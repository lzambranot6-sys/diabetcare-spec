"""Fase 2 · Tarea 6: validación técnica vs. rango clínico (validacion.py)."""

from __future__ import annotations

import os
from contextlib import contextmanager

import pytest

import validacion as val
from auth import User


class TestMedidas:
    def test_valor_normal_sin_avisos(self):
        avisos = []
        assert val.medida({"bmi": "24,5"}, "bmi", avisos) == 24.5
        assert avisos == []

    @pytest.mark.parametrize("campo,valor", [
        ("blood_glucose_level", "1200"),  # estado hiperosmolar: extremo pero posible
        ("hba1c_level", "18"),
        ("bmi", "72"),
        ("age", "104"),
    ])
    def test_extremo_clinico_se_acepta_con_aviso(self, campo, valor):
        avisos = []
        assert val.medida({campo: valor}, campo, avisos) == float(valor)
        assert len(avisos) == 1 and "fuera del rango habitual" in avisos[0]

    @pytest.mark.parametrize("campo,valor", [
        ("age", "-1"), ("bmi", "0"), ("blood_glucose_level", "0"),
        ("hba1c_level", "40"), ("age", "abc"), ("bmi", "nan"), ("bmi", "inf"),
    ])
    def test_imposible_o_no_numerico_se_rechaza(self, campo, valor):
        with pytest.raises(val.ErrorValidacion):
            val.medida({campo: valor}, campo, [])

    def test_obligatorio_y_defecto(self):
        with pytest.raises(val.ErrorValidacion, match="obligatorio"):
            val.medida({}, "age", [])
        assert val.medida({}, "age", [], defecto=45) == 45


class TestEnteros:
    @pytest.mark.parametrize("valor", ["2", "", "1.5", "x", "-1"])
    def test_binario(self, valor):
        if valor == "":
            with pytest.raises(val.ErrorValidacion):
                val.binario({"b": valor}, "b", "B")
            return
        with pytest.raises(val.ErrorValidacion):
            val.binario({"b": valor}, "b", "B")

    def test_binario_valido(self):
        assert val.binario({"b": "1"}, "b", "B") == 1
        assert val.binario({}, "b", "B", defecto=0) == 0

    def test_id_fuera_de_uint8(self):
        with pytest.raises(val.ErrorValidacion):
            val.id_dimension({"c": "256"}, "c", "Clínica")
        assert val.id_dimension({"c": "255"}, "c", "Clínica") == 255

    def test_anio(self):
        with pytest.raises(val.ErrorValidacion):
            val.anio({"year": "1800"})
        assert val.anio({"year": "2021"}) == 2021


class TestAmbito:
    def test_admin_usa_el_formulario(self):
        assert val.ambito_alta(User(1, "a", ["admin"], "A"), 4, 6) == (4, 6)

    def test_medico_usa_su_clinica_y_su_medico(self):
        m = User(2, "m", ["medico"], "M", id_clinica=1, id_medico=3)
        assert val.ambito_alta(m, 5, 6) == (1, 3)

    def test_sin_clinica_se_rechaza(self):
        with pytest.raises(val.ErrorValidacion):
            val.ambito_alta(User(2, "m", ["medico"], "M"), 5, 6)


# ------------------------------------------------------------- rutas
@pytest.mark.skipif(os.getenv("DIABETCARE_PRUEBAS_AISLADAS") != "1",
                    reason="Ejecutar con: python scripts/pruebas_aisladas.py")
class TestRutaFact:
    def _cliente(self, monkeypatch, usuario, anios=((3, 2019),)):
        import app as modulo

        insertados = []

        class CH:
            def query(self, sql, parameters=None):
                class R:
                    pass
                r = R()
                if "dim_rango_edad" in sql:
                    r.result_rows = [(1, "Niño/Adolescente", 0, 17), (2, "Adulto Joven", 18, 35),
                                     (3, "Adulto", 36, 59), (4, "Adulto Mayor", 60, 120)]
                elif "dim_anio" in sql and parameters:
                    r.result_rows = [[i] for i, a in anios if a == parameters["y"]]
                elif "dim_anio" in sql:  # listado completo (alta con año: crear_o_obtener)
                    r.result_rows = [list(x) for x in anios]
                else:
                    r.result_rows = [[100]]
                return r

            def insert(self, tabla, filas, column_names=None):
                insertados.append(dict(zip(column_names, filas[0])))

        @contextmanager
        def _conn():
            class _Cur:
                def __enter__(self): return self
                def __exit__(self, *a): return False
                def execute(self, *a, **k): pass
            class _C:
                def cursor(self): return _Cur()
                def rollback(self): pass
            yield _C()

        monkeypatch.setattr(modulo, "load_user_from_db", lambda conn, uid: usuario)
        monkeypatch.setattr(modulo, "_session_is_active", lambda: True)
        monkeypatch.setattr(modulo, "get_db_connection", _conn)
        monkeypatch.setattr(modulo, "get_ch_client", lambda: CH())
        modulo.app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
        c = modulo.app.test_client()
        with c.session_transaction() as s:
            s["_user_id"] = str(usuario.id_usuario)
            s["_fresh"] = True
        return c, insertados

    FORM = {"id_genero": "1", "id_ubicacion": "2", "id_fumado": "1", "id_rango_edad": "3",
            "age": "50", "bmi": "28", "hba1c_level": "7.1", "blood_glucose_level": "180",
            "hypertension": "0", "heart_disease": "0", "diabetes": "1", "year": "2019",
            "id_clinica": "5", "id_medico": "6"}

    def test_campo_vacio_no_da_500(self, monkeypatch):
        c, ins = self._cliente(monkeypatch, User(1, "a", ["admin"], "A"))
        r = c.post("/fact/crear", data=dict(self.FORM, age=""))
        assert r.status_code == 302 and not ins

    def test_medico_no_puede_registrar_en_otra_clinica(self, monkeypatch):
        m = User(2, "m", ["medico"], "M", id_clinica=1, id_medico=3)
        c, ins = self._cliente(monkeypatch, m)
        c.post("/fact/crear", data=self.FORM)
        assert ins and ins[0]["id_clinica"] == 1 and ins[0]["id_medico"] == 3
        assert ins[0]["id_paciente"] == 101

    def test_anio_inexistente_se_rechaza(self, monkeypatch):
        c, ins = self._cliente(monkeypatch, User(1, "a", ["admin"], "A"))
        c.post("/fact/crear", data=dict(self.FORM, year="2024"))
        assert not ins

    def test_glucosa_extrema_se_registra(self, monkeypatch):
        # Fase 3 · roles: registrar mediciones clínicas es del médico.
        m = User(2, "m", ["medico"], "M", id_clinica=1, id_medico=3)
        c, ins = self._cliente(monkeypatch, m)
        c.post("/fact/crear", data=dict(self.FORM, blood_glucose_level="1250"))
        assert ins and ins[0]["blood_glucose_level"] == 1250 and ins[0]["id_anio"] == 3

    def test_admin_global_no_registra_datos_clinicos(self, monkeypatch):
        c, ins = self._cliente(monkeypatch, User(1, "a", ["admin"], "A"))
        r = c.post("/fact/crear", data=self.FORM)
        assert r.status_code == 302 and not ins
