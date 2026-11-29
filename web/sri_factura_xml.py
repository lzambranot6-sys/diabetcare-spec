"""
Parseo de facturas XML estilo SRI Ecuador (comprobante electrónico).

Referencia: Ficha Técnica Comprobantes Electrónicos — esquema offline SRI
(factura con infoTributaria / infoFactura / detalles).

También acepta el XML descargado tras autorización:
  <autorizacion><comprobante><![CDATA[<factura>...</factura>]]></comprobante></autorizacion>

No valida XSD ni firma XAdES-BES ni consulta la autorización en el SRI:
que un archivo se importe NO significa que el comprobante sea válido ante el
SRI. Solo lee los campos útiles al módulo de facturación.

Fase 3: los valores ilegibles ya no se sustituyen en silencio (antes una fecha
inválida pasaba a ser «hoy» y un importe inválido «0»): se anotan en
`problemas` y la carga los muestra antes de confirmar.
"""

from __future__ import annotations

from datetime import date, datetime
from xml.etree import ElementTree as ET


def _local(tag: str) -> str:
    return tag.split("}")[-1]


def _text(node: ET.Element | None, tag: str, default: str = "") -> str:
    if node is None:
        return default
    val = node.findtext(tag)
    return (val or default).strip()


def _float(val: str | None, default: float = 0.0, problemas: list | None = None,
           campo: str = "") -> float:
    if val is None or str(val).strip() == "":
        return default
    try:
        return float(str(val).strip().replace(",", "."))
    except ValueError:
        if problemas is not None:
            problemas.append(f"«{campo}» no es un número ({str(val).strip()[:20]}).")
        return default


def _parse_fecha_sri(txt: str, problemas: list | None = None) -> date | None:
    """SRI usa dd/mm/aaaa; también acepta ISO yyyy-mm-dd. Sin fecha válida
    devuelve None y anota el problema (antes devolvía la fecha de hoy)."""
    txt = (txt or "").strip()
    if not txt:
        if problemas is not None:
            problemas.append("Falta la fecha de emisión.")
        return None
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(txt, fmt).date()
        except ValueError:
            continue
    if problemas is not None:
        problemas.append(f"Fecha de emisión ilegible ({txt[:20]}).")
    return None


def _campo_adicional(info_adicional: ET.Element | None, nombre: str) -> str:
    if info_adicional is None:
        return ""
    nombre_l = nombre.lower()
    for campo in info_adicional.findall("campoAdicional"):
        n = (campo.get("nombre") or "").strip().lower()
        if n == nombre_l:
            return (campo.text or "").strip()
    return ""


def _unwrap_autorizacion(root: ET.Element) -> ET.Element:
    """
    Si el root es <autorizacion>, extrae el XML de <comprobante>
    (suele venir en CDATA como texto con la <factura> completa).
    """
    if _local(root.tag) != "autorizacion":
        return root
    comprobante = root.find("comprobante")
    if comprobante is None:
        raise ValueError("autorizacion sin nodo <comprobante>")
    inner = (comprobante.text or "").strip()
    if not inner:
        # a veces el CDATA queda como hijo texto vacío y hay que leer todos
        inner = "".join(comprobante.itertext()).strip()
    if not inner:
        raise ValueError("comprobante vacío en autorizacion")
    try:
        return ET.fromstring(inner)
    except ET.ParseError as e:
        raise ValueError(f"no se pudo parsear CDATA del comprobante: {e}") from e


def extract_factura_nodes(root: ET.Element) -> list[ET.Element]:
    """
    Soporta:
      - <factura> suelta
      - <autorizacion> con factura en CDATA de <comprobante>
      - envoltorio con varias <factura> hijas
    """
    if _local(root.tag) == "autorizacion":
        root = _unwrap_autorizacion(root)

    tag = _local(root.tag)
    if tag == "factura":
        return [root]
    return [c for c in list(root) if _local(c.tag) == "factura"]


