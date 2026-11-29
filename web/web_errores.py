"""Manejadores de error HTTP de la app (Fase 3: extraídos de app.py).

Mismo comportamiento que antes; registrar(app) los asocia a la aplicación.
- CSRF inválido -> 400 explicativo.
- ClickHouse / PostgreSQL caídos -> 503 controlado.
- Violación de FK -> 409 explicativo.
- Tabla inexistente (migración pendiente) -> 503.
Los errores de programación siguen siendo 500 (no se ocultan).
"""

from __future__ import annotations

import psycopg2
import psycopg2.errors
from clickhouse_connect.driver.exceptions import OperationalError as _CHOperationalError
from flask import current_app, render_template, request, url_for
from flask_wtf.csrf import CSRFError

from seguridad import destino_interno_seguro


def _csrf_error(e):
    """Token CSRF ausente/inválido/caducado: HTTP 400 con página explicativa."""
    current_app.logger.warning(
        f"CSRF rechazado en {request.method} {request.path}: {e.description}"
    )
    from seguridad import error_json, peticion_json

    if peticion_json():
        return error_json("csrf", "El token de seguridad de esta página caducó (por ejemplo, tras "
                          "volver a iniciar sesión).", 400)
    volver = destino_interno_seguro(request.referrer) or url_for("index")
    return render_template("error_csrf.html", volver=volver), 400


def _pagina_servicio(titulo: str, mensaje: str, e: Exception):
    """Respuesta 503 controlada (en lugar de un 500 genérico)."""
    current_app.logger.error(f"{titulo} en {request.method} {request.path}: {type(e).__name__}: {e}")
    volver = destino_interno_seguro(request.referrer) or url_for("index")
    return render_template("error_servicio.html", titulo=titulo, mensaje=mensaje,
                           volver=volver), 503


def _servicio_analitico_caido(e):
    return _pagina_servicio(
        "Servicio analítico no disponible",
        "No se pudo conectar con la base analítica (ClickHouse). Las secciones de "
        "análisis, pacientes del dataset e indicadores vuelven a funcionar cuando el "
        "servicio esté activo.", e)


def _base_operativa_caida(e):
    return _pagina_servicio(
        "Base operativa no disponible",
        "No se pudo conectar con la base operativa (PostgreSQL). Inténtalo de nuevo "
        "en unos minutos.", e)


def _registro_con_dependencias(e):
    """Una FK impidió borrar o modificar un registro todavía referenciado
    (p. ej. una clínica con departamentos u órdenes). Antes de las FK de
    pg_001 esas operaciones dejaban huérfanos en silencio."""
    current_app.logger.warning(f"FK en {request.method} {request.path}: {e.diag.constraint_name}")
    volver = destino_interno_seguro(request.referrer) or url_for("index")
    return render_template(
        "error_servicio.html",
        titulo="No se puede completar la operación",
        mensaje=("El registro tiene información relacionada (por ejemplo departamentos, "
                 "órdenes o historias). Reasígnala o desactiva el registro en lugar de "
                 "eliminarlo. No se modificó nada."),
        volver=volver,
    ), 409


def _modulo_no_instalado(e):
    return _pagina_servicio(
        "Módulo pendiente de instalación",
        "Esta sección necesita tablas que todavía no existen en la base de datos "
        "(migración pendiente). No se perdió ningún dato.", e)


def registrar(app) -> None:
    app.register_error_handler(CSRFError, _csrf_error)
    app.register_error_handler(_CHOperationalError, _servicio_analitico_caido)
    app.register_error_handler(ConnectionError, _servicio_analitico_caido)
    app.register_error_handler(psycopg2.OperationalError, _base_operativa_caida)
    app.register_error_handler(psycopg2.errors.ForeignKeyViolation, _registro_con_dependencias)
    app.register_error_handler(psycopg2.errors.UndefinedTable, _modulo_no_instalado)
