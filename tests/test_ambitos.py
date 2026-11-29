"""Fase 3 · Regla central de ámbito (ambitos.py) y rutas que la usan."""

from __future__ import annotations

import os
from contextlib import contextmanager

import pytest

import ambitos
from auth import User

ADMIN = User(1, "a", ["admin"], "A")
ANALISTA = User(3, "an", ["analista"], "An")
MEDICO_1 = User(2, "m", ["medico"], "M", id_clinica=1, id_medico=1)
ADMIN_CLI_1 = User(5, "c", ["admin_clinica"], "C", id_clinica=1)
MEDICO_SIN = User(9, "s", ["medico"], "S", id_clinica=0)
PACIENTE = User(6, "p", ["paciente"], "P", id_clinica=1)


@pytest.mark.parametrize("user,clinica,esperado", [
    (ADMIN, 2, True), (ANALISTA, 2, True), (MEDICO_1, 1, True), (MEDICO_1, 2, False),
    (ADMIN_CLI_1, 1, True), (ADMIN_CLI_1, 2, False), (MEDICO_SIN, 1, False),
    (PACIENTE, 1, False),
])
def test_clinica_visible(user, clinica, esperado):
    assert ambitos.clinica_visible(user, clinica) is esperado


@pytest.mark.parametrize("user,esperado", [(ADMIN, True), (ANALISTA, True), (MEDICO_1, False)])
def test_paciente_sin_clinica_solo_global(user, esperado):
    assert ambitos.paciente_visible(user, None) is esperado


class _Cur:
    def __init__(self, fila): self.fila = fila
    def execute(self, sql, params=None): self.sql = sql
    def fetchone(self): return self.fila


def test_paciente_en_ambito_consulta_pg():
    assert ambitos.paciente_en_ambito(_Cur((1,)), MEDICO_1, 7) is True
    assert ambitos.paciente_en_ambito(_Cur((2,)), MEDICO_1, 7) is False
    assert ambitos.paciente_en_ambito(_Cur(None), ADMIN, 7) is False


# ------------------------------------------------------------- rutas
@pytest.mark.skipif(os.getenv("DIABETCARE_PRUEBAS_AISLADAS") != "1",
                    reason="Ejecutar con: python scripts/pruebas_aisladas.py")
class TestRecetas:
    def _cliente(self, monkeypatch, usuario, clinica_paciente):
        import app as modulo

        escrituras = []

        @contextmanager
        def _conn():
            class C:
                def __enter__(self): return self
                def __exit__(self, *a): return False
                def execute(self, sql, params=None):
                    self.sql = sql
                    if sql.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
                        escrituras.append(sql)
                def fetchone(self):
                    if "SELECT id_clinica FROM pacientes" in self.sql:
                        return (clinica_paciente,)
                    return None
                def fetchall(self): return []

            class Conn:
                def cursor(self, *a, **k): return C()
                def commit(self): pass
                def rollback(self): pass
            yield Conn()

        monkeypatch.setattr(modulo, "load_user_from_db", lambda conn, uid: usuario)
        monkeypatch.setattr(modulo, "_session_is_active", lambda: True)
        monkeypatch.setattr(modulo, "get_db_connection", _conn)
        monkeypatch.setattr(modulo, "_ensure_modulo_recetas", lambda: None)
        monkeypatch.setattr(modulo, "_seed_interacciones_basicas", lambda cur: None)
        modulo.app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
        c = modulo.app.test_client()
        with c.session_transaction() as s:
            s["_user_id"] = str(usuario.id_usuario)
            s["_fresh"] = True
        return c, escrituras

    def test_detalle_de_paciente_ajeno_no_se_carga(self, monkeypatch):
        c, _ = self._cliente(monkeypatch, MEDICO_1, 2)
        r = c.get("/recetas?id_paciente=12")
        assert "No tienes acceso a ese paciente" in r.get_data(as_text=True)

    @pytest.mark.parametrize("ruta,datos", [
        ("/recetas/enviar", {"id_paciente": "12", "id_medicamento": "1", "dosis": "1"}),
        ("/recetas/alergia", {"id_paciente": "12", "sustancia": "penicilina"}),
    ])
    def test_post_sobre_paciente_ajeno_no_escribe(self, monkeypatch, ruta, datos):
        c, escrituras = self._cliente(monkeypatch, MEDICO_1, 2)
        r = c.post(ruta, data=datos)
        assert r.status_code == 302 and escrituras == []


# ------------------------------------------------- escrituras al navegar
@pytest.mark.skipif(os.getenv("DIABETCARE_PRUEBAS_AISLADAS") != "1",
                    reason="Ejecutar con: python scripts/pruebas_aisladas.py")
class TestSinEscriturasAlNavegar:
    def test_columna_nombre_ch_solo_se_altera_si_falta(self, monkeypatch):
        import app as modulo

        class CH:
            def __init__(self, existe): self.existe, self.comandos = existe, []
            def query(self, sql):
                class R: pass
                r = R(); r.result_rows = [[1 if self.existe else 0]]
                return r
            def command(self, sql): self.comandos.append(sql)

        for existe, alteraciones in ((True, 0), (False, 1)):
            monkeypatch.setattr(modulo, "_ch_columna_nombre_ok", False)
            ch = CH(existe)
            modulo._ensure_ch_nombre_paciente(ch)
            modulo._ensure_ch_nombre_paciente(ch)  # segunda vez: ni siquiera consulta
            assert len(ch.comandos) == alteraciones

    def test_modulo_recetas_no_escribe_si_ya_esta(self, monkeypatch):
        import app as modulo

        sql = []

        @contextmanager
        def _conn():
            class C:
                def __enter__(self): return self
                def __exit__(self, *a): return False
                def execute(self, s, p=None): sql.append(s.strip().split()[0].upper())
                def fetchone(self): return (True, 7)
            class Conn:
                def cursor(self): return C()
                def commit(self): sql.append("COMMIT")
                def rollback(self): pass
            yield Conn()

        monkeypatch.setattr(modulo, "get_db_connection", _conn)
        monkeypatch.setattr(modulo, "_modulo_recetas_ok", False)
        modulo._ensure_modulo_recetas()
        modulo._ensure_modulo_recetas()
        assert sql == ["SELECT"]
