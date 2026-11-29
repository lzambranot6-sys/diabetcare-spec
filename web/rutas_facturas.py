"""Facturas: cambio de estado auditado y carga XML con revisión previa (Fase 3).

Mismas URL que antes (/seguros/factura/<id>/estado, /seguros/facturas/carga-xml)
más dos pasos nuevos: revisar (/carga-xml/<token>) y confirmar/descartar.
El archivo subido se guarda solo hasta confirmar o descartar, fuera del
repositorio (carpeta temporal del sistema), y se ata a la sesión de quien lo
subió: nadie más puede confirmarlo.
"""

from __future__ import annotations

import hashlib
import secrets
import tempfile
import time
from pathlib import Path

from flask import current_app, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required

import facturas_xml
from auth import role_required

CARPETA = Path(tempfile.gettempdir()) / "diabetcare_cargas_xml"
CLAVE = "carga_xml"
CADUCIDAD_S = 2 * 3600


def _app():
    return current_app.extensions["diabetcare"]


def _limpiar_antiguos() -> None:
    if not CARPETA.exists():
        return
    ahora = time.time()
    for f in CARPETA.glob("*.xml"):
        try:
            if ahora - f.stat().st_mtime > CADUCIDAD_S:
                f.unlink()
        except OSError:
            pass


def _archivo(token: str) -> Path | None:
    meta = session.get(CLAVE) or {}
    if not token or meta.get("token") != token or meta.get("usuario") != current_user.id_usuario:
        return None
    ruta = CARPETA / f"{token}.xml"
    return ruta if ruta.exists() else None


@login_required
@role_required("admin")
def carga_subir():
    archivo = request.files.get("archivo")
    if not archivo or not archivo.filename:
        flash("Selecciona un archivo XML.", "error")
        return redirect(url_for("seguros_list"))
    if not archivo.filename.lower().endswith(".xml"):
        flash("El archivo debe tener extensión .xml.", "error")
        return redirect(url_for("seguros_list"))
    contenido = archivo.stream.read(facturas_xml.LIMITE_BYTES + 1)
    try:
        facturas_xml.leer_raiz(contenido)
    except facturas_xml.ArchivoInvalido as e:
        flash(str(e), "error")
        return redirect(url_for("seguros_list"))
    _limpiar_antiguos()
    CARPETA.mkdir(parents=True, exist_ok=True)
    anterior = (session.get(CLAVE) or {}).get("token")
    if anterior:
        (CARPETA / f"{anterior}.xml").unlink(missing_ok=True)
    token = secrets.token_urlsafe(16)
    (CARPETA / f"{token}.xml").write_bytes(contenido)
    session[CLAVE] = {"token": token, "usuario": current_user.id_usuario,
                      "nombre": Path(archivo.filename).name[:80],
                      "sha": hashlib.sha256(contenido).hexdigest()[:16]}
    return redirect(url_for("seguros_carga_revisar", token=token))


@login_required
@role_required("admin")
def carga_revisar(token):
    ruta = _archivo(token)
    if not ruta:
        flash("Esa carga ya se procesó, se descartó o caducó. Vuelve a subir el archivo.", "info")
        return redirect(url_for("seguros_list"))
    with _app().get_db_connection() as conn:
        with conn.cursor() as cur:
            try:
                plan = facturas_xml.analizar(cur, ruta.read_bytes())
            except facturas_xml.ArchivoInvalido as e:
                flash(str(e), "error")
                return redirect(url_for("seguros_list"))
        conn.rollback()
    return render_template("factura_carga.html", plan=plan, token=token,
                           nombre=session[CLAVE]["nombre"], acciones=facturas_xml.ACCIONES)


