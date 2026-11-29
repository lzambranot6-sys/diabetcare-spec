"""Fase 2 · Tarea 4: autenticación, licencia y aislamiento (pruebas AISLADAS)."""

from __future__ import annotations

import os
from contextlib import contextmanager

import pytest
from psycopg2 import errors as pg_errors

import auth
from auth import User, clinic_filter_clause

pytestmark = pytest.mark.skipif(
    os.getenv("DIABETCARE_PRUEBAS_AISLADAS") != "1",
    reason="Ejecutar con: python scripts/pruebas_aisladas.py",
)


class CursorGuion:
    """Cursor falso: cada SELECT consume la siguiente acción del guion
    (una excepción a lanzar o la fila que devolverá fetchone)."""

    def __init__(self, guion):
        self.guion = list(guion)
        self.sql: list[str] = []
        self._fila = None

    def __enter__(self): return self
    def __exit__(self, *a): return False

    def execute(self, sql, params=None):
        self.sql.append(sql.strip().split()[0] + " " + sql.strip().split()[1])
        if sql.startswith(("SAVEPOINT", "RELEASE", "ROLLBACK")):
            return
        accion = self.guion.pop(0)
        if isinstance(accion, Exception):
            raise accion
        self._fila = accion

    def fetchone(self):
        return self._fila


class TestFilaUsuario:
    def test_esquema_completo(self):
        cur = CursorGuion([(1, "u", "h", "N", 3, 4, 5)])
        assert auth._fila_usuario(cur, "id_usuario = %s", 1) == (1, "u", "h", "N", 3, 4, 5)
        assert cur.sql == ["SAVEPOINT dc_auth", "SELECT id_usuario,", "RELEASE SAVEPOINT"]

    def test_columna_ausente_usa_savepoint_y_reintenta(self):
        cur = CursorGuion([pg_errors.UndefinedColumn(), (1, "u", "h", "N", 3, 4)])
        assert auth._fila_usuario(cur, "id_usuario = %s", 1) == (1, "u", "h", "N", 3, 4)
        assert "ROLLBACK TO" in cur.sql  # la transacción no queda abortada

    def test_otros_errores_no_se_ocultan(self):
        cur = CursorGuion([pg_errors.InsufficientPrivilege()])
        with pytest.raises(pg_errors.InsufficientPrivilege):
            auth._fila_usuario(cur, "id_usuario = %s", 1)


class TestLicencia:
    def test_error_al_consultar_es_sin_licencia(self):
        cur = CursorGuion([pg_errors.UndefinedTable()])
        assert auth._consultar_licencia(cur, 9, 6, 7, ["medico"]) == (False, None)

    def test_plan_individual(self):
        cur = CursorGuion([(1,)])
        assert auth._consultar_licencia(cur, 9, 6, 7, ["medico"]) == (True, "individual")

    def test_admin_no_consulta(self):
        assert auth._consultar_licencia(None, 1, 0, 0, ["admin"]) == (True, "admin")


class TestAmbito:
    @pytest.mark.parametrize("roles,clinica,esperado", [
        (["admin"], 0, False),
        (["medico"], 3, False),
        (["medico"], 0, True),
        (["admin_clinica"], 0, True),
        (["analista", "medico"], 0, True),
        (["analista"], 0, False),
        (["paciente"], 0, False),
    ])
    def test_sin_ambito(self, roles, clinica, esperado):
        assert User(1, "u", roles, "N", id_clinica=clinica).sin_ambito is esperado

    @pytest.mark.parametrize("roles,clinica,esperado", [
        (["admin"], 0, ""),
        (["admin", "medico"], 2, ""),
        (["medico"], 2, " AND dc.id_clinica = 2"),
        (["admin_clinica"], 5, " AND dc.id_clinica = 5"),
        (["medico"], 0, auth.FILTRO_SIN_ACCESO),
        (["analista"], 0, ""),
        (["analista", "medico"], 4, " AND dc.id_clinica = 4"),
        (["paciente"], 2, auth.FILTRO_SIN_ACCESO),
        ([], 0, auth.FILTRO_SIN_ACCESO),
    ])
    def test_filtro_clinica(self, roles, clinica, esperado):
        assert clinic_filter_clause(roles, clinica) == esperado


class TestAutenticar:
    def test_usuario_inexistente_iguala_tiempo(self, monkeypatch):
        llamadas = []
        monkeypatch.setattr(auth, "_igualar_tiempo", lambda p: llamadas.append(p))

        class _Conn:
            def cursor(self): return CursorGuion([None])
        assert auth.authenticate(_Conn(), "nadie", "x") is None
        assert llamadas == ["x"]

    def test_hash_vacio_no_autentica(self):
        class _Conn:
            def cursor(self): return CursorGuion([(1, "u", "", "N", 1, 0, 0)])
        assert auth.authenticate(_Conn(), "u", "") is None


