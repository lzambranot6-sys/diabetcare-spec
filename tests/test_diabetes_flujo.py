"""Tests del flujo clínico diabetes (detección, lab, derivación)."""

from auth import MENU_POR_ROL, _filtrar_modulos_menu
from diabetes_flujo import ESTADOS_DIAGNOSTICO, evaluar_examen

_MODULOS_FIXTURE = [
    {"codigo": "dashboard", "nombre": "Dashboard", "ruta": "/", "orden": 1},
    {"codigo": "pacientes", "nombre": "Pacientes", "ruta": "/pacientes", "orden": 10},
    {"codigo": "citas", "nombre": "Citas", "ruta": "/citas", "orden": 20},
    {"codigo": "recetas", "nombre": "Recetas", "ruta": "/recetas", "orden": 30},
    {"codigo": "analisis", "nombre": "Análisis", "ruta": "/analisis", "orden": 40},
    {"codigo": "registros", "nombre": "Registros", "ruta": "/registros", "orden": 50},
    {"codigo": "informes", "nombre": "Informes", "ruta": "/informes", "orden": 60},
    {"codigo": "derivaciones", "nombre": "Derivaciones", "ruta": "/derivaciones", "orden": 70},
    {"codigo": "clinicas", "nombre": "Clínicas", "ruta": "/clinicas", "orden": 80},
]


def test_menu_admin_oculta_recetas_y_analisis():
    visibles = _filtrar_modulos_menu(_MODULOS_FIXTURE, ["admin"])
    codigos = {m["codigo"] for m in visibles}
    assert "pacientes" in codigos
    assert "recetas" not in codigos
    assert "analisis" not in codigos
    assert "derivaciones" not in codigos


def test_menu_medico_incluye_historias_y_derivaciones():
    visibles = _filtrar_modulos_menu(_MODULOS_FIXTURE, ["medico"])
    codigos = {m["codigo"] for m in visibles}
    assert "historias" in codigos
    assert "derivaciones" in codigos
    assert "recetas" in codigos


def test_menu_analista_sin_pacientes_ni_derivaciones():
    visibles = _filtrar_modulos_menu(_MODULOS_FIXTURE, ["analista"])
    codigos = {m["codigo"] for m in visibles}
    assert "analisis" in codigos
    assert "pacientes" not in codigos
    assert "derivaciones" not in codigos
    assert "dimensiones" not in codigos


def test_menu_admin_clinica_limitado():
    visibles = _filtrar_modulos_menu(_MODULOS_FIXTURE, ["admin_clinica"])
    codigos = {m["codigo"] for m in visibles}
    assert codigos <= MENU_POR_ROL["admin_clinica"]
    assert "recetas" not in codigos


def test_evaluar_examen_glucosa_normal():
    css, label, abnormal = evaluar_examen("GLU", 90)
    assert css == "normal"
    assert abnormal is False


def test_evaluar_examen_glucosa_diabetes():
    css, label, abnormal = evaluar_examen("GLU", 140)
    assert css == "danger"
    assert abnormal is True


def test_evaluar_examen_hba1c_prediabetes():
    css, _, abnormal = evaluar_examen("HBA1C", 5.9)
    assert css == "warning"
    assert abnormal is True


def test_estados_diagnostico_catalogo():
    assert "SOSPECHA" in ESTADOS_DIAGNOSTICO
    assert "CONFIRMADO" in ESTADOS_DIAGNOSTICO


def test_derivaciones_route_requires_auth(app_client):
    resp = app_client.get("/derivaciones", follow_redirects=False)
    assert resp.status_code == 302


def test_seguimiento_route_requires_auth(app_client):
    resp = app_client.get("/seguimiento-diabetes/1", follow_redirects=False)
    assert resp.status_code == 302
