"""Fase 2 · Tarea 7: el DAG bootstrap no borra tablas CH con datos sin autorización."""

from __future__ import annotations

import pytest

import etl_tasks


class CHFalso:
    def __init__(self, filas):
        self.filas = filas
        self.consultas = []

    def query(self, sql):
        self.consultas.append(sql)

        class R:
            result_rows = self.filas
        return R()


def test_tablas_con_datos_bloquean(monkeypatch):
    monkeypatch.delenv(etl_tasks.VARIABLE_RECONSTRUCCION, raising=False)
    ch = CHFalso([("diabetes_clinical", 3_000_010)])
    with pytest.raises(RuntimeError, match="Bootstrap detenido"):
        etl_tasks.exigir_autorizacion_reconstruccion(("diabetes_clinical",), ch)


def test_entorno_vacio_no_bloquea(monkeypatch):
    monkeypatch.delenv(etl_tasks.VARIABLE_RECONSTRUCCION, raising=False)
    etl_tasks.exigir_autorizacion_reconstruccion(etl_tasks.TABLAS_DIMENSIONES, CHFalso([]))


def test_autorizacion_explicita(monkeypatch):
    monkeypatch.setenv(etl_tasks.VARIABLE_RECONSTRUCCION, "1")
    ch = CHFalso([("diabetes_clinical", 10)])
    etl_tasks.exigir_autorizacion_reconstruccion(("diabetes_clinical",), ch)
    assert ch.consultas == []


@pytest.mark.parametrize("valor", ["0", "true", "si", ""])
def test_solo_el_valor_1_autoriza(monkeypatch, valor):
    monkeypatch.setenv(etl_tasks.VARIABLE_RECONSTRUCCION, valor)
    with pytest.raises(RuntimeError):
        etl_tasks.exigir_autorizacion_reconstruccion(("dim_clinica",), CHFalso([("dim_clinica", 9)]))


def test_las_tareas_destructivas_llaman_al_guardian():
    src = (etl_tasks.__file__)
    texto = open(src, encoding="utf-8").read()
    carga = texto.split("def task_load_clickhouse", 1)[1].split("\ndef ", 1)[0]
    dims = texto.split("def task_transform_dimensions", 1)[1].split("\ndef ", 1)[0]
    assert carga.index("exigir_autorizacion_reconstruccion") < carga.index("recrear_tabla_principal()")
    assert dims.index("exigir_autorizacion_reconstruccion") < dims.index("crear_dimensiones()")