# ------------------------------------------------------------- rutas
@contextmanager
def _conexion(filas=None):
    class _Cur:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def execute(self, *a, **k): pass
        def fetchone(self): return filas
        def fetchall(self): return []

    class _Conn:
        def cursor(self, *a, **k): return _Cur()
        def commit(self): pass
        def rollback(self): pass
    yield _Conn()


def _cliente(monkeypatch, usuario):
    import app as modulo

    monkeypatch.setattr(modulo, "load_user_from_db", lambda conn, uid: usuario)
    monkeypatch.setattr(modulo, "_session_is_active", lambda: True)
    monkeypatch.setattr(modulo, "get_db_connection", _conexion)
    modulo.app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
    c = modulo.app.test_client()
    with c.session_transaction() as s:
        s["_user_id"] = str(usuario.id_usuario)
        s["_fresh"] = True
    return c, modulo


class TestCierreSinAmbito:
    def test_medico_sin_clinica_no_entra_a_datos(self, monkeypatch):
        c, _ = _cliente(monkeypatch, User(9, "m", ["medico"], "M", id_clinica=0, id_medico=7))
        for ruta in ("/pacientes", "/citas", "/historias", "/"):
            r = c.get(ruta)
            assert r.status_code == 302 and r.headers["Location"].endswith("/cuenta/sin-ambito"), ruta
        r = c.post("/pacientes/eliminar/5")
        assert r.headers["Location"].endswith("/cuenta/sin-ambito")

    def test_pagina_de_aviso_403(self, monkeypatch):
        c, _ = _cliente(monkeypatch, User(9, "m", ["medico"], "M", id_clinica=0))
        r = c.get("/cuenta/sin-ambito")
        assert r.status_code == 403 and "clínica asignada" in r.get_data(as_text=True)

    def test_medico_con_clinica_no_afectado(self, monkeypatch):
        c, modulo = _cliente(monkeypatch, User(2, "m", ["medico"], "M", id_clinica=1, id_medico=1))
        monkeypatch.setitem(modulo.app.config, "PROPAGATE_EXCEPTIONS", False)
        r = c.get("/historias")  # el doble de BD no tiene datos: basta con que no redirija
        assert not r.headers.get("Location", "").endswith("/cuenta/sin-ambito")


class TestLimiteIntentos:
    def _login(self, monkeypatch, fallos):
        import app as modulo

        auditados = []
        monkeypatch.setattr(modulo, "get_db_connection", lambda: _conexion(fallos))
        monkeypatch.setattr(modulo, "_audit_login_attempt",
                            lambda conn, u, ok, motivo="": auditados.append(motivo))
        monkeypatch.setattr(modulo, "_login_stats", lambda: {})
        monkeypatch.setattr(modulo, "authenticate", lambda conn, u, p: None)
        modulo.app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
        r = modulo.app.test_client().post("/login", data={"username": "u", "password": "x"})
        return r, auditados

    def test_bloqueo_por_usuario(self, monkeypatch):
        import app as modulo
        r, auditados = self._login(monkeypatch, (modulo.LOGIN_MAX_FALLOS_USUARIO, 0))
        assert r.status_code == 429 and auditados == ["bloqueado por intentos"]

    def test_bloqueo_por_ip(self, monkeypatch):
        import app as modulo
        r, _ = self._login(monkeypatch, (0, modulo.LOGIN_MAX_FALLOS_IP))
        assert r.status_code == 429

    def test_por_debajo_del_limite(self, monkeypatch):
        r, auditados = self._login(monkeypatch, (1, 1))
        assert r.status_code == 200 and auditados == ["credenciales inválidas"]


class TestIPCliente:
    def test_ignora_x_forwarded_for_por_defecto(self, monkeypatch):
        import app as modulo
        monkeypatch.delenv("CONFIAR_PROXY", raising=False)
        with modulo.app.test_request_context(
                "/", headers={"X-Forwarded-For": "1.2.3.4"}, environ_base={"REMOTE_ADDR": "9.9.9.9"}):
            assert modulo._client_ip() == "9.9.9.9"

    def test_proxy_de_confianza(self, monkeypatch):
        import app as modulo
        monkeypatch.setenv("CONFIAR_PROXY", "1")
        with modulo.app.test_request_context(
                "/", headers={"X-Forwarded-For": "1.2.3.4, 10.0.0.1"},
                environ_base={"REMOTE_ADDR": "9.9.9.9"}):
            assert modulo._client_ip() == "1.2.3.4"