def parse_sri_factura(nodo: ET.Element) -> dict:
    """
    Extrae campos de una <factura> SRI (o formato simple legacy).

    Returns dict con:
      numero, identificacion_comprador, razon_social, codigo_paciente,
      numero_poliza, fecha, subtotal, descuento, total, estado,
      id_clinica, lineas[{descripcion, cantidad, precio, total_linea}]
    """
    tag = nodo.tag.split("}")[-1]
    if tag != "factura":
        raise ValueError("nodo no es <factura>")

    info_trib = nodo.find("infoTributaria")
    info_fac = nodo.find("infoFactura")

    problemas: list[str] = []
    # ── Formato SRI ──────────────────────────────────────────────
    if info_trib is not None and info_fac is not None:
        estab = _text(info_trib, "estab")
        pto = _text(info_trib, "ptoEmi")
        sec = _text(info_trib, "secuencial")
        if estab and pto and sec:
            numero = f"{estab}-{pto}-{sec}"
        else:
            numero = _text(info_trib, "claveAcceso") or ""

        fecha = _parse_fecha_sri(_text(info_fac, "fechaEmision"), problemas)
        subtotal = _float(_text(info_fac, "totalSinImpuestos"), 0.0, problemas, "totalSinImpuestos")
        descuento = _float(_text(info_fac, "totalDescuento"), 0.0, problemas, "totalDescuento")
        total = _float(_text(info_fac, "importeTotal"), subtotal - descuento, problemas, "importeTotal")

        identificacion = _text(info_fac, "identificacionComprador")
        razon = _text(info_fac, "razonSocialComprador")

        info_adi = nodo.find("infoAdicional")
        codigo_paciente = (
            _campo_adicional(info_adi, "codigoPaciente")
            or _campo_adicional(info_adi, "codigo_paciente")
            or _campo_adicional(info_adi, "CodigoPaciente")
        )
        numero_poliza = (
            _campo_adicional(info_adi, "numeroPoliza")
            or _campo_adicional(info_adi, "numero_poliza")
            or None
        )
        id_clinica_txt = (
            _campo_adicional(info_adi, "idClinica")
            or _campo_adicional(info_adi, "id_clinica")
        )
        estado_txt = (_campo_adicional(info_adi, "estado") or "pendiente").strip().lower()
        estado = estado_txt if estado_txt in ("pendiente", "pagada") else "pendiente"
        if estado != estado_txt:
            problemas.append(f"Estado «{estado_txt[:20]}» no reconocido: se importará como pendiente.")

        lineas = []
        detalles = nodo.find("detalles")
        if detalles is not None:
            for det in detalles.findall("detalle"):
                desc = _text(det, "descripcion") or "Servicio"
                cant = _float(_text(det, "cantidad"), 1.0, problemas, "cantidad")
                precio = _float(_text(det, "precioUnitario"), 0.0, problemas, "precioUnitario")
                total_linea = _float(
                    _text(det, "precioTotalSinImpuesto"), round(cant * precio, 2),
                    problemas, "precioTotalSinImpuesto"
                )
                lineas.append(
                    {
                        "descripcion": desc[:150],
                        "cantidad": max(1, int(cant)),
                        "precio": precio,
                        "total_linea": total_linea,
                    }
                )

        return {
            "numero": numero,
            "identificacion_comprador": identificacion,
            "razon_social": razon,
            "codigo_paciente": codigo_paciente,
            "numero_poliza": numero_poliza,
            "fecha": fecha,
            "subtotal": subtotal,
            "descuento": descuento,
            "total": total,
            "estado": estado,
            "id_clinica": int(id_clinica_txt) if id_clinica_txt.isdigit() else None,
            "lineas": lineas,
            "formato": "sri",
            "problemas": problemas,
        }

    # ── Formato simple legacy (compat) ────────────────────────────
    numero = _text(nodo, "numero")
    codigo_paciente = _text(nodo, "codigo_paciente")
    num_poliza = _text(nodo, "numero_poliza") or None
    fecha = _parse_fecha_sri(_text(nodo, "fecha"), problemas)
    estado = (_text(nodo, "estado") or "pendiente").lower()
    if estado not in ("pendiente", "pagada"):
        estado = "pendiente"
    subtotal = _float(_text(nodo, "subtotal"), 0.0, problemas, "subtotal")
    descuento = _float(_text(nodo, "descuento"), 0.0, problemas, "descuento")
    total = _float(_text(nodo, "total"), subtotal - descuento, problemas, "total")
    id_clinica_txt = _text(nodo, "id_clinica")
    lineas = []
    detalle = nodo.find("detalle")
    if detalle is not None:
        for linea in detalle.findall("linea"):
            desc = (linea.get("descripcion") or "Servicio").strip()
            try:
                cant = int(linea.get("cantidad") or 1)
            except ValueError:
                problemas.append("Una línea tiene una cantidad no entera.")
                cant = 1
            precio = _float(linea.get("precio"))
            lineas.append(
                {
                    "descripcion": desc[:150],
                    "cantidad": cant,
                    "precio": precio,
                    "total_linea": round(cant * precio, 2),
                }
            )

    return {
        "numero": numero,
        "identificacion_comprador": "",
        "razon_social": "",
        "codigo_paciente": codigo_paciente,
        "numero_poliza": num_poliza,
        "fecha": fecha,
        "subtotal": subtotal,
        "descuento": descuento,
        "total": total,
        "estado": estado,
        "id_clinica": int(id_clinica_txt) if id_clinica_txt.isdigit() else None,
        "lineas": lineas,
        "formato": "legacy",
        "problemas": problemas,
    }


