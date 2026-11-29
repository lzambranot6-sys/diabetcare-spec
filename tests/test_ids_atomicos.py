"""Fase 2 · Tarea 3: asignación atómica de IDs (ids_atomicos.py).

- Pruebas de lógica: siempre (sin BD).
- Prueba de CONCURRENCIA real: solo con scripts/pruebas_ensayo.py, porque el
  cerrojo es un advisory lock de PostgreSQL. Usa una base de ensayo y una
  tabla ClickHouse simulada en memoria.
"""

from __future__ import annotations

import os
import threading
import time

import pytest

import ids_atomicos

requiere_ensayo = pytest.mark.skipif(
    os.getenv("DIABETCARE_PRUEBAS_ENSAYO") != "1"
    or not any(m in os.getenv("DB_NAME", "") for m in ("pruebas", "ensayo")),
    reason="Ejecutar con: python scripts/pruebas_ensayo.py",
)


class TablaCH:
    """Tabla ClickHouse en memoria con una lectura de max() 'lenta' para
    forzar la intercalación entre hilos si no hubiera cerrojo."""

    def __init__(self):
        self.ids: list[int] = []
        self._mutex = threading.Lock()

    def query(self, sql):
        with self._mutex:
            m = max(self.ids, default=0)
        time.sleep(0.01)

        class R:
            result_rows = [[m]]
        return R()

    def insertar(self, ids):
        time.sleep(0.005)
        with self._mutex:
            self.ids.extend(ids)


def test_clave_estable_y_distinta():
    a = ids_atomicos.clave_cerrojo("diabetcare.diabetes_clinical", "id_paciente")
    assert a == ids_atomicos.clave_cerrojo("diabetcare.diabetes_clinical", "id_paciente")
    assert a != ids_atomicos.clave_cerrojo("diabetcare.dim_raza", "id_raza")
    assert 0 <= a < 2**63


@pytest.mark.parametrize("tabla,col", [("x; DROP", "id"), ("t", "id) FROM t; --")])
def test_rechaza_identificadores_no_validos(tabla, col):
    with pytest.raises(ValueError):
        with ids_atomicos.reservar_ids(None, None, tabla, col):
            pass


def test_sin_cerrojo_habria_duplicados():
    """Control: demuestra que el doble de CH sí produce colisiones sin cerrojo."""
    ch = TablaCH()

    def escritor():
        m = ch.query("")
        ch.insertar([m.result_rows[0][0] + 1])

    hilos = [threading.Thread(target=escritor) for _ in range(8)]
    [h.start() for h in hilos]
    [h.join() for h in hilos]
    assert len(set(ch.ids)) < len(ch.ids)


@requiere_ensayo
def test_concurrencia_real_sin_duplicados():
    import psycopg2
    from config import DB_CONFIG

    ch = TablaCH()
    errores = []

    def escritor(cantidad):
        conn = psycopg2.connect(**DB_CONFIG)
        try:
            with ids_atomicos.reservar_ids(conn, ch, "diabetcare.prueba_concurrencia",
                                           "id_paciente", cantidad) as ids:
                ch.insertar(list(ids))
        except Exception as e:  # pragma: no cover
            errores.append(e)
        finally:
            conn.close()

    hilos = [threading.Thread(target=escritor, args=(1 if i % 3 else 5,)) for i in range(12)]
    [h.start() for h in hilos]
    [h.join(60) for h in hilos]
    assert not errores
    assert len(ch.ids) == len(set(ch.ids)) == 8 * 1 + 4 * 5
    assert sorted(ch.ids) == list(range(1, 29))


@requiere_ensayo
def test_el_cerrojo_se_libera_tras_un_error():
    import psycopg2
    from config import DB_CONFIG

    ch = TablaCH()
    conn = psycopg2.connect(**DB_CONFIG)
    with pytest.raises(RuntimeError):
        with ids_atomicos.reservar_ids(conn, ch, "diabetcare.prueba_error", "id"):
            raise RuntimeError("fallo en la inserción")
    otra = psycopg2.connect(**DB_CONFIG)
    try:
        with otra.cursor() as cur:
            cur.execute("SELECT pg_try_advisory_xact_lock(%s)",
                        (ids_atomicos.clave_cerrojo("diabetcare.prueba_error", "id"),))
            assert cur.fetchone()[0] is True
        otra.rollback()
    finally:
        otra.close()
        conn.close()


def test_guardian_solo_admite_el_clickhouse_de_ensayo(monkeypatch):
    """El guardián deja pasar únicamente el ClickHouse de ensayo indicado."""
    import sys
    from pathlib import Path

    import clickhouse_connect
    import psycopg2

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    import regresion_ab

    llamadas = []
    monkeypatch.setattr(clickhouse_connect, "get_client", lambda *a, **k: llamadas.append(k) or "cliente")
    monkeypatch.setattr(psycopg2, "connect", psycopg2.connect)
    import smtplib
    monkeypatch.setattr(smtplib, "SMTP", smtplib.SMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", smtplib.SMTP_SSL)
    # Todo lo que el guardián sustituye se restaura al terminar la prueba.
    import clickhouse_connect.driver as _drv
    import requests
    monkeypatch.setattr(_drv, "create_client", _drv.create_client)
    monkeypatch.setattr(requests.Session, "request", requests.Session.request)
    regresion_ab.instalar_guardian("x_pruebas", ("127.0.0.1", 18123))
    assert clickhouse_connect.get_client(host="127.0.0.1", port=18123) == "cliente"
    with pytest.raises(regresion_ab.BloqueadoPorGuardian):
        clickhouse_connect.get_client(host="localhost", port=8123)
    assert len(llamadas) == 1
