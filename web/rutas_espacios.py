"""Rutas del modelo de espacios: ámbito activo y afiliaciones (Fase 3).

Primer módulo de rutas fuera del monolito. Las rutas se registran sobre la
app con los mismos nombres de endpoint (sin prefijo de blueprint), y las
dependencias de app.py (conexión, auditoría) se resuelven en el momento de
la llamada mediante current_app.extensions["diabetcare"], de modo que las
pruebas que sustituyen app.get_db_connection siguen funcionando.
"""

from __future__ import annotations

from flask import current_app, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required

import espacios
from auth import role_required
from seguridad import destino_interno_seguro


def _app():
    return current_app.extensions["diabetcare"]


def _modelo(cur) -> bool:
    return espacios.modelo_activo(cur)


@login_required
def cuenta_ambito():
    """Cambia el espacio de trabajo activo (solo a uno permitido)."""
    try:
        elegido = int(request.form.get("id_clinica") or 0)
    except ValueError:
        elegido = 0
    permitidos = {e.id_clinica: e for e in getattr(current_user, "espacios", [])}
    if elegido not in permitidos:
        flash("No puedes trabajar en ese espacio.", "error")
    else:
        session[espacios.CLAVE_SESION] = elegido
        flash(f"Ahora trabajas en: {permitidos[elegido].etiqueta}.", "success")
    return redirect(destino_interno_seguro(request.referrer) or url_for("index"))


@login_required
@role_required("admin", "admin_clinica", "medico")
def afiliaciones():
    a = _app()
    with a.get_db_connection() as conn:
        with conn.cursor() as cur:
            if not _modelo(cur):
                return render_template("afiliaciones.html", modelo=False), 200
            propias, disponibles, gestion = [], [], []
            if current_user.is_medico and current_user.id_medico:
                propias = espacios.afiliaciones_de_medico(cur, current_user.id_medico)
                disponibles = espacios.instituciones_disponibles(cur, current_user.id_medico)
            if current_user.is_admin or (current_user.is_admin_clinica
                                         and current_user.id_clinica):
                gestion = espacios.afiliaciones_para_resolver(cur, current_user)
            conn.rollback()
    return render_template("afiliaciones.html", modelo=True, propias=propias,
                           disponibles=disponibles, gestion=gestion)


@login_required
@role_required("medico")
def afiliaciones_solicitar():
    a = _app()
    try:
        id_clinica = int(request.form.get("id_clinica") or 0)
    except ValueError:
        id_clinica = 0
    with a.get_db_connection() as conn:
        with conn.cursor() as cur:
            if not _modelo(cur) or not current_user.id_medico:
                flash("Las afiliaciones aún no están disponibles.", "error")
                return redirect(url_for("afiliaciones"))
            try:
                espacios.solicitar(cur, current_user.id_medico, id_clinica, current_user.id_usuario)
            except espacios.AfiliacionNoPermitida as e:
                conn.rollback()
                flash(str(e), "error")
                return redirect(url_for("afiliaciones"))
            conn.commit()
        a._registrar_auditoria(conn, current_user.id_usuario, "AFILIACION_SOLICITADA",
                               "clinica_medico", f"{id_clinica}-{current_user.id_medico}",
                               "Solicitud de afiliación a una institución")
    flash("Solicitud enviada. La institución debe aprobarla antes de que tengas acceso.",
          "success")
    return redirect(url_for("afiliaciones"))


@login_required
@role_required("admin", "admin_clinica")
def afiliaciones_resolver(id_clinica: int, id_medico: int, accion: str):
    a = _app()
    with a.get_db_connection() as conn:
        with conn.cursor() as cur:
            if not _modelo(cur):
                flash("Las afiliaciones aún no están disponibles.", "error")
                return redirect(url_for("afiliaciones"))
            try:
                nuevo = espacios.resolver(cur, current_user, id_clinica, id_medico, accion)
            except espacios.AfiliacionNoPermitida as e:
                conn.rollback()
                flash(str(e), "error")
                return redirect(url_for("afiliaciones"))
            conn.commit()
        a._registrar_auditoria(conn, current_user.id_usuario, "AFILIACION_" + nuevo.upper(),
                               "clinica_medico", f"{id_clinica}-{id_medico}",
                               f"Afiliación {nuevo}")
    flash(f"Afiliación {nuevo}.", "success")
    return redirect(url_for("afiliaciones"))


# Endpoints accesibles aunque el usuario no tenga ámbito (para poder pedir
# una afiliación o cambiar de espacio).
ENDPOINTS_SIN_AMBITO = {"cuenta_ambito", "afiliaciones", "afiliaciones_solicitar"}


def registrar(app) -> None:
    app.add_url_rule("/cuenta/ambito", "cuenta_ambito", cuenta_ambito, methods=["POST"])
    app.add_url_rule("/afiliaciones", "afiliaciones", afiliaciones)
    app.add_url_rule("/afiliaciones/solicitar", "afiliaciones_solicitar",
                     afiliaciones_solicitar, methods=["POST"])
    app.add_url_rule("/afiliaciones/<int:id_clinica>/<int:id_medico>/<accion>",
                     "afiliaciones_resolver", afiliaciones_resolver, methods=["POST"])
