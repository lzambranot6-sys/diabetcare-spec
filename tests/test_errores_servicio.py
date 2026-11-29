"""Fase 2 · Tarea 9: servicio caído o módulo sin tablas -> 503 controlado, no 500."""

from __future__ import annotations

import os
from contextlib import contextmanager

import psycopg2
import psycopg2.errors
import pytest
from clickhouse_connect.driver.exceptions import OperationalError, ProgrammingError

from auth import User

pytestmark = pytest.mark.skipif(
    os.getenv("DIABETCARE_PRUEBAS_AISLADAS") != "1",
    reason="Ejecutar con: python scripts/pruebas_aisladas.py",
)


def _conexion_que_lanza(exc):
    @contextmanager
    def _cm():
        class _Cur:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def execute(self, *a, **k): raise exc
            def fetchone(self): return None
            def fetchall(self): return []

        class _Conn:
            def cursor(self, *a, **k): return _Cur()
            def commit(self): pass
            def rollback(self): pass
        yield _Conn()
    return _cm


def _cliente(monkeypatch, ch_exc=None, pg_exc=None):
    import app as modulo

    usuario = User(1, "admin", ["admin"], "Admin")
    monkeypatch.setattr(modulo, "load_user_from_db", lambda conn, uid: usuario)
    monkeypatch.setattr(modulo, "_session_is_active", lambda: True)
    if pg_exc is not None:
        monkeypatch.setattr(modulo, "get_db_connection", _conexion_que_lanza(pg_exc))
    else:
        @contextmanager
        def _neutra():
            yield None
        monkeypatch.setattr(modulo, "get_db_connection", _neutra)

    def _ch():
        raise ch_exc
    if ch_exc is not None:
        monkeypatch.setattr(modulo, "get_ch_client", _ch)
    modulo.app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
    c = modulo.app.test_client()
    with c.session_transaction() as s:
        s["_user_id"] = "1"
        s["_fresh"] = True
    return c, modulo


@pytest.mark.parametrize("exc", [OperationalError("sin conexión"), ConnectionError("x")])
def test_clickhouse_caido_es_503(monkeypatch, exc):
    c, _ = _cliente(monkeypatch, ch_exc=exc, pg_exc=psycopg2.errors.UndefinedTable("x"))
    r = c.get("/analisis")
    assert r.status_code == 503
    assert "Servicio analítico no disponible" in r.get_data(as_text=True)


def test_tabla_inexistente_es_503(monkeypatch):
    c, _ = _cliente(monkeypatch, ch_exc=ConnectionError("x"),
                    pg_exc=psycopg2.errors.UndefinedTable("no existe empleados"))
    r = c.get("/personal")
    assert r.status_code in (503,)
    txt = r.get_data(as_text=True)
    assert "Módulo pendiente de instalación" in txt or "Servicio analítico" in txt


def test_postgresql_caido_es_503(monkeypatch):
    c, modulo = _cliente(monkeypatch)
    with modulo.app.test_request_context("/x"):
        resp, status = modulo._base_operativa_caida(psycopg2.OperationalError("caído"))
    assert status == 503


def test_errores_de_programacion_siguen_siendo_500(monkeypatch):
    """Un SQL mal escrito es un bug: no debe ocultarse como 'servicio caído'."""
    c, modulo = _cliente(monkeypatch, ch_exc=ProgrammingError("SQL inválido"))
    monkeypatch.setitem(modulo.app.config, "PROPAGATE_EXCEPTIONS", False)
    r = c.get("/analisis")
    assert r.status_code == 500


def test_violacion_de_fk_es_409_explicativo(monkeypatch):
    """Con las FK de pg_001, borrar algo referenciado no debe dar 500."""
    _, modulo = _cliente(monkeypatch)

    class _Diag:
        constraint_name = "fk_departamentos_id_clinica"

    class _FK(psycopg2.errors.ForeignKeyViolation):
        diag = _Diag()

    with modulo.app.test_request_context("/clinicas/eliminar/1", method="POST"):
        resp, status = modulo._registro_con_dependencias(_FK())
    assert status == 409 and "información relacionada" in resp


def test_dashboard_avisa_si_la_analitica_no_responde(monkeypatch):
    c, _ = _cliente(monkeypatch, ch_exc=ConnectionError("x"))
    r = c.get("/")
    assert r.status_code == 200
    assert "Las métricas no están disponibles" in r.get_data(as_text=True)
