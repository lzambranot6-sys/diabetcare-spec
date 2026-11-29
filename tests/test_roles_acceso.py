"""Fase 3 · roles y acciones reales: reglas puras (sin base de datos).

Las comprobaciones de extremo a extremo (POST directos, IDs de otra clínica,
exportaciones) están en scripts/verificar_permisos.py, que se ejecuta sobre
una copia de ensayo.
"""

import pytest
from flask import Flask, g

import navegacion
import roles_acceso
from auth import User


def _u(roles, **kw):
    return User(1, "u", roles, "U", **kw)


ADMIN = _u(["admin"])
ADMIN_CLINICA = _u(["admin_clinica"], id_clinica=1)
MEDICO = _u(["medico"], id_clinica=1, id_medico=3)
MEDICO_SIN_ESPACIO = _u(["medico"], id_medico=3)
ANALISTA = _u(["analista"])
PACIENTE = _u(["paciente"], id_paciente=7)
ADMIN_MEDICO = _u(["admin", "medico"], id_clinica=2, id_medico=4)


@pytest.mark.parametrize("user, clinico, agenda", [
    (ADMIN, False, False),
    (ADMIN_CLINICA, False, True),
    (MEDICO, True, True),
    (MEDICO_SIN_ESPACIO, False, False),
    (ANALISTA, False, False),
    (PACIENTE, False, False),
    (ADMIN_MEDICO, True, True),
])
def test_capacidades_por_rol(user, clinico, agenda):
    c = roles_acceso.capacidades(user)
    assert c["clinico"] is clinico
    assert c["agenda"] is agenda


def test_admin_clinica_no_marca_atendida():
    assert "ATEN" not in roles_acceso.ESTADOS_CITA_ADMIN_CLINICA
    assert "ATEN" in roles_acceso.ESTADOS_CITA_MEDICO


def test_admin_medico_actua_como_medico_en_modo_clinico():
    app = Flask(__name__)
    with app.app_context():
        assert ADMIN_MEDICO.is_admin is True
        assert ADMIN_MEDICO.has_perm("usuarios", "EDITAR") is True
        g.modo_clinico = True
        # Durante un acto clínico no tiene privilegios globales.
        assert ADMIN_MEDICO.is_admin is False
        assert ADMIN_MEDICO.has_perm("usuarios", "EDITAR") is False
        g.modo_clinico = False
        assert ADMIN_MEDICO.is_admin is True


def _rutas(user, path="/"):
    nav = navegacion.construir(user, path)
    return {it["ruta"] for grupo in nav["grupos"] for it in grupo["items"]}


def test_menu_paciente_solo_portal():
    rutas = _rutas(PACIENTE, "/mi-salud")
    assert rutas and all(r.startswith("/mi-salud") for r in rutas)


def test_menu_admin_incluye_administracion_y_no_portal():
    user = _u(["admin"])
    user.modulos = [{"codigo": "dashboard"}, {"codigo": "clinicas"}, {"codigo": "portal_paciente"}]
    rutas = _rutas(user)
    assert {"/usuarios", "/roles", "/auditoria", "/clinicas", "/informes"} <= rutas
    assert "/mi-salud" not in rutas


def test_menu_medico_sin_administracion():
    user = _u(["medico"], id_clinica=1, id_medico=3)
    user.modulos = [{"codigo": "dashboard"}, {"codigo": "citas"}, {"codigo": "pacientes"}]
    rutas = _rutas(user)
    assert {"/citas", "/historias", "/recetas"} <= rutas
    assert not rutas & {"/usuarios", "/roles", "/auditoria", "/clinicas"}


def test_menu_marca_la_seccion_activa():
    user = _u(["medico"], id_clinica=1, id_medico=3)
    user.modulos = [{"codigo": "dashboard"}, {"codigo": "citas"}]
    nav = navegacion.construir(user, "/citas")
    activos = [it["ruta"] for g_ in nav["grupos"] for it in g_["items"] if it["activo"]]
    assert activos == ["/citas"]


def test_cada_informe_tiene_presentacion_sin_jerga_tecnica():
    import informes
    import informes_presentacion as ip

    for inf in informes.CATALOGO:
        p = ip.presentar(inf)
        assert inf["id"] in ip.PRESENTACION, inf["id"]
        assert p["nombre"] and p["resumen"], inf["id"]
        texto = (p["nombre"] + " " + p["resumen"]).lower()
        for jerga in ("clickhouse", "postgresql", "compuesto", "simple +"):
            assert jerga not in texto, (inf["id"], jerga)


def test_catalogo_separa_informes_de_atajos():
    import informes
    import informes_presentacion as ip

    grupos, atajos = ip.agrupar(informes.CATALOGO)
    generan = {i["id"] for g_ in grupos for i in g_["items"]}
    assert all(informes.get_informe(i)["runner"] for i in generan)
    assert all(informes.get_informe(a["id"])["runner"] is None for a in atajos)
    assert len(generan) + len(atajos) == len(informes.CATALOGO)
