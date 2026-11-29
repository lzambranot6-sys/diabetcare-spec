"""Pruebas del catálogo y ejecución de informes tácticos."""

import pytest

from auth import authenticate
from conftest import password_prueba
from informes import CATALOGO, ejecutar_informe, listar_por_departamento


def test_catalogo_no_vacio():
    assert len(CATALOGO) >= 20


def test_informe_operativo_pg(operativo_ready):
    conn = operativo_ready
    user = authenticate(conn, "admin", password_prueba("admin"))
    assert user is not None
    deptos = listar_por_departamento(user)
    assert deptos

    res = ejecutar_informe("dir_estado_operativo", conn=conn, ch=None, params={}, user=user)
    assert res.get("sections")
    assert res["sections"][0].get("rows") is not None
    assert isinstance(res.get("charts"), list)


def test_informe_pdf_bytes(operativo_ready):
    from informes import build_informe_pdf, get_informe

    conn = operativo_ready
    user = authenticate(conn, "admin", password_prueba("admin"))
    res = ejecutar_informe("consult_estados_cita", conn=conn, ch=None, params={}, user=user)
    inf = get_informe("consult_estados_cita")
    pdf = build_informe_pdf(inf, res)
    assert pdf[:4] == b"%PDF"


def test_informe_estados_cita(operativo_ready):
    conn = operativo_ready
    user = authenticate(conn, "admin", password_prueba("admin"))
    res = ejecutar_informe("consult_estados_cita", conn=conn, ch=None, params={}, user=user)
    assert res.get("sections")


def test_informe_compuesto_requiere_ch(test_db_connection):
    conn = test_db_connection
    user = authenticate(conn, "admin", password_prueba("admin"))
    item = next(i for i in CATALOGO if i["id"] == "dir_panel_ejecutivo")
    assert item.get("runner")
    with pytest.raises(RuntimeError, match="ClickHouse"):
        ejecutar_informe(item["id"], conn=conn, ch=None, params={}, user=user)


def test_admin_clinica_ve_informes_operativos(operativo_ready):
    conn = operativo_ready
    user = authenticate(conn, "clinica", password_prueba("clinica"))
    assert user is not None
    deptos = listar_por_departamento(user)
    ids = {inf["id"] for items in deptos.values() for inf in items}
    assert "consult_agenda" in ids
    assert "adm_padron_operativo" in ids
    assert "dir_panel_ejecutivo" not in ids
    assert "gest_carga_dataset" not in ids

    res = ejecutar_informe(
        "consult_estados_cita", conn=conn, ch=None, params={}, user=user
    )
    assert res.get("sections")


def test_consult_derivaciones_catalogo_y_runner(operativo_ready):
    conn = operativo_ready
    item = next(i for i in CATALOGO if i["id"] == "consult_derivaciones")
    assert item["tipo"] == "simple"
    assert item["motor"] == "PostgreSQL"
    assert "admin_clinica" not in item["roles"]
    user = authenticate(conn, "medico", password_prueba("medico"))
    res = ejecutar_informe(item["id"], conn=conn, ch=None, params={}, user=user)
    assert res.get("sections")
    assert len(res["sections"]) >= 2
