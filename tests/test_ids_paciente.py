"""Fase 2 · Tarea 1: el ID de ClickHouse nunca se confunde con el de PostgreSQL."""

from __future__ import annotations

import os
from contextlib import contextmanager

import pytest

from auth import User

pytestmark = pytest.mark.skipif(
    os.getenv("DIABETCARE_PRUEBAS_AISLADAS") != "1",
    reason="Ejecutar con: python scripts/pruebas_aisladas.py",
)


class PacientesPG:
    """Tabla pacientes en memoria: id_pg -> (id_clinica, id_registro_tamizaje, activo)."""

    def __init__(self, filas):
        self.filas = dict(filas)
        self.sql = []

    @contextmanager
    def conexion(self):
        pg = self

        class _Cur:
            def __enter__(self): return self
            def __exit__(self, *a): return False

            def execute(self, sql, params=None):
                pg.sql.append((sql, params))
                self.res = []
                if "WHERE id_registro_tamizaje = %s OR id_paciente = %s" in sql:
                    # consulta antigua (ambigua): se emula para que la prueba la detecte
                    self.res = [(i, f[0], f[1]) for i, f in sorted(pg.filas.items())
                                if f[1] == params[0] or i == params[1]][:1]
                elif "FROM pacientes WHERE id_registro_tamizaje = %s" in sql:
                    self.res = [(i, f[0]) for i, f in sorted(pg.filas.items()) if f[1] == params[0]]
                elif sql.startswith("UPDATE pacientes SET activo = FALSE"):
                    c, r, _ = pg.filas[params[0]]
                    pg.filas[params[0]] = (c, r, False)

            def fetchall(self): return self.res
            def fetchone(self): return self.res[0] if self.res else None

        class _Conn:
            def cursor(self, *a, **k): return _Cur()
            def commit(self): pass
            def rollback(self): pass
        yield _Conn()


class CH:
    def __init__(self):
        self.comandos = []

    def command(self, sql, settings=None):
        self.comandos.append(sql)


def _cliente(monkeypatch, pg, ch, usuario):
    import app as modulo

    monkeypatch.setattr(modulo, "load_user_from_db", lambda conn, uid: usuario)
    monkeypatch.setattr(modulo, "_session_is_active", lambda: True)
    monkeypatch.setattr(modulo, "get_db_connection", pg.conexion)
    monkeypatch.setattr(modulo, "get_ch_client", lambda: ch)
    modulo.app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
    c = modulo.app.test_client()
    with c.session_transaction() as s:
        s["_user_id"] = "1"
        s["_fresh"] = True
    return c


ADMIN = User(1, "admin", ["admin"], "Admin")


def test_fila_ch_sin_expediente_no_toca_al_paciente_pg_con_el_mismo_numero(monkeypatch):
    # PG 5 está enlazado a la fila CH 4000; la fila CH 5 no tiene expediente.
    pg, ch = PacientesPG({5: (1, 4000, True)}), CH()
    r = _cliente(monkeypatch, pg, ch, ADMIN).post("/pacientes/eliminar/5")
    assert r.status_code == 302
    assert pg.filas[5][2] is True          # antes: se daba de baja a PG 5
    assert ch.comandos == []               # antes: se borraba la fila CH 4000


def test_baja_por_enlace_explicito(monkeypatch):
    pg, ch = PacientesPG({5: (1, 4000, True)}), CH()
    _cliente(monkeypatch, pg, ch, ADMIN).post("/pacientes/eliminar/4000")
    assert pg.filas[5][2] is False
    assert ch.comandos == ["ALTER TABLE diabetcare.diabetes_clinical DELETE WHERE id_paciente = 4000"]


def test_enlace_ambiguo_no_modifica(monkeypatch):
    pg, ch = PacientesPG({5: (1, 4000, True), 6: (1, 4000, True)}), CH()
    _cliente(monkeypatch, pg, ch, ADMIN).post("/pacientes/eliminar/4000")
    assert pg.filas[5][2] and pg.filas[6][2] and not ch.comandos


def test_medico_de_otra_clinica_no_puede_dar_de_baja(monkeypatch):
    pg, ch = PacientesPG({5: (2, 4000, True)}), CH()
    medico = User(2, "m", ["medico"], "M", id_clinica=1, id_medico=1)
    _cliente(monkeypatch, pg, ch, medico).post("/pacientes/eliminar/4000")
    assert pg.filas[5][2] is True and not ch.comandos


def test_editar_fila_sin_expediente_no_modifica(monkeypatch):
    pg, ch = PacientesPG({5: (1, 4000, True)}), CH()
    _cliente(monkeypatch, pg, ch, ADMIN).post(
        "/pacientes/5/editar", data={"nombres": "A", "apellidos": "B"})
    assert not any(s.startswith("UPDATE pacientes") for s, _ in pg.sql)
    assert ch.comandos == []


class _PGConteo:
    def __init__(self, n):
        self.n = n

    @contextmanager
    def conexion(self):
        n = self.n

        class _Cur:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def execute(self, *a, **k): pass
            def fetchone(self): return (n,)

        class _Conn:
            def cursor(self, *a, **k): return _Cur()
        yield _Conn()


class CHConSettings(CH):
    def command(self, sql, settings=None):
        self.comandos.append((sql, settings))


def test_fact_eliminar_bloquea_fila_enlazada(monkeypatch):
    ch = CHConSettings()
    _cliente(monkeypatch, _PGConteo(1), ch, ADMIN).post("/fact/eliminar/4000")
    assert ch.comandos == []


def test_fact_eliminar_fila_sin_expediente(monkeypatch):
    ch = CHConSettings()
    _cliente(monkeypatch, _PGConteo(0), ch, ADMIN).post("/fact/eliminar/4000")
    assert ch.comandos == [("ALTER TABLE diabetcare.diabetes_clinical DELETE WHERE id_paciente = 4000",
                            {"mutations_sync": 2})]
