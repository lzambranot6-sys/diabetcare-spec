"""Fase 3 · Informes de la demo: rankings, procedencia y filtros (sin BD)."""

from __future__ import annotations

import json
import re

import pytest

import informes
import procedencia
from auth import User


class Conn:
    """clinicas: id, nombre, activa, tipo · medicos: id, nombre, id_clinica."""

    CLINICAS = [(1, "Clínica Central", True, "institucion"),
                (2, "DiabetCare Norte", True, "institucion"),
                (6, "Consultorio de Persona Real", True, "institucion"),
                (7, "Consultorio eliminado #7", False, "institucion"),
                (15, "Consultorio de Otra Persona", True, "consultorio_independiente")]
    MEDICOS = [(1, "Dr. Uno", 1), (3, "Dra. Tres", 2), (7, "Persona Real", 6),
               (8, "Médico eliminado #8", 7), (11, "Otra Persona", 15)]

    def cursor(self):
        conn = self

        class C:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def execute(self, sql, params=None): self.sql = sql
            def fetchone(self): return (True,)
            def fetchall(self):
                if "FROM clinicas" in self.sql:
                    return conn.CLINICAS
                if "FROM medicos" in self.sql:
                    return conn.MEDICOS
                return []
        return C()

    def rollback(self): pass


class CH:
    """Por clínica: 1->100, 2->80, 6->4, 7->1, 15->2 · por médico igual."""
    POR_CLI = [(1, 100), (2, 80), (6, 4), (7, 1), (15, 2)]
    POR_MED = [(1, 1, 100), (3, 2, 80), (7, 6, 4), (8, 7, 1), (11, 15, 2)]

    def __init__(self, huella=(187, "999")):
        self.huella = huella
        self.sql = []

    def query(self, sql):
        self.sql.append(sql)

        class R:
            pass
        r = R()
        if "GROUP BY dc.id_medico" in sql:
            r.result_rows = self.POR_MED
        elif "GROUP BY dc.id_clinica" in sql:
            r.result_rows = self.POR_CLI
        elif "sum(cityHash64" in sql:
            r.result_rows = [self.huella]
        elif "countIf((dc.id_paciente" in sql:
            r.result_rows = [(150, 187)]
        elif "countIf(hypertension" in sql:
            r.result_rows = [(187, 90, 40)]
        else:
            r.result_rows = [(0,)]
        return r


@pytest.fixture(autouse=True)
def excluir_6(monkeypatch):
    monkeypatch.setenv("AFILIACION_EXCLUIR_CLINICAS", "6")


def _texto(secciones):
    return json.dumps(secciones, ensure_ascii=False)


def test_rankings_separan_y_conservan_totales():
    secs = informes._rankings(CH(), Conn(), "")
    inst = next(s for s in secs if s["title"].startswith("Ranking de instituciones"))
    otros = next(s for s in secs if s["title"].startswith("Otros espacios"))
    assert [r[0] for r in inst["rows"]] == ["Clínica Central", "DiabetCare Norte"]
    assert sum(r[-1] for r in inst["rows"]) + sum(r[-1] for r in otros["rows"]) == 187
    assert "187" in otros["nota"]
    situaciones = {r[0]: r[1] for r in otros["rows"]}
    assert situaciones["Espacio #6 (en verificación)"].startswith("En verificación")
    assert situaciones["Espacio dado de baja #7"] == "Dado de baja"
    assert situaciones["Consultorio independiente #15"] == "Consultorio independiente"


def test_rankings_sin_nombres_de_consultorios_ni_sus_medicos():
    texto = _texto(informes._rankings(CH(), Conn(), ""))
    for nombre in ("Persona Real", "Otra Persona", "Consultorio de", "Consultorio eliminado",
                   "Médico eliminado"):
        assert nombre not in texto, nombre
    assert "Dr. Uno" in texto and "Médico #7" in texto


def test_procedencia_no_verificada_sin_registro(monkeypatch, tmp_path):
    monkeypatch.setattr(procedencia, "ARCHIVO", tmp_path / "no_existe.json")
    est = procedencia.estado(CH())
    assert est["verificada"] is False
    assert "no verificada" in procedencia.etiqueta(est)


