"""Carga masiva de facturas XML en dos pasos: revisar y confirmar (Fase 3).

1. `analizar(cur, contenido)` lee el archivo y decide, factura a factura, qué
   pasaría SIN escribir nada: importar, importar creando un paciente mínimo,
   omitir (ya existe / repetida en el archivo) o rechazar (con el motivo).
2. `importar(cur, contenido)` vuelve a analizar con la base bloqueada y
   escribe cada factura en su propio SAVEPOINT: un error en una no deja datos
   a medias ni impide las demás. Reintentar la misma carga no duplica nada
   (el número de factura es único y se comprueba antes de insertar).

Límites: 2 MB por archivo y 500 facturas. Se rechazan DOCTYPE y entidades
XML (protección frente a archivos maliciosos). El formato admitido es el de
la factura electrónica de Ecuador (o el XML de autorización que la envuelve)
y un formato simple antiguo; importar NO valida el comprobante ante el SRI.
"""

from __future__ import annotations

import re
from xml.etree import ElementTree as ET

from sri_factura_xml import extract_factura_nodes, parse_sri_factura

LIMITE_BYTES = 2 * 1024 * 1024
LIMITE_FACTURAS = 500
CONSUMIDOR_FINAL = "9999999999999"
TOLERANCIA = 0.02
_IDENT = re.compile(r"^[A-Za-z0-9]{5,20}$")

ACCIONES = {
    "importar": "Se importará",
    "crear_paciente": "Se importará y se creará un paciente mínimo",
    "existe": "Se omitirá: ya está registrada",
    "repetida": "Se omitirá: repetida en el archivo",
    "error": "No se puede importar",
}


class ArchivoInvalido(Exception):
    pass


def leer_raiz(contenido: bytes) -> ET.Element:
    if len(contenido) > LIMITE_BYTES:
        raise ArchivoInvalido(f"El archivo supera el límite de {LIMITE_BYTES // (1024 * 1024)} MB.")
    if not contenido.strip():
        raise ArchivoInvalido("El archivo está vacío.")
    cabecera = contenido[:4096].upper()
    if b"<!DOCTYPE" in cabecera or b"<!ENTITY" in contenido.upper():
        raise ArchivoInvalido("El XML declara DOCTYPE o entidades; por seguridad no se procesa.")
    try:
        return ET.fromstring(contenido)
    except ET.ParseError as e:
        raise ArchivoInvalido(f"El archivo no es un XML válido ({e}).") from e


def _instituciones(cur) -> dict[int, str]:
    import espacios

    excluir = espacios.ids_por_clasificar(cur)
    cur.execute("SELECT id_clinica, nombre FROM clinicas WHERE activa = TRUE"
                + espacios.condicion_instituciones(cur))
    return {r[0]: r[1] for r in cur.fetchall() if r[0] not in excluir}


def _paciente(cur, data) -> tuple[int | None, str]:
    if data.get("codigo_paciente"):
        cur.execute("SELECT id_paciente, nombres || ' ' || apellidos, id_clinica FROM pacientes "
                    "WHERE codigo_paciente = %s", (data["codigo_paciente"],))
        r = cur.fetchone()
        if r:
            return r[0], r[1], r[2]
    ident = data.get("identificacion_comprador") or ""
    if ident:
        cur.execute("SELECT id_paciente, nombres || ' ' || apellidos, id_clinica FROM pacientes "
                    "WHERE documento_identidad = %s OR codigo_paciente = %s ORDER BY id_paciente LIMIT 1",
                    (ident, f"SRI-{ident}"[:30]))
        r = cur.fetchone()
        if r:
            return r[0], r[1], r[2]
    return None, None, None


