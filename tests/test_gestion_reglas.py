"""Fase 3 · reglas puras de personal, facturas XML, sesiones y citas (sin base de datos)."""

import pytest

import facturas_xml
import gestion_reglas as r
import roles_acceso
import sesiones
from sri_factura_xml import extract_factura_nodes, parse_sri_factura

M = ("07:00", "13:00")   # mañana
T = ("13:00", "19:00")   # tarde
N = ("19:00", "07:00")   # noche: termina al día siguiente


def test_turnos_contiguos_no_se_solapan():
    assert not r.se_solapan(1, *M, 1, *T)
    assert not r.se_solapan(1, *T, 1, *N)


def test_noche_cruza_al_dia_siguiente():
    # Lunes noche (19:00–07:00 del martes) y martes mañana (07:00) solo se tocan.
    assert not r.se_solapan(1, *N, 2, *M)
    # Un turno 05:00–09:00 del martes sí se cruza con la noche del lunes.
    assert r.se_solapan(1, *N, 2, "05:00", "09:00")


def test_domingo_noche_toca_el_lunes():
    assert r.se_solapan(7, *N, 1, "06:00", "08:00")
    assert not r.se_solapan(7, *N, 1, *M)


def test_mismo_turno_mismo_dia_se_solapa():
    assert r.se_solapan(3, *M, 3, *M)
    assert not r.se_solapan(3, *M, 4, *M)


def _h(id_, dia, turno, ini, fin, clinica=1):
    return {"id": id_, "dia": dia, "id_turno": turno, "turno": "T", "inicio": ini, "fin": fin,
            "id_clinica": clinica, "clinica": f"Clínica {clinica}"}


def test_conflictos_duplicado_y_cruce_en_otra_clinica():
    existentes = [_h(1, 1, 1, *M, clinica=1), _h(2, 2, 3, *N, clinica=2)]
    dup = r.conflictos_horario({"id": None, "dia": 1, "id_turno": 1, "inicio": M[0], "fin": M[1],
                                "id_clinica": 1}, existentes)
    assert dup and "duplicado" in dup[0]
    cruce = r.conflictos_horario({"id": None, "dia": 3, "id_turno": 9, "inicio": "06:00", "fin": "10:00",
                                  "id_clinica": 1}, existentes)
    assert cruce and "Clínica 2" in cruce[0]


def test_editar_un_horario_no_choca_consigo_mismo():
    existentes = [_h(5, 1, 1, *M)]
    assert r.conflictos_horario({"id": 5, "dia": 1, "id_turno": 1, "inicio": M[0], "fin": M[1],
                                 "id_clinica": 1}, existentes) == []


def test_huella_detecta_cambios_y_es_estable():
    a = r.huella({"codigo": "A", "nombre": "x", "id_clinica": 1})
    assert a == r.huella({"id_clinica": 1, "nombre": "x", "codigo": "A"})
    assert a != r.huella({"codigo": "A", "nombre": "y", "id_clinica": 1})


@pytest.mark.parametrize("contenido, mensaje", [
    (b"", "vacío"),
    (b"<factura>", "no es un XML válido"),
    (b'<!DOCTYPE x [<!ENTITY a "b">]><factura/>', "DOCTYPE"),
    (b"<a>" + b" " * (facturas_xml.LIMITE_BYTES + 1) + b"</a>", "límite"),
], ids=["vacio", "mal_formado", "doctype", "demasiado_grande"])
def test_xml_inseguro_o_invalido_se_rechaza(contenido, mensaje):
    with pytest.raises(facturas_xml.ArchivoInvalido, match=mensaje):
        facturas_xml.leer_raiz(contenido)


def test_parser_no_inventa_fecha_ni_importes():
    raiz = facturas_xml.leer_raiz(
        b"<factura><infoTributaria><estab>1</estab><ptoEmi>1</ptoEmi><secuencial>1</secuencial>"
        b"</infoTributaria><infoFactura><fechaEmision>31/02/2026</fechaEmision>"
        b"<importeTotal>abc</importeTotal></infoFactura></factura>")
    d = parse_sri_factura(extract_factura_nodes(raiz)[0])
    assert d["fecha"] is None
    assert any("Fecha" in p for p in d["problemas"])
    assert any("importeTotal" in p for p in d["problemas"])


def test_dispositivo_legible():
    assert sesiones.dispositivo("python-requests/2.32") == "Script o herramienta automática"
    assert sesiones.dispositivo(
        "Mozilla/5.0 (Windows NT 10.0) AppleWebKit Chrome/131 Safari/537") == "Chrome · Windows"
    assert sesiones.dispositivo(None) == "Desconocido"


def test_transiciones_de_cita():
    assert roles_acceso.TRANSICIONES_CITA["CONF"] == {"PROG"}
    assert "CONF" in roles_acceso.ESTADOS_CITA_ADMIN_CLINICA
    assert "ATEN" not in roles_acceso.ESTADOS_CITA_ADMIN_CLINICA
    assert roles_acceso.REQUIEREN_FECHA_LLEGADA == {"ATEN", "NOAS"}