def test_procedencia_verificada_solo_si_la_huella_coincide(monkeypatch, tmp_path):
    archivo = tmp_path / "p.json"
    archivo.write_text(json.dumps({"fecha": "2026-11-20", "coincidentes": 99999,
                                   "huella": {"count": 187, "sum": "999"}}), encoding="utf-8")
    monkeypatch.setattr(procedencia, "ARCHIVO", archivo)
    assert procedencia.estado(CH(huella=(187, "999")))["verificada"] is True
    assert procedencia.estado(CH(huella=(187, "998")))["verificada"] is False
    assert procedencia.estado(CH(huella=(186, "999")))["verificada"] is False


def test_excluidos_quedan_fuera_de_la_referencia(monkeypatch, tmp_path):
    archivo = tmp_path / "p.json"
    archivo.write_text(json.dumps({"fecha": "2026-11-20", "coincidentes": 99995, "ausentes": 1,
                                   "excluidos": [99997, 99998],
                                   "huella": {"count": 187, "sum": "999"}}), encoding="utf-8")
    monkeypatch.setattr(procedencia, "ARCHIVO", archivo)
    ch = CH()
    est = procedencia.estado(ch)
    assert est["verificada"] is True
    # la huella se recalcula SIN los excluidos
    assert "NOT IN (99997, 99998)" in ch.sql[-1]
    cond = procedencia.condicion_referencia(est, "dc")
    assert cond.startswith("(dc.id_paciente <= ") and "NOT IN (99997, 99998)" in cond
    assert "adicionales" in est["detalle"] and "no están en esta base: 1" in est["detalle"]
    # sin verificar: solo el rango, sin exclusiones que no estén demostradas
    no = {"n": 100000, "verificada": False, "excluidos": [5]}
    assert procedencia.condicion_referencia(no) == "(id_paciente <= 100000)"


def test_panel_ejecutivo_filtro_de_ambito_cubre_toda_la_condicion():
    ch = CH()
    medico = User(2, "m", ["medico", "analista"], "M", id_clinica=1)
    res = informes.r_dir_panel_ejecutivo(Conn(), ch, {}, medico)
    sql = next(s for s in ch.sql if "countIf(hypertension" in s)
    cuerpo = re.sub(r"--[^\n]*", "", sql)  # sin comentarios
    # el OR de prediabetes va entre paréntesis y el filtro queda fuera del OR
    assert "countIf((blood_glucose_level BETWEEN 100 AND 125)" in cuerpo
    assert re.search(r"WHERE 1=1 AND dc\.id_clinica = 1", cuerpo)
    titulos = [s["title"] for s in res["sections"]]
    assert "Procedencia de los registros" in titulos
    assert "no son una prevalencia clínica" in next(
        s for s in res["sections"] if s["title"] == "Procedencia de los registros")["nota"]


def test_etiqueta_medico_como_en_rankings():
    clas = informes._clasificar_espacios(Conn())
    assert informes._etiqueta_medico(1, "Dr. Uno", 1, clas) == "Dr. Uno"
    assert informes._etiqueta_medico(7, "Persona Real", 6, clas) == "Médico #7 · en verificación"
    assert informes._etiqueta_medico(8, "Médico eliminado #8", 7, clas) == "Médico #8 · dado de baja"
    assert informes._etiqueta_medico(11, "Otra Persona", 15, clas).startswith("Médico #11")
    # el propio médico ve su nombre aunque su espacio sea un consultorio
    yo = User(5, "o", ["medico"], "O", id_clinica=15, id_medico=11)
    assert informes._etiqueta_medico(11, "Otra Persona", 15, clas, yo) == "Otra Persona"
    assert informes._etiqueta_medico(None, None, None, clas) == "Sin médico"


def test_seccion_con_chart_false_no_se_grafica_en_pdf():
    res = {"sections": [{"title": "T", "columns": ["origen", "registros"],
                         "rows": [["A", 1], ["B", 2]], "chart": False}]}
    informes.enrich_result_with_charts(res)
    assert res["sections"][0]["chart"] is False
    # una sección que sí procede conserva su gráfico (dict)
    res2 = {"sections": [{"title": "T", "columns": ["clinica", "pacientes"],
                          "rows": [["A", 1], ["B", 2]]}]}
    informes.enrich_result_with_charts(res2)
    assert isinstance(res2["sections"][0]["chart"], dict)