def analizar(cur, contenido: bytes) -> dict:
    """Plan de la carga, sin escribir. {'filas': [...], 'resumen': {...}}."""
    raiz = leer_raiz(contenido)
    try:
        nodos = extract_factura_nodes(raiz)
    except ValueError as e:
        raise ArchivoInvalido(str(e)) from e
    if not nodos:
        raise ArchivoInvalido("No hay ninguna <factura>. Usa la plantilla de ejemplo o el XML de "
                              "factura electrónica (infoTributaria / infoFactura).")
    if len(nodos) > LIMITE_FACTURAS:
        raise ArchivoInvalido(f"El archivo tiene {len(nodos)} facturas; el máximo por carga es "
                              f"{LIMITE_FACTURAS}. Divídelo en varios archivos.")
    instituciones = _instituciones(cur)
    vistos: set[str] = set()
    pacientes_nuevos: dict[str, str] = {}
    filas = []
    for i, nodo in enumerate(nodos, start=1):
        fila = {"n": i, "numero": "", "fecha": None, "total": None, "comprador": "",
                "paciente": "", "institucion": "", "accion": "error", "motivos": [], "avisos": []}
        try:
            d = parse_sri_factura(nodo)
        except Exception as e:  # nodo mal formado
            fila["motivos"].append(f"Factura ilegible: {e}")
            filas.append(fila)
            continue
        fila.update({"numero": d["numero"], "fecha": d["fecha"], "total": d["total"],
                     "comprador": d.get("razon_social") or "", "datos": d})
        motivos, avisos = fila["motivos"], fila["avisos"]
        for p in d.get("problemas", []):
            (avisos if "se importará como" in p else motivos).append(p)
        numero = d["numero"] or ""
        if not numero:
            motivos.append("Sin número de factura (estab-ptoEmi-secuencial).")
        elif len(numero) > 40:
            motivos.append("Número de factura demasiado largo (máx. 40).")
        if d["total"] is not None and d["total"] < 0:
            motivos.append("El total es negativo.")
        if d["lineas"]:
            suma = round(sum(l["total_linea"] for l in d["lineas"]), 2)
            if abs(suma - (d["subtotal"] or 0)) > TOLERANCIA:
                motivos.append(f"Las líneas suman {suma:.2f} pero el subtotal declarado es "
                               f"{(d['subtotal'] or 0):.2f}.")
        if (d["subtotal"] or 0) - (d["descuento"] or 0) - (d["total"] or 0) > TOLERANCIA:
            motivos.append("El total es menor que subtotal menos descuento.")
        id_cli = d.get("id_clinica")
        if id_cli is not None and id_cli not in instituciones:
            motivos.append(f"La institución {id_cli} no existe o no está activa.")
        # Duplicados
        if numero and numero in vistos:
            fila["accion"] = "repetida"
            filas.append(fila)
            continue
        if numero:
            vistos.add(numero)
            cur.execute("SELECT 1 FROM facturas WHERE numero_factura = %s", (numero,))
            if cur.fetchone():
                fila["accion"] = "existe"
                filas.append(fila)
                continue
        # Paciente
        id_pac, nombre_pac, cli_pac = _paciente(cur, d)
        ident = d.get("identificacion_comprador") or ""
        if id_pac:
            fila["paciente"] = nombre_pac
            if id_cli is None:
                id_cli = cli_pac
            elif cli_pac and cli_pac != id_cli:
                avisos.append("El paciente está registrado en otra institución que la indicada en la factura.")
        elif ident == CONSUMIDOR_FINAL:
            motivos.append("El comprador es «consumidor final»: no identifica a ningún paciente.")
        elif ident and not _IDENT.match(ident):
            motivos.append(f"Identificación del comprador no válida ({ident[:20]}).")
        elif ident:
            if id_cli is None:
                motivos.append("Para crear el paciente hace falta la institución (idClinica en infoAdicional).")
            else:
                codigo = f"SRI-{ident}"[:30]
                fila["paciente"] = (d.get("razon_social") or "Comprador sin nombre").strip()[:120]
                fila["nuevo_paciente"] = codigo
                if codigo in pacientes_nuevos:
                    avisos.append("El paciente nuevo se crea una sola vez aunque aparezca en varias facturas.")
                pacientes_nuevos[codigo] = fila["paciente"]
        else:
            motivos.append("No se encontró el paciente: indica codigoPaciente o la cédula del comprador.")
        fila["id_clinica"] = id_cli
        fila["institucion"] = instituciones.get(id_cli, "—") if id_cli else "—"
        if not motivos:
            fila["accion"] = "crear_paciente" if fila.get("nuevo_paciente") else "importar"
        filas.append(fila)
    resumen = {k: sum(1 for f in filas if f["accion"] == k) for k in ACCIONES}
    resumen["total"] = len(filas)
    resumen["pacientes_nuevos"] = len(pacientes_nuevos)
    resumen["importe"] = round(sum((f["total"] or 0) for f in filas
                                   if f["accion"] in ("importar", "crear_paciente")), 2)
    return {"filas": filas, "resumen": resumen}