@login_required
@role_required("admin")
def carga_confirmar(token):
    ruta = _archivo(token)
    if not ruta:
        flash("Esa carga ya se procesó o caducó. No se importó nada nuevo.", "info")
        return redirect(url_for("seguros_list"))
    contenido = ruta.read_bytes()
    a = _app()
    with a.get_db_connection() as conn:
        with conn.cursor() as cur:
            try:
                res = facturas_xml.importar(cur, contenido)
            except facturas_xml.ArchivoInvalido as e:
                conn.rollback()
                flash(str(e), "error")
                return redirect(url_for("seguros_list"))
        conn.commit()
        a._registrar_auditoria(
            conn, current_user.id_usuario, "CARGA_XML", "facturas", None,
            f"Carga XML «{session[CLAVE]['nombre']}»: {len(res['importadas'])} importadas, "
            f"{len(res['omitidas'])} omitidas, {len(res['errores'])} con error, "
            f"{len(res['pacientes_creados'])} pacientes mínimos creados",
            datos_nuevos={"importadas": [n for n, _ in res["importadas"]][:100],
                          "pacientes_creados": [c for c, _ in res["pacientes_creados"]][:100]},
        )
    ruta.unlink(missing_ok=True)
    session.pop(CLAVE, None)
    session["resultado_carga_xml"] = {
        "importadas": res["importadas"][:50], "n_importadas": len(res["importadas"]),
        "omitidas": res["omitidas"][:50], "n_omitidas": len(res["omitidas"]),
        "errores": res["errores"][:50], "n_errores": len(res["errores"]),
        "pacientes": res["pacientes_creados"][:50], "n_pacientes": len(res["pacientes_creados"]),
    }
    flash(f"Carga terminada: {len(res['importadas'])} factura(s) importada(s), "
          f"{len(res['omitidas'])} omitida(s), {len(res['errores'])} con error.",
          "success" if res["importadas"] else "info")
    return redirect(url_for("seguros_list") + "#resultado-carga")


@login_required
@role_required("admin")
def carga_descartar(token):
    ruta = _archivo(token)
    if ruta:
        ruta.unlink(missing_ok=True)
    session.pop(CLAVE, None)
    flash("Carga descartada. No se importó nada.", "info")
    return redirect(url_for("seguros_list"))


TRANSICIONES = {"pagada": "pendiente", "pendiente": "pagada"}


@login_required
@role_required("admin")
def factura_estado(id_factura):
    """pendiente → pagada (registra el pago si no hay) o pagada → pendiente
    (el pago registrado se conserva como historial). Queda en la auditoría."""
    nuevo = (request.form.get("estado") or "").strip().lower()
    if nuevo not in TRANSICIONES:
        flash("Estado no válido.", "error")
        return redirect(url_for("seguros_list"))
    a = _app()
    with a.get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT numero_factura, total, estado FROM facturas WHERE id_factura = %s FOR UPDATE",
                        (id_factura,))
            fila = cur.fetchone()
            if not fila:
                conn.rollback()
                flash("Factura no encontrada.", "error")
                return redirect(url_for("seguros_list"))
            numero, total, previo = fila
            if previo == nuevo:
                conn.rollback()
                flash(f"La factura {numero} ya estaba «{nuevo}». No se cambió nada.", "info")
                return redirect(url_for("seguros_list") + "#facturas")
            cur.execute("UPDATE facturas SET estado = %s WHERE id_factura = %s", (nuevo, id_factura))
            pago_nuevo = False
            if nuevo == "pagada":
                cur.execute("SELECT COUNT(*) FROM pagos WHERE id_factura = %s", (id_factura,))
                if cur.fetchone()[0] == 0:
                    cur.execute("INSERT INTO pagos (id_factura, monto, metodo_pago, referencia) "
                                "VALUES (%s,%s,%s,%s)", (id_factura, total, "manual", f"ESTADO-{id_factura}"))
                    pago_nuevo = True
        conn.commit()
        a._registrar_auditoria(conn, current_user.id_usuario, "EDITAR", "facturas", id_factura,
                               f"Factura {numero}: {previo} → {nuevo}"
                               + (" (pago registrado)" if pago_nuevo else ""),
                               datos_anteriores={"estado": previo}, datos_nuevos={"estado": nuevo})
    if nuevo == "pagada":
        flash(f"Factura {numero} marcada como pagada" + (" y pago registrado." if pago_nuevo else "."), "success")
    else:
        flash(f"Factura {numero} vuelve a «pendiente». El pago registrado se conserva en el historial.",
              "success")
    return redirect(url_for("seguros_list") + "#facturas")


def registrar(app) -> None:
    app.add_url_rule("/seguros/factura/<int:id_factura>/estado", "seguros_factura_estado",
                     factura_estado, methods=["POST"])
    app.add_url_rule("/seguros/facturas/carga-xml", "seguros_facturas_carga_xml", carga_subir,
                     methods=["POST"])
    app.add_url_rule("/seguros/facturas/carga-xml/<token>", "seguros_carga_revisar", carga_revisar)
    app.add_url_rule("/seguros/facturas/carga-xml/<token>/confirmar", "seguros_carga_confirmar",
                     carga_confirmar, methods=["POST"])
    app.add_url_rule("/seguros/facturas/carga-xml/<token>/descartar", "seguros_carga_descartar",
                     carga_descartar, methods=["POST"])