def plantilla_sri_xml(codigo_paciente: str = "PAC-000001", id_clinica: int = 1) -> str:
    """Plantilla demo alineada a factura electrónica SRI (campos principales)."""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!--
  Plantilla de EJEMPLO de DiabetCare para la carga masiva de facturas.
  Sigue la estructura principal de la factura electrónica de Ecuador
  (infoTributaria / infoFactura / detalles), pero NO es un comprobante
  autorizado: no tiene firma electrónica, su clave de acceso es ficticia y no
  se ha validado contra el esquema ni ante el SRI.
  Enlace con DiabetCare en infoAdicional: codigoPaciente (o la cédula en
  identificacionComprador), idClinica, estado (pendiente | pagada) y
  numeroPoliza (opcional).
-->
<factura id="comprobante" version="1.1.0">
  <infoTributaria>
    <ambiente>1</ambiente>
    <tipoEmision>1</tipoEmision>
    <razonSocial>DIABETCARE S.A.</razonSocial>
    <nombreComercial>DiabetCare Guayaquil</nombreComercial>
    <ruc>1792146739001</ruc>
    <claveAcceso>1907202601179214673900110010010000000011234567811</claveAcceso>
    <codDoc>01</codDoc>
    <estab>001</estab>
    <ptoEmi>001</ptoEmi>
    <secuencial>000000001</secuencial>
    <dirMatriz>Av. Principal 100 y Calle Hospitalaria</dirMatriz>
  </infoTributaria>
  <infoFactura>
    <fechaEmision>19/07/2026</fechaEmision>
    <dirEstablecimiento>Av. Principal 100</dirEstablecimiento>
    <obligadoContabilidad>SI</obligadoContabilidad>
    <tipoIdentificacionComprador>05</tipoIdentificacionComprador>
    <razonSocialComprador>PACIENTE DEMO DIABETCARE</razonSocialComprador>
    <identificacionComprador>0912345678</identificacionComprador>
    <direccionComprador>Guayaquil</direccionComprador>
    <totalSinImpuestos>45.00</totalSinImpuestos>
    <totalDescuento>0.00</totalDescuento>
    <totalConImpuestos>
      <totalImpuesto>
        <codigo>2</codigo>
        <codigoPorcentaje>0</codigoPorcentaje>
        <baseImponible>45.00</baseImponible>
        <valor>0.00</valor>
      </totalImpuesto>
    </totalConImpuestos>
    <propina>0.00</propina>
    <importeTotal>45.00</importeTotal>
    <moneda>DOLAR</moneda>
    <pagos>
      <pago>
        <formaPago>01</formaPago>
        <total>45.00</total>
      </pago>
    </pagos>
  </infoFactura>
  <detalles>
    <detalle>
      <codigoPrincipal>CONS-END</codigoPrincipal>
      <descripcion>Consulta endocrinologia</descripcion>
      <cantidad>1.000000</cantidad>
      <precioUnitario>45.000000</precioUnitario>
      <descuento>0.00</descuento>
      <precioTotalSinImpuesto>45.00</precioTotalSinImpuesto>
      <impuestos>
        <impuesto>
          <codigo>2</codigo>
          <codigoPorcentaje>0</codigoPorcentaje>
          <tarifa>0</tarifa>
          <baseImponible>45.00</baseImponible>
          <valor>0.00</valor>
        </impuesto>
      </impuestos>
    </detalle>
  </detalles>
  <infoAdicional>
    <campoAdicional nombre="codigoPaciente">{codigo_paciente}</campoAdicional>
    <campoAdicional nombre="idClinica">{id_clinica}</campoAdicional>
    <campoAdicional nombre="estado">pendiente</campoAdicional>
    <campoAdicional nombre="numeroPoliza"></campoAdicional>
  </infoAdicional>
</factura>
"""