def importar(cur, contenido: bytes) -> dict:
    """Escribe lo que `analizar` marque como importable. Llamar dentro de una
    transacción; el llamador hace COMMIT. Devuelve el resultado por factura."""
    cur.execute("SELECT pg_advisory_xact_lock(hashtext('dc_facturas_carga'))")
    plan = analizar(cur, contenido)
    resultado = {"importadas": [], "omitidas": [], "errores": [], "pacientes_creados": []}
    for f in plan["filas"]:
        if f["accion"] in ("existe", "repetida"):
            resultado["omitidas"].append((f["numero"], ACCIONES[f["accion"]].replace("Se omitirá: ", "")))
            continue
        if f["accion"] == "error":
            resultado["errores"].append((f["numero"] or f"#{f['n']}", "; ".join(f["motivos"])))
            continue
        d = f["datos"]
        cur.execute("SAVEPOINT factura")
        try:
            id_pac, _, _ = _paciente(cur, d)
            if id_pac is None:
                razon = (d.get("razon_social") or "Comprador").strip()
                partes = razon.split(None, 1)
                cur.execute(
                    "INSERT INTO pacientes (codigo_paciente, nombres, apellidos, documento_identidad, "
                    "id_clinica, origen_tamizaje) VALUES (%s,%s,%s,%s,%s,FALSE) RETURNING id_paciente",
                    (f["nuevo_paciente"], partes[0][:120], (partes[1] if len(partes) > 1 else "(sin apellido)")[:120],
                     d["identificacion_comprador"][:40], f["id_clinica"]))
                id_pac = cur.fetchone()[0]
                resultado["pacientes_creados"].append((f["nuevo_paciente"], razon[:120]))
            id_poliza = None
            if d.get("numero_poliza"):
                cur.execute("SELECT id_poliza FROM polizas WHERE numero_poliza = %s AND id_paciente = %s",
                            (d["numero_poliza"], id_pac))
                r = cur.fetchone()
                id_poliza = r[0] if r else None
            cur.execute(
                "INSERT INTO facturas (numero_factura, id_paciente, id_poliza, id_clinica, fecha_emision, "
                "subtotal, descuento, total, estado) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                "ON CONFLICT (numero_factura) DO NOTHING RETURNING id_factura",
                (d["numero"], id_pac, id_poliza, f["id_clinica"], d["fecha"], d["subtotal"],
                 d["descuento"], d["total"], d["estado"]))
            r = cur.fetchone()
            if not r:  # otra carga simultánea la insertó: se omite, sin duplicar
                cur.execute("ROLLBACK TO SAVEPOINT factura")
                resultado["omitidas"].append((d["numero"], "ya está registrada"))
                continue
            id_factura = r[0]
            for l in d["lineas"]:
                cur.execute("INSERT INTO detalle_factura (id_factura, descripcion, cantidad, precio_unitario, "
                            "total_linea) VALUES (%s,%s,%s,%s,%s)",
                            (id_factura, l["descripcion"], l["cantidad"], l["precio"], l["total_linea"]))
            if d["estado"] == "pagada":
                cur.execute("INSERT INTO pagos (id_factura, monto, metodo_pago, referencia) VALUES (%s,%s,%s,%s)",
                            (id_factura, d["total"], "carga-xml", f"XML-{d['numero']}"[:60]))
            cur.execute("RELEASE SAVEPOINT factura")
            resultado["importadas"].append((d["numero"], float(d["total"] or 0)))
        except Exception as e:  # noqa: BLE001 - se informa por factura
            cur.execute("ROLLBACK TO SAVEPOINT factura")
            resultado["errores"].append((d.get("numero") or f"#{f['n']}", f"error al guardar: {e}"[:200]))
    return resultado
