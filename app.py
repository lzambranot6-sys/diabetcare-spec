"""
app.py — DiabetCare S.A. Flask application.
"""

import _rutas  # noqa: F401  (carpetas del proyecto en sys.path; ver _rutas.py)
import json
import math
import os
import sys
import re
import smtplib
import threading
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from email.message import EmailMessage

import psycopg2
import psycopg2.extras
import psycopg2.errors
from psycopg2 import sql as psql
import clickhouse_connect
from flask import (
    Flask, flash, jsonify, redirect, render_template, request, send_file, session, url_for,
)
from flask_login import current_user, login_required, login_user, logout_user
from flask_wtf.csrf import CSRFError, CSRFProtect
from werkzeug.security import generate_password_hash

from roles_acceso import agenda_required, clinico_required
import gestion_reglas
import roles_acceso
import sesiones
from auth import (
    authenticate,
    _savepoint,
    clinic_filter_clause,
    esc_ch,
    generate_session_token,
    hash_token,
    license_required,
    load_user_from_db,
    login_manager,
    role_required,
    ruta_requiere_licencia,
)
from env_config import ConfigError, flag, opcional, requerir, variable_password_demo
from seguridad import error_json, peticion_json
from seguridad import destino_interno_seguro
from ids_atomicos import reservar_ids
import validacion as val
import ambitos
import espacios
from config import DB_CONFIG
from ch_config import get_ch_client as _ch_client
from operativo_sync import (
    count_pacientes_clinica,
    count_pacientes_medico,
    count_pacientes_por_clinica,
    count_pacientes_por_medico,
    sync_clinica_delete,
    sync_clinica_insert,
    sync_clinica_update,
    sync_medico_delete,
    sync_medico_insert,
    sync_medico_update,
)
from informes import (
    fmt_celda,
    build_informe_pdf,
    ejecutar_informe,
    get_informe,
    listar_por_departamento,
)
from diabetes_flujo import (
    ESTADOS_DIAGNOSTICO,
    actualizar_estado_diagnostico,
    crear_derivacion,
    crear_orden_laboratorio,
    crear_tamizaje_sospecha,
    get_ultimo_tamizaje,
    listar_derivaciones,
    listar_derivaciones_creadas,
    listar_derivaciones_recibidas,
    listar_diagnosticos_flujo,
    listar_endocrinologos,
    listar_resultados_paciente,
    marcar_tamizaje_sospecha,
    medico_es_endocrino,
    medico_puede_iniciar_flujo,
    obtener_derivacion,
    programar_seguimiento_post_cita,
    registrar_resultados_orden,
    registrar_valoracion_endocrino,
)

def get_ch_client():
    return _ch_client()

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
DATASET_URL = os.getenv(
    "DATASET_URL",
    "https://raw.githubusercontent.com/diabetcare/dataset/main/diabetes_dataset.csv",
)
PAGE_SIZE = 100
BATCH_SIZE = 1000
DOWNLOAD_TIMEOUT = 30  # seconds

# ---------------------------------------------------------------------------
# Reload state (protected by reload_lock)
# ---------------------------------------------------------------------------
reload_state = {
    "status": "idle",  # "idle" | "in_progress" | "done" | "error"
    "count": 0,
    "error": None,
}
# RLock (reentrante): reload() toma el lock y, dentro, set_reload_status()
# vuelve a tomarlo. Con un Lock normal la petición quedaba bloqueada para
# siempre (deadlock).
reload_lock = threading.RLock()

# ---------------------------------------------------------------------------
# Flask app
# ---------------------------------------------------------------------------
app = Flask(__name__, static_folder="web/static", template_folder="web/templates")
# Obligatoria (repositorio público: sin valor por defecto). Ver .env.example.
app.secret_key = requerir("SECRET_KEY")
if len(app.secret_key) < 32:
    raise ConfigError("SECRET_KEY debe tener al menos 32 caracteres (ver .env.example).")

# Cookies de sesión: no accesibles desde JS, no enviadas en peticiones
# cruzadas de otros sitios y (opcional) solo por HTTPS. La duración coincide
# con la expiración de sesiones_usuario (8 h).
from datetime import timedelta as _timedelta  # noqa: E402

app.config.update(
    DEBUG=flag("FLASK_DEBUG", False),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=flag("SESSION_COOKIE_SECURE", False),
    REMEMBER_COOKIE_HTTPONLY=True,
    REMEMBER_COOKIE_SAMESITE="Lax",
    REMEMBER_COOKIE_SECURE=flag("SESSION_COOKIE_SECURE", False),
    PERMANENT_SESSION_LIFETIME=_timedelta(hours=8),
    # Nombre configurable: dos instancias en el mismo host (p. ej. ensayo en
    # :5000 y :5001) deben usar nombres distintos, porque los navegadores NO
    # separan las cookies por puerto y una sesión pisaría a la otra.
    SESSION_COOKIE_NAME=opcional("SESSION_COOKIE_NAME", "session"),
    REMEMBER_COOKIE_NAME=opcional("REMEMBER_COOKIE_NAME", "remember_token"),
    # Token CSRF válido mientras dure la sesión (8 h), no solo 1 h.
    WTF_CSRF_TIME_LIMIT=8 * 3600,
)

# Protección CSRF global: todo POST/PUT/PATCH/DELETE exige csrf_token
# (campo oculto en formularios o cabecera X-CSRFToken en fetch).
csrf = CSRFProtect(app)


_DEMO_HINT_USUARIOS = ("admin", "medico", "jefe", "clinica", "paciente")


@app.context_processor
def _inyectar_demo_hint():
    """Pista de usuarios demo en el login: solo si SHOW_DEMO_HINT=1.

    Las contraseñas se leen de DEMO_<USUARIO>_PASSWORD (.env); no hay
    ninguna escrita en el código ni en las plantillas.
    """
    if request.endpoint != "login" or not flag("SHOW_DEMO_HINT", False):
        return {"demo_hint": None}
    datos = []
    for usuario in _DEMO_HINT_USUARIOS:
        valor = opcional(variable_password_demo(usuario))
        if valor:
            datos.append({"usuario": usuario, "password": valor})
    return {"demo_hint": datos or None}


# Manejadores de error (Fase 3: en web_errores.py). Se reexportan los nombres
# que usan otras partes y las pruebas.
import web_errores  # noqa: E402
from web_errores import (  # noqa: E402,F401
    _base_operativa_caida,
    _csrf_error,
    _modulo_no_instalado,
    _pagina_servicio,
    _registro_con_dependencias,
    _servicio_analitico_caido,
)

web_errores.registrar(app)



# Filtros Jinja (Fase 3: en web_filtros.py).
import web_filtros  # noqa: E402
from web_filtros import _MESES_CORTOS, fmt_fecha as _fmt_fecha  # noqa: E402,F401

web_filtros.registrar(app, fmt_celda)


@app.context_processor
def _inyectar_capacidades():
    """`puede`: qué acciones mostrar según el rol (el servidor las revalida)."""
    import navegacion

    nombre_bd = str(DB_CONFIG.get("dbname", ""))
    entorno = "ensayo" if any(m in nombre_bd for m in ("ensayo", "pruebas", "_pytest")) else None
    if current_user.is_authenticated and hasattr(current_user, "roles"):
        return {"puede": roles_acceso.capacidades(current_user),
                "nav": navegacion.construir(current_user, request.path),
                "rol_legible": navegacion.etiqueta_roles(current_user),
                "entorno_datos": entorno}
    return {"puede": {}, "nav": None, "rol_legible": "", "entorno_datos": entorno}

login_manager.init_app(app)


@login_manager.user_loader
def load_user(user_id):
    try:
        with get_db_connection() as conn:
            return load_user_from_db(conn, user_id)
    except Exception:
        return None


# Rutas públicas (sin sesión): login + altas self-service
_PUBLIC_ENDPOINTS = frozenset({
    None,
    "login",
    "static",
    "registro",
    "registro_paciente",
})


@app.before_request
def require_login():
    if request.endpoint in _PUBLIC_ENDPOINTS:
        return
    if not current_user.is_authenticated:
        if peticion_json():
            return error_json("sesion", "Tu sesión expiró o se cerró.", 401)
        return redirect(url_for("login", next=request.url))
    if not _session_is_active():
        logout_user()
        session.pop("sess_token", None)
        if peticion_json():
            return error_json("sesion", "Tu sesión ya no es válida (expiró, se cerró o se "
                              "inició otra sesión en este navegador).", 401)
        flash(
            "Tu sesión no es válida o expiró (o un administrador la cerró). "
            "Inicia sesión de nuevo.",
            "error",
        )
        return redirect(url_for("login", next=request.url))
    # Cierre seguro: personal clínico sin clínica asignada no accede a datos
    # (ver User.sin_ambito) hasta que exista el modelo de médico independiente.
    if getattr(current_user, "sin_ambito", False) and request.endpoint not in (
        {"logout", "cuenta_sin_ambito"} | rutas_espacios.ENDPOINTS_SIN_AMBITO
    ):
        if peticion_json():
            return error_json("ambito", "Tu cuenta no tiene un espacio de trabajo activo.", 403)
        return redirect(url_for("cuenta_sin_ambito"))


@app.route("/cuenta/token-csrf")
def cuenta_token_csrf():
    """Token CSRF de la sesión actual, para reintentar una acción del
    formulario sin recargar la página (y sin perder lo escrito)."""
    from flask_wtf.csrf import generate_csrf

    return jsonify({"ok": True, "csrf": generate_csrf()})


@app.route("/cuenta/sin-ambito")
def cuenta_sin_ambito():
    """Aviso para cuentas clínicas sin clínica asignada (cierre seguro)."""
    if not getattr(current_user, "sin_ambito", False):
        return redirect(url_for("index"))
    return render_template("cuenta_sin_ambito.html"), 403


# Buscar templates en carpetas de cada paquete
from jinja2 import ChoiceLoader, FileSystemLoader
app.jinja_loader = ChoiceLoader([
    # Plantillas agrupadas por área bajo web/templates (antes P1–P4 y templates/).
    FileSystemLoader(os.path.join(app.root_path, "web", "templates")),
    FileSystemLoader(os.path.join(app.root_path, "web", "templates", "dashboard")),
    FileSystemLoader(os.path.join(app.root_path, "web", "templates", "registros")),
    FileSystemLoader(os.path.join(app.root_path, "web", "templates", "pacientes")),
    FileSystemLoader(os.path.join(app.root_path, "web", "templates", "dimensiones")),
])
# ---------------------------------------------------------------------------
# Nombres legibles para pacientes sembrados (PacienteN / TamizajeN)
# ---------------------------------------------------------------------------

_NOMBRES_M = [
    "Carlos", "Luis", "Jorge", "Andrés", "Diego", "Miguel", "José", "Pedro",
    "Fernando", "Ricardo", "Eduardo", "Daniel", "Sebastián", "Mateo", "Gabriel",
]
_NOMBRES_F = [
    "María", "Ana", "Patricia", "Laura", "Carmen", "Sofía", "Valentina", "Camila",
    "Andrea", "Elena", "Lucía", "Paula", "Gabriela", "Isabella", "Daniela",
]
_APELLIDOS = [
    "García", "Rodríguez", "Martínez", "López", "González", "Pérez", "Sánchez",
    "Ramírez", "Torres", "Flores", "Vargas", "Castro", "Romero", "Herrera",
    "Morales", "Ortiz", "Jiménez", "Ruiz", "Mendoza", "Navarro",
]


def _es_nombre_semilla(nombres: str, apellidos: str) -> bool:
    n = (nombres or "").strip()
    a = (apellidos or "").strip()
    return n.startswith("Paciente") or a.startswith("Tamizaje")


def nombre_paciente_display(id_paciente: int, nombres: str, apellidos: str, genero: str = "") -> tuple[str, str]:
    """Si el paciente viene del seed genérico, muestra un nombre realista."""
    if not _es_nombre_semilla(nombres, apellidos):
        return (nombres or ""), (apellidos or "")
    i = max(1, int(id_paciente)) - 1
    pool = _NOMBRES_F if str(genero).lower().startswith("f") else _NOMBRES_M
    return pool[i % len(pool)], f"{_APELLIDOS[i % len(_APELLIDOS)]} {_APELLIDOS[(i * 3) % len(_APELLIDOS)]}"


def etiqueta_paciente(id_paciente, codigo, nombres, apellidos, genero="") -> str:
    nom, ape = nombre_paciente_display(id_paciente, nombres, apellidos, genero)
    return f"{nom} {ape}".strip()


def _form_float(key: str, default: float) -> float:
    raw = (request.form.get(key) or "").strip().replace(",", ".")
    if raw == "":
        return float(default)
    return float(raw)


def _form_int(key: str, default: int) -> int:
    raw = (request.form.get(key) or "").strip()
    if raw == "":
        return int(default)
    return int(float(raw))


def _pg_table_exists(cur, table_name: str) -> bool:
    cur.execute(
        "SELECT EXISTS (SELECT 1 FROM information_schema.tables "
        "WHERE table_schema = 'public' AND table_name = %s)",
        (table_name,),
    )
    return bool(cur.fetchone()[0])


def _nombre_medico_lookup(cur, id_medico: int) -> str:
    if id_medico and _pg_table_exists(cur, "medicos"):
        cur.execute("SELECT nombre FROM medicos WHERE id_medico = %s", (id_medico,))
        row = cur.fetchone()
        if row and row[0]:
            return row[0]
    try:
        ch = get_ch_client()
        rows = ch.query(
            f"SELECT nombre FROM diabetcare.dim_medico "
            f"WHERE id_medico = {int(id_medico)} LIMIT 1"
        ).result_rows
        if rows and rows[0][0]:
            return rows[0][0]
    except Exception:
        pass
    return f"Médico #{id_medico}" if id_medico else "tu médico"


def _nombre_clinica_lookup(cur, id_clinica: int) -> str:
    if id_clinica and _pg_table_exists(cur, "clinicas"):
        cur.execute("SELECT nombre FROM clinicas WHERE id_clinica = %s", (id_clinica,))
        row = cur.fetchone()
        if row and row[0]:
            return row[0]
    try:
        ch = get_ch_client()
        rows = ch.query(
            f"SELECT nombre FROM diabetcare.dim_clinica "
            f"WHERE id_clinica = {int(id_clinica)} LIMIT 1"
        ).result_rows
        if rows and rows[0][0]:
            return rows[0][0]
    except Exception:
        pass
    return f"Clínica #{id_clinica}" if id_clinica else "—"


def _medicos_opts(cur, *, solo_medico: bool = False) -> list[tuple]:
    if _pg_table_exists(cur, "medicos"):
        med_sql = (
            "SELECT id_medico, nombre, id_clinica FROM medicos WHERE activo = TRUE"
        )
        med_params: list = []
        if solo_medico and getattr(current_user, "id_medico", 0):
            med_sql += " AND id_medico = %s"
            med_params.append(current_user.id_medico)
        elif solo_medico and current_user.id_clinica:
            med_sql += " AND id_clinica = %s"
            med_params.append(current_user.id_clinica)
        med_sql += " ORDER BY nombre"
        cur.execute(med_sql, med_params)
        return cur.fetchall()
    try:
        ch = get_ch_client()
        rows = ch.query(
            "SELECT id_medico, nombre, id_clinica "
            "FROM diabetcare.dim_medico ORDER BY nombre"
        ).result_rows
        opts = [tuple(r) for r in rows]
        if solo_medico and getattr(current_user, "id_medico", 0):
            opts = [o for o in opts if o[0] == current_user.id_medico]
        elif solo_medico and current_user.id_clinica:
            opts = [o for o in opts if o[2] == current_user.id_clinica]
        return opts or [(1, "Médico general", 1)]
    except Exception:
        return [(1, "Médico general", 1)]


def _citas_medico_sql(cur) -> tuple[str, str]:
    """JOIN y columna de nombre del médico (PG o id como texto)."""
    if _pg_table_exists(cur, "medicos"):
        return (
            "LEFT JOIN medicos m ON ci.id_medico = m.id_medico",
            "m.nombre",
        )
    return ("", "CAST(ci.id_medico AS TEXT)")


def _citas_clinica_sql(cur) -> tuple[str, str]:
    if _pg_table_exists(cur, "clinicas"):
        return (
            "LEFT JOIN clinicas c ON ci.id_clinica = c.id_clinica",
            "c.nombre",
        )
    return ("", "CAST(ci.id_clinica AS TEXT)")


def _clinicas_from_ch() -> list[tuple]:
    try:
        ch = get_ch_client()
        return [
            tuple(r)
            for r in ch.query(
                "SELECT id_clinica, nombre, ciudad "
                "FROM diabetcare.dim_clinica ORDER BY id_clinica"
            ).result_rows
        ]
    except Exception:
        return [(1, "Clínica general", "")]


def _clinicas_list(cur) -> list[tuple]:
    """(id_clinica, nombre, ciudad) — PG operativo o dimensiones ClickHouse."""
    if _pg_table_exists(cur, "clinicas"):
        cur.execute(
            "SELECT id_clinica, nombre, ciudad FROM clinicas "
            "WHERE activa = TRUE" + espacios.condicion_instituciones(cur) + " ORDER BY id_clinica"
        )
        rows = cur.fetchall()
        if rows:
            return rows
    return _clinicas_from_ch()


def _espacio_activo_opcion(cur) -> list[tuple]:
    """[(id_clinica, etiqueta)] del espacio de trabajo activo del usuario."""
    id_cli = getattr(current_user, "id_clinica", 0) or 0
    if not id_cli:
        return []
    esp = next((e for e in (getattr(current_user, "espacios", None) or []) if e.id_clinica == id_cli), None)
    if esp is not None:
        etiqueta = (f"Consultorio del médico · {current_user.nombre}" if esp.es_consultorio else esp.nombre)
        return [(id_cli, etiqueta)]
    cur.execute("SELECT nombre FROM clinicas WHERE id_clinica = %s", (id_cli,))
    fila = cur.fetchone()
    return [(id_cli, fila[0])] if fila else []


def _clinicas_opts(cur) -> list[tuple]:
    return [(r[0], r[1]) for r in _clinicas_list(cur)]


def _medicos_list_full(cur) -> list[tuple]:
    """(id_medico, nombre, especialidad, id_clinica) — PG o ClickHouse."""
    if _pg_table_exists(cur, "medicos"):
        cur.execute(
            "SELECT id_medico, nombre, especialidad, id_clinica FROM medicos "
            "WHERE activo = TRUE ORDER BY id_medico"
        )
        rows = cur.fetchall()
        if rows:
            return rows
    try:
        ch = get_ch_client()
        rows = ch.query(
            "SELECT id_medico, nombre, especialidad, id_clinica "
            "FROM diabetcare.dim_medico ORDER BY id_medico"
        ).result_rows
        return [tuple(r) for r in rows] or [(1, "Médico general", "General", 1)]
    except Exception:
        return [(1, "Médico general", "General", 1)]


def _pacientes_pg_map(cur) -> dict:
    pg_map: dict = {}
    if not _pg_table_exists(cur, "pacientes"):
        return pg_map
    cur.execute(
        """
        SELECT id_registro_tamizaje, id_paciente, nombres, apellidos,
               email, id_clinica, codigo_paciente
        FROM pacientes WHERE activo = TRUE
        """
    )
    for r in cur.fetchall():
        key = str(r[0] or r[1])
        pg_map[key] = {
            "id_pg": r[1],
            "nombres": r[2] or "",
            "apellidos": r[3] or "",
            "email": r[4] or "",
            "id_clinica": r[5],
            "codigo": r[6],
        }
    return pg_map


_ch_columna_nombre_ok = False


def _ensure_ch_nombre_paciente(ch) -> None:
    """Asegura columna nombre en diabetes_clinical (ClickHouse).

    Fase 3: antes lanzaba un ALTER TABLE (DDL) en cada petición. Ahora lo
    comprueba en system.columns (lectura) y solo altera si falta; el
    resultado se recuerda en el proceso.
    """
    global _ch_columna_nombre_ok
    if _ch_columna_nombre_ok:
        return
    try:
        existe = ch.query(
            "SELECT count() FROM system.columns WHERE database = 'diabetcare' "
            "AND table = 'diabetes_clinical' AND name = 'nombre'"
        ).result_rows[0][0]
        if not existe:
            ch.command(
                "ALTER TABLE diabetcare.diabetes_clinical "
                "ADD COLUMN IF NOT EXISTS nombre String DEFAULT ''"
            )
        _ch_columna_nombre_ok = True
    except Exception as e:
        app.logger.warning(f"No se pudo asegurar columna nombre en CH: {e}")


def _portal_registro_url(codigo: str = "") -> str:
    base = url_for("registro_paciente", _external=True)
    if codigo:
        return f"{base}?codigo={codigo}"
    return base


def _mensaje_invitacion_portal(nombre_paciente: str, codigo: str) -> tuple[str, str]:
    """Asunto y cuerpo del correo de invitación al portal."""
    link = _portal_registro_url(codigo)
    asunto = "DiabetCare — activa tu portal de paciente"
    cuerpo = (
        f"Hola {nombre_paciente},\n\n"
        "Tu clínica te registró en DiabetCare. Aún no tienes usuario de ingreso:\n"
        "debes crear tu acceso en el Portal del paciente.\n\n"
        f"Código de paciente: {codigo}\n"
        f"Enlace: {link}\n\n"
        "Pasos:\n"
        "1) Abre el enlace\n"
        "2) Confirma tu código\n"
        "3) Elige usuario y contraseña\n"
        "4) Inicia sesión en DiabetCare\n\n"
        "Sin completar ese registro no podrás entrar al portal.\n\n"
        "— DiabetCare\n"
    )
    return asunto, cuerpo


def _enviar_invitacion_portal_paciente(
    email: str, codigo: str, nombre_paciente: str
) -> tuple[bool, str]:
    """
    Envía invitación al portal. No crea usuario de login.
    Con SMTP_* usa correo real; si no, guarda copia en outbox_portal/ (demo).
    """
    email = (email or "").strip().lower()
    if not email or "@" not in email:
        return False, "correo inválido"

    asunto, cuerpo = _mensaje_invitacion_portal(nombre_paciente, codigo)
    msg = EmailMessage()
    msg["Subject"] = asunto
    msg["From"] = os.getenv("SMTP_FROM", "noreply@diabetcare.local")
    msg["To"] = email
    msg.set_content(cuerpo)

    host = (os.getenv("SMTP_HOST") or "").strip()
    if host:
        port = int(os.getenv("SMTP_PORT", "587"))
        user = os.getenv("SMTP_USER") or ""
        password = os.getenv("SMTP_PASSWORD") or ""
        try:
            with smtplib.SMTP(host, port, timeout=20) as smtp:
                smtp.ehlo()
                if os.getenv("SMTP_STARTTLS", "1") != "0":
                    smtp.starttls()
                    smtp.ehlo()
                if user:
                    smtp.login(user, password)
                smtp.send_message(msg)
            return True, "smtp"
        except Exception as e:
            app.logger.error(f"SMTP invitación portal: {e}")
            return False, str(e)

    # Modo demo: archivo en outbox (sin SMTP configurado)
    outbox = os.path.join(app.root_path, "outbox_portal")
    os.makedirs(outbox, exist_ok=True)
    safe = re.sub(r"[^a-z0-9._-]+", "_", email)[:80]
    path = os.path.join(
        outbox,
        f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{codigo}_{safe}.txt",
    )
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"To: {email}\nSubject: {asunto}\n\n{cuerpo}")
    app.logger.info(f"Invitación portal (demo outbox): {path}")
    return True, "outbox"


@contextmanager
def get_db_connection():
    """Request-scoped psycopg2 connection context manager."""
    conn = psycopg2.connect(**DB_CONFIG)
    try:
        yield conn
    finally:
        conn.close()


def build_where_clause(filters: dict) -> tuple:
    """
    Build a parameterized WHERE clause from a filters dict.
    Only %s placeholders are used — no string interpolation of user values.
    The column names come from the filters dict keys, which are a controlled
    set of known column names (not user input), so f"{col} = %s" is safe.
    Returns (where_string, params_list).
    """
    clauses, params = [], []
    for col, val in filters.items():
        if val not in (None, ""):
            clauses.append(f"{col} = %s")
            params.append(val)
    if clauses:
        return "WHERE " + " AND ".join(clauses), params
    return "", params


def set_reload_status(status: str, count: int = 0, error=None) -> None:
    """Update reload_state under reload_lock."""
    with reload_lock:
        reload_state["status"] = status
        reload_state["count"] = count
        reload_state["error"] = error


def _get_dropdown_options(ch):
    return {
        "gender": [
            r[0]
            for r in ch.query(
                "SELECT DISTINCT genero FROM diabetcare.dim_genero ORDER BY genero"
            ).result_rows
        ],
        "diabetes": [
            r[0]
            for r in ch.query(
                "SELECT DISTINCT diabetes FROM diabetcare.diabetes_clinical ORDER BY diabetes"
            ).result_rows
        ],
        "hypertension": [
            r[0]
            for r in ch.query(
                "SELECT DISTINCT hypertension FROM diabetcare.diabetes_clinical ORDER BY hypertension"
            ).result_rows
        ],
        "smoking_history": [
            r[0]
            for r in ch.query(
                "SELECT DISTINCT historial FROM diabetcare.dim_fumado ORDER BY historial"
            ).result_rows
        ],
    }


def _build_pacientes_where(filters, cf="", id_q=None):
    where_clauses = []
    if id_q:
        q = str(id_q).strip()
        if q.isdigit():
            where_clauses.append(f"dc.id_paciente = {int(q)}")
        elif q:
            eq = esc_ch(q)
            where_clauses.append(
                "("
                f"positionCaseInsensitive(dc.nombre, '{eq}') > 0 "
                f"OR positionCaseInsensitive(toString(dc.id_paciente), '{eq}') > 0"
                ")"
            )
    if filters.get("gender"):
        where_clauses.append(f"g.genero = '{esc_ch(filters['gender'])}'")
    if filters.get("diabetes") not in (None, ""):
        where_clauses.append(f"dc.diabetes = {int(filters['diabetes'])}")
    if filters.get("hypertension") not in (None, ""):
        where_clauses.append(f"dc.hypertension = {int(filters['hypertension'])}")
    if filters.get("smoking_history"):
        where_clauses.append(f"f.historial = '{esc_ch(filters['smoking_history'])}'")
    if cf:
        where_clauses.append(cf.strip().replace("AND ", "", 1))
    if where_clauses:
        return "WHERE " + " AND ".join(where_clauses)
    return ""


def _query_pacientes(ch, filters, page, cf="", id_q=None, page_size=PAGE_SIZE):
    _ensure_ch_nombre_paciente(ch)
    offset = (page - 1) * page_size
    where_sql = _build_pacientes_where(filters, cf, id_q)
    base_sql = f"""
        FROM diabetcare.diabetes_clinical dc
        JOIN diabetcare.dim_genero g ON dc.id_genero = g.id_genero
        JOIN diabetcare.dim_ubicacion u ON dc.id_ubicacion = u.id_ubicacion
        JOIN diabetcare.dim_fumado f ON dc.id_fumado = f.id_fumado
        JOIN diabetcare.dim_rango_edad r ON dc.id_rango_edad = r.id_rango
        {where_sql}
    """
    total_records = ch.query(f"SELECT COUNT(*) {base_sql}").result_rows[0][0]
    rows = ch.query(f"""
        SELECT dc.id_paciente, dc.nombre, dc.year, g.genero, dc.age, u.ubicacion,
               dc.hypertension, dc.heart_disease, f.historial,
               dc.bmi, dc.hba1c_level, dc.blood_glucose_level, dc.diabetes
        {base_sql}
        ORDER BY dc.id_paciente DESC
        LIMIT {page_size} OFFSET {offset}
    """).result_rows
    columns = [
        "id_paciente", "nombre", "year", "gender", "age", "location",
        "hypertension", "heart_disease", "smoking_history",
        "bmi", "hba1c_level", "blood_glucose_level", "diabetes",
    ]
    records = [dict(zip(columns, row)) for row in rows]
    total_pages = max(1, math.ceil(total_records / page_size))
    pagination = PaginationInfo(
        page=page,
        page_size=page_size,
        total_records=total_records,
        total_pages=total_pages,
        has_prev=page > 1,
        has_next=page < total_pages,
        offset=offset,
    )
    return records, pagination


def _ensure_pg_paciente_from_ch(ch_id: int) -> tuple[int | None, str]:
    """
    Resuelve expediente PG desde id de diabetes_clinical.
    Si no existe, lo crea mínimo (para poder emitir receta / portal).
    """
    ch = get_ch_client()
    _ensure_ch_nombre_paciente(ch)
    rows = ch.query(f"""
        SELECT dc.id_paciente, dc.nombre, dc.id_clinica, dc.age
        FROM diabetcare.diabetes_clinical dc
        WHERE dc.id_paciente = {int(ch_id)}
        LIMIT 1
    """).result_rows
    if not rows:
        return None, "Paciente no encontrado en la tabla clínica."
    _, nombre_ch, id_clinica, age = rows[0]
    nombre_ch = (nombre_ch or "").strip() or f"Paciente {ch_id}"
    partes = nombre_ch.split(None, 1)
    nombres = (partes[0] if partes else "Paciente")[:120]
    apellidos = (partes[1] if len(partes) > 1 else f"ID{ch_id}")[:120]
    codigo = f"PAC-{int(ch_id):06d}"
    id_clinica = int(id_clinica or 1)

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id_paciente FROM pacientes WHERE id_registro_tamizaje = %s",
                (int(ch_id),),
            )
            row = cur.fetchone()
            if row:
                return row[0], nombre_ch
            cur.execute(
                "SELECT id_paciente FROM pacientes WHERE codigo_paciente = %s",
                (codigo,),
            )
            row = cur.fetchone()
            if row:
                cur.execute(
                    "UPDATE pacientes SET id_registro_tamizaje = %s WHERE id_paciente = %s",
                    (int(ch_id), row[0]),
                )
                conn.commit()
                return row[0], nombre_ch
            cur.execute(
                """
                INSERT INTO pacientes
                  (codigo_paciente, nombres, apellidos, id_clinica,
                   origen_tamizaje, id_registro_tamizaje, activo)
                VALUES (%s, %s, %s, %s, TRUE, %s, TRUE)
                RETURNING id_paciente
                """,
                (codigo, nombres, apellidos, id_clinica, int(ch_id)),
            )
            id_pg = cur.fetchone()[0]
            conn.commit()
            return id_pg, nombre_ch


# ---------------------------------------------------------------------------
# Pagination dataclass
# ---------------------------------------------------------------------------


@dataclass
class PaginationInfo:
    page: int
    page_size: int
    total_records: int
    total_pages: int
    has_prev: bool
    has_next: bool
    offset: int


# ---------------------------------------------------------------------------
# Expected columns for reload validation
# ---------------------------------------------------------------------------
EXPECTED_COLUMNS = {
    "year",
    "gender",
    "age",
    "location",
    "race:AfricanAmerican",
    "race:Asian",
    "race:Caucasian",
    "race:Hispanic",
    "race:Other",
    "hypertension",
    "heart_disease",
    "smoking_history",
    "bmi",
    "hbA1c_level",
    "blood_glucose_level",
    "diabetes",
}

# ---------------------------------------------------------------------------
# Column mapping (CSV → table) — reused by reload_dataset
# ---------------------------------------------------------------------------
COLUMN_MAPPING = {
    "year": "year",
    "gender": "gender",
    "age": "age",
    "location": "location",
    "race:AfricanAmerican": "race_african_american",
    "race:Asian": "race_asian",
    "race:Caucasian": "race_caucasian",
    "race:Hispanic": "race_hispanic",
    "race:Other": "race_other",
    "hypertension": "hypertension",
    "heart_disease": "heart_disease",
    "smoking_history": "smoking_history",
    "bmi": "bmi",
    "hbA1c_level": "hba1c_level",
    "blood_glucose_level": "blood_glucose_level",
    "diabetes": "diabetes",
}

TABLE_COLUMNS = [
    "year",
    "gender",
    "age",
    "location",
    "race_african_american",
    "race_asian",
    "race_caucasian",
    "race_hispanic",
    "race_other",
    "hypertension",
    "heart_disease",
    "smoking_history",
    "bmi",
    "hba1c_level",
    "blood_glucose_level",
    "diabetes",
]

INSERT_SQL = (
    "INSERT INTO diabetes_clinical ("
    + ", ".join(TABLE_COLUMNS)
    + ") VALUES ("
    + ", ".join(["%s"] * len(TABLE_COLUMNS))
    + ")"
)


# ---------------------------------------------------------------------------
# Dataset reloader stub (implemented in task 7.1)
# ---------------------------------------------------------------------------


def reload_dataset() -> None:
    """[SIN USO desde Fase 2] Recarga desde CSV local (destructiva: TRUNCATE).

    /reload ya no la invoca: la carga la gestiona el ETL. Se conserva solo
    porque retirar código requiere autorización (candidata para Fase 5).
    """
    import pandas as pd
    base_dir = os.path.dirname(os.path.abspath(__file__))
    csv_path = os.path.join(base_dir, "dataset", "diabetes_dataset.csv")

    try:
        if not os.path.exists(csv_path):
            set_reload_status("error", error=f"Archivo no encontrado: {csv_path}")
            return

        df = pd.read_csv(csv_path)

        if not EXPECTED_COLUMNS.issubset(set(df.columns)):
            set_reload_status("error", error="Columnas inválidas en el CSV.")
            return

        if df.empty:
            set_reload_status("error", error="El archivo CSV está vacío.")
            return

        df = df.rename(columns=COLUMN_MAPPING)

        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("TRUNCATE TABLE diabetes_clinical RESTART IDENTITY")
                rows = [tuple(row[col] for col in TABLE_COLUMNS) for _, row in df.iterrows()]
                for i in range(0, len(rows), BATCH_SIZE):
                    batch = rows[i:i + BATCH_SIZE]
                    cur.executemany(INSERT_SQL, batch)
                conn.commit()

        set_reload_status("done", count=len(df))

    except Exception as e:
        set_reload_status("error", error=str(e))


# ---------------------------------------------------------------------------
# Routes — Auth
# ---------------------------------------------------------------------------


def _client_ip():
    """IP del cliente. X-Forwarded-For solo se usa si la app está detrás de un
    proxy de confianza (CONFIAR_PROXY=1); si no, cualquiera podría falsificarla
    para esquivar el límite de intentos o alterar la auditoría."""
    if flag("CONFIAR_PROXY", False):
        reenviada = (request.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
        if reenviada:
            return reenviada[:45]
    return (request.remote_addr or "")[:45]


# Límite de intentos de login (Fase 2): fallos desde el último acceso
# correcto del usuario, y fallos por IP, dentro de la ventana.
LOGIN_MAX_FALLOS_USUARIO = 5
LOGIN_MAX_FALLOS_IP = 20
LOGIN_VENTANA_MIN = 15


def _login_bloqueado(conn, username: str) -> bool:
    """¿Hay demasiados intentos fallidos recientes para este usuario o IP?"""
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                  count(*) FILTER (
                    WHERE lower(i.username) = lower(%(u)s)
                      AND i.fecha_intento > COALESCE((
                        SELECT max(fecha_intento) FROM intentos_login
                        WHERE lower(username) = lower(%(u)s) AND exitoso), '-infinity')
                  ),
                  count(*) FILTER (WHERE i.ip_address = %(ip)s)
                FROM intentos_login i
                WHERE i.exitoso = FALSE
                  AND i.fecha_intento > LOCALTIMESTAMP - make_interval(mins => %(min)s)
                """,
                {"u": (username or "")[:50], "ip": _client_ip(), "min": LOGIN_VENTANA_MIN},
            )
            fallos_usuario, fallos_ip = cur.fetchone()
        return (fallos_usuario or 0) >= LOGIN_MAX_FALLOS_USUARIO or (
            (fallos_ip or 0) >= LOGIN_MAX_FALLOS_IP)
    except Exception as e:
        app.logger.warning(f"No se pudo comprobar el límite de intentos: {e}")
        conn.rollback()
        return False


def _slugify_codigo(texto: str) -> str:
    """Convierte un nombre libre en un código seguro para usar como
    identificador (rol.codigo, nombre_rol_bd, etc.)."""
    nfkd = unicodedata.normalize("NFKD", texto or "")
    ascii_txt = nfkd.encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "_", ascii_txt.lower()).strip("_")
    return slug or "rol"


def _registrar_auditoria(conn, id_usuario, accion, tabla_afectada=None,
                          id_registro=None, descripcion=None, resultado="EXITOSO",
                          datos_anteriores=None, datos_nuevos=None):
    """Inserta un evento en auditoria_log. Análogo a sp_registrar_auditoria
    de CLAB: nunca revienta el flujo principal si falla (solo loguea warning).
    datos_anteriores/datos_nuevos: dict opcional -> se guarda como JSONB."""
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO auditoria_log
                    (id_usuario, accion, tabla_afectada, id_registro, detalle,
                     ip_address, resultado, datos_anteriores, datos_nuevos)
                VALUES (%s,%s,%s,%s,%s::jsonb,%s,%s,%s::jsonb,%s::jsonb)
                """,
                (
                    id_usuario,
                    accion,
                    tabla_afectada,
                    str(id_registro) if id_registro is not None else None,
                    json.dumps({"descripcion": descripcion}) if descripcion else None,
                    _client_ip(),
                    resultado,
                    json.dumps(datos_anteriores) if datos_anteriores else None,
                    json.dumps(datos_nuevos) if datos_nuevos else None,
                ),
            )
        conn.commit()
    except Exception as e:
        app.logger.warning(f"No se pudo registrar auditoría ({accion}): {e}")
        conn.rollback()


def _audit_login_attempt(conn, username, exitoso, motivo=""):
    try:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO intentos_login (username, ip_address, exitoso, motivo) "
                "VALUES (%s,%s,%s,%s)",
                (username[:50] if username else None, _client_ip(), exitoso, motivo[:120]),
            )
        conn.commit()
    except Exception as e:
        app.logger.warning(f"No se pudo registrar intento de login: {e}")
        conn.rollback()


def _iniciar_sesion(conn, user):
    """Crea una sesión con token real (varias sesiones activas por usuario permitidas).

    Devuelve el token en claro, o None si no se pudo registrar en la BD
    (en ese caso el login debe fallar: una sesión sin registro no validaría).
    """
    raw_token = generate_session_token()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO sesiones_usuario "
                "(id_usuario, token_hash, ip_address, user_agent, activa, "
                " expira_en) "
                "VALUES (%s,%s,%s,%s,TRUE, NOW() + INTERVAL '8 hours')",
                (
                    user.id_usuario,
                    hash_token(raw_token),
                    _client_ip(),
                    (request.headers.get("User-Agent") or "")[:500],
                ),
            )
        conn.commit()
        _registrar_auditoria(
            conn, user.id_usuario, "LOGIN", "usuarios", user.id_usuario,
            f"Inicio de sesión: {user.username}",
        )
    except Exception as e:
        app.logger.error(f"No se pudo registrar sesión: {e}")
        conn.rollback()
        return None
    return raw_token


def _abrir_sesion(conn, user) -> bool:
    """Registra la sesión en BD y, solo si eso funcionó, autentica al usuario.

    Limpia la sesión previa del navegador (evita fijación de sesión).
    Devuelve False si no se pudo registrar: el llamador NO debe dar acceso.
    """
    token = _iniciar_sesion(conn, user)
    if not token:
        return False
    session.clear()
    session["sess_token"] = token
    login_user(user)
    return True


def _cerrar_sesion(conn, user, motivo="Cierre de sesión"):
    try:
        raw_token = session.get("sess_token")
        with conn.cursor() as cur:
            if raw_token:
                cur.execute(
                    "UPDATE sesiones_usuario SET activa=FALSE, fin=NOW() "
                    "WHERE id_usuario=%s AND token_hash=%s AND activa=TRUE",
                    (user.id_usuario, hash_token(raw_token)),
                )
            # Sin token (cookie incompleta) NO se cierran las demás sesiones del
            # usuario: antes «Salir» en un navegador cerraba las de todos.
        conn.commit()
        _registrar_auditoria(
            conn, user.id_usuario, "LOGOUT", "usuarios", user.id_usuario, motivo,
        )
    except Exception as e:
        app.logger.warning(f"No se pudo registrar logout: {e}")
        conn.rollback()


def _session_is_active():
    """Valida contra sesiones_usuario que el token de la cookie sigue activo
    y no ha expirado.

    Falla de forma SEGURA: sin token, o si la validación no puede hacerse
    (BD caída, tabla inexistente), la sesión se considera inválida.
    """
    raw_token = session.get("sess_token")
    if not raw_token:
        return False
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT 1 FROM sesiones_usuario "
                    "WHERE token_hash=%s AND activa=TRUE AND expira_en > NOW()",
                    (hash_token(raw_token),),
                )
                return cur.fetchone() is not None
    except Exception as e:
        app.logger.error(f"No se pudo validar la sesión (acceso denegado): {e}")
        return False


def _login_stats():
    """Cifras rápidas para el panel de branding del login. Nunca bloquea el
    login: si PostgreSQL no responde, se devuelven ceros."""
    stats = {"usuarios": 0, "clinicas": 0, "medicos": 0, "roles": 0}
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM usuarios WHERE activo = TRUE")
                stats["usuarios"] = cur.fetchone()[0]
                cur.execute("SELECT COUNT(*) FROM clinicas WHERE activa = TRUE" + espacios.condicion_instituciones(cur))
                stats["clinicas"] = cur.fetchone()[0]
                cur.execute("SELECT COUNT(*) FROM medicos WHERE activo = TRUE")
                stats["medicos"] = cur.fetchone()[0]
                cur.execute("SELECT COUNT(*) FROM rol WHERE estado = 'ACTIVO'")
                stats["roles"] = cur.fetchone()[0]
    except Exception:
        pass
    return stats


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("index"))
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        try:
            with get_db_connection() as conn:
                if _login_bloqueado(conn, username):
                    _audit_login_attempt(conn, username, False, "bloqueado por intentos")
                    error = (
                        "Demasiados intentos fallidos. Espera "
                        f"{LOGIN_VENTANA_MIN} minutos e inténtalo de nuevo."
                    )
                    return render_template(
                        "login.html", error=error, stats=_login_stats(),
                        username=username,
                    ), 429
                user = authenticate(conn, username, password)
                if user:
                    if not _abrir_sesion(conn, user):
                        _audit_login_attempt(conn, username, False, "sesión no registrada")
                        error = (
                            "No se pudo iniciar la sesión de forma segura. "
                            "Inténtalo de nuevo en unos minutos."
                        )
                        return render_template(
                            "login.html", error=error, stats=_login_stats(),
                            username=username,
                        )
                    _audit_login_attempt(conn, username, True, "ok")
                    if getattr(user, "is_paciente", False) and getattr(user, "id_paciente", 0):
                        next_url = url_for("portal_home")
                    else:
                        # Solo destinos internos (evita open redirect).
                        next_url = (
                            destino_interno_seguro(request.args.get("next"))
                            or url_for("index")
                        )
                    return redirect(next_url)
                _audit_login_attempt(conn, username, False, "credenciales inválidas")
        except Exception as e:
            app.logger.error(f"Error de login (PostgreSQL): {e}")
            error = "No se pudo conectar a la base operativa (PostgreSQL)."
            return render_template("login.html", error=error, stats=_login_stats(), username=username)
        error = "Usuario o contraseña incorrectos."
        return render_template("login.html", error=error, stats=_login_stats(), username=username)
    return render_template("login.html", error=error, stats=_login_stats())


@app.route("/registro", methods=["GET", "POST"])
def registro():
    """Alta self-service de médico: capa gratuita sin que admin lo cree."""
    if current_user.is_authenticated:
        return redirect(url_for("index"))

    error = None
    form = {
        "username": "",
        "nombre": "",
        "especialidad": "Medicina General",
        "ciudad": "",
    }
    if request.method == "POST":
        username = (request.form.get("username") or "").strip().lower()
        password = request.form.get("password") or ""
        password2 = request.form.get("password2") or ""
        nombre = (request.form.get("nombre") or "").strip()
        especialidad = (request.form.get("especialidad") or "Medicina General").strip()
        # Ciudad donde atiende (opcional). Antes se guardaba siempre «Online»,
        # que no es una ciudad; ahora vacío significa «sin ciudad registrada».
        ciudad_consultorio = " ".join((request.form.get("ciudad") or "").split())[:100]
        if ciudad_consultorio.lower() == "online":
            ciudad_consultorio = ""
        form = {
            "username": username,
            "nombre": nombre,
            "especialidad": especialidad,
            "ciudad": ciudad_consultorio,
        }
        if not re.match(r"^[a-z0-9_]{3,30}$", username):
            error = "Usuario: 3–30 caracteres (minúsculas, números o guion bajo)."
        elif len(password) < 6:
            error = "La contraseña debe tener al menos 6 caracteres."
        elif password != password2:
            error = "Las contraseñas no coinciden."
        elif len(nombre) < 3:
            error = "Indica tu nombre completo."
        else:
            try:
                with get_db_connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            "SELECT 1 FROM usuarios WHERE username = %s", (username,)
                        )
                        if cur.fetchone():
                            error = "Ese nombre de usuario ya existe. Elige otro."
                        else:
                            cur.execute(
                                "SELECT id_rol FROM rol WHERE codigo = 'medico' "
                                "ORDER BY id_rol LIMIT 1"
                            )
                            rol = cur.fetchone()
                            if not rol:
                                error = "Rol médico no configurado. Contacta soporte."
                            else:
                                id_rol = rol[0]
                                # Consultorio personal = clínica propia del médico
                                nombre_cli = f"Consultorio de {nombre}"[:150]
                                cur.execute(
                                    """
                                    INSERT INTO clinicas (nombre, ciudad, activa)
                                    VALUES (%s, %s, TRUE)
                                    RETURNING id_clinica
                                    """,
                                    (nombre_cli, ciudad_consultorio),
                                )
                                id_clinica = cur.fetchone()[0]
                                cur.execute(
                                    """
                                    INSERT INTO medicos
                                        (nombre, especialidad, id_clinica, activo)
                                    VALUES (%s, %s, %s, TRUE)
                                    RETURNING id_medico
                                    """,
                                    (nombre[:150], especialidad[:100], id_clinica),
                                )
                                id_medico = cur.fetchone()[0]
                                # Fase 3 (pg_004): el espacio propio del médico es
                                # un consultorio independiente, no una clínica.
                                if espacios.modelo_activo(cur):
                                    espacios.marcar_consultorio(cur, id_clinica, id_medico)
                                cur.execute(
                                    """
                                    INSERT INTO usuarios
                                        (username, password_hash, nombre, id_clinica,
                                         id_medico, activo)
                                    VALUES (%s, %s, %s, %s, %s, TRUE)
                                    RETURNING id_usuario
                                    """,
                                    (
                                        username,
                                        generate_password_hash(password),
                                        nombre[:150],
                                        id_clinica,
                                        id_medico,
                                    ),
                                )
                                id_usuario = cur.fetchone()[0]
                                cur.execute(
                                    "INSERT INTO usuario_rol (id_usuario, id_rol) "
                                    "VALUES (%s, %s)",
                                    (id_usuario, id_rol),
                                )
                                conn.commit()
                                try:
                                    sync_clinica_insert(
                                        get_ch_client(),
                                        id_clinica,
                                        nombre_cli,
                                        ciudad_consultorio,
                                    )
                                    sync_medico_insert(
                                        get_ch_client(),
                                        id_medico,
                                        nombre,
                                        especialidad,
                                        id_clinica,
                                    )
                                except Exception as e:
                                    app.logger.warning(
                                        f"Sync CH tras registro omitido: {e}"
                                    )
                                _registrar_auditoria(
                                    conn,
                                    id_usuario,
                                    "REGISTRO_MEDICO",
                                    "usuarios",
                                    id_usuario,
                                    f"Alta self-service médico {username}",
                                )
                                user = load_user_from_db(conn, id_usuario)
                                if user and _abrir_sesion(conn, user):
                                    flash(
                                        "Cuenta creada. Estás en el plan Gratuito: "
                                        "Dashboard, Pacientes y Citas. "
                                        "Suscríbete para desbloquear Análisis, "
                                        "Informes y más.",
                                        "success",
                                    )
                                    return redirect(url_for("index"))
                                error = "Cuenta creada; inicia sesión manualmente."
            except Exception as e:
                app.logger.error(f"Error en registro: {e}")
                error = f"No se pudo completar el registro: {e}"

    return render_template(
        "registro.html", error=error, form=form, stats=_login_stats()
    )


@app.before_request
def _gate_freemium():
    """Bloquea URLs premium si el usuario no tiene licencia activa."""
    if not getattr(current_user, "is_authenticated", False):
        return None
    if current_user.is_admin or getattr(current_user, "tiene_licencia", False):
        return None
    if request.method == "OPTIONS":
        return None
    if ruta_requiere_licencia(request.path):
        flash(
            "Esa sección es Premium. Ve a Suscripciones para activar tu plan "
            "o pide a tu clínica que contrate una licencia de sede.",
            "info",
        )
        return redirect(url_for("suscripciones_list"))
    return None


@app.route("/logout")
@login_required
def logout():
    try:
        with get_db_connection() as conn:
            _cerrar_sesion(conn, current_user)
    except Exception as e:
        app.logger.warning(f"Logout sin auditoría: {e}")
    session.pop("sess_token", None)
    logout_user()
    return redirect(url_for("login"))


# ---------------------------------------------------------------------------
# Routes — Dashboard
# ---------------------------------------------------------------------------


def _notificar_paciente(conn, id_paciente, tipo, titulo, mensaje, enlace=None):
    """Crea notificación in-app para el portal del paciente. No rompe el flujo."""
    if not id_paciente:
        return
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO notificacion_paciente
                    (id_paciente, tipo, titulo, mensaje, enlace)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (id_paciente, (tipo or "INFO")[:40], titulo[:160], mensaje, enlace),
            )
        conn.commit()
    except Exception as e:
        app.logger.warning(f"No se pudo notificar paciente: {e}")
        try:
            conn.rollback()
        except Exception:
            pass


def _id_paciente_actual():
    return getattr(current_user, "id_paciente", 0) or 0


@app.route("/")
@login_required
def index():
    if getattr(current_user, "is_paciente", False) and not current_user.is_admin:
        return redirect(url_for("portal_home"))
    metrics = {}
    chart_data = {"edad": [], "ubicacion": [], "tipo_diabetes": []}
    cf = clinic_filter_clause(current_user.roles, current_user.id_clinica)
    try:
        ch = get_ch_client()
        total = ch.query(
            f"SELECT COUNT(*) FROM diabetcare.diabetes_clinical dc WHERE 1=1{cf}"
        ).result_rows[0][0]
        con_diabetes = ch.query(
            f"SELECT COUNT(*) FROM diabetcare.diabetes_clinical dc "
            f"WHERE diabetes = 1{cf}"
        ).result_rows[0][0]
        con_hipertension = ch.query(
            f"SELECT COUNT(*) FROM diabetcare.diabetes_clinical dc "
            f"WHERE hypertension = 1{cf}"
        ).result_rows[0][0]
        con_heart = ch.query(
            f"SELECT COUNT(*) FROM diabetcare.diabetes_clinical dc "
            f"WHERE heart_disease = 1{cf}"
        ).result_rows[0][0]
        clinica_top = ch.query(f"""
            SELECT c.nombre, COUNT(*) as total
            FROM diabetcare.diabetes_clinical dc
            JOIN diabetcare.dim_clinica c ON dc.id_clinica = c.id_clinica
            WHERE 1=1{cf}
            GROUP BY c.nombre
            ORDER BY total DESC
            LIMIT 1
        """).result_rows
        medico_top = ch.query(f"""
            SELECT m.nombre, COUNT(*) as total
            FROM diabetcare.diabetes_clinical dc
            JOIN diabetcare.dim_medico m ON dc.id_medico = m.id_medico
            WHERE 1=1{cf}
            GROUP BY m.nombre
            ORDER BY total DESC
            LIMIT 1
        """).result_rows

        chart_edad = ch.query(f"""
            SELECT r.descripcion, COUNT(*) AS total
            FROM diabetcare.diabetes_clinical dc
            JOIN diabetcare.dim_rango_edad r ON dc.id_rango_edad = r.id_rango
            WHERE 1=1{cf}
            GROUP BY r.descripcion, r.id_rango
            ORDER BY r.id_rango
        """).result_rows
        chart_ubicacion = ch.query(f"""
            SELECT u.ubicacion, COUNT(*) AS total
            FROM diabetcare.diabetes_clinical dc
            JOIN diabetcare.dim_ubicacion u ON dc.id_ubicacion = u.id_ubicacion
            WHERE 1=1{cf}
            GROUP BY u.ubicacion
            ORDER BY total DESC
            LIMIT 15
        """).result_rows
        chart_tipo = ch.query(f"""
            SELECT t.tipo, COUNT(*) AS total
            FROM diabetcare.diabetes_clinical dc
            JOIN diabetcare.dim_tipo_diabetes t ON dc.id_tipo_diabetes = t.id_tipo
            WHERE 1=1{cf}
            GROUP BY t.tipo, t.id_tipo
            ORDER BY t.id_tipo
        """).result_rows

        chart_data = {
            "edad": {"labels": [r[0] for r in chart_edad], "values": [r[1] for r in chart_edad]},
            "ubicacion": {
                "labels": [r[0] for r in chart_ubicacion],
                "values": [r[1] for r in chart_ubicacion],
            },
            "tipo_diabetes": {
                "labels": [r[0] for r in chart_tipo],
                "values": [r[1] for r in chart_tipo],
            },
        }

        metrics = {
            "total": total,
            "con_diabetes": con_diabetes,
            "pct_diabetes": round(con_diabetes / total * 100, 1) if total else 0,
            "con_hipertension": con_hipertension,
            "pct_hipertension": round(con_hipertension / total * 100, 1) if total else 0,
            "con_heart": con_heart,
            "pct_heart": round(con_heart / total * 100, 1) if total else 0,
            "clinica_top": clinica_top[0][0] if clinica_top else "N/D",
            "medico_top": medico_top[0][0] if medico_top else "N/D",
        }
        # Fase 3: procedencia de los datos. La tabla mezcla el dataset de
        # referencia (procedencia.condicion_referencia) con registros
        # generados para pruebas de volumen y altas desde la app; los % globales
        # no son una prevalencia clínica y se aclara en pantalla.
        try:
            import procedencia

            est_ref = procedencia.estado(ch)
            cref = procedencia.condicion_referencia(est_ref, "dc")
            ref, ref_diab = ch.query(
                f"SELECT countIf({cref}), "
                f"countIf({cref} AND dc.diabetes = 1) "
                f"FROM diabetcare.diabetes_clinical dc WHERE 1=1{cf}"
            ).result_rows[0]
            metrics["n_referencia"] = int(ref)
            metrics["n_adicionales"] = int(total) - int(ref)
            metrics["pct_diabetes_ref"] = round(ref_diab / ref * 100, 1) if ref else None
            metrics["etiqueta_ref"] = procedencia.etiqueta(est_ref)
            metrics["detalle_ref"] = est_ref["detalle"]
            metrics["ref_verificada"] = est_ref["verificada"]
        except Exception as e:
            app.logger.warning(f"Procedencia de datos no disponible: {e}")
    except Exception as e:
        app.logger.error(f"Error cargando métricas: {e}")
        # Fase 3: antes se mostraban ceros ("0 pacientes"), como si no hubiera
        # datos; ahora la plantilla avisa de que el servicio no respondió.
        analitica_no_disponible = True
    else:
        analitica_no_disponible = False

    return render_template("index.html", metrics=metrics, chart_data=chart_data,
                           analitica_no_disponible=analitica_no_disponible,
                           proximas_citas=_proximas_citas_inicio())


def _proximas_citas_inicio(limite: int = 6) -> list[dict]:
    """Próximas citas pendientes del ámbito del usuario para el inicio:
    médico → su agenda; admin de clínica → su clínica. Otros roles: ninguna."""
    alcance, params = [], []
    if roles_acceso.puede_actuar_como_medico(current_user):
        alcance.append("ci.id_medico = %s")
        params.append(current_user.id_medico)
    if roles_acceso.es_admin_clinica(current_user):
        alcance.append("ci.id_clinica = %s")
        params.append(current_user.id_clinica)
    if not alcance:
        return []
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT ci.fecha_hora, p.id_paciente, p.nombres, p.apellidos,
                           COALESCE(g.codigo, ''), ci.motivo, e.nombre
                    FROM citas ci
                    JOIN pacientes p ON p.id_paciente = ci.id_paciente
                    LEFT JOIN cat_genero g ON g.id_genero = p.id_genero
                    JOIN cat_estado_cita e ON e.id_estado_cita = ci.id_estado_cita
                    WHERE ({" OR ".join(alcance)}) AND e.codigo IN ('PROG', 'CONF')
                      AND ci.fecha_hora >= NOW()
                    ORDER BY ci.fecha_hora
                    LIMIT %s
                    """,
                    params + [limite],
                )
                filas = cur.fetchall()
    except Exception as e:  # el inicio no debe caer por la agenda
        app.logger.warning("Próximas citas no disponibles: %s", type(e).__name__)
        return []
    out = []
    for fecha, pid, nom, ape, gen, motivo, estado in filas:
        n, a = nombre_paciente_display(pid, nom, ape, gen)
        out.append({"fecha": fecha, "paciente": f"{n} {a}".strip(), "motivo": motivo,
                    "estado": estado})
    return out


@app.route("/registros")
@login_required
@role_required("admin", "medico", "analista")
def registros():
    """GET /registros — Clinical records table with filters and pagination (ClickHouse)."""
    try:
        filters = {
            k: request.args.get(k)
            for k in ["gender", "diabetes", "hypertension", "smoking_history"]
        }
        try:
            page = max(1, int(request.args.get("page", 1)))
        except (ValueError, TypeError):
            page = 1

        ch = get_ch_client()
        cf = clinic_filter_clause(current_user.roles, current_user.id_clinica)
        records, pagination = _query_pacientes(ch, filters, page, cf)
        dropdown_options = _get_dropdown_options(ch)

        return render_template(
            "registros.html",
            records=records,
            pagination=pagination,
            dropdown_options=dropdown_options,
            active_filters=filters,
            reload_state=reload_state,
        )

    except Exception as e:
        app.logger.error(f"Error recuperando registros clínicos: {e}")
        return render_template(
            "registros.html",
            error=f"Los registros no pudieron recuperarse: {str(e)}",
            records=[],
            pagination=None,
            dropdown_options={},
            active_filters={},
            reload_state=reload_state,
        )


@app.route("/reload", methods=["POST"])
@login_required
@role_required("admin")
def reload():
    """POST /reload — conservada por compatibilidad (Fase 2, decisión H/opción A).

    Antes lanzaba reload_dataset(), que vaciaba con TRUNCATE la tabla
    PostgreSQL obsoleta diabetes_clinical y leía un CSV que ya no existe. La
    carga del dataset la gestiona ahora el ETL (P5_pipeline_etl / DAGs de
    Airflow); esta ruta NO reconstruye tablas ni dispara ningún DAG.
    """
    return jsonify({
        "status": "gestionado_por_etl",
        "mensaje": (
            "La recarga del dataset se gestiona con el pipeline ETL "
            "(P5_pipeline_etl / Airflow). Esta acción ya no modifica datos."
        ),
    }), 200


@app.route("/reload/status")
@login_required
@role_required("admin", "medico", "analista")
def reload_status_endpoint():
    """GET /reload/status — Return current reload state as JSON."""
    return jsonify(reload_state)

# ─────────────────────────────────────────
# CRUD - DIMENSIONES
# ─────────────────────────────────────────

@app.route('/dimensiones')
@login_required
@role_required("admin", "analista")
def dimensiones():
    """Catálogo de dimensiones analíticas (ClickHouse) con su significado y
    su uso. Los valores se muestran tal como están guardados."""
    import dimensiones_info

    try:
        dims = dimensiones_info.cargar(get_ch_client())
        error_ch = None
    except Exception as e:  # ClickHouse no disponible
        app.logger.warning(f"dimensiones: ClickHouse no disponible: {e}")
        dims, error_ch = [], True
    return render_template("dimensiones.html", dims=dims, grupos=dimensiones_info.GRUPOS,
                           error_ch=error_ch, can_admin=current_user.is_admin)


def _safe_next_redirect(default_endpoint="dimensiones"):
    """Redirect a next=/ruta interna o al endpoint por defecto."""
    nxt = request.form.get("next") or request.args.get("next")
    destino = destino_interno_seguro(nxt)
    return redirect(destino or url_for(default_endpoint))


def _crear_valor_dimension(tipo, campo):
    """Agrega un valor a una dimensión (raza, ubicación o año).

    Permisos: administrador global, o un médico con espacio clínico activo
    (lo necesita al registrar pacientes). Si la petición viene del formulario
    de pacientes (JSON) responde con el id para seleccionarlo sin recargar,
    así no se pierde lo escrito. Duplicados (sin distinguir mayúsculas ni
    tildes) devuelven el valor existente; nada histórico se modifica.
    """
    import pacientes_form as pf

    quiere_json = request.accept_mimetypes.best == "application/json" or request.is_json
    permitido = current_user.is_admin or roles_acceso.puede_actuar_como_medico(current_user)

    def responder(ok, mensaje, estado=200, **extra):
        if quiere_json:
            return jsonify({"ok": ok, "mensaje": mensaje, **extra}), estado
        flash(mensaje, "success" if ok else "error")
        return _safe_next_redirect()

    if not permitido:
        return responder(False, "No tienes permiso para agregar valores a esta lista.", 403)
    bruto = (request.get_json(silent=True) or {}).get("valor") if request.is_json else request.form.get(campo)
    try:
        with get_db_connection() as conn_ids:
            nuevo_id, valor, creado = pf.crear_o_obtener(conn_ids, get_ch_client(), tipo, bruto)
    except pf.ValorInvalido as e:
        return responder(False, str(e), 400)
    except Exception as e:  # ClickHouse o PostgreSQL no disponibles
        app.logger.error(f"Alta de valor en dimensión {tipo}: {e}")
        return responder(False, "No se pudo guardar ahora. Inténtalo de nuevo; tu formulario no se perdió.", 503)
    nombre = pf.TIPOS[tipo][3]
    if creado:
        with get_db_connection() as conn:
            _registrar_auditoria(conn, current_user.id_usuario, "CREAR", pf.TIPOS[tipo][0].split(".")[-1],
                                 nuevo_id, f"Nuevo valor de {nombre}: {valor}",
                                 datos_nuevos={"id": nuevo_id, "valor": valor})
        mensaje = f"Se agregó «{valor}» a {nombre}."
    else:
        mensaje = f"«{valor}» ya existía en {nombre}: se usará el existente."
    etiqueta = dict(pf.ETIQUETAS.get(tipo, {})).get(valor, valor)
    return responder(True, mensaje, id=nuevo_id, valor=valor, etiqueta=str(etiqueta), creado=creado)


@app.route("/dimensiones/ubicacion/crear", methods=["POST"])
@login_required
@role_required("admin", "medico")
def dimensiones_ubicacion_crear():
    return _crear_valor_dimension("ubicacion", "ubicacion")


@app.route("/dimensiones/raza/crear", methods=["POST"])
@login_required
@role_required("admin", "medico")
def dimensiones_raza_crear():
    return _crear_valor_dimension("raza", "raza")


@app.route("/dimensiones/anio/crear", methods=["POST"])
@login_required
@role_required("admin", "medico")
def dimensiones_anio_crear():
    return _crear_valor_dimension("anio", "anio")

# ─────────────────────────────────────────
# CRUD - FACT PACIENTES
# ─────────────────────────────────────────

@app.route('/fact')
@login_required
@role_required("admin", "medico")
def fact_pacientes():
    ch = get_ch_client()
    try:
        page = max(1, int(request.args.get('page', 1)))
    except:
        page = 1
    offset = (page - 1) * 100

    total = ch.query("SELECT COUNT(*) FROM diabetcare.diabetes_clinical").result_rows[0][0]
    rows = ch.query(f"""
        SELECT f.id_paciente, g.genero, u.ubicacion, fm.historial,
               r.descripcion, f.age, f.bmi, f.hba1c_level,
               f.blood_glucose_level, f.hypertension, f.heart_disease, f.diabetes
        FROM diabetcare.diabetes_clinical f
        JOIN diabetcare.dim_genero g ON f.id_genero = g.id_genero
        JOIN diabetcare.dim_ubicacion u ON f.id_ubicacion = u.id_ubicacion
        JOIN diabetcare.dim_fumado fm ON f.id_fumado = fm.id_fumado
        JOIN diabetcare.dim_rango_edad r ON f.id_rango_edad = r.id_rango
        ORDER BY f.id_paciente
        LIMIT 100 OFFSET {offset}
    """).result_rows

    total_pages = max(1, -(-total // 100))
    import pacientes_form as pf

    generos = pf.opciones(ch.query("SELECT id_genero, genero FROM diabetcare.dim_genero ORDER BY id_genero").result_rows, "genero")
    ubicaciones = pf.opciones(ch.query("SELECT id_ubicacion, ubicacion FROM diabetcare.dim_ubicacion ORDER BY ubicacion").result_rows, "ubicacion")
    fumados = pf.opciones(ch.query("SELECT id_fumado, historial FROM diabetcare.dim_fumado ORDER BY id_fumado").result_rows, "fumado")
    rangos = ch.query("SELECT id_rango, descripcion, edad_min, edad_max FROM diabetcare.dim_rango_edad ORDER BY edad_min").result_rows

    return render_template('fact.html',
                           rows=rows,
                           page=page,
                           total=total,
                           total_pages=total_pages,
                           generos=generos,
                           ubicaciones=ubicaciones,
                           fumados=fumados,
                           rangos=rangos)

@app.route('/fact/crear', methods=['POST'])
@login_required
@clinico_required
def fact_crear():
    ch = get_ch_client()
    f = request.form
    avisos: list[str] = []
    try:
        id_genero = val.id_dimension(f, "id_genero", "Género")
        id_ubicacion = val.id_dimension(f, "id_ubicacion", "Ubicación", maximo=65535)
        id_fumado = val.id_dimension(f, "id_fumado", "Historial de fumado")
        age = val.edad_entera(f, "age", avisos)
        id_rango_edad = _rango_validado(ch, age, f.get("id_rango_edad"))
        bmi = val.medida(f, "bmi", avisos)
        hba1c = val.medida(f, "hba1c_level", avisos)
        glucosa = int(round(val.medida(f, "blood_glucose_level", avisos)))
        hypertension = val.binario(f, "hypertension", "Hipertensión")
        heart_disease = val.binario(f, "heart_disease", "Cardiopatía")
        diabetes = val.binario(f, "diabetes", "Diabetes")
        year = val.anio(f)
        id_raza = val.id_dimension(f, "id_raza", "Raza", defecto=5)
        id_clinica, id_medico = val.ambito_alta(
            current_user,
            val.id_dimension(f, "id_clinica", "Clínica", defecto=1),
            val.id_dimension(f, "id_medico", "Médico", defecto=1),
        )
        import pacientes_form as pf
        with get_db_connection() as conn_dim:
            id_anio, _, _ = pf.crear_o_obtener(conn_dim, ch, "anio", year)
    except (val.ErrorValidacion, ValueError) as e:
        flash(str(e), "error")
        return redirect('/fact')

    id_nivel_glucosa = 1 if glucosa < 100 else 2 if glucosa < 126 else 3 if glucosa < 200 else 4
    id_nivel_bmi = 1 if bmi < 18.5 else 2 if bmi < 25 else 3 if bmi < 30 else 4
    id_nivel_hba1c = 1 if hba1c < 5.7 else 2 if hba1c < 6.5 else 3
    id_tipo = 1 if diabetes == 0 and hba1c < 5.7 and glucosa < 100 else 2 if diabetes == 0 else 3
    for aviso in avisos:
        flash(aviso, "warning")

    with get_db_connection() as conn_ids, reservar_ids(
        conn_ids, ch, "diabetcare.diabetes_clinical", "id_paciente"
    ) as ids:
        nuevo_id = ids[0]
        ch.insert("diabetcare.diabetes_clinical", [[
            nuevo_id, id_genero, id_ubicacion, id_fumado, id_rango_edad,
            id_raza, id_anio, id_nivel_glucosa, id_nivel_bmi, id_nivel_hba1c,
            id_clinica, id_medico, id_tipo,
            age, bmi, hba1c, glucosa, hypertension, heart_disease, diabetes, year
        ]], column_names=[
            "id_paciente", "id_genero", "id_ubicacion", "id_fumado", "id_rango_edad",
            "id_raza", "id_anio", "id_nivel_glucosa", "id_nivel_bmi", "id_nivel_hba1c",
            "id_clinica", "id_medico", "id_tipo_diabetes",
            "age", "bmi", "hba1c_level", "blood_glucose_level",
            "hypertension", "heart_disease", "diabetes", "year"
        ])
    return redirect('/fact')

def _rango_validado(ch, edad, id_rango_form):
    """Rango de edad calculado con la regla del ETL; rechaza uno incompatible."""
    import pacientes_form as pf

    rangos = ch.query("SELECT id_rango, descripcion, edad_min, edad_max "
                      "FROM diabetcare.dim_rango_edad").result_rows
    try:
        return pf.validar_rango(float(edad), id_rango_form, rangos)
    except pf.EdadRangoIncompatible as e:
        raise val.ErrorValidacion(str(e)) from None


def _id_anio_de(ch, year: int) -> int:
    """id_anio de dim_anio para `year`. Antes, si el año no existía se usaba
    id_anio = 1 en silencio (registro incoherente); ahora se rechaza."""
    filas = ch.query(
        "SELECT id_anio FROM diabetcare.dim_anio WHERE anio = {y:Int32} LIMIT 1",
        parameters={"y": int(year)},
    ).result_rows
    if not filas:
        raise val.ErrorValidacion(
            f"El año {year} no existe en la dimensión de años; agrégalo primero en Dimensiones.")
    return int(filas[0][0])


@app.route('/fact/eliminar/<int:id_paciente>', methods=['POST'])
@login_required
@role_required("admin")
def fact_eliminar(id_paciente):
    """Borra una fila analítica SIN expediente. Si la fila está enlazada a un
    paciente de PostgreSQL, se bloquea: antes se borraba igualmente y el
    expediente quedaba apuntando a una fila inexistente."""
    ch = get_ch_client()
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT count(*) FROM pacientes WHERE id_registro_tamizaje = %s",
                (int(id_paciente),),
            )
            enlazados = cur.fetchone()[0]
    if enlazados:
        flash("Este registro está enlazado a un expediente de paciente: usa la baja "
              "desde Pacientes para mantener ambos sistemas sincronizados.", "error")
        return redirect('/fact')
    ch.command(
        f"ALTER TABLE diabetcare.diabetes_clinical DELETE WHERE id_paciente = {int(id_paciente)}",
        settings={"mutations_sync": 2},
    )
    flash("Registro analítico eliminado.", "success")
    return redirect('/fact')

@app.route('/pacientes')
@login_required
@role_required("admin", "medico", "admin_clinica")
def pacientes():
    ch = get_ch_client()
    _ensure_ch_nombre_paciente(ch)
    try:
        page = max(1, int(request.args.get('page', 1)))
    except:
        page = 1
    offset = (page - 1) * 100

    cf = clinic_filter_clause(current_user.roles, current_user.id_clinica, "dc")
    # Búsqueda operativa: nombre, ID analítico o código PAC-NNNNNN (dentro del ámbito).
    q = (request.args.get("q") or "").strip()[:80]
    qparams: dict = {}
    if q:
        m_cod = re.fullmatch(r"(?i)PAC-?0*(\d+)", q)
        if q.isdigit() or m_cod:
            cf += " AND dc.id_paciente = {qid:UInt64}"
            qparams["qid"] = int(m_cod.group(1) if m_cod else q)
        else:
            cf += " AND positionCaseInsensitiveUTF8(dc.nombre, {q:String}) > 0"
            qparams["q"] = q
    total = ch.query(
        f"SELECT COUNT(*) FROM diabetcare.diabetes_clinical dc WHERE 1=1{cf}", parameters=qparams
    ).result_rows[0][0]
    rows = ch.query(f"""
        SELECT dc.id_paciente, dc.nombre, g.genero, u.ubicacion, f.historial,
               r.descripcion, dc.age, dc.bmi, dc.hba1c_level,
               dc.blood_glucose_level, dc.hypertension, dc.heart_disease, dc.diabetes,
               c.nombre, m.nombre
        FROM diabetcare.diabetes_clinical dc
        JOIN diabetcare.dim_genero g ON dc.id_genero = g.id_genero
        JOIN diabetcare.dim_ubicacion u ON dc.id_ubicacion = u.id_ubicacion
        JOIN diabetcare.dim_fumado f ON dc.id_fumado = f.id_fumado
        JOIN diabetcare.dim_rango_edad r ON dc.id_rango_edad = r.id_rango
        JOIN diabetcare.dim_clinica c ON dc.id_clinica = c.id_clinica
        JOIN diabetcare.dim_medico m ON dc.id_medico = m.id_medico
        WHERE 1=1{cf}
        ORDER BY dc.id_paciente DESC
        LIMIT 100 OFFSET {offset}
    """, parameters=qparams).result_rows

    import pacientes_form as pf

    generos = pf.opciones(ch.query("SELECT id_genero, genero FROM diabetcare.dim_genero ORDER BY id_genero").result_rows, "genero")
    ubicaciones = pf.opciones(ch.query("SELECT id_ubicacion, ubicacion FROM diabetcare.dim_ubicacion ORDER BY ubicacion").result_rows, "ubicacion")
    fumados = pf.opciones(ch.query("SELECT id_fumado, historial FROM diabetcare.dim_fumado ORDER BY id_fumado").result_rows, "fumado")
    rangos = ch.query("SELECT id_rango, descripcion, edad_min, edad_max FROM diabetcare.dim_rango_edad ORDER BY edad_min").result_rows
    razas = pf.opciones(ch.query("SELECT id_raza, raza FROM diabetcare.dim_raza ORDER BY id_raza").result_rows, "raza")
    anios = ch.query("SELECT anio FROM diabetcare.dim_anio ORDER BY anio").result_rows

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            clinicas = _clinicas_list(cur)
            medicos = _medicos_list_full(cur)
            pg_map = _pacientes_pg_map(cur)

    if not current_user.is_admin:
        clinicas = [c for c in clinicas if c[0] == current_user.id_clinica]
        medicos = [m for m in medicos if m[3] == current_user.id_clinica]

    total_pages = max(1, -(-total // 100))

    return render_template('pacientes.html',
                           rows=rows,
                           page=page,
                           total=total,
                           total_pages=total_pages,
                           generos=generos,
                           ubicaciones=ubicaciones,
                           fumados=fumados,
                           rangos=rangos,
                           razas=razas,
                           clinicas=clinicas,
                           medicos=medicos,
                           anios=anios,
                           anio_actual=datetime.now().year,
                           anio_maximo=datetime.now().year + 1,
                           pg_map=pg_map,
                           q=q,
                           can_admin=current_user.is_admin,
                           # Fase 3 · roles: dar de alta un paciente (con mediciones
                           # clínicas) es del médico; editar datos administrativos o
                           # dar de baja, del médico en su espacio o del admin global.
                           can_alta=roles_acceso.puede_actuar_como_medico(current_user),
                           can_gestion=(current_user.is_admin
                                        or roles_acceso.puede_actuar_como_medico(current_user)))

@app.route('/pacientes/crear', methods=['POST'])
@login_required
@clinico_required
def pacientes_crear():
    ch = get_ch_client()
    _ensure_ch_nombre_paciente(ch)

    nombres = (request.form.get("nombres") or "").strip()
    apellidos = (request.form.get("apellidos") or "").strip()
    email = (request.form.get("email") or "").strip().lower()
    if not nombres or not apellidos:
        flash("Indica nombre y apellidos del paciente.", "error")
        return redirect("/pacientes")
    if email and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        flash("El correo electrónico no es válido.", "error")
        return redirect("/pacientes")

    nombre_completo = f"{nombres} {apellidos}".strip()[:200]

    f = request.form
    avisos: list[str] = []
    try:
        # Sin valores por defecto: cada dato demográfico y clínico debe venir
        # del formulario (antes faltaba uno y se guardaba 45 años, IMC 27,5…).
        id_genero = val.id_dimension(f, "id_genero", "Sexo")
        id_ubicacion = val.id_dimension(f, "id_ubicacion", "Ubicación", maximo=65535)
        id_fumado = val.id_dimension(f, "id_fumado", "Tabaquismo")
        id_raza = val.id_dimension(f, "id_raza", "Origen étnico")
        id_clinica, id_medico = val.ambito_alta(
            current_user,
            val.id_dimension(f, "id_clinica", "Clínica", defecto=1),
            val.id_dimension(f, "id_medico", "Médico",
                             defecto=getattr(current_user, "id_medico", None) or 1),
        )
        age = val.edad_entera(f, "age", avisos)
        bmi = val.medida(f, "bmi", avisos)
        hba1c = val.medida(f, "hba1c_level", avisos)
        glucosa = int(round(val.medida(f, "blood_glucose_level", avisos)))
        hypertension = val.binario(f, "hypertension", "Hipertensión")
        heart_disease = val.binario(f, "heart_disease", "Cardiopatía")
        diabetes = val.binario(f, "diabetes", "Diabetes")
        year = val.anio(f)
        id_rango_edad = _rango_validado(ch, age, f.get("id_rango_edad"))
        if (f.get("confirmo_mediciones") or "") != "1":
            raise val.ErrorValidacion(
                "Confirma que las mediciones clínicas son del paciente antes de guardar.")
        # El año del registro y su dimensión salen del MISMO valor: si el año
        # aún no está en dim_anio se agrega (con cerrojo), nunca se usa otro.
        import pacientes_form as pf
        with get_db_connection() as conn_dim:
            id_anio, _, anio_creado = pf.crear_o_obtener(conn_dim, ch, "anio", year)
        if anio_creado:
            avisos.append(f"El año {year} se agregó a la lista de años de registro.")
    except (val.ErrorValidacion, ValueError) as e:
        flash(str(e), "error")
        return redirect("/pacientes")
    for aviso in avisos:
        flash(aviso, "warning")

    try:
        id_nivel_glucosa = (
            1 if glucosa < 100 else 2 if glucosa < 126 else 3 if glucosa < 200 else 4
        )
        id_nivel_bmi = 1 if bmi < 18.5 else 2 if bmi < 25 else 3 if bmi < 30 else 4
        id_nivel_hba1c = 1 if hba1c < 5.7 else 2 if hba1c < 6.5 else 3
        id_tipo = (
            1 if diabetes == 0 and hba1c < 5.7 and glucosa < 100
            else 2 if diabetes == 0
            else 3
        )

        # ID atómico: cerrojo común con el resto de escritores (ids_atomicos.py)
        with get_db_connection() as conn_ids, reservar_ids(
            conn_ids, ch, "diabetcare.diabetes_clinical", "id_paciente"
        ) as ids:
            nuevo_id = ids[0]
            ch.insert(
                "diabetcare.diabetes_clinical",
                [[
                    nuevo_id, id_genero, id_ubicacion, id_fumado, id_rango_edad,
                    id_raza, id_anio, id_nivel_glucosa, id_nivel_bmi, id_nivel_hba1c,
                    id_clinica, id_medico, id_tipo,
                    age, bmi, hba1c, glucosa, hypertension, heart_disease, diabetes, year,
                    nombre_completo,
                ]],
                column_names=[
                    "id_paciente", "id_genero", "id_ubicacion", "id_fumado", "id_rango_edad",
                    "id_raza", "id_anio", "id_nivel_glucosa", "id_nivel_bmi", "id_nivel_hba1c",
                    "id_clinica", "id_medico", "id_tipo_diabetes",
                    "age", "bmi", "hba1c_level", "blood_glucose_level",
                    "hypertension", "heart_disease", "diabetes", "year", "nombre",
                ],
            )

        # Expediente operativo (PostgreSQL). Opcional si no hay esquema hospitalario.
        codigo = f"PAC-{nuevo_id:06d}"
        id_pg = None
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                if _pg_table_exists(cur, "pacientes"):
                    cur.execute(
                        """
                        INSERT INTO pacientes
                          (codigo_paciente, nombres, apellidos, email, id_clinica,
                           origen_tamizaje, id_registro_tamizaje, activo)
                        VALUES (%s, %s, %s, %s, %s, TRUE, %s, TRUE)
                        ON CONFLICT (codigo_paciente) DO UPDATE SET
                          nombres = EXCLUDED.nombres,
                          apellidos = EXCLUDED.apellidos,
                          email = COALESCE(EXCLUDED.email, pacientes.email),
                          id_clinica = EXCLUDED.id_clinica,
                          id_registro_tamizaje = EXCLUDED.id_registro_tamizaje,
                          activo = TRUE
                        RETURNING id_paciente
                        """,
                        (
                            codigo,
                            nombres[:120],
                            apellidos[:120],
                            email[:120] if email else None,
                            id_clinica,
                            nuevo_id,
                        ),
                    )
                    id_pg = cur.fetchone()[0]
            conn.commit()

        msg = f"Paciente {nombre_completo} agregado. Código {codigo}"
        if id_pg:
            msg += f" (expediente #{id_pg})"
        msg += (
            ". Aún no puede iniciar sesión: debe crear su acceso en Portal paciente."
        )
        if email:
            ok, detalle = _enviar_invitacion_portal_paciente(
                email, codigo, nombre_completo
            )
            if ok:
                if detalle == "outbox":
                    msg += (
                        f" Invitación preparada para {email} "
                        "(demo: carpeta outbox_portal/; configura SMTP_* para correo real)."
                    )
                else:
                    msg += f" Invitación enviada a {email}."
            else:
                msg += (
                    f" No se pudo enviar el correo a {email} ({detalle}). "
                    f"Entrégale el código {codigo} y el enlace {_portal_registro_url(codigo)}."
                )
        else:
            msg += (
                " Sin correo: entrégale el código en recepción para que se registre "
                f"en {_portal_registro_url()}."
            )
        flash(msg, "success")
    except Exception as e:
        app.logger.error(f"Error creando paciente: {e}")
        flash("No se pudo agregar el paciente. El detalle quedó en el registro de la aplicación.", "error")
    return redirect("/pacientes")

@app.route('/pacientes/masivo', methods=['POST'])
@login_required
@role_required("admin")
def pacientes_masivo():
    """Lanza el generador de registros SINTÉTICOS en segundo plano.

    Fase 2: cantidad validada (1..LIMITE), registro en auditoría y argumentos
    explícitos. El generador asigna IDs con el cerrojo común (ids_atomicos)
    y no modifica filas existentes.
    """
    import subprocess
    import sys
    LIMITE = 1_000_000
    try:
        cantidad = int((request.form.get("cantidad") or "").strip())
    except ValueError:
        cantidad = 0
    if not 1 <= cantidad <= LIMITE:
        flash(f"La cantidad debe estar entre 1 y {LIMITE:,}.", "error")
        return redirect(url_for("pacientes"))
    base_dir = os.path.dirname(os.path.abspath(__file__))
    script = os.path.join(base_dir, 'P5_pipeline_etl', 'generar_registros.py')
    subprocess.Popen([sys.executable, script, str(cantidad)], cwd=base_dir)
    try:
        with get_db_connection() as conn:
            _registrar_auditoria(
                conn, current_user.id_usuario, "GENERAR_SINTETICOS", "diabetes_clinical",
                None, f"Generación en segundo plano de {cantidad} registros sintéticos",
            )
    except Exception as e:
        app.logger.warning(f"No se pudo auditar la generación de sintéticos: {e}")
    flash(f"Generando {cantidad:,} registros sintéticos en segundo plano.", "success")
    return redirect(url_for("pacientes"))

def _expediente_por_id_ch(cur, id_ch: int):
    """Expediente PostgreSQL enlazado a la fila `id_ch` de ClickHouse.

    Los IDs de ClickHouse (diabetes_clinical.id_paciente) y los de
    PostgreSQL (pacientes.id_paciente) son espacios DISTINTOS que se solapan
    numéricamente. Antes se buscaba `id_registro_tamizaje = X OR
    id_paciente = X`, de modo que una fila de ClickHouse sin expediente podía
    resolverse al paciente PostgreSQL con ese mismo número (otra persona).
    Ahora solo se acepta el enlace explícito. Devuelve
    (id_paciente_pg, id_clinica) o None.
    """
    cur.execute(
        "SELECT id_paciente, id_clinica FROM pacientes "
        "WHERE id_registro_tamizaje = %s ORDER BY id_paciente",
        (int(id_ch),),
    )
    filas = cur.fetchall()
    if len(filas) > 1:
        app.logger.error(f"id_registro_tamizaje {id_ch} enlazado a {len(filas)} expedientes")
        return None
    return filas[0] if filas else None


@app.route('/pacientes/eliminar/<int:id_paciente>', methods=['POST'])
@login_required
@role_required("admin", "medico")
def pacientes_eliminar(id_paciente):
    """id_paciente = ID analítico (ClickHouse). Sincroniza baja en PG y CH."""
    ch = get_ch_client()
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            row = _expediente_por_id_ch(cur, id_paciente)
            if not row:
                flash("Este registro no tiene un expediente operativo enlazado "
                      "(o el enlace es ambiguo); no se modificó nada.", "error")
                return redirect("/pacientes")
            id_pg, id_cli, id_ch = row[0], row[1], id_paciente
            # Fuera del personal global, solo pacientes del espacio activo
            # (antes un médico SIN espacio podía eliminar pacientes de cualquier clínica).
            if not current_user.is_admin and (
                not current_user.id_clinica or id_cli != current_user.id_clinica
            ):
                flash("No puedes eliminar pacientes de otra clínica.", "error")
                return redirect("/pacientes")
            cur.execute(
                "UPDATE pacientes SET activo = FALSE WHERE id_paciente = %s",
                (id_pg,),
            )
        conn.commit()
    try:
        ch.command(
            f"ALTER TABLE diabetcare.diabetes_clinical DELETE WHERE id_paciente = {int(id_ch)}"
        )
    except Exception as e:
        app.logger.warning(f"Eliminar paciente CH {id_ch}: {e}")
        flash("El expediente se dio de baja, pero no se pudo quitar el registro "
              "analítico (ClickHouse). Queda pendiente de sincronizar.", "warning")
        return redirect("/pacientes")
    flash("Paciente dado de baja correctamente.", "success")
    return redirect("/pacientes")


@app.route("/pacientes/<int:ch_id>/editar", methods=["POST"])
@login_required
@role_required("admin", "medico")
def pacientes_editar(ch_id):
    nombres = (request.form.get("nombres") or "").strip()
    apellidos = (request.form.get("apellidos") or "").strip()
    email = (request.form.get("email") or "").strip().lower() or None
    if not nombres or not apellidos:
        flash("Nombre y apellidos son obligatorios.", "error")
        return redirect("/pacientes")
    try:
        id_clinica = int(request.form.get("id_clinica") or 0)
    except (TypeError, ValueError):
        id_clinica = 0
    if not current_user.is_admin:
        id_clinica = current_user.id_clinica  # solo el admin global reasigna clínica
    nombre_completo = f"{nombres} {apellidos}".strip()[:200]
    ch = get_ch_client()
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            row = _expediente_por_id_ch(cur, ch_id)
            if not row:
                flash("Este registro no tiene un expediente operativo enlazado "
                      "(o el enlace es ambiguo); no se modificó nada.", "error")
                return redirect("/pacientes")
            id_pg, id_cli = row[0], row[1]
            # Fuera del personal global, solo pacientes del espacio activo
            # (antes un médico SIN espacio podía editar pacientes de cualquier clínica).
            if not current_user.is_admin and (
                not current_user.id_clinica or id_cli != current_user.id_clinica
            ):
                flash("No puedes editar pacientes de otra clínica.", "error")
                return redirect("/pacientes")
            if id_clinica and id_clinica != id_cli:
                # Reasignar (solo admin global): nunca desde ni hacia un
                # consultorio independiente o una clínica por clasificar.
                cat = espacios.clasificar(cur)
                if cat.get(id_cli, "institucion") != "institucion" or not _es_institucion_elegible(cur, id_clinica):
                    flash("Ese paciente pertenece al consultorio de un médico o el destino no es una "
                          "institución activa: no se reasigna desde aquí. No se modificó nada.", "error")
                    return redirect("/pacientes")
            cur.execute(
                """
                UPDATE pacientes
                SET nombres = %s, apellidos = %s, email = %s,
                    id_clinica = COALESCE(NULLIF(%s, 0), id_clinica), activo = TRUE
                WHERE id_paciente = %s
                """,
                (nombres[:120], apellidos[:120], email, id_clinica, id_pg),
            )
        conn.commit()
    try:
        ch.command(
            f"ALTER TABLE diabetcare.diabetes_clinical "
            f"UPDATE nombre = '{esc_ch(nombre_completo)}' "
            f"WHERE id_paciente = {int(ch_id)}"
        )
        if id_clinica:
            ch.command(
                f"ALTER TABLE diabetcare.diabetes_clinical "
                f"UPDATE id_clinica = {int(id_clinica)} WHERE id_paciente = {int(ch_id)}"
            )
    except Exception as e:
        app.logger.warning(f"Sync CH paciente {ch_id}: {e}")
    msg_edad = _corregir_edad_paciente(ch, ch_id, request.form.get("age"))
    if msg_edad and msg_edad.startswith("!"):
        flash("Datos de contacto actualizados, pero la edad no se cambió: " + msg_edad[1:], "error")
        return redirect("/pacientes")
    flash("Paciente actualizado." + (f" {msg_edad}" if msg_edad else ""), "success")
    return redirect("/pacientes")


def _corregir_edad_paciente(ch, ch_id, edad_txt):
    """Corrige la edad del registro analítico y recalcula su rango con la
    regla del ETL. Solo un médico en su espacio (dato clínico); queda en la
    auditoría con el valor anterior. Devuelve un mensaje, "!error" o None."""
    if edad_txt in (None, ""):
        return None
    if not roles_acceso.puede_actuar_como_medico(current_user):
        return "!solo el médico tratante puede corregir la edad."
    avisos = []
    try:
        edad = val.edad_entera({"age": edad_txt}, "age", avisos)
        fila = ch.query(f"SELECT age, id_rango_edad FROM diabetcare.diabetes_clinical "
                        f"WHERE id_paciente = {int(ch_id)}").result_rows
        if not fila:
            return "!el registro analítico no existe."
        edad_ant, rango_ant = float(fila[0][0]), int(fila[0][1])
        if abs(edad_ant - edad) < 1e-9:
            return None
        rango = _rango_validado(ch, edad, None)
    except val.ErrorValidacion as e:
        return "!" + str(e)
    ch.command(
        f"ALTER TABLE diabetcare.diabetes_clinical UPDATE age = {float(edad)}, "
        f"id_rango_edad = {int(rango)} WHERE id_paciente = {int(ch_id)}",
        settings={"mutations_sync": 2},
    )
    with get_db_connection() as conn:
        _registrar_auditoria(conn, current_user.id_usuario, "EDITAR", "diabetes_clinical", ch_id,
                             "Corrección de edad (rango recalculado)",
                             datos_anteriores={"age": edad_ant, "id_rango_edad": rango_ant},
                             datos_nuevos={"age": edad, "id_rango_edad": rango})
    return f"Edad corregida de {edad_ant:g} a {edad:g} años." + (" " + " ".join(avisos) if avisos else "")

@app.route('/pacientes/eliminar-masivo', methods=['POST'])
@login_required
@role_required("admin")
def pacientes_eliminar_masivo():
    """Borrado masivo protegido (ver borrado_masivo.py).

    1.er POST (sin `confirmacion`): vista previa con el plan, no borra nada.
    2.º POST (con `confirmacion` = "ELIMINAR <n>" y la `firma` del plan):
    recalcula el plan y, si no cambió, elimina solo registros generados
    posteriores al dataset original y no enlazados a expedientes.
    """
    import borrado_masivo as bm

    cantidad = request.form.get("cantidad", "")
    confirmando = "confirmacion" in request.form
    try:
        ch = get_ch_client()
    except Exception as e:
        app.logger.error(f"Borrado masivo: ClickHouse no disponible: {e}")
        flash("No se puede eliminar ahora: ClickHouse no está disponible.", "error")
        return redirect(url_for("pacientes"))
    try:
        with get_db_connection() as conn:
            try:
                if not confirmando:
                    plan = bm.planificar(ch, conn, cantidad)
                    return render_template("pacientes_eliminar_masivo.html", plan=plan)
                plan = bm.ejecutar(
                    ch, conn, cantidad,
                    request.form.get("confirmacion", ""), request.form.get("firma", ""),
                )
            except bm.BorradoBloqueado as e:
                _registrar_auditoria(
                    conn, current_user.id_usuario, "BORRADO_MASIVO", "diabetes_clinical",
                    None, f"Bloqueado: {e}", resultado="FALLIDO",
                )
                flash(str(e), "error")
                return redirect(url_for("pacientes"))
            _registrar_auditoria(
                conn, current_user.id_usuario, "BORRADO_MASIVO", "diabetes_clinical",
                None,
                f"Eliminados {plan.candidatos} registros generados "
                f"(IDs {plan.desde}-{plan.hasta}, {len(plan.protegidos)} protegidos)",
                datos_nuevos=plan.como_dict(),
            )
    except Exception as e:
        app.logger.error(f"Borrado masivo: error inesperado: {e}")
        flash("No se pudo completar la eliminación masiva. No se borró nada nuevo; "
              "revisa el registro de la aplicación.", "error")
        return redirect(url_for("pacientes"))
    flash(
        f"Se eliminaron {plan.candidatos:,} registros generados "
        f"(IDs {plan.desde:,}–{plan.hasta:,}). Protegidos: dataset original y "
        f"{len(plan.protegidos):,} enlazados a expedientes.",
        "success",
    )
    return redirect(url_for("pacientes"))


# ─────────────────────────────────────────
# CRUD - CLÍNICAS
# ─────────────────────────────────────────


@app.route("/clinicas")
@login_required
@role_required("admin")
def clinicas_list():
    """Instituciones, consultorios independientes y casos por clasificar.

    Solo presenta: no reclasifica ni cambia ningún registro (ver
    migraciones/propuestas/ para la corrección que requiere autorización)."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            categorias = espacios.clasificar(cur)
            modelo = espacios.modelo_activo(cur)
            cur.execute(
                "SELECT c.id_clinica, c.nombre, c.ciudad, "
                + ("c.id_medico_titular, m.nombre" if modelo else "NULL, NULL")
                + ", (SELECT COUNT(*) FROM sucursales s WHERE s.id_clinica = c.id_clinica)"
                + (", (SELECT COUNT(*) FROM clinica_medico cm WHERE cm.id_clinica = c.id_clinica"
                   " AND cm.estado = 'aprobada')" if modelo else
                   ", (SELECT COUNT(*) FROM medicos mm WHERE mm.id_clinica = c.id_clinica AND mm.activo)")
                + " FROM clinicas c"
                + (" LEFT JOIN medicos m ON m.id_medico = c.id_medico_titular" if modelo else "")
                + " WHERE c.activa = TRUE ORDER BY c.nombre"
            )
            rows = cur.fetchall()

    counts = {}
    try:
        counts = count_pacientes_por_clinica(get_ch_client())
    except Exception as e:
        app.logger.warning(f"No se pudo contar pacientes por clínica: {e}")

    grupos = {"institucion": [], "por_clasificar": [], "consultorio": []}
    for r in rows:
        grupos[categorias.get(r[0], "institucion")].append({
            "id": r[0], "nombre": r[1], "ciudad": r[2] or "",
            "ubicacion": espacios.ubicacion_legible(r[2]),
            "titular": r[4], "sucursales": r[5], "medicos": r[6],
            "pacientes": counts.get(r[0], 0),
        })
    return render_template("clinicas.html", grupos=grupos, modelo=modelo)


def _nombre_clinica_repetido(cur, nombre, excluir_id=None):
    cur.execute(
        "SELECT 1 FROM clinicas WHERE lower(btrim(nombre)) = lower(btrim(%s))"
        + (" AND id_clinica <> %s" if excluir_id else "") + " LIMIT 1",
        (nombre, excluir_id) if excluir_id else (nombre,),
    )
    return cur.fetchone() is not None


@app.route("/clinicas/crear", methods=["POST"])
@login_required
@role_required("admin")
def clinicas_crear():
    nombre = " ".join(request.form.get("nombre", "").split())
    ciudad = " ".join(request.form.get("ciudad", "").split())
    if not nombre or not ciudad:
        flash("Nombre y ciudad son obligatorios para una institución.", "error")
        return _safe_next_redirect("clinicas_list")
    if ciudad.lower() == "online":
        flash("Indica la ciudad de la sede principal. «Online» no es una ciudad.", "error")
        return _safe_next_redirect("clinicas_list")

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(hashtext('dc_gestion:clinicas'))")
            if _nombre_clinica_repetido(cur, nombre):
                conn.rollback()
                flash(f"Ya existe una institución llamada «{nombre}».", "error")
                return _safe_next_redirect("clinicas_list")
            cur.execute(
                "INSERT INTO clinicas (nombre, ciudad) VALUES (%s, %s) RETURNING id_clinica",
                (nombre, ciudad),
            )
            nuevo_id = cur.fetchone()[0]
        conn.commit()
        _registrar_auditoria(conn, current_user.id_usuario, "CREAR", "clinicas", nuevo_id,
                             f"Alta de institución {nombre}",
                             datos_nuevos={"nombre": nombre, "ciudad": ciudad})

    try:
        sync_clinica_insert(get_ch_client(), nuevo_id, nombre, ciudad)
    except Exception as e:
        app.logger.warning(f"Clínica creada en PG; sync CH falló: {e}")
        flash("Institución creada. La copia en el almacén analítico quedó pendiente.", "warning")
        return _safe_next_redirect("clinicas_list")

    flash(f"Institución «{nombre}» creada.", "success")
    return _safe_next_redirect("clinicas_list")


@app.route("/clinicas/editar/<int:id_clinica>", methods=["POST"])
@login_required
@role_required("admin")
def clinicas_editar(id_clinica):
    nombre = " ".join(request.form.get("nombre", "").split())
    ciudad = " ".join(request.form.get("ciudad", "").split())
    if not nombre:
        flash("El nombre es obligatorio.", "error")
        return redirect(url_for("clinicas_list"))

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT nombre, ciudad FROM clinicas WHERE id_clinica = %s FOR UPDATE",
                        (id_clinica,))
            antes = cur.fetchone()
            if not antes:
                conn.rollback()
                flash("Esa institución ya no existe.", "error")
                return redirect(url_for("clinicas_list"))
            # Se conserva el dato antiguo si no se escribe una ciudad nueva.
            if not ciudad:
                ciudad = antes[1]
            if (request.form.get("version") or "") not in ("", gestion_reglas.huella(
                    {"nombre": antes[0], "ciudad": antes[1]})):
                conn.rollback()
                flash("Otra persona modificó esta institución mientras la editabas. Revisa los datos actuales.",
                      "error")
                return redirect(url_for("clinicas_list"))
            if _nombre_clinica_repetido(cur, nombre, id_clinica):
                conn.rollback()
                flash(f"Ya existe otra institución llamada «{nombre}».", "error")
                return redirect(url_for("clinicas_list"))
            if (nombre, ciudad) == tuple(antes):
                conn.rollback()
                flash("No había cambios que guardar.", "info")
                return redirect(url_for("clinicas_list"))
            cur.execute(
                "UPDATE clinicas SET nombre = %s, ciudad = %s WHERE id_clinica = %s",
                (nombre, ciudad, id_clinica),
            )
        conn.commit()
        _registrar_auditoria(conn, current_user.id_usuario, "EDITAR", "clinicas", id_clinica,
                             "Edición de institución",
                             datos_anteriores={"nombre": antes[0], "ciudad": antes[1]},
                             datos_nuevos={"nombre": nombre, "ciudad": ciudad})

    try:
        sync_clinica_update(get_ch_client(), id_clinica, nombre, ciudad)
    except Exception as e:
        app.logger.warning(f"Clínica actualizada en PG; sync CH falló: {e}")

    flash(f"«{nombre}» actualizada.", "success")
    return redirect(url_for("clinicas_list"))


def _referencias_pg(cur, columna, valor, tablas):
    """Cuenta filas que referencian `columna = valor` en cada tabla existente.

    Las tablas pacientes/citas/suscripcion no tienen FK hacia clinicas/medicos,
    así que sin esta comprobación un borrado deja registros huérfanos.
    """
    refs = []
    for tabla, etiqueta, extra in tablas:
        if not _pg_table_exists(cur, tabla):
            continue
        cur.execute(
            psql.SQL("SELECT COUNT(*) FROM {} WHERE {} = %s" + extra).format(
                psql.Identifier(tabla), psql.Identifier(columna)
            ),
            (valor,),
        )
        n = cur.fetchone()[0]
        if n:
            refs.append(f"{n:,} {etiqueta}")
    return refs


@app.route("/clinicas/eliminar/<int:id_clinica>", methods=["POST"])
@login_required
@role_required("admin")
def clinicas_eliminar(id_clinica):
    try:
        count = count_pacientes_clinica(get_ch_client(), id_clinica)
    except Exception as e:
        # Antes se asumía 0 y se borraba igual: así quedaron pacientes huérfanos.
        app.logger.warning(f"clinicas_eliminar: no se pudo consultar ClickHouse: {e}")
        flash(
            "No se puede eliminar ahora: no se pudo verificar en ClickHouse si la "
            "clínica tiene pacientes. Inténtalo cuando el servicio esté disponible.",
            "error",
        )
        return redirect(url_for("clinicas_list"))
    if count > 0:
        flash(
            f"No se puede eliminar: hay {count:,} pacientes asignados a esta clínica.",
            "error",
        )
        return redirect(url_for("clinicas_list"))

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) FROM medicos WHERE id_clinica = %s AND activo = TRUE",
                (id_clinica,),
            )
            med_count = cur.fetchone()[0]
            if med_count > 0:
                flash(
                    f"No se puede eliminar: hay {med_count} médico(s) asignados a esta clínica.",
                    "error",
                )
                return redirect(url_for("clinicas_list"))
            cur.execute(
                "SELECT COUNT(*) FROM usuarios WHERE id_clinica = %s AND activo = TRUE",
                (id_clinica,),
            )
            user_count = cur.fetchone()[0]
            if user_count > 0:
                flash(
                    "No se puede eliminar: hay usuarios asignados a esta clínica.",
                    "error",
                )
                return redirect(url_for("clinicas_list"))
            refs = _referencias_pg(cur, "id_clinica", id_clinica, [
                ("pacientes", "paciente(s)", ""),
                ("citas", "cita(s)", ""),
                ("suscripcion", "suscripción(es)", ""),
            ])
            if refs:
                flash(
                    "No se puede eliminar: la clínica tiene " + ", ".join(refs) +
                    ". Reasígnalos o desactiva la clínica.",
                    "error",
                )
                return redirect(url_for("clinicas_list"))
            cur.execute("DELETE FROM clinicas WHERE id_clinica = %s", (id_clinica,))
        conn.commit()

    try:
        sync_clinica_delete(get_ch_client(), id_clinica)
    except Exception as e:
        app.logger.warning(f"Clínica eliminada en PG; sync CH falló: {e}")

    flash("Clínica eliminada.", "success")
    return redirect(url_for("clinicas_list"))


# ─────────────────────────────────────────
# CRUD - MÉDICOS
# ─────────────────────────────────────────


@app.route("/medicos")
@login_required
@role_required("admin")
def medicos_list():
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            categorias = espacios.clasificar(cur)
            modelo = espacios.modelo_activo(cur)
            cur.execute("SELECT id_clinica, nombre, ciudad FROM clinicas WHERE activa = TRUE ORDER BY nombre")
            todas = {r[0]: {"id": r[0], "nombre": r[1], "ciudad": r[2]} for r in cur.fetchall()}
            # Solo instituciones reales son elegibles como ámbito principal.
            clinicas = [c for i, c in todas.items() if categorias.get(i) == "institucion"]
            cur.execute(
                "SELECT id_medico, nombre, especialidad, id_clinica, "
                "COALESCE(codigo_especialidad, 'GENERAL') "
                "FROM medicos WHERE activo = TRUE ORDER BY nombre"
            )
            rows = cur.fetchall()
            afiliaciones = {}
            if modelo:
                cur.execute(
                    "SELECT cm.id_medico, c.nombre FROM clinica_medico cm JOIN clinicas c USING (id_clinica) "
                    "WHERE cm.estado = 'aprobada' AND c.tipo = 'institucion' ORDER BY c.nombre"
                )
                for idm, nom in cur.fetchall():
                    afiliaciones.setdefault(idm, []).append(nom)

    counts = {}
    try:
        counts = count_pacientes_por_medico(get_ch_client())
    except Exception as e:
        app.logger.warning(f"No se pudo contar pacientes por médico: {e}")

    medicos = []
    for r in rows:
        cat = categorias.get(r[3], "institucion")
        medicos.append({
            "id": r[0], "nombre": r[1], "especialidad": r[2], "id_clinica": r[3],
            "codigo_especialidad": r[4], "pacientes": counts.get(r[0], 0),
            "ambito": (todas.get(r[3]) or {}).get("nombre", "—"),
            "categoria": cat, "categoria_txt": espacios.CATEGORIAS[cat],
            "afiliaciones": afiliaciones.get(r[0], []),
            "registro": {"id": r[0], "nombre": r[1], "especialidad": r[2],
                         "codigo_especialidad": r[4],
                         "id_clinica": r[3] if cat == "institucion" else "",
                         "fijo": cat != "institucion",
                         "version": gestion_reglas.huella({"nombre": r[1], "especialidad": r[2],
                                                           "codigo_especialidad": r[4], "id_clinica": r[3]})},
        })
    return render_template(
        "medicos.html",
        medicos=medicos,
        clinicas=clinicas,
        especialidades=ESPECIALIDAD_OPCIONES,
    )


def _leer_medico_form():
    nombre = " ".join(request.form.get("nombre", "").split())
    codigo_esp = request.form.get("codigo_especialidad", "GENERAL").strip().upper()
    if codigo_esp not in ESPECIALIDAD_OPCIONES:
        codigo_esp = "GENERAL"
    especialidad = " ".join(request.form.get("especialidad", "").split()) or ESPECIALIDAD_OPCIONES.get(
        codigo_esp, codigo_esp
    )
    try:
        id_clinica = int(request.form.get("id_clinica") or 0)
    except ValueError:
        id_clinica = 0
    return nombre[:150], codigo_esp, especialidad[:100], id_clinica


def _es_institucion_elegible(cur, id_clinica):
    cur.execute("SELECT 1 FROM clinicas WHERE id_clinica = %s AND activa = TRUE"
                + espacios.condicion_instituciones(cur), (id_clinica,))
    return cur.fetchone() is not None and id_clinica not in espacios.ids_por_clasificar(cur)


@app.route("/medicos/crear", methods=["POST"])
@login_required
@role_required("admin")
def medicos_crear():
    nombre, codigo_esp, especialidad, id_clinica = _leer_medico_form()
    if not nombre or not id_clinica:
        flash("Nombre e institución son obligatorios.", "error")
        return redirect(url_for("medicos_list"))

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            if not _es_institucion_elegible(cur, id_clinica):
                flash("Elige una institución activa. El consultorio de otro médico no se puede asignar.",
                      "error")
                return redirect(url_for("medicos_list"))
            cur.execute("SELECT pg_advisory_xact_lock(hashtext('dc_gestion:medicos'))")
            cur.execute("SELECT 1 FROM medicos WHERE lower(btrim(nombre)) = lower(%s) AND id_clinica = %s "
                        "AND activo LIMIT 1", (nombre, id_clinica))
            if cur.fetchone():
                conn.rollback()
                flash(f"Ya hay un médico activo llamado «{nombre}» en esa institución.", "error")
                return redirect(url_for("medicos_list"))
            cur.execute(
                """
                INSERT INTO medicos (nombre, especialidad, codigo_especialidad, id_clinica)
                VALUES (%s, %s, %s, %s) RETURNING id_medico
                """,
                (nombre, especialidad, codigo_esp, id_clinica),
            )
            nuevo_id = cur.fetchone()[0]
            if espacios.modelo_activo(cur):
                cur.execute(
                    "INSERT INTO clinica_medico (id_clinica, id_medico, estado, origen, solicitado_por, "
                    "resuelto_por, resuelto_en) VALUES (%s, %s, 'aprobada', 'admin', %s, %s, NOW()) "
                    "ON CONFLICT DO NOTHING",
                    (id_clinica, nuevo_id, current_user.id_usuario, current_user.id_usuario),
                )
        conn.commit()
        _registrar_auditoria(conn, current_user.id_usuario, "CREAR", "medicos", nuevo_id,
                             f"Alta de médico {nombre}",
                             datos_nuevos={"nombre": nombre, "especialidad": especialidad,
                                           "id_clinica": id_clinica})

    try:
        sync_medico_insert(get_ch_client(), nuevo_id, nombre, especialidad, id_clinica)
    except Exception as e:
        app.logger.warning(f"Médico creado en PG; sync CH falló: {e}")
        flash("Médico creado. La copia en el almacén analítico quedó pendiente.", "warning")
        return redirect(url_for("medicos_list"))

    flash(f"Médico «{nombre}» creado y afiliado a la institución elegida.", "success")
    return redirect(url_for("medicos_list"))


@app.route("/medicos/editar/<int:id_medico>", methods=["POST"])
@login_required
@role_required("admin")
def medicos_editar(id_medico):
    nombre, codigo_esp, especialidad, id_clinica = _leer_medico_form()
    if not nombre:
        flash("El nombre es obligatorio.", "error")
        return redirect(url_for("medicos_list"))

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT nombre, especialidad, COALESCE(codigo_especialidad, 'GENERAL'), id_clinica "
                        "FROM medicos WHERE id_medico = %s FOR UPDATE", (id_medico,))
            antes = cur.fetchone()
            if not antes:
                conn.rollback()
                flash("Ese médico ya no existe.", "error")
                return redirect(url_for("medicos_list"))
            version = request.form.get("version") or ""
            if version and version != gestion_reglas.huella(
                    {"nombre": antes[0], "especialidad": antes[1], "codigo_especialidad": antes[2],
                     "id_clinica": antes[3]}):
                conn.rollback()
                flash("Otra persona modificó este médico mientras lo editabas. Revisa los datos actuales.",
                      "error")
                return redirect(url_for("medicos_list"))
            categorias = espacios.clasificar(cur)
            # Sin institución en el formulario (o ámbito fijo): se conserva el actual.
            if not id_clinica or categorias.get(antes[3]) != "institucion":
                if id_clinica and id_clinica != antes[3]:
                    conn.rollback()
                    flash("Este médico trabaja en su consultorio independiente (o en uno pendiente de "
                          "clasificar). Su ámbito no se cambia desde aquí: para que trabaje en una "
                          "institución, debe solicitar la afiliación en «Afiliaciones».", "error")
                    return redirect(url_for("medicos_list"))
                id_clinica = antes[3]
            elif id_clinica != antes[3] and not _es_institucion_elegible(cur, id_clinica):
                conn.rollback()
                flash("Elige una institución activa.", "error")
                return redirect(url_for("medicos_list"))
            nuevos = (nombre, especialidad, codigo_esp, id_clinica)
            if nuevos == tuple(antes):
                conn.rollback()
                flash("No había cambios que guardar.", "info")
                return redirect(url_for("medicos_list"))
            cur.execute(
                """
                UPDATE medicos SET nombre = %s, especialidad = %s,
                    codigo_especialidad = %s, id_clinica = %s
                WHERE id_medico = %s
                """,
                (*nuevos, id_medico),
            )
            if id_clinica != antes[3] and espacios.modelo_activo(cur):
                # La nueva institución principal también le da acceso (afiliación
                # aprobada). Las afiliaciones anteriores NO se revocan aquí.
                cur.execute(
                    "INSERT INTO clinica_medico (id_clinica, id_medico, estado, origen, solicitado_por, "
                    "resuelto_por, resuelto_en) VALUES (%s, %s, 'aprobada', 'admin', %s, %s, NOW()) "
                    "ON CONFLICT (id_clinica, id_medico) DO UPDATE SET estado = 'aprobada', "
                    "resuelto_por = EXCLUDED.resuelto_por, resuelto_en = NOW()",
                    (id_clinica, id_medico, current_user.id_usuario, current_user.id_usuario),
                )
        conn.commit()
        _registrar_auditoria(conn, current_user.id_usuario, "EDITAR", "medicos", id_medico,
                             "Edición de médico",
                             datos_anteriores=dict(zip(("nombre", "especialidad", "codigo_especialidad",
                                                        "id_clinica"), antes)),
                             datos_nuevos=dict(zip(("nombre", "especialidad", "codigo_especialidad",
                                                    "id_clinica"), nuevos)))

    try:
        sync_medico_update(get_ch_client(), id_medico, nombre, especialidad, id_clinica)
    except Exception as e:
        app.logger.warning(f"Médico actualizado en PG; sync CH falló: {e}")

    flash(f"«{nombre}» actualizado.", "success")
    return redirect(url_for("medicos_list"))


@app.route("/medicos/eliminar/<int:id_medico>", methods=["POST"])
@login_required
@role_required("admin")
def medicos_eliminar(id_medico):
    try:
        count = count_pacientes_medico(get_ch_client(), id_medico)
    except Exception as e:
        app.logger.warning(f"medicos_eliminar: no se pudo consultar ClickHouse: {e}")
        flash(
            "No se puede eliminar ahora: no se pudo verificar en ClickHouse si el "
            "médico tiene pacientes. Inténtalo cuando el servicio esté disponible.",
            "error",
        )
        return redirect(url_for("medicos_list"))
    if count > 0:
        flash(
            f"No se puede eliminar: hay {count:,} pacientes asignados a este médico.",
            "error",
        )
        return redirect(url_for("medicos_list"))

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            refs = _referencias_pg(cur, "id_medico", id_medico, [
                ("citas", "cita(s)", ""),
                ("suscripcion", "suscripción(es)", ""),
                ("usuarios", "usuario(s) vinculado(s)", ""),
            ])
            if refs:
                flash(
                    "No se puede eliminar: el médico tiene " + ", ".join(refs) + ".",
                    "error",
                )
                return redirect(url_for("medicos_list"))
            cur.execute("DELETE FROM medicos WHERE id_medico = %s", (id_medico,))
        conn.commit()

    try:
        sync_medico_delete(get_ch_client(), id_medico)
    except Exception as e:
        app.logger.warning(f"Médico eliminado en PG; sync CH falló: {e}")

    flash("Médico eliminado.", "success")
    return redirect(url_for("medicos_list"))


# ─────────────────────────────────────────
# ANÁLISIS DE PACIENTES
# ─────────────────────────────────────────


def _glucose_status(value):
    if value < 100:
        return "normal", "Normal"
    if value < 126:
        return "warning", "Prediabetes"
    if value < 200:
        return "danger", "Diabetes"
    return "critical", "Crítico"


def _hba1c_status(value):
    if value < 5.7:
        return "normal", "Normal"
    if value < 6.5:
        return "warning", "Prediabetes"
    return "danger", "Diabetes"


def _bmi_status(value):
    if value < 18.5:
        return "warning", "Bajo peso"
    if value < 25:
        return "normal", "Normal"
    if value < 30:
        return "warning", "Sobrepeso"
    return "danger", "Obesidad"


@app.route("/analisis")
@login_required
@role_required("admin", "medico", "analista")
def analisis_paciente():
    ch = get_ch_client()
    cf = clinic_filter_clause(current_user.roles, current_user.id_clinica, "dc")
    paciente_id = request.args.get("paciente", "").strip()
    paciente = None
    pg_id = None
    poblacion = {}
    alertas = []
    chart_compare = {}

    poblacion_rows = ch.query(f"""
        SELECT
            round(avg(dc.bmi), 2),
            round(avg(dc.hba1c_level), 2),
            round(avg(dc.blood_glucose_level), 0),
            round(avg(dc.age), 1),
            round(avg(dc.diabetes) * 100, 1)
        FROM diabetcare.diabetes_clinical dc
        WHERE 1=1{cf}
    """).result_rows[0]
    poblacion = {
        "bmi": float(poblacion_rows[0] or 0),
        "hba1c": float(poblacion_rows[1] or 0),
        "glucosa": float(poblacion_rows[2] or 0),
        "edad": float(poblacion_rows[3] or 0),
        "pct_diabetes": float(poblacion_rows[4] or 0),
    }

    _ensure_ch_nombre_paciente(ch)
    sugerencias = ch.query(f"""
        SELECT dc.id_paciente, dc.nombre, g.genero, dc.age, dc.blood_glucose_level
        FROM diabetcare.diabetes_clinical dc
        JOIN diabetcare.dim_genero g ON dc.id_genero = g.id_genero
        WHERE 1=1{cf}
        ORDER BY dc.id_paciente DESC
        LIMIT 30
    """).result_rows

    dropdown_options = _get_dropdown_options(ch)
    medicamentos = []
    can_enviar_receta = current_user.has_role("medico")
    puede_derivar = False
    endocrinos = []
    tamizaje_pg = None
    diagnostico_ref = None
    if can_enviar_receta:
        try:
            with get_db_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT id_medicamento, nombre_generico, concentracion
                        FROM medicamentos WHERE activo = TRUE
                        ORDER BY nombre_generico
                        """
                    )
                    medicamentos = cur.fetchall()
        except Exception as e:
            app.logger.warning(f"Medicamentos para análisis: {e}")

    paciente = None
    pg_id = None
    if paciente_id:
        try:
            pid = int(paciente_id)
        except ValueError:
            flash("Ingresa un ID de paciente válido (número entero).", "error")
            return render_template(
                "analisis.html",
                paciente=None,
                poblacion=poblacion,
                alertas=[],
                chart_compare={},
                sugerencias=sugerencias,
                paciente_id=paciente_id,
                dropdown_options=dropdown_options,
                medicamentos=medicamentos,
                can_enviar_receta=can_enviar_receta,
                paciente_pg_id=None,
                puede_derivar=False,
                endocrinos=[],
                tamizaje_pg=None,
                diagnostico_ref=None,
            )

        rows = ch.query(f"""
            SELECT
                dc.id_paciente, dc.nombre, g.genero, u.ubicacion, rz.raza,
                r.descripcion, dc.age, dc.bmi, dc.hba1c_level,
                dc.blood_glucose_level, dc.hypertension, dc.heart_disease,
                dc.diabetes, c.nombre, m.nombre, t.tipo, f.historial,
                dc.year, dc.id_clinica
            FROM diabetcare.diabetes_clinical dc
            JOIN diabetcare.dim_genero g ON dc.id_genero = g.id_genero
            JOIN diabetcare.dim_ubicacion u ON dc.id_ubicacion = u.id_ubicacion
            JOIN diabetcare.dim_raza rz ON dc.id_raza = rz.id_raza
            JOIN diabetcare.dim_rango_edad r ON dc.id_rango_edad = r.id_rango
            JOIN diabetcare.dim_clinica c ON dc.id_clinica = c.id_clinica
            JOIN diabetcare.dim_medico m ON dc.id_medico = m.id_medico
            JOIN diabetcare.dim_tipo_diabetes t ON dc.id_tipo_diabetes = t.id_tipo
            JOIN diabetcare.dim_fumado f ON dc.id_fumado = f.id_fumado
            WHERE dc.id_paciente = {pid}{cf}
        """).result_rows

        if not rows:
            flash(f"No se encontró el paciente #{pid} o no tienes acceso.", "error")
        else:
            r = rows[0]
            gluc_status, gluc_label = _glucose_status(r[9])
            hba_status, hba_label = _hba1c_status(r[8])
            bmi_status, bmi_label = _bmi_status(r[7])

            if r[9] >= 200:
                alertas.append(("critical", "Glucosa crítica", f"Nivel de {r[9]} mg/dL — requiere atención inmediata."))
            elif r[9] >= 126:
                alertas.append(("danger", "Glucosa elevada", f"Nivel de {r[9]} mg/dL — por encima del rango diabético."))
            if r[8] >= 6.5:
                alertas.append(("danger", "HbA1c elevada", f"Valor de {r[8]}% — indica diabetes mal controlada."))
            if r[7] >= 30:
                alertas.append(("warning", "Obesidad", f"IMC de {r[7]} — factor de riesgo cardiovascular."))
            if r[10] == 1:
                alertas.append(("warning", "Hipertensión", "Paciente con diagnóstico de hipertensión arterial."))
            if r[11] == 1:
                alertas.append(("danger", "Enfermedad cardíaca", "Antecedente de enfermedad cardiovascular."))
            if not alertas:
                alertas.append(("normal", "Sin alertas críticas", "Indicadores dentro de rangos manejables."))

            paciente = {
                "id": r[0],
                "nombre": r[1] or "",
                "genero": r[2],
                "ubicacion": r[3],
                "raza": r[4],
                "rango_edad": r[5],
                "edad": r[6],
                "bmi": r[7],
                "hba1c": r[8],
                "glucosa": r[9],
                "hipertension": r[10],
                "heart_disease": r[11],
                "diabetes": r[12],
                "clinica": r[13],
                "medico": r[14],
                "tipo_diabetes": r[15],
                "fumado": r[16],
                "year": r[17],
                "gluc_status": gluc_status,
                "gluc_label": gluc_label,
                "hba_status": hba_status,
                "hba_label": hba_label,
                "bmi_status": bmi_status,
                "bmi_label": bmi_label,
            }
            chart_compare = {
                "labels": ["Glucosa", "HbA1c", "BMI", "Edad"],
                "paciente": [r[9], r[8], r[7], r[6]],
                "poblacion": [
                    poblacion["glucosa"],
                    poblacion["hba1c"],
                    poblacion["bmi"],
                    poblacion["edad"],
                ],
            }
            pg_id, _ = _ensure_pg_paciente_from_ch(pid)
            if pg_id and current_user.has_role("admin", "medico"):
                try:
                    with get_db_connection() as conn:
                        with conn.cursor() as cur:
                            puede_derivar = medico_puede_iniciar_flujo(
                                cur, current_user.id_medico, current_user.is_admin
                            )
                            if puede_derivar:
                                cur.execute(
                                    "SELECT id_clinica FROM pacientes WHERE id_paciente = %s",
                                    (pg_id,),
                                )
                                prow = cur.fetchone()
                                id_clinica_pg = prow[0] if prow else current_user.id_clinica
                                endocrinos = listar_endocrinologos(cur, id_clinica_pg)
                                tamizaje_pg = get_ultimo_tamizaje(cur, pg_id)
                                diags = listar_diagnosticos_flujo(cur, pg_id)
                                diagnostico_ref = diags[0] if diags else None
                except Exception as e:
                    app.logger.warning(f"Contexto derivación análisis: {e}")

    return render_template(
        "analisis.html",
        paciente=paciente,
        poblacion=poblacion,
        alertas=alertas,
        chart_compare=chart_compare,
        sugerencias=sugerencias,
        paciente_id=paciente_id,
        dropdown_options=dropdown_options,
        medicamentos=medicamentos,
        can_enviar_receta=can_enviar_receta,
        paciente_pg_id=pg_id if paciente_id else None,
        puede_derivar=puede_derivar,
        endocrinos=endocrinos,
        tamizaje_pg=tamizaje_pg,
        diagnostico_ref=diagnostico_ref,
    )


@app.route("/analisis/buscar")
@login_required
@role_required("admin", "medico", "analista")
def analisis_buscar():
    """JSON: lista de pacientes con filtros (para modal de búsqueda)."""
    ch = get_ch_client()
    cf = clinic_filter_clause(current_user.roles, current_user.id_clinica, "dc")
    filters = {
        k: request.args.get(k)
        for k in ["gender", "diabetes", "hypertension", "smoking_history"]
    }
    id_q = request.args.get("q", "").strip()
    try:
        page = max(1, int(request.args.get("page", 1)))
    except (ValueError, TypeError):
        page = 1
    try:
        page_size = min(100, max(10, int(request.args.get("page_size", 40))))
    except (ValueError, TypeError):
        page_size = 40

    records, pagination = _query_pacientes(
        ch, filters, page, cf, id_q=id_q or None, page_size=page_size
    )

    return jsonify({
        "records": records,
        "pagination": {
            "page": pagination.page,
            "total_pages": pagination.total_pages,
            "total_records": pagination.total_records,
            "has_prev": pagination.has_prev,
            "has_next": pagination.has_next,
        },
    })


@app.route("/analisis/receta", methods=["POST"])
@login_required
@clinico_required
def analisis_enviar_receta():
    """Compatibilidad: redirige el flujo al módulo Recetas."""
    id_ch = (request.form.get("id_paciente_ch") or "").strip()
    return redirect(url_for("recetas_medico", ch=id_ch or None))


def _alertas_medicamento(cur, id_paciente, id_medicamento):
    """Alergias e interacciones relevantes para un medicamento."""
    alertas = []
    cur.execute(
        """
        SELECT id_medicamento, nombre_generico, COALESCE(nombre_comercial, '')
        FROM medicamentos WHERE id_medicamento = %s AND activo = TRUE
        """,
        (id_medicamento,),
    )
    med = cur.fetchone()
    if not med:
        return ["Medicamento no encontrado."], None
    _, gen, com = med
    nombre_med = f"{gen} {com}".lower()

    cur.execute(
        """
        SELECT sustancia, reaccion, severidad
        FROM alergias
        WHERE id_paciente = %s AND activa = TRUE
        ORDER BY id_alergia
        """,
        (id_paciente,),
    )
    for sustancia, reaccion, severidad in cur.fetchall():
        s = (sustancia or "").strip().lower()
        if s and (s in nombre_med or nombre_med.find(s) >= 0 or s in gen.lower()):
            alertas.append(
                f"ALERGIA ({severidad or 'N/D'}): {sustancia}"
                + (f" — {reaccion}" if reaccion else "")
            )

    cur.execute(
        """
        SELECT med.id_medicamento, med.nombre_generico
        FROM prescripciones pr
        JOIN medicamentos med ON med.id_medicamento = pr.id_medicamento
        WHERE pr.id_paciente = %s AND pr.estado = 'activa'
        """,
        (id_paciente,),
    )
    activos = cur.fetchall()
    ids_activos = [r[0] for r in activos]
    if ids_activos:
        cur.execute(
            """
            SELECT i.severidad, i.descripcion, a.nombre_generico, b.nombre_generico
            FROM interacciones_medicamentosas i
            JOIN medicamentos a ON a.id_medicamento = i.id_medicamento_a
            JOIN medicamentos b ON b.id_medicamento = i.id_medicamento_b
            WHERE (i.id_medicamento_a = %s AND i.id_medicamento_b = ANY(%s))
               OR (i.id_medicamento_b = %s AND i.id_medicamento_a = ANY(%s))
            """,
            (id_medicamento, ids_activos, id_medicamento, ids_activos),
        )
        for sev, desc, na, nb in cur.fetchall():
            alertas.append(
                f"INTERACCIÓN ({sev}): {na} + {nb}"
                + (f" — {desc}" if desc else "")
            )
    return alertas, gen


def _emitir_receta_a_paciente(
    id_paciente,
    id_medicamento,
    dosis,
    frecuencia,
    duracion_dias,
    indicaciones,
    forzar=False,
):
    """Crea prescripción + receta + notificación. Devuelve (ok, mensaje, numero)."""
    id_medico = getattr(current_user, "id_medico", None) or None
    if id_medico == 0:
        id_medico = None
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            alertas, gen = _alertas_medicamento(cur, id_paciente, id_medicamento)
            if gen is None:
                return False, "Medicamento no encontrado.", None
            graves = [a for a in alertas if a.startswith("ALERGIA")]
            if graves and not forzar:
                return (
                    False,
                    "Riesgo de alergia: " + " | ".join(graves)
                    + ". Elige otro medicamento o confirma el riesgo.",
                    None,
                )
            cur.execute(
                """
                INSERT INTO prescripciones
                  (id_paciente, id_medico, id_medicamento, dosis, frecuencia,
                   duracion_dias, indicaciones, visible_paciente, estado)
                VALUES (%s, %s, %s, %s, %s, %s, %s, TRUE, 'activa')
                RETURNING id_prescripcion
                """,
                (
                    id_paciente,
                    id_medico,
                    id_medicamento,
                    dosis,
                    frecuencia,
                    duracion_dias,
                    indicaciones or None,
                ),
            )
            id_rx = cur.fetchone()[0]
            numero = f"RX-{datetime.now().strftime('%Y%m%d')}-{id_rx:06d}"
            cur.execute(
                """
                INSERT INTO recetas
                  (numero_receta, id_prescripcion, id_paciente, fecha_emision)
                VALUES (%s, %s, %s, CURRENT_DATE)
                """,
                (numero, id_rx, id_paciente),
            )
            conn.commit()
            nota = f"Tu médico te envió: {gen} ({dosis}, {frecuencia})."
            if graves and forzar:
                nota += " (emitida con confirmación de riesgo)"
            _notificar_paciente(
                conn,
                id_paciente,
                "RECETA",
                "Nueva receta disponible",
                nota,
                "/mi-salud/recetas",
            )
            extra = (" Alertas: " + " | ".join(alertas)) if alertas else ""
            return True, f"Receta {numero} enviada ({gen}).{extra}", numero


_modulo_recetas_ok = False


def _modulo_recetas_completo(cur) -> bool:
    """Solo lectura: ¿ya existen el módulo, sus 7 permisos y sus asignaciones?"""
    cur.execute(
        """
        SELECT
          EXISTS (SELECT 1 FROM modulo WHERE codigo = 'recetas' AND ruta = '/recetas'),
          (SELECT count(*) FROM rol_permiso rp
             JOIN permisos p ON p.id_permiso = rp.id_permiso
             JOIN rol r ON r.id_rol = rp.id_rol
            WHERE p.codigo LIKE 'RECETAS\\_%%' AND r.codigo IN ('admin', 'medico'))
        """
    )
    existe, asignados = cur.fetchone()
    return bool(existe) and asignados >= 7


def _ensure_modulo_recetas():
    """Registra el módulo Recetas en menú/permisos si aún no está.

    Fase 3: antes hacía INSERT ... ON CONFLICT DO UPDATE en CADA visita a
    /recetas (escrituras al navegar). Ahora primero comprueba (solo lectura)
    y solo escribe si falta algo; el resultado se recuerda en el proceso.
    """
    global _modulo_recetas_ok
    if _modulo_recetas_ok:
        return
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                if _modulo_recetas_completo(cur):
                    _modulo_recetas_ok = True
                    conn.rollback()
                    return
                cur.execute(
                    """
                    INSERT INTO modulo (codigo, nombre, descripcion, ruta, orden)
                    VALUES (
                      'recetas', 'Recetas',
                      'Emitir recetas al paciente con control de alergias',
                      '/recetas', 6
                    )
                    ON CONFLICT (codigo) DO UPDATE SET
                      nombre = EXCLUDED.nombre,
                      ruta = EXCLUDED.ruta,
                      orden = EXCLUDED.orden
                    """
                )
                for rol_cod in ("admin", "medico"):
                    cur.execute("SELECT id_rol FROM rol WHERE codigo = %s", (rol_cod,))
                    rol = cur.fetchone()
                    if not rol:
                        continue
                    for acc in ("CREAR", "LEER", "EDITAR", "ELIMINAR"):
                        if rol_cod == "medico" and acc == "ELIMINAR":
                            continue
                        pcod = f"RECETAS_{acc}"
                        cur.execute(
                            """
                            INSERT INTO permisos (codigo, nombre, modulo)
                            VALUES (%s, %s, 'recetas')
                            ON CONFLICT (codigo) DO NOTHING
                            """,
                            (pcod, f"Recetas — {acc}"),
                        )
                        cur.execute(
                            "SELECT id_permiso FROM permisos WHERE codigo = %s",
                            (pcod,),
                        )
                        pid = cur.fetchone()
                        if not pid:
                            continue
                        cur.execute(
                            """
                            INSERT INTO rol_permiso (id_rol, id_permiso)
                            VALUES (%s, %s)
                            ON CONFLICT (id_rol, id_permiso) DO NOTHING
                            """,
                            (rol[0], pid[0]),
                        )
            conn.commit()
            _modulo_recetas_ok = True
    except Exception as e:
        app.logger.warning(f"ensure modulo recetas: {e}")


def _seed_interacciones_basicas(cur):
    cur.execute("SELECT COUNT(*) FROM interacciones_medicamentosas")
    if cur.fetchone()[0] > 0:
        return
    cur.execute(
        "SELECT id_medicamento, codigo FROM medicamentos WHERE activo = TRUE"
    )
    by_cod = {r[1]: r[0] for r in cur.fetchall()}
    pares = [
        ("MET500", "GLI5", "moderada", "Riesgo de hipoglucemia: vigilar glucosa."),
        ("INSGLA", "GLI5", "alta", "Potencia el efecto hipoglucemiante."),
        ("EMPA", "INSGLA", "moderada", "Ajustar dosis de insulina si es necesario."),
    ]
    for a, b, sev, desc in pares:
        if a in by_cod and b in by_cod:
            cur.execute(
                """
                INSERT INTO interacciones_medicamentosas
                  (id_medicamento_a, id_medicamento_b, severidad, descripcion)
                VALUES (%s, %s, %s, %s)
                """,
                (by_cod[a], by_cod[b], sev, desc),
            )


@app.route("/recetas")
@login_required
@role_required("admin", "medico")
def recetas_medico():
    """Apartado dedicado: elegir paciente, ver alergias y emitir receta."""
    _ensure_modulo_recetas()
    q = (request.args.get("q") or "").strip()
    id_paciente = request.args.get("id_paciente", "").strip()
    ch = request.args.get("ch", "").strip()

    pacientes = []
    seleccionado = None
    alergias = []
    historial = []
    medicamentos = []
    alertas_med = []
    alternativas = []
    id_med_sel = request.args.get("id_medicamento", "").strip()

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            _seed_interacciones_basicas(cur)
            conn.commit()

            if ch and not id_paciente:
                try:
                    id_pg, _ = _ensure_pg_paciente_from_ch(int(ch))
                    if id_pg:
                        id_paciente = str(id_pg)
                except (TypeError, ValueError):
                    pass

            list_sql = """
                SELECT p.id_paciente, p.codigo_paciente, p.nombres, p.apellidos,
                       p.id_registro_tamizaje
                FROM pacientes p
                WHERE p.activo = TRUE
            """
            list_args: list = []
            if current_user.is_medico and not current_user.is_admin and current_user.id_clinica:
                list_sql += " AND p.id_clinica = %s"
                list_args.append(current_user.id_clinica)
            elif getattr(current_user, "is_admin_clinica", False) and current_user.id_clinica:
                list_sql += " AND p.id_clinica = %s"
                list_args.append(current_user.id_clinica)

            if q:
                like = f"%{q}%"
                list_sql += """
                  AND (
                    p.nombres ILIKE %s OR p.apellidos ILIKE %s
                    OR p.codigo_paciente ILIKE %s
                    OR CAST(p.id_paciente AS TEXT) = %s
                    OR CAST(COALESCE(p.id_registro_tamizaje,0) AS TEXT) = %s
                  )
                """
                list_args.extend([like, like, like, q, q])
            list_sql += " ORDER BY p.apellidos, p.nombres LIMIT 50"
            cur.execute(list_sql, list_args)
            pacientes = cur.fetchall()

            if id_paciente:
                try:
                    idp = int(id_paciente)
                except ValueError:
                    idp = None
                if idp and not _paciente_acceso_ok(cur, idp):
                    # Fase 3: antes cualquier médico veía aquí alergias y
                    # prescripciones de pacientes de otras clínicas.
                    flash("No tienes acceso a ese paciente.", "error")
                    idp = None
                if idp:
                    cur.execute(
                        """
                        SELECT p.id_paciente, p.codigo_paciente, p.nombres, p.apellidos,
                               p.email, p.id_registro_tamizaje, c.nombre
                        FROM pacientes p
                        LEFT JOIN clinicas c ON c.id_clinica = p.id_clinica
                        WHERE p.id_paciente = %s
                        """,
                        (idp,),
                    )
                    row = cur.fetchone()
                    if row:
                        seleccionado = {
                            "id": row[0],
                            "codigo": row[1],
                            "nombres": row[2],
                            "apellidos": row[3],
                            "email": row[4] or "",
                            "id_ch": row[5],
                            "clinica": row[6] or "—",
                            "nombre": f"{row[2]} {row[3]}".strip(),
                        }
                        cur.execute(
                            """
                            SELECT id_alergia, sustancia, reaccion, severidad
                            FROM alergias
                            WHERE id_paciente = %s AND activa = TRUE
                            ORDER BY id_alergia
                            """,
                            (idp,),
                        )
                        alergias = cur.fetchall()
                        cur.execute(
                            """
                            SELECT pr.id_prescripcion, pr.fecha_prescripcion,
                                   med.nombre_generico, pr.dosis, pr.frecuencia,
                                   pr.estado, r.numero_receta, pr.visible_paciente
                            FROM prescripciones pr
                            JOIN medicamentos med
                              ON med.id_medicamento = pr.id_medicamento
                            LEFT JOIN recetas r
                              ON r.id_prescripcion = pr.id_prescripcion
                            WHERE pr.id_paciente = %s
                            ORDER BY pr.fecha_prescripcion DESC, pr.id_prescripcion DESC
                            LIMIT 30
                            """,
                            (idp,),
                        )
                        historial = cur.fetchall()
                        cur.execute(
                            """
                            SELECT id_medicamento, nombre_generico, concentracion,
                                   COALESCE(nombre_comercial, '')
                            FROM medicamentos WHERE activo = TRUE
                            ORDER BY nombre_generico
                            """
                        )
                        medicamentos = cur.fetchall()
                        if id_med_sel:
                            try:
                                imid = int(id_med_sel)
                            except ValueError:
                                imid = None
                            if imid:
                                alertas_med, _ = _alertas_medicamento(cur, idp, imid)
                                # Alternativas: otros meds sin match de alergia
                                ids_alerta = set()
                                for a in alergias:
                                    sus = (a[1] or "").lower()
                                    for m in medicamentos:
                                        blob = f"{m[1]} {m[3]}".lower()
                                        if sus and sus in blob:
                                            ids_alerta.add(m[0])
                                alternativas = [
                                    m for m in medicamentos
                                    if m[0] != imid and m[0] not in ids_alerta
                                ][:8]

    return render_template(
        "recetas_medico.html",
        q=q,
        pacientes=pacientes,
        seleccionado=seleccionado,
        alergias=alergias,
        historial=historial,
        medicamentos=medicamentos,
        alertas_med=alertas_med,
        alternativas=alternativas,
        id_med_sel=id_med_sel,
    )


@app.route("/recetas/enviar", methods=["POST"])
@login_required
@clinico_required
def recetas_enviar():
    try:
        id_paciente = int(request.form.get("id_paciente") or 0)
        id_medicamento = int(request.form.get("id_medicamento") or 0)
    except (TypeError, ValueError):
        flash("Datos inválidos.", "error")
        return redirect(url_for("recetas_medico"))
    if not _paciente_en_ambito_o_aviso(id_paciente):
        return redirect(url_for("recetas_medico"))

    dosis = (request.form.get("dosis") or "").strip()[:60]
    frecuencia = (request.form.get("frecuencia") or "").strip()[:60]
    indicaciones = (request.form.get("indicaciones") or "").strip()[:500]
    forzar = request.form.get("forzar_riesgo") == "1"
    try:
        duracion = int(request.form.get("duracion_dias") or 30)
    except (TypeError, ValueError):
        duracion = 30

    if not id_paciente or not id_medicamento or not dosis or not frecuencia:
        flash("Completa paciente, medicamento, dosis y frecuencia.", "error")
        return redirect(url_for("recetas_medico", id_paciente=id_paciente or None))

    try:
        ok, msg, _numero = _emitir_receta_a_paciente(
            id_paciente,
            id_medicamento,
            dosis,
            frecuencia,
            duracion,
            indicaciones,
            forzar=forzar,
        )
        flash(msg, "success" if ok else "error")
        if not ok and "alergia" in msg.lower():
            return redirect(
                url_for(
                    "recetas_medico",
                    id_paciente=id_paciente,
                    id_medicamento=id_medicamento,
                )
            )
    except Exception as e:
        app.logger.error(f"recetas_enviar: {e}")
        flash(f"No se pudo emitir la receta: {e}", "error")
    return redirect(url_for("recetas_medico", id_paciente=id_paciente))


@app.route("/recetas/alergia", methods=["POST"])
@login_required
@clinico_required
def recetas_alergia():
    try:
        id_paciente = int(request.form.get("id_paciente") or 0)
    except (TypeError, ValueError):
        flash("Paciente inválido.", "error")
        return redirect(url_for("recetas_medico"))
    if not _paciente_en_ambito_o_aviso(id_paciente):
        return redirect(url_for("recetas_medico"))
    sustancia = (request.form.get("sustancia") or "").strip()[:150]
    reaccion = (request.form.get("reaccion") or "").strip()[:150]
    severidad = (request.form.get("severidad") or "moderada").strip()[:40]
    if not id_paciente or not sustancia:
        flash("Indica la sustancia de la alergia.", "error")
        return redirect(url_for("recetas_medico", id_paciente=id_paciente or None))
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO alergias (id_paciente, sustancia, reaccion, severidad, activa)
                    VALUES (%s, %s, %s, %s, TRUE)
                    """,
                    (id_paciente, sustancia, reaccion or None, severidad),
                )
            conn.commit()
        flash(f"Alergia a «{sustancia}» registrada. Evita recetar ese fármaco.", "success")
    except Exception as e:
        flash(f"No se pudo guardar la alergia: {e}", "error")
    return redirect(url_for("recetas_medico", id_paciente=id_paciente))


# ─────────────────────────────────────────
# HOSPITAL — Historias / Catálogos (PostgreSQL)
# ─────────────────────────────────────────


@app.route("/historias")
@login_required
@role_required("admin", "medico", "analista")
def historias_list():
    q = request.args.get("q", "").strip()
    id_clinica = request.args.get("id_clinica", "").strip()
    try:
        page = max(1, int(request.args.get("page", 1)))
    except (ValueError, TypeError):
        page = 1
    page_size = 50
    offset = (page - 1) * page_size

    clauses = ["p.activo = TRUE"]
    params = []
    if current_user.is_medico and not current_user.is_admin and current_user.id_clinica:
        clauses.append("p.id_clinica = %s")
        params.append(current_user.id_clinica)
    if id_clinica:
        clauses.append("p.id_clinica = %s")
        params.append(int(id_clinica))
    if q:
        clauses.append(
            "(p.codigo_paciente ILIKE %s OR p.nombres ILIKE %s OR p.apellidos ILIKE %s "
            "OR COALESCE(p.documento_identidad,'') ILIKE %s)"
        )
        like = f"%{q}%"
        params.extend([like, like, like, like])
    where = "WHERE " + " AND ".join(clauses)

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(f"SELECT COUNT(*) FROM pacientes p {where}", params)
            total = cur.fetchone()[0]
            cur.execute(
                f"""
                SELECT p.id_paciente, p.codigo_paciente, p.nombres, p.apellidos,
                       g.nombre, u.nombre, c.nombre, h.numero_historia, p.origen_tamizaje
                FROM pacientes p
                LEFT JOIN cat_genero g ON p.id_genero = g.id_genero
                LEFT JOIN cat_ubicacion u ON p.id_ubicacion = u.id_ubicacion
                LEFT JOIN clinicas c ON p.id_clinica = c.id_clinica
                LEFT JOIN historias_clinicas h ON h.id_paciente = p.id_paciente
                {where}
                ORDER BY p.id_paciente
                LIMIT %s OFFSET %s
                """,
                params + [page_size, offset],
            )
            raw = cur.fetchall()
            cur.execute(
                "SELECT id_clinica, nombre FROM clinicas WHERE activa = TRUE" + espacios.condicion_instituciones(cur) + " ORDER BY id_clinica"
            )
            clinicas = cur.fetchall()

    rows = [
        {
            "id": r[0],
            "codigo": r[1],
            "nombres": r[2],
            "apellidos": r[3],
            "genero": r[4],
            "ubicacion": r[5],
            "clinica": r[6],
            "historia": r[7],
            "origen_tamizaje": r[8],
        }
        for r in raw
    ]
    total_pages = max(1, math.ceil(total / page_size))
    return render_template(
        "historias.html",
        rows=rows,
        total=total,
        page=page,
        total_pages=total_pages,
        q=q,
        id_clinica=id_clinica,
        clinicas=clinicas,
    )


@app.route("/historias/<int:id_paciente>")
@login_required
@role_required("admin", "medico", "analista")
def historia_detalle(id_paciente):
    prescripciones = []
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT p.id_paciente, p.codigo_paciente, p.nombres, p.apellidos,
                       p.documento_identidad, p.telefono, p.origen_tamizaje, p.activo,
                       g.nombre, rz.nombre, ub.nombre, c.nombre
                FROM pacientes p
                LEFT JOIN cat_genero g ON p.id_genero = g.id_genero
                LEFT JOIN cat_raza rz ON p.id_raza = rz.id_raza
                LEFT JOIN cat_ubicacion ub ON p.id_ubicacion = ub.id_ubicacion
                LEFT JOIN clinicas c ON p.id_clinica = c.id_clinica
                WHERE p.id_paciente = %s
                """,
                (id_paciente,),
            )
            row = cur.fetchone()
            if not row:
                flash("Paciente no encontrado.", "error")
                return redirect(url_for("historias_list"))

            # Regla central (ambitos.py). Antes un paciente SIN clínica era
            # visible para cualquier médico.
            if not ambitos.paciente_en_ambito(cur, current_user, id_paciente,
                                              solo_activos=False):
                flash("No tienes acceso a este paciente.", "error")
                return redirect(url_for("historias_list"))

            paciente = {
                "id_paciente": row[0],
                "codigo_paciente": row[1],
                "nombres": row[2],
                "apellidos": row[3],
                "documento_identidad": row[4],
                "telefono": row[5],
                "origen_tamizaje": row[6],
                "activo": row[7],
                "genero": row[8],
                "raza": row[9],
                "ubicacion": row[10],
                "clinica": row[11],
            }

            cur.execute(
                """
                SELECT numero_historia, fecha_apertura, estado, resumen
                FROM historias_clinicas WHERE id_paciente = %s
                ORDER BY id_historia LIMIT 1
                """,
                (id_paciente,),
            )
            h = cur.fetchone()
            historia = (
                {
                    "numero_historia": h[0],
                    "fecha_apertura": h[1],
                    "estado": h[2],
                    "resumen": h[3],
                }
                if h
                else None
            )

            cur.execute(
                """
                SELECT t.glucosa, t.hba1c, t.bmi, t.anio_registro, td.nombre, cr.nombre
                FROM tamizaje_diabetes t
                LEFT JOIN cat_tipo_diabetes td ON t.id_tipo_diabetes = td.id_tipo_diabetes
                LEFT JOIN cat_categoria_riesgo cr ON t.id_categoria_riesgo = cr.id_categoria_riesgo
                WHERE t.id_paciente = %s
                ORDER BY t.id_tamizaje DESC LIMIT 1
                """,
                (id_paciente,),
            )
            t = cur.fetchone()
            tamizaje = (
                {
                    "glucosa": t[0],
                    "hba1c": t[1],
                    "bmi": t[2],
                    "anio_registro": t[3],
                    "tipo_diabetes": t[4],
                    "riesgo": t[5],
                }
                if t
                else None
            )

            try:
                with _savepoint(cur):
                    cur.execute(
                        """
                        SELECT d.id_diagnostico, d.fecha_diagnostico, td.nombre, cie.codigo,
                               d.descripcion, m.nombre, COALESCE(d.visible_paciente, FALSE)
                        FROM diagnosticos d
                        JOIN historias_clinicas h ON d.id_historia = h.id_historia
                        LEFT JOIN cat_tipo_diabetes td ON d.id_tipo_diabetes = td.id_tipo_diabetes
                        LEFT JOIN cat_codigo_cie10 cie ON d.id_cie10 = cie.id_cie10
                        LEFT JOIN medicos m ON d.id_medico = m.id_medico
                        WHERE h.id_paciente = %s
                        ORDER BY d.fecha_diagnostico DESC
                        """,
                        (id_paciente,),
                    )
                    diagnosticos = cur.fetchall()  # antes del RELEASE SAVEPOINT
            except Exception:
                cur.execute(
                    """
                    SELECT d.id_diagnostico, d.fecha_diagnostico, td.nombre, cie.codigo,
                           d.descripcion, m.nombre, FALSE
                    FROM diagnosticos d
                    JOIN historias_clinicas h ON d.id_historia = h.id_historia
                    LEFT JOIN cat_tipo_diabetes td ON d.id_tipo_diabetes = td.id_tipo_diabetes
                    LEFT JOIN cat_codigo_cie10 cie ON d.id_cie10 = cie.id_cie10
                    LEFT JOIN medicos m ON d.id_medico = m.id_medico
                    WHERE h.id_paciente = %s
                    ORDER BY d.fecha_diagnostico DESC
                    """,
                    (id_paciente,),
                )
                diagnosticos = cur.fetchall()

            try:
                with _savepoint(cur):
                    cur.execute(
                        """
                        SELECT pr.id_prescripcion, pr.fecha_prescripcion, med.nombre_generico,
                               pr.dosis, pr.frecuencia, pr.indicaciones, m.nombre,
                               COALESCE(pr.visible_paciente, FALSE)
                        FROM prescripciones pr
                        JOIN medicamentos med ON med.id_medicamento = pr.id_medicamento
                        LEFT JOIN medicos m ON m.id_medico = pr.id_medico
                        WHERE pr.id_paciente = %s
                        ORDER BY pr.fecha_prescripcion DESC
                        LIMIT 30
                        """,
                        (id_paciente,),
                    )
                    prescripciones = cur.fetchall()
            except Exception:
                prescripciones = []

            cur.execute(
                """
                SELECT s.fecha_hora, s.peso_kg, s.talla_cm, s.frecuencia_cardiaca, s.temperatura
                FROM signos_vitales s
                JOIN historias_clinicas h ON s.id_historia = h.id_historia
                WHERE h.id_paciente = %s
                ORDER BY s.fecha_hora DESC LIMIT 10
                """,
                (id_paciente,),
            )
            signos = cur.fetchall()

            cur.execute(
                """
                SELECT c.nombre, p.nombre, c.telefono
                FROM contactos_emergencia c
                LEFT JOIN cat_parentesco p ON c.id_parentesco = p.id_parentesco
                WHERE c.id_paciente = %s
                """,
                (id_paciente,),
            )
            contactos = cur.fetchall()

            cur.execute(
                """
                SELECT t.nombre, h.actividad_fisica
                FROM habitos_paciente h
                LEFT JOIN cat_tabaquismo t ON h.id_tabaquismo = t.id_tabaquismo
                WHERE h.id_paciente = %s
                """,
                (id_paciente,),
            )
            habitos = cur.fetchall()

            cur.execute(
                """
                SELECT sustancia, reaccion, severidad FROM alergias
                WHERE id_paciente = %s AND activa = TRUE
                """,
                (id_paciente,),
            )
            alergias = cur.fetchall()

    return render_template(
        "historia_detalle.html",
        paciente=paciente,
        historia=historia,
        tamizaje=tamizaje,
        diagnosticos=diagnosticos,
        prescripciones=prescripciones,
        signos=signos,
        contactos=contactos,
        habitos=habitos,
        alergias=alergias,
    )


@app.route("/portal/publicar/diagnostico/<int:id_diagnostico>", methods=["POST"])
@login_required
@clinico_required
def portal_publicar_diagnostico(id_diagnostico):
    publicar = request.form.get("visible") == "1"
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT d.id_diagnostico, h.id_paciente, d.descripcion
                FROM diagnosticos d
                JOIN historias_clinicas h ON h.id_historia = d.id_historia
                WHERE d.id_diagnostico = %s
                """,
                (id_diagnostico,),
            )
            row = cur.fetchone()
            if not row:
                flash("Diagnóstico no encontrado.", "error")
                return redirect(url_for("historias_list"))
            _, id_pac, desc = row
            cur.execute(
                "UPDATE diagnosticos SET visible_paciente = %s WHERE id_diagnostico = %s",
                (publicar, id_diagnostico),
            )
            conn.commit()
            if publicar:
                _notificar_paciente(
                    conn,
                    id_pac,
                    "DIAGNOSTICO",
                    "Nuevo diagnóstico disponible",
                    (desc or "Tu médico publicó un diagnóstico en tu portal.")[:300],
                    "/mi-salud/diagnosticos",
                )
    flash(
        "Diagnóstico publicado en el portal del paciente."
        if publicar
        else "Diagnóstico ocultado del portal.",
        "success",
    )
    return redirect(url_for("historia_detalle", id_paciente=id_pac))


@app.route("/portal/publicar/prescripcion/<int:id_prescripcion>", methods=["POST"])
@login_required
@clinico_required
def portal_publicar_prescripcion(id_prescripcion):
    publicar = request.form.get("visible") == "1"
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT pr.id_prescripcion, pr.id_paciente, med.nombre_generico
                FROM prescripciones pr
                JOIN medicamentos med ON med.id_medicamento = pr.id_medicamento
                WHERE pr.id_prescripcion = %s
                """,
                (id_prescripcion,),
            )
            row = cur.fetchone()
            if not row:
                flash("Prescripción no encontrada.", "error")
                return redirect(url_for("historias_list"))
            _, id_pac, med_nom = row
            cur.execute(
                "UPDATE prescripciones SET visible_paciente = %s WHERE id_prescripcion = %s",
                (publicar, id_prescripcion),
            )
            conn.commit()
            if publicar:
                _notificar_paciente(
                    conn,
                    id_pac,
                    "RECETA",
                    "Nueva receta disponible",
                    f"Se publicó la medicación: {med_nom}.",
                    "/mi-salud/recetas",
                )
    flash(
        "Receta publicada en el portal del paciente."
        if publicar
        else "Receta ocultada del portal.",
        "success",
    )
    return redirect(url_for("historia_detalle", id_paciente=id_pac))


@app.route("/catalogos")
@login_required
@role_required("admin", "analista")
def catalogos_hospital():
    """Listas de referencia: para qué sirven, quién depende de ellas y si se
    pueden ampliar o requieren especial cuidado (solo lectura)."""
    import catalogos_info

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            catalogos = catalogos_info.cargar(cur)
        conn.rollback()
    return render_template("catalogos.html", catalogos=catalogos, grupos=catalogos_info.GRUPOS,
                           limite=catalogos_info.LIMITE_FILAS)


# ─────────────────────────────────────────
# FLUJO CLÍNICO — Detección / laboratorio / derivación diabetes
# ─────────────────────────────────────────

ESPECIALIDAD_OPCIONES = {
    "GENERAL": "Medicina general",
    "ENDOCRINOLOGIA": "Endocrinología",
    "MEDICINA_INTERNA": "Medicina interna",
}


def _paciente_acceso_ok(cur, id_paciente: int) -> bool:
    """Regla central de ámbito (ambitos.py). Fase 3: además cubre al admin
    de clínica (su clínica) y niega pacientes sin clínica a no globales."""
    return ambitos.paciente_en_ambito(cur, current_user, id_paciente)


def _paciente_en_ambito_o_aviso(id_paciente: int) -> bool:
    """Para rutas POST que reciben id_paciente del formulario."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            if _paciente_acceso_ok(cur, id_paciente):
                return True
    flash("No tienes acceso a ese paciente.", "error")
    return False


def _cargar_paciente_pg(cur, id_paciente: int) -> dict | None:
    cur.execute(
        """
        SELECT id_paciente, codigo_paciente, nombres, apellidos, id_clinica,
               id_registro_tamizaje
        FROM pacientes WHERE id_paciente = %s
        """,
        (id_paciente,),
    )
    row = cur.fetchone()
    if not row:
        return None
    return {
        "id_paciente": row[0],
        "codigo_paciente": row[1],
        "nombres": row[2],
        "apellidos": row[3],
        "id_clinica": row[4],
        "id_registro_tamizaje": row[5],
        "nombre_completo": f"{row[2]} {row[3]}".strip(),
    }


@app.route("/seguimiento-diabetes/desde-ch/<int:ch_id>")
@login_required
@role_required("admin", "medico")
def seguimiento_desde_ch(ch_id: int):
    id_pg, _ = _ensure_pg_paciente_from_ch(ch_id)
    if not id_pg:
        flash("No se pudo vincular el paciente analítico al expediente operativo.", "error")
        return redirect(url_for("analisis_paciente", paciente=ch_id))
    return redirect(url_for("seguimiento_diabetes", id_paciente=id_pg))


@app.route("/seguimiento-diabetes/<int:id_paciente>")
@login_required
@role_required("admin", "medico")
def seguimiento_diabetes(id_paciente: int):
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            if not _paciente_acceso_ok(cur, id_paciente):
                flash("No tienes acceso a este paciente.", "error")
                return redirect(url_for("historias_list"))
            paciente = _cargar_paciente_pg(cur, id_paciente)
            if not paciente:
                flash("Paciente no encontrado.", "error")
                return redirect(url_for("historias_list"))
            tamizaje = get_ultimo_tamizaje(cur, id_paciente)
            resultados = listar_resultados_paciente(cur, id_paciente)
            diagnosticos = listar_diagnosticos_flujo(cur, id_paciente)
            endocrinos = listar_endocrinologos(cur, paciente["id_clinica"])
            derivaciones = listar_derivaciones(cur, id_clinica=paciente["id_clinica"])
            derivaciones = [d for d in derivaciones if d[10] == id_paciente]
            puede_flujo = medico_puede_iniciar_flujo(
                cur, current_user.id_medico, current_user.is_admin
            )
            puede_derivar = puede_flujo
            es_endo = medico_es_endocrino(cur, current_user.id_medico)
            diag_ref = diagnosticos[0] if diagnosticos else None
            import diabetes_flujo as dfl

            etapas = dfl.etapas_seguimiento(cur, id_paciente)

    return render_template(
        "seguimiento_diabetes.html",
        paciente=paciente,
        tamizaje=tamizaje,
        resultados=resultados,
        diagnosticos=diagnosticos,
        endocrinos=endocrinos,
        derivaciones=derivaciones,
        puede_flujo=puede_flujo,
        puede_derivar=puede_derivar,
        diagnostico_ref=diag_ref,
        es_endocrino=es_endo,
        estados_diagnostico=ESTADOS_DIAGNOSTICO,
        etapas=etapas,
    )


@app.route("/seguimiento-diabetes/<int:id_paciente>/sospecha", methods=["POST"])
@login_required
@clinico_required
def seguimiento_marcar_sospecha(id_paciente: int):
    motivo = request.form.get("motivo", "").strip() or "Sospecha de diabetes por síntomas o glucosa elevada"
    glucosa = request.form.get("glucosa", "").strip()
    hba1c = request.form.get("hba1c", "").strip()
    id_tamizaje = request.form.get("id_tamizaje", "").strip()

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            if not _paciente_acceso_ok(cur, id_paciente):
                flash("Sin acceso al paciente.", "error")
                return redirect(url_for("historias_list"))
            if not medico_puede_iniciar_flujo(cur, current_user.id_medico, current_user.is_admin):
                flash("Solo médico de cabecera puede iniciar sospecha clínica.", "error")
                return redirect(url_for("seguimiento_diabetes", id_paciente=id_paciente))
            paciente = _cargar_paciente_pg(cur, id_paciente)
            tam_prev = get_ultimo_tamizaje(cur, id_paciente)
            id_medico = current_user.id_medico
            if not id_medico and not current_user.is_admin:
                flash("Su usuario no está vinculado a un médico.", "error")
                return redirect(url_for("seguimiento_diabetes", id_paciente=id_paciente))
            if not id_medico:
                id_medico = tam_prev["id_medico"] if tam_prev else None
            if id_tamizaje:
                marcar_tamizaje_sospecha(cur, int(id_tamizaje), motivo, id_medico)
            else:
                crear_tamizaje_sospecha(
                    cur,
                    id_paciente,
                    id_medico,
                    paciente["id_clinica"],
                    motivo,
                    int(glucosa) if glucosa.isdigit() else None,
                    float(hba1c) if hba1c else None,
                )
        conn.commit()
    flash("Sospecha de diabetes registrada. Solicite estudios de laboratorio.", "success")
    return redirect(url_for("seguimiento_diabetes", id_paciente=id_paciente))


@app.route("/seguimiento-diabetes/<int:id_paciente>/orden-lab", methods=["POST"])
@login_required
@clinico_required
def seguimiento_orden_lab(id_paciente: int):
    examenes = request.form.getlist("examenes")
    indicaciones = request.form.get("indicaciones", "").strip() or "Panel diabetes: glucosa, HbA1c, curva de tolerancia"
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            if not _paciente_acceso_ok(cur, id_paciente):
                flash("Sin acceso al paciente.", "error")
                return redirect(url_for("historias_list"))
            paciente = _cargar_paciente_pg(cur, id_paciente)
            tam = get_ultimo_tamizaje(cur, id_paciente)
            id_orden = crear_orden_laboratorio(
                cur,
                id_paciente,
                current_user.id_medico or (tam["id_medico"] if tam else None),
                paciente["id_clinica"],
                tam["id_tamizaje"] if tam else None,
                examenes,
                indicaciones,
            )
        conn.commit()
    flash(f"Orden de laboratorio creada (ID {id_orden}). El laboratorio registrará resultados sin emitir diagnóstico.", "success")
    return redirect(url_for("laboratorio_orden", id_orden=id_orden))


@app.route("/seguimiento-diabetes/<int:id_paciente>/diagnostico", methods=["POST"])
@login_required
@clinico_required
def seguimiento_decision_diagnostico(id_paciente: int):
    estado = request.form.get("estado_diagnostico", "").strip().upper()
    id_diagnostico = request.form.get("id_diagnostico", "").strip()
    descripcion = request.form.get("descripcion", "").strip()
    visible = request.form.get("visible_paciente") == "on"
    if estado not in ESTADOS_DIAGNOSTICO:
        flash("Estado de diagnóstico inválido.", "error")
        return redirect(url_for("seguimiento_diabetes", id_paciente=id_paciente))
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            if not _paciente_acceso_ok(cur, id_paciente):
                flash("Sin acceso.", "error")
                return redirect(url_for("historias_list"))
            actualizar_estado_diagnostico(
                cur,
                id_paciente,
                estado,
                current_user.id_medico,
                int(id_diagnostico) if id_diagnostico else None,
                descripcion,
                visible,
            )
        conn.commit()
    flash(f"Diagnóstico actualizado: {estado}.", "success")
    return redirect(url_for("seguimiento_diabetes", id_paciente=id_paciente))


@app.route("/seguimiento-diabetes/<int:id_paciente>/derivar", methods=["POST"])
@login_required
@clinico_required
def seguimiento_crear_derivacion(id_paciente: int):
    motivo = request.form.get("motivo", "").strip() or "Derivación a endocrinología para manejo especializado"
    id_destino = request.form.get("id_medico_destino", "").strip()
    visible = request.form.get("visible_paciente") == "on"
    redirect_to = request.form.get("redirect_to", "").strip()
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            if not _paciente_acceso_ok(cur, id_paciente):
                flash("Sin acceso.", "error")
                return redirect(url_for("historias_list"))
            if not medico_puede_iniciar_flujo(cur, current_user.id_medico, current_user.is_admin):
                flash("Solo médico de cabecera o administrador pueden crear derivaciones.", "error")
                return redirect(url_for("seguimiento_diabetes", id_paciente=id_paciente))
            tam = get_ultimo_tamizaje(cur, id_paciente)
            diags = listar_diagnosticos_flujo(cur, id_paciente)
            id_diag = diags[0][0] if diags else None
            id_deriv = crear_derivacion(
                cur,
                id_paciente,
                current_user.id_medico,
                int(id_destino) if id_destino else None,
                tam["id_tamizaje"] if tam else None,
                id_diag,
                motivo,
                visible,
            )
        conn.commit()
    flash(f"Derivación #{id_deriv} registrada.", "success")
    if redirect_to == "analisis":
        ch_id = request.form.get("ch_id", "").strip()
        if ch_id:
            return redirect(url_for("analisis_paciente", paciente=ch_id))
    return redirect(url_for("seguimiento_diabetes", id_paciente=id_paciente))


@app.route("/derivaciones")
@login_required
@role_required("admin", "medico")
def derivaciones_list():
    if not (
        current_user.is_admin
        or current_user.has_perm("derivaciones", "LEER")
    ):
        flash("No tienes permiso para ver derivaciones.", "error")
        return redirect(url_for("index"))
    vista = request.args.get("vista", "").strip().lower()
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            es_endo = medico_es_endocrino(cur, current_user.id_medico)
            if not vista:
                if es_endo and current_user.id_medico and not current_user.is_admin:
                    vista = "recibidas"
                elif current_user.id_medico and not current_user.is_admin:
                    vista = "creadas"
                else:
                    vista = "todas"
            if current_user.is_admin:
                rows = listar_derivaciones(cur)
            elif vista == "recibidas" and current_user.id_medico:
                rows = listar_derivaciones_recibidas(
                    cur, current_user.id_medico, current_user.id_clinica
                )
            elif vista == "creadas" and current_user.id_medico:
                rows = listar_derivaciones_creadas(cur, current_user.id_medico)
            elif es_endo and current_user.id_medico:
                rows = listar_derivaciones_recibidas(
                    cur, current_user.id_medico, current_user.id_clinica
                )
            elif current_user.id_medico:
                rows = listar_derivaciones_creadas(cur, current_user.id_medico)
            elif current_user.id_clinica:
                rows = listar_derivaciones(cur, id_clinica=current_user.id_clinica)
            else:
                rows = listar_derivaciones(cur)
            es_endo_flag = es_endo
    return render_template(
        "derivaciones.html",
        rows=rows,
        es_endocrino=es_endo_flag,
        vista=vista,
    )


@app.route("/derivaciones/<int:id_derivacion>/estado", methods=["POST"])
@login_required
@clinico_required
def derivaciones_cambiar_estado(id_derivacion: int):
    if not (
        current_user.is_admin
        or current_user.has_perm("derivaciones", "EDITAR")
    ):
        flash("Sin permiso para gestionar derivaciones.", "error")
        return redirect(url_for("derivaciones_list", vista=request.args.get("vista", "")))
    nuevo_estado = request.form.get("estado", "").strip().upper()
    notas = request.form.get("notas_atencion", "").strip()
    vista = request.form.get("vista", request.args.get("vista", ""))
    if nuevo_estado not in ("ACEPTADA", "ATENDIDA", "RECHAZADA"):
        flash("Estado inválido.", "error")
        return redirect(url_for("derivaciones_list", vista=vista))
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id_medico_destino, id_paciente, estado FROM derivaciones "
                "WHERE id_derivacion = %s FOR UPDATE",
                (id_derivacion,),
            )
            row = cur.fetchone()
            # Mismo mensaje si no existe o es de otro ámbito (no revela datos ajenos).
            if not row or (not current_user.is_admin and not _paciente_acceso_ok(cur, row[1])):
                flash("Derivación no encontrada o fuera de tu ámbito.", "error")
                return redirect(url_for("derivaciones_list", vista=vista))
            if (
                not current_user.is_admin
                and row[0]
                and row[0] != current_user.id_medico
            ):
                flash("Esta derivación no está asignada a usted.", "error")
                return redirect(url_for("derivaciones_list", vista=vista))
            import diabetes_flujo as dfl

            if nuevo_estado not in dfl.TRANSICIONES_DERIVACION.get(row[2], set()):
                flash(f"Una derivación {row[2].lower()} no puede pasar a {nuevo_estado.lower()}.", "error")
                return redirect(url_for("derivaciones_list", vista=vista))
            if (not row[0] and not current_user.is_admin
                    and not medico_es_endocrino(cur, current_user.id_medico)):
                flash("Solo un endocrinólogo puede aceptar o rechazar una derivación sin asignar.", "error")
                return redirect(url_for("derivaciones_list", vista=vista))
            cur.execute(
                """
                UPDATE derivaciones
                SET estado = %s, notas_atencion = COALESCE(%s, notas_atencion),
                    fecha_atencion = CASE WHEN %s = 'ATENDIDA' THEN CURRENT_DATE ELSE fecha_atencion END,
                    id_medico_destino = CASE
                        WHEN %s = 'ACEPTADA' THEN COALESCE(id_medico_destino, %s)
                        ELSE id_medico_destino
                    END
                WHERE id_derivacion = %s
                """,
                (
                    nuevo_estado,
                    notas or None,
                    nuevo_estado,
                    nuevo_estado,
                    current_user.id_medico or None,
                    id_derivacion,
                ),
            )
        conn.commit()
        _registrar_auditoria(conn, current_user.id_usuario, "EDITAR", "derivaciones", id_derivacion,
                             f"Derivación {row[2]} → {nuevo_estado}",
                             datos_anteriores={"estado": row[2]}, datos_nuevos={"estado": nuevo_estado})
    flash(f"Derivación marcada como {nuevo_estado.lower()}." +
          (" La derivación queda cerrada." if nuevo_estado in ("ATENDIDA", "RECHAZADA") else ""), "success")
    if nuevo_estado == "ATENDIDA" and row:
        return redirect(url_for("seguimiento_diabetes", id_paciente=row[1]))
    return redirect(url_for("derivaciones_list", vista=vista))


@app.route("/derivaciones/<int:id_derivacion>/valoracion", methods=["POST"])
@login_required
@clinico_required
def derivaciones_valoracion(id_derivacion: int):
    if not (
        current_user.is_admin
        or current_user.has_perm("derivaciones", "EDITAR")
    ):
        flash("Sin permiso para registrar valoración.", "error")
        return redirect(url_for("derivaciones_list"))
    valoracion = request.form.get("valoracion", "").strip()
    confirmar = request.form.get("confirmar_diagnostico") == "on"
    descripcion = request.form.get("descripcion_diag", "").strip() or None
    vista = request.form.get("vista", "recibidas")
    if not valoracion:
        flash("Ingrese la valoración especializada.", "error")
        return redirect(url_for("derivaciones_list", vista=vista))
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            deriv = obtener_derivacion(cur, id_derivacion)
            if not deriv or (not current_user.is_admin
                             and not _paciente_acceso_ok(cur, deriv["id_paciente"])):
                flash("Derivación no encontrada o fuera de tu ámbito.", "error")
                return redirect(url_for("derivaciones_list", vista=vista))
            if (
                not current_user.is_admin
                and deriv["id_medico_destino"]
                and deriv["id_medico_destino"] != current_user.id_medico
            ):
                flash("Esta derivación no está asignada a usted.", "error")
                return redirect(url_for("derivaciones_list", vista=vista))
            if not current_user.is_admin and not medico_es_endocrino(cur, current_user.id_medico):
                flash("La valoración especializada la registra un endocrinólogo.", "error")
                return redirect(url_for("derivaciones_list", vista=vista))
            if deriv["estado"] not in ("ACEPTADA", "PENDIENTE"):
                flash("Solo se puede valorar una derivación aceptada o pendiente.", "error")
                return redirect(url_for("derivaciones_list", vista=vista))
            if deriv["estado"] == "PENDIENTE":
                cur.execute(
                    """
                    UPDATE derivaciones
                    SET estado = 'ACEPTADA',
                        id_medico_destino = COALESCE(id_medico_destino, %s)
                    WHERE id_derivacion = %s
                    """,
                    (current_user.id_medico, id_derivacion),
                )
            registrar_valoracion_endocrino(
                cur,
                id_derivacion,
                current_user.id_medico,
                valoracion,
                confirmar_diagnostico=confirmar,
                descripcion_diag=descripcion,
            )
        conn.commit()
        _registrar_auditoria(conn, current_user.id_usuario, "EDITAR", "derivaciones", id_derivacion,
                             "Valoración especializada registrada (derivación atendida)",
                             datos_anteriores={"estado": deriv["estado"]},
                             datos_nuevos={"estado": "ATENDIDA", "confirma_diagnostico": confirmar})
    flash("Valoración endocrinológica registrada. La derivación queda cerrada (atendida).", "success")
    return redirect(url_for("derivaciones_list", vista=vista))


@app.route("/laboratorio/orden/<int:id_orden>")
@login_required
@role_required("admin", "medico")
def laboratorio_orden(id_orden: int):
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT o.id_orden, o.numero_orden, o.fecha_orden, o.estado, o.indicaciones,
                       p.codigo_paciente, p.nombres, p.apellidos, p.id_paciente, o.id_clinica
                FROM ordenes_laboratorio o
                JOIN pacientes p ON p.id_paciente = o.id_paciente
                WHERE o.id_orden = %s
                """,
                (id_orden,),
            )
            orden = cur.fetchone()
            if not orden or not _orden_lab_accesible(cur, orden[8], orden[9]):
                # Mismo mensaje si no existe o es ajena: no revela qué órdenes existen.
                flash("Orden no encontrada o fuera de tu ámbito.", "error")
                return redirect(url_for("laboratorio_list"))
            cur.execute(
                """
                SELECT d.id_detalle, tel.codigo, tel.nombre, r.valor_numerico, r.id_resultado
                FROM orden_examen_detalle d
                JOIN cat_tipo_examen_lab tel ON tel.id_tipo_examen = d.id_tipo_examen
                LEFT JOIN resultados_laboratorio r ON r.id_detalle = d.id_detalle
                WHERE d.id_orden = %s
                ORDER BY tel.codigo
                """,
                (id_orden,),
            )
            detalles = cur.fetchall()
    return render_template(
        "laboratorio_orden.html",
        orden=orden,
        detalles=detalles,
    )


def _orden_lab_accesible(cur, id_paciente, id_clinica_orden) -> bool:
    """Ver o registrar una orden: admin global (supervisión, solo lectura por
    las reglas clínicas), o personal clínico cuyo espacio activo es la
    institución de la orden y cuyo ámbito incluye al paciente."""
    if current_user.is_admin:
        return True
    if not current_user.id_clinica or int(id_clinica_orden or 0) != int(current_user.id_clinica):
        return False
    return _paciente_acceso_ok(cur, id_paciente)


@app.route("/laboratorio/orden/<int:id_orden>/resultados", methods=["POST"])
@login_required
@clinico_required
def laboratorio_registrar_resultados(id_orden: int):
    """Registra resultados de una orden. Valida en el servidor (también ante
    solicitudes directas): la orden existe, pertenece al espacio activo del
    médico, su paciente está en su ámbito, los exámenes son de ESA orden y los
    valores son posibles. No sobrescribe resultados ya registrados."""
    import diabetes_flujo as dfl

    valores = {}
    for key, val in request.form.items():
        if key.startswith("valor_") and val.strip():
            try:
                valores[int(key.replace("valor_", ""))] = float(val.replace(",", "."))
            except ValueError:
                flash("Los resultados deben ser números.", "error")
                return redirect(url_for("laboratorio_orden", id_orden=id_orden))
    if not valores:
        flash("Ingrese al menos un resultado numérico.", "error")
        return redirect(url_for("laboratorio_orden", id_orden=id_orden))
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id_paciente, id_clinica, estado FROM ordenes_laboratorio "
                        "WHERE id_orden = %s FOR UPDATE", (id_orden,))
            fila = cur.fetchone()
            if not fila or not _orden_lab_accesible(cur, fila[0], fila[1]):
                conn.rollback()
                flash("Orden no encontrada o fuera de tu ámbito. No se guardó nada.", "error")
                return redirect(url_for("laboratorio_list"))
            try:
                res = dfl.registrar_resultados_orden(cur, id_orden, valores, current_user.id_usuario)
            except dfl.ResultadoInvalido as e:
                conn.rollback()
                flash(str(e), "error")
                return redirect(url_for("laboratorio_orden", id_orden=id_orden))
        conn.commit()
        if res["registrados"]:
            _registrar_auditoria(conn, current_user.id_usuario, "CREAR", "resultados_laboratorio", id_orden,
                                 f"Resultados de la orden {id_orden}", datos_nuevos={"resultados": res["registrados"]})
    partes = []
    if res["registrados"]:
        partes.append(f"{len(res['registrados'])} resultado(s) registrados. El médico tratante debe "
                      "interpretarlos; el laboratorio no emite diagnóstico.")
    if res["ya_tenian"]:
        partes.append("Ya tenían resultado y no se cambiaron: " + ", ".join(res["ya_tenian"]) +
                      ". Un resultado registrado no se sobrescribe.")
    flash(" ".join(partes), "success" if res["registrados"] else "warning")
    return redirect(url_for("seguimiento_diabetes", id_paciente=fila[0]))


@app.route("/mi-salud/derivaciones")
@login_required
def portal_derivaciones():
    guard = _portal_guard()
    if guard is not None:
        return guard
    id_pac = _id_paciente_actual()
    rows = []
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            try:
                if _pg_table_exists(cur, "derivaciones"):
                    cur.execute(
                        """
                        SELECT d.fecha_derivacion, d.motivo, d.estado,
                               mo.nombre, md.nombre, d.visible_paciente, d.notas_atencion
                        FROM derivaciones d
                        LEFT JOIN medicos mo ON mo.id_medico = d.id_medico_origen
                        LEFT JOIN medicos md ON md.id_medico = d.id_medico_destino
                        WHERE d.id_paciente = %s AND d.visible_paciente = TRUE
                        ORDER BY d.fecha_derivacion DESC
                        """,
                        (id_pac,),
                    )
                    rows = cur.fetchall()
            except Exception:
                _portal_db_error(conn, "derivaciones")
                rows = []
    return render_template("portal_derivaciones.html", rows=rows)


# ─────────────────────────────────────────
# HOSPITAL — Lab / Farmacia / Citas
# ─────────────────────────────────────────


@app.route("/laboratorio")
@login_required
@role_required("admin", "medico")
def laboratorio_list():
    q = request.args.get("q", "").strip()
    try:
        page = max(1, int(request.args.get("page", 1)))
    except (ValueError, TypeError):
        page = 1
    page_size = 50
    offset = (page - 1) * page_size
    clauses = ["1=1"]
    params = []
    if not current_user.is_admin:
        # Personal no global: solo su espacio activo (sin espacio, nada).
        clauses.append("o.id_clinica = %s")
        params.append(current_user.id_clinica or 0)
    if q:
        clauses.append(
            "(o.numero_orden ILIKE %s OR p.codigo_paciente ILIKE %s OR p.nombres ILIKE %s)"
        )
        like = f"%{q}%"
        params.extend([like, like, like])
    where = "WHERE " + " AND ".join(clauses)

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(f"SELECT COUNT(*) FROM ordenes_laboratorio o JOIN pacientes p ON o.id_paciente=p.id_paciente {where}", params)
            total = cur.fetchone()[0]
            cur.execute(
                f"""
                SELECT o.numero_orden, p.nombres, p.apellidos, p.codigo_paciente,
                       m.nombre, o.fecha_orden, o.prioridad, o.estado,
                       (SELECT COUNT(*) FROM orden_examen_detalle d WHERE d.id_orden = o.id_orden),
                       o.id_orden
                FROM ordenes_laboratorio o
                JOIN pacientes p ON o.id_paciente = p.id_paciente
                LEFT JOIN medicos m ON o.id_medico = m.id_medico
                {where}
                ORDER BY o.fecha_orden DESC
                LIMIT %s OFFSET %s
                """,
                params + [page_size, offset],
            )
            rows = cur.fetchall()
            cur.execute("SELECT COUNT(*) FROM ordenes_laboratorio")
            n_ord = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM resultados_laboratorio")
            n_res = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM resultados_laboratorio WHERE flag_anormal = TRUE")
            n_abn = cur.fetchone()[0]

    return render_template(
        "laboratorio.html",
        rows=rows,
        q=q,
        page=page,
        total_pages=max(1, math.ceil(total / page_size)),
        stats={"ordenes": n_ord, "resultados": n_res, "anormales": n_abn},
    )


@app.route("/farmacia")
@login_required
@role_required("admin", "medico")
def farmacia_list():
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM prescripciones")
            n_rx = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM recetas")
            n_rec = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM alertas_clinicas WHERE atendida = FALSE")
            n_al = cur.fetchone()[0]
            cur.execute(
                """
                SELECT p.nombres, p.apellidos, med.nombre_generico, pr.dosis, pr.frecuencia,
                       m.nombre, pr.estado, r.numero_receta
                FROM prescripciones pr
                JOIN pacientes p ON pr.id_paciente = p.id_paciente
                JOIN medicamentos med ON pr.id_medicamento = med.id_medicamento
                LEFT JOIN medicos m ON pr.id_medico = m.id_medico
                LEFT JOIN recetas r ON r.id_prescripcion = pr.id_prescripcion
                ORDER BY pr.id_prescripcion DESC
                LIMIT 100
                """
            )
            rows = cur.fetchall()
            cur.execute(
                """
                SELECT c.nombre, med.nombre_generico, i.lote, i.stock, i.stock_minimo, i.fecha_vencimiento
                FROM inventario_farmacia i
                JOIN clinicas c ON i.id_clinica = c.id_clinica
                JOIN medicamentos med ON i.id_medicamento = med.id_medicamento
                ORDER BY c.id_clinica, med.nombre_generico
                LIMIT 50
                """
            )
            inventario = cur.fetchall()

    return render_template(
        "farmacia.html",
        rows=rows,
        inventario=inventario,
        stats={"prescripciones": n_rx, "recetas": n_rec, "alertas": n_al},
    )


@app.route("/citas")
@login_required
@role_required("admin", "medico", "admin_clinica")
def citas_list():
    estado = request.args.get("estado", "").strip()
    try:
        page = max(1, int(request.args.get("page", 1)))
    except (ValueError, TypeError):
        page = 1
    page_size = 50
    offset = (page - 1) * page_size
    clauses = ["1=1"]
    params = []
    # Ámbito (Fase 3 · roles): admin global ve todo (supervisión, solo
    # lectura); médico, su agenda; admin de clínica, la agenda de su clínica
    # (antes veía las citas de TODAS las clínicas). Con varios roles se suman.
    if not current_user.is_admin:
        alcance = []
        if current_user.is_medico and getattr(current_user, "id_medico", 0):
            alcance.append("ci.id_medico = %s")
            params.append(current_user.id_medico)
        if current_user.is_admin_clinica and current_user.id_clinica:
            alcance.append("ci.id_clinica = %s")
            params.append(current_user.id_clinica)
        clauses.append("(" + " OR ".join(alcance) + ")" if alcance else "0 = 1")
    if estado:
        clauses.append("ci.id_estado_cita = %s")
        params.append(int(estado))
    where = "WHERE " + " AND ".join(clauses)

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(f"SELECT COUNT(*) FROM citas ci {where}", params)
            total = cur.fetchone()[0]
            med_join, med_col = _citas_medico_sql(cur)
            cli_join, cli_col = _citas_clinica_sql(cur)
            cur.execute(
                f"""
                SELECT ci.id_cita, ci.fecha_hora, p.id_paciente, p.nombres, p.apellidos,
                       COALESCE(g.codigo, ''), {med_col}, {cli_col},
                       e.nombre, e.codigo, ci.motivo
                FROM citas ci
                JOIN pacientes p ON ci.id_paciente = p.id_paciente
                LEFT JOIN cat_genero g ON p.id_genero = g.id_genero
                {med_join}
                {cli_join}
                LEFT JOIN cat_estado_cita e ON ci.id_estado_cita = e.id_estado_cita
                {where}
                ORDER BY ci.fecha_hora DESC
                LIMIT %s OFFSET %s
                """,
                params + [page_size, offset],
            )
            raw_rows = cur.fetchall()
            rows = []
            for r in raw_rows:
                nom, ape = nombre_paciente_display(r[2], r[3], r[4], r[5])
                rows.append(
                    (r[0], r[1], nom, ape, r[6], r[7], r[8], r[9], r[10])
                )
            cur.execute(
                "SELECT id_estado_cita, nombre FROM cat_estado_cita ORDER BY id_estado_cita"
            )
            estados = cur.fetchall()

            # Stats del mismo alcance (mis citas / todas)
            def _count_codigo(codigo):
                cur.execute(
                    f"""
                    SELECT COUNT(*) FROM citas ci
                    JOIN cat_estado_cita e ON ci.id_estado_cita = e.id_estado_cita
                    {where} AND e.codigo = %s
                    """,
                    params + [codigo],
                )
                return cur.fetchone()[0]

            n_total = total
            n_prog = _count_codigo("PROG") + _count_codigo("CONF")
            n_aten = _count_codigo("ATEN")
            n_noas = _count_codigo("NOAS")
            n_canc = _count_codigo("CANC")

            # Opciones del formulario de nueva cita según quién agenda.
            solo_medico = (roles_acceso.puede_actuar_como_medico(current_user)
                           and not roles_acceso.es_admin_clinica(current_user))
            medicos_opts = _medicos_opts(cur, solo_medico=solo_medico)
            if roles_acceso.es_admin_clinica(current_user):
                medicos_opts = [m for m in medicos_opts
                                if roles_acceso.medico_trabaja_en(cur, m[0], current_user.id_clinica)]
            clinicas_opts = _clinicas_opts(cur)
            if not current_user.is_admin:
                # El espacio ACTIVO (consultorio o institución afiliada). Antes
                # se filtraba la lista de instituciones y, para un médico
                # independiente, quedaba vacía: no se podía guardar la cita.
                clinicas_opts = _espacio_activo_opcion(cur)

    return render_template(
        "citas.html",
        rows=rows,
        hoy=datetime.now().date(),
        estados=estados,
        estado=estado,
        page=page,
        total_pages=max(1, math.ceil(total / page_size) if total else 1),
        stats={
            "total": n_total,
            "programadas": n_prog,
            "atendidas": n_aten,
            "no_asistio": n_noas,
            "canceladas": n_canc,
        },
        medicos_opts=medicos_opts,
        clinicas_opts=clinicas_opts,
        solo_mis_citas=solo_medico and bool(getattr(current_user, "id_medico", 0)),
    )


@app.route("/citas/buscar-pacientes")
@login_required
@role_required("admin", "medico", "admin_clinica")
def citas_buscar_pacientes():
    q = (request.args.get("q") or "").strip()
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            sql = (
                "SELECT p.id_paciente, p.codigo_paciente, p.nombres, p.apellidos, "
                "COALESCE(g.codigo, '') "
                "FROM pacientes p "
                "LEFT JOIN cat_genero g ON p.id_genero = g.id_genero "
                "WHERE p.activo = TRUE"
            )
            params: list = []
            # Solo pacientes de la clínica o espacio activo (los pacientes sin
            # clínica solo los ve el personal global; ver ambitos.py).
            if not current_user.is_admin:
                sql += " AND p.id_clinica = %s"
                params.append(current_user.id_clinica or 0)
            if q:
                like = f"%{q}%"
                sql += (
                    " AND (p.nombres ILIKE %s OR p.apellidos ILIKE %s "
                    "OR p.codigo_paciente ILIKE %s "
                    "OR CAST(p.id_paciente AS TEXT) ILIKE %s "
                    "OR CAST(COALESCE(p.id_registro_tamizaje, 0) AS TEXT) ILIKE %s)"
                )
                params.extend([like, like, like, like, like])
            sql += " ORDER BY p.id_paciente DESC LIMIT 50"
            cur.execute(sql, params)
            todos = cur.fetchall()

    resultados = []
    for pid, codigo, nombres, apellidos, genero in todos:
        nom, ape = nombre_paciente_display(pid, nombres, apellidos, genero)
        etiqueta = f"{nom} {ape}".strip() or codigo
        resultados.append(
            {
                "id": pid,
                "codigo": codigo,
                "nombre": etiqueta,
                "label": f"{etiqueta} ({codigo})",
            }
        )
    return jsonify(resultados)


@app.route("/citas/crear", methods=["POST"])
@login_required
@agenda_required
def citas_crear():
    from datetime import datetime as dt

    try:
        id_paciente = int(request.form["id_paciente"])
        id_medico = int(request.form["id_medico"])
        id_clinica = int(request.form["id_clinica"])
        fecha_hora = dt.strptime(
            request.form.get("fecha_hora", "").strip(), "%Y-%m-%dT%H:%M"
        )
    except (KeyError, TypeError, ValueError):
        flash("Datos de la cita incompletos o inválidos.", "error")
        return redirect(url_for("citas_list"))

    motivo = (request.form.get("motivo") or "").strip() or None
    notas = (request.form.get("notas") or "").strip() or None
    try:
        id_estado = int(request.form.get("id_estado_cita") or 0)
    except (TypeError, ValueError):
        id_estado = 0

    # Fase 3 · roles: el médico agenda en SU agenda y en su espacio activo;
    # el admin de clínica, en su clínica y con médicos que trabajan en ella.
    # El paciente debe pertenecer a esa clínica. El estado inicial siempre es
    # programada o confirmada (no se puede crear una cita ya "atendida").
    if roles_acceso.puede_actuar_como_medico(current_user) and (
            not current_user.is_admin_clinica or id_medico == current_user.id_medico):
        id_clinica = current_user.id_clinica
        id_medico = current_user.id_medico
    else:
        id_clinica = current_user.id_clinica

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id_clinica FROM pacientes WHERE id_paciente = %s AND activo = TRUE",
                        (id_paciente,))
            fila_pac = cur.fetchone()
            if not fila_pac or fila_pac[0] != id_clinica:
                flash("El paciente no pertenece a tu clínica o espacio de trabajo.", "error")
                return redirect(url_for("citas_list"))
            if not roles_acceso.medico_trabaja_en(cur, id_medico, id_clinica):
                flash("El médico elegido no trabaja en tu clínica.", "error")
                return redirect(url_for("citas_list"))
            if fecha_hora.date() < datetime.now().date():
                flash("No se puede agendar una cita en una fecha pasada.", "error")
                return redirect(url_for("citas_list"))
            choque = _cita_choca(cur, id_medico, fecha_hora)
            if choque:
                flash(choque, "error")
                return redirect(url_for("citas_list"))
            if id_estado:
                cur.execute("SELECT codigo FROM cat_estado_cita WHERE id_estado_cita = %s",
                            (id_estado,))
                fila_est = cur.fetchone()
                if not fila_est or fila_est[0] not in ("PROG", "CONF"):
                    id_estado = 0
            if not id_estado:
                cur.execute(
                    "SELECT id_estado_cita FROM cat_estado_cita WHERE codigo = 'PROG'"
                )
                row = cur.fetchone()
                id_estado = row[0] if row else None
            try:
                nom_med = _nombre_medico_lookup(cur, id_medico)
                cur.execute(
                    """
                    INSERT INTO citas
                      (id_paciente, id_medico, id_clinica, id_estado_cita,
                       fecha_hora, motivo, notas)
                    VALUES (%s,%s,%s,%s,%s,%s,%s)
                    """,
                    (
                        id_paciente,
                        id_medico,
                        id_clinica,
                        id_estado,
                        fecha_hora,
                        motivo,
                        notas,
                    ),
                )
                conn.commit()
                _notificar_paciente(
                    conn,
                    id_paciente,
                    "CITA",
                    "Nueva cita agendada",
                    f"Tienes una cita con {nom_med} el {fecha_hora.strftime('%d/%m/%Y %H:%M')}. "
                    "Consulta los detalles en Mi salud → Mis citas.",
                    "/mi-salud/citas",
                )
            except Exception as e:
                conn.rollback()
                flash(f"No se pudo crear la cita: {e}", "error")
                return redirect(url_for("citas_list"))

    flash("Cita agendada correctamente.", "success")
    return redirect(url_for("citas_list"))


def _cita_puede_gestionar(cur, id_cita):
    """Devuelve (id_clinica, id_medico, codigo_estado) o None si no existe.
    Valida permisos del usuario actual."""
    cur.execute(
        """
        SELECT ci.id_clinica, ci.id_medico, e.codigo
        FROM citas ci
        JOIN cat_estado_cita e ON ci.id_estado_cita = e.id_estado_cita
        WHERE ci.id_cita = %s
        """,
        (id_cita,),
    )
    row = cur.fetchone()
    if not row:
        return None
    id_clinica, id_medico, codigo = row
    if current_user.is_admin:
        return row
    if current_user.is_medico:
        if getattr(current_user, "id_medico", 0):
            if id_medico != current_user.id_medico:
                return False
        elif current_user.id_clinica and id_clinica != current_user.id_clinica:
            return False
        return row
    return False


@app.route("/citas/<int:id_cita>/estado", methods=["POST"])
@login_required
@agenda_required
def citas_cambiar_estado(id_cita):
    """Confirmar (PROG→CONF) o cerrar (ATEN / NOAS / CANC) una cita.
    Reglas en roles_acceso.TRANSICIONES_CITA; la fila se bloquea para que dos
    cambios simultáneos no se pisen."""
    nuevo = (request.form.get("estado") or "").strip().upper()
    if nuevo not in roles_acceso.TRANSICIONES_CITA:
        flash("Estado no válido.", "error")
        return redirect(url_for("citas_list"))

    etiquetas = {
        "CONF": "confirmada",
        "ATEN": "atendida",
        "NOAS": "no asistió",
        "CANC": "cancelada",
    }

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT ci.id_cita, ci.id_paciente, ci.id_medico, ci.id_clinica,
                       ci.motivo, e.codigo, (ci.fecha_hora::date <= CURRENT_DATE)
                FROM citas ci
                JOIN cat_estado_cita e ON e.id_estado_cita = ci.id_estado_cita
                WHERE ci.id_cita = %s
                FOR UPDATE OF ci
                """,
                (id_cita,),
            )
            cita_row = cur.fetchone()
            if not cita_row:
                flash("Cita no encontrada.", "error")
                return redirect(url_for("citas_list"))
            _, id_paciente, id_medico_c, id_clinica_c, motivo_c, codigo, ya_llego = cita_row
            nombres_estado = {"PROG": "programada", "CONF": "confirmada", "ATEN": "atendida",
                              "NOAS": "no asistió", "CANC": "cancelada"}
            if codigo in ("ATEN", "NOAS", "CANC"):
                flash(f"La cita ya está cerrada ({nombres_estado[codigo]}). No se cambió nada.", "info")
                return redirect(url_for("citas_list"))
            if codigo not in roles_acceso.TRANSICIONES_CITA[nuevo]:
                flash(f"Una cita {nombres_estado.get(codigo, codigo)} no puede pasar a "
                      f"«{etiquetas[nuevo]}».", "error")
                return redirect(url_for("citas_list"))
            if nuevo in roles_acceso.REQUIEREN_FECHA_LLEGADA and not ya_llego:
                flash("Esa cita aún no ha llegado: no se puede registrar como atendida ni como "
                      "inasistencia antes de su fecha. Si no se realizará, cancélala.", "error")
                return redirect(url_for("citas_list"))
            # Fase 3 · roles: el médico cierra SUS citas (incluida "atendida");
            # el admin de clínica solo cancela o marca inasistencia en su
            # clínica. El admin global no cambia citas (agenda_required).
            es_suya = (roles_acceso.puede_actuar_como_medico(current_user)
                       and id_medico_c == current_user.id_medico)
            es_de_su_clinica = (roles_acceso.es_admin_clinica(current_user)
                                and id_clinica_c == current_user.id_clinica)
            permitido = ((es_suya and nuevo in roles_acceso.ESTADOS_CITA_MEDICO)
                         or (es_de_su_clinica and nuevo in roles_acceso.ESTADOS_CITA_ADMIN_CLINICA))
            if not permitido:
                if es_de_su_clinica and nuevo == "ATEN":
                    flash("Marcar una cita como atendida le corresponde al médico.", "error")
                else:
                    flash("No tienes permiso para modificar esta cita.", "error")
                return redirect(url_for("citas_list"))
            cur.execute(
                "SELECT id_estado_cita FROM cat_estado_cita WHERE codigo = %s",
                (nuevo,),
            )
            est = cur.fetchone()
            if not est:
                flash(f"Estado «{nuevo}» no configurado en catálogo.", "error")
                return redirect(url_for("citas_list"))
            cur.execute(
                "UPDATE citas SET id_estado_cita = %s WHERE id_cita = %s",
                (est[0], id_cita),
            )
            seguimiento_msg = None
            if nuevo == "ATEN":
                prog = programar_seguimiento_post_cita(
                    cur, id_cita, id_paciente, id_medico_c, id_clinica_c, motivo_c
                )
                if prog:
                    nueva_id, dias = prog
                    seguimiento_msg = (
                        f" Siguiente control programado en {dias} días (cita #{nueva_id})."
                    )
                    _notificar_paciente(
                        conn,
                        id_paciente,
                        "CITA",
                        "Seguimiento diabetes agendado",
                        f"Tu próximo control quedó programado para dentro de {dias} días. "
                        "Revísalo en Mi salud → Mis citas.",
                        "/mi-salud/citas",
                    )
            conn.commit()
            _registrar_auditoria(
                conn, current_user.id_usuario, "CAMBIAR_ESTADO_CITA", "citas",
                id_cita, f"Cita {id_cita}: {codigo} → {nuevo}",
                datos_anteriores={"estado": codigo},
                datos_nuevos={"estado": nuevo},
            )
    flash(f"Cita marcada como {etiquetas[nuevo]}.{seguimiento_msg or ''}", "success")
    return redirect(url_for("citas_list"))


MARGEN_CITA_MIN = 30


def _cita_choca(cur, id_medico, fecha_hora, excluir=None):
    """Explicación si el médico ya tiene otra cita pendiente a menos de 30 min.
    Bloquea por médico (transacción) para que dos altas simultáneas no se crucen."""
    cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"dc_agenda:{int(id_medico)}",))
    cur.execute(
        """
        SELECT ci.fecha_hora FROM citas ci JOIN cat_estado_cita e USING (id_estado_cita)
        WHERE ci.id_medico = %s AND e.codigo IN ('PROG', 'CONF')
          AND ci.fecha_hora > %s - make_interval(mins => %s)
          AND ci.fecha_hora < %s + make_interval(mins => %s)
          AND (%s::int IS NULL OR ci.id_cita <> %s)
        ORDER BY ci.fecha_hora LIMIT 1
        """,
        (id_medico, fecha_hora, MARGEN_CITA_MIN, fecha_hora, MARGEN_CITA_MIN, excluir, excluir),
    )
    r = cur.fetchone()
    if r:
        return (f"El médico ya tiene una cita pendiente el {r[0]:%d/%m/%Y a las %H:%M}. "
                f"Deja al menos {MARGEN_CITA_MIN} minutos entre citas.")
    return None


@app.route("/citas/<int:id_cita>/reprogramar", methods=["POST"])
@login_required
@agenda_required
def citas_reprogramar(id_cita):
    """Cambia fecha/hora y motivo de una cita pendiente. Una cita confirmada
    vuelve a «programada» (hay que confirmar la nueva fecha). Queda en la
    auditoría con el antes y el después, y se avisa al paciente."""
    from datetime import datetime as dt

    try:
        nueva = dt.strptime(request.form.get("fecha_hora", "").strip(), "%Y-%m-%dT%H:%M")
    except ValueError:
        flash("Indica una fecha y hora válidas.", "error")
        return redirect(url_for("citas_list"))
    motivo = (request.form.get("motivo") or "").strip()[:500] or None
    if nueva.date() < datetime.now().date():
        flash("La nueva fecha no puede estar en el pasado.", "error")
        return redirect(url_for("citas_list"))
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT ci.id_paciente, ci.id_medico, ci.id_clinica, ci.fecha_hora, ci.motivo, e.codigo
                   FROM citas ci JOIN cat_estado_cita e USING (id_estado_cita)
                   WHERE ci.id_cita = %s FOR UPDATE OF ci""", (id_cita,))
            fila = cur.fetchone()
            if not fila:
                flash("Cita no encontrada.", "error")
                return redirect(url_for("citas_list"))
            id_paciente, id_medico_c, id_clinica_c, fecha_ant, motivo_ant, codigo = fila
            es_suya = (roles_acceso.puede_actuar_como_medico(current_user)
                       and id_medico_c == current_user.id_medico)
            de_su_clinica = (roles_acceso.es_admin_clinica(current_user)
                             and id_clinica_c == current_user.id_clinica)
            if not (es_suya or de_su_clinica):
                conn.rollback()
                flash("No tienes permiso para modificar esta cita.", "error")
                return redirect(url_for("citas_list"))
            if codigo not in ("PROG", "CONF"):
                conn.rollback()
                flash("Solo se reprograman citas pendientes (programadas o confirmadas).", "error")
                return redirect(url_for("citas_list"))
            motivo = motivo if motivo is not None else motivo_ant
            if nueva == fecha_ant and motivo == motivo_ant:
                conn.rollback()
                flash("No había cambios que guardar.", "info")
                return redirect(url_for("citas_list"))
            choque = _cita_choca(cur, id_medico_c, nueva, excluir=id_cita)
            if choque:
                conn.rollback()
                flash(choque, "error")
                return redirect(url_for("citas_list"))
            cur.execute(
                "UPDATE citas SET fecha_hora = %s, motivo = %s, id_estado_cita = "
                "(SELECT id_estado_cita FROM cat_estado_cita WHERE codigo = 'PROG') WHERE id_cita = %s",
                (nueva, motivo, id_cita))
        conn.commit()
        _registrar_auditoria(
            conn, current_user.id_usuario, "REPROGRAMAR_CITA", "citas", id_cita,
            f"Cita {id_cita} reprogramada",
            datos_anteriores={"fecha_hora": fecha_ant.isoformat() if fecha_ant else None,
                              "motivo": motivo_ant, "estado": codigo},
            datos_nuevos={"fecha_hora": nueva.isoformat(), "motivo": motivo, "estado": "PROG"})
        _notificar_paciente(conn, id_paciente, "CITA", "Tu cita cambió de fecha",
                            f"Tu cita se reprogramó para el {nueva:%d/%m/%Y a las %H:%M}.",
                            "/mi-salud/citas")
    flash(f"Cita reprogramada para el {nueva:%d/%m/%Y %H:%M}."
          + (" Vuelve a quedar «programada» hasta que el paciente la confirme." if codigo == "CONF" else ""),
          "success")
    return redirect(url_for("citas_list"))


@app.route("/citas/<int:id_cita>/atender", methods=["POST"])
@login_required
@clinico_required
def citas_atender(id_cita):
    """Compatibilidad con formularios antiguos → ATEN."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT ci.id_paciente, ci.id_medico, ci.id_clinica, ci.motivo, e.codigo,
                       (ci.fecha_hora::date <= CURRENT_DATE)
                FROM citas ci
                JOIN cat_estado_cita e ON e.id_estado_cita = ci.id_estado_cita
                WHERE ci.id_cita = %s
                FOR UPDATE OF ci
                """,
                (id_cita,),
            )
            row = cur.fetchone()
            if not row:
                flash("Cita no encontrada.", "error")
                return redirect(url_for("citas_list"))
            id_paciente, id_medico_c, id_clinica_c, motivo_c, codigo, ya_llego = row
            if not ya_llego and codigo in ("PROG", "CONF"):
                flash("Esa cita aún no ha llegado: no se puede registrar como atendida.", "error")
                return redirect(url_for("citas_list"))
            if codigo in ("ATEN", "NOAS", "CANC"):
                flash(f"La cita ya está cerrada ({codigo}).", "info")
                return redirect(url_for("citas_list"))
            if codigo not in ("PROG", "CONF"):
                flash("Solo se pueden actualizar citas programadas o confirmadas.", "error")
                return redirect(url_for("citas_list"))
            info = _cita_puede_gestionar(cur, id_cita)
            if info is False:
                flash("No tienes permiso para modificar esta cita.", "error")
                return redirect(url_for("citas_list"))
            cur.execute(
                "SELECT id_estado_cita FROM cat_estado_cita WHERE codigo = 'ATEN'"
            )
            est = cur.fetchone()
            if not est:
                flash("Estado «Atendida» no configurado en catálogo.", "error")
                return redirect(url_for("citas_list"))
            cur.execute(
                "UPDATE citas SET id_estado_cita = %s WHERE id_cita = %s",
                (est[0], id_cita),
            )
            seguimiento_msg = ""
            prog = programar_seguimiento_post_cita(
                cur, id_cita, id_paciente, id_medico_c, id_clinica_c, motivo_c
            )
            if prog:
                nueva_id, dias = prog
                seguimiento_msg = f" Siguiente control en {dias} días (cita #{nueva_id})."
                _notificar_paciente(
                    conn,
                    id_paciente,
                    "CITA",
                    "Seguimiento diabetes agendado",
                    f"Tu próximo control quedó programado para dentro de {dias} días.",
                    "/mi-salud/citas",
                )
            conn.commit()
    flash(f"Cita marcada como atendida.{seguimiento_msg}", "success")
    return redirect(url_for("citas_list"))


# ─────────────────────────────────────────
# HOSPITAL — Infra / Seguros / Personal / Auditoría / Indicadores
# ─────────────────────────────────────────


# /infraestructura y sus altas/ediciones: rutas_gestion.py (Fase 3).


@app.route("/seguros")
@login_required
@role_required("admin")
def seguros_list():
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM aseguradoras")
            n_a = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM polizas")
            n_p = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM facturas")
            n_f = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM pagos")
            n_pay = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM facturas WHERE estado='pendiente'")
            n_pend = cur.fetchone()[0]
            cur.execute(
                """
                SELECT a.nombre, c.nombre, c.porcentaje_cobertura, a.telefono
                FROM coberturas c
                JOIN aseguradoras a ON c.id_aseguradora = a.id_aseguradora
                ORDER BY a.nombre, c.nombre
                """
            )
            coberturas = cur.fetchall()
            cur.execute(
                """
                SELECT f.id_factura, f.numero_factura, p.nombres, p.apellidos, po.numero_poliza,
                       f.fecha_emision, f.total, f.estado,
                       (SELECT COUNT(*) FROM pagos pg WHERE pg.id_factura = f.id_factura),
                       c.nombre
                FROM facturas f
                LEFT JOIN clinicas c ON c.id_clinica = f.id_clinica
                JOIN pacientes p ON f.id_paciente = p.id_paciente
                LEFT JOIN polizas po ON f.id_poliza = po.id_poliza
                ORDER BY f.fecha_emision DESC, f.id_factura DESC
                LIMIT 80
                """
            )
            facturas = cur.fetchall()
            cur.execute(
                """
                SELECT f.numero_factura, pa.fecha_pago, pa.monto, pa.metodo_pago, pa.referencia
                FROM pagos pa
                JOIN facturas f ON pa.id_factura = f.id_factura
                ORDER BY pa.fecha_pago DESC
                LIMIT 50
                """
            )
            pagos = cur.fetchall()

    return render_template(
        "seguros.html",
        resultado_carga=session.pop("resultado_carga_xml", None),
        coberturas=coberturas,
        facturas=facturas,
        pagos=pagos,
        stats={
            "aseguradoras": n_a,
            "polizas": n_p,
            "facturas": n_f,
            "pagos": n_pay,
            "pendientes": n_pend,
        },
    )


# Cambio de estado de factura: rutas_facturas.py (auditado, Fase 3).


@app.route("/seguros/facturas/plantilla-xml")
@login_required
@role_required("admin")
def seguros_facturas_plantilla_xml():
    from flask import Response

    from sri_factura_xml import plantilla_sri_xml

    codigo = "PAC-000001"
    id_clinica = 1
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT codigo_paciente, id_clinica FROM pacientes "
                "ORDER BY id_paciente LIMIT 1"
            )
            row = cur.fetchone()
            if row:
                codigo = row[0]
                id_clinica = row[1] or 1

    return Response(
        plantilla_sri_xml(codigo_paciente=codigo, id_clinica=id_clinica),
        mimetype="application/xml",
        headers={
            "Content-Disposition": "attachment; filename=factura_sri_diabetcare.xml"
        },
    )


# Carga XML en dos pasos (revisar y confirmar): rutas_facturas.py.


# /personal (departamentos, enfermería, empleados, horarios): rutas_gestion.py.


AUDITORIA_PAGE_SIZE = 15


@app.route("/auditoria")
@login_required
@role_required("admin")
def auditoria_list():
    tab = request.args.get("tab", "registros")
    page = max(1, request.args.get("page", 1, type=int))
    busqueda = request.args.get("q", "").strip()
    filtro_accion = request.args.get("accion", "Todos")
    filtro_resultado = request.args.get("resultado", "Todos")

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            resumen_sesiones = sesiones.resumen(cur)
            n_s = resumen_sesiones["vigentes"]
            cur.execute("SELECT COUNT(*) FROM intentos_login")
            n_i = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM intentos_login WHERE exitoso = FALSE")
            n_f = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM auditoria_log")
            n_e = cur.fetchone()[0]
            cur.execute(
                "SELECT COUNT(*) FROM auditoria_log WHERE resultado = 'FALLIDO'"
            )
            n_fallidos = cur.fetchone()[0]

            cur.execute("SELECT DISTINCT accion FROM auditoria_log ORDER BY accion")
            acciones_disponibles = [r[0] for r in cur.fetchall()]

            # ── Filtros para la tabla de eventos ──
            where = []
            params = []
            if busqueda:
                where.append(
                    "(u.username ILIKE %s OR a.accion ILIKE %s OR "
                    "a.tabla_afectada ILIKE %s OR a.detalle::text ILIKE %s)"
                )
                like = f"%{busqueda}%"
                params += [like, like, like, like]
            if filtro_accion and filtro_accion != "Todos":
                where.append("a.accion = %s")
                params.append(filtro_accion)
            if filtro_resultado and filtro_resultado != "Todos":
                where.append("a.resultado = %s")
                params.append(filtro_resultado)
            where_sql = ("WHERE " + " AND ".join(where)) if where else ""

            cur.execute(
                f"""
                SELECT COUNT(*)
                FROM auditoria_log a
                LEFT JOIN usuarios u ON a.id_usuario = u.id_usuario
                {where_sql}
                """,
                params,
            )
            total_eventos_filtrados = cur.fetchone()[0]
            total_paginas = max(1, math.ceil(total_eventos_filtrados / AUDITORIA_PAGE_SIZE))
            page = min(page, total_paginas)
            offset = (page - 1) * AUDITORIA_PAGE_SIZE

            cur.execute(
                f"""
                SELECT a.id_audit, u.username, a.accion, a.tabla_afectada,
                       a.id_registro, a.ip_address, a.resultado, a.fecha_evento,
                       (a.datos_anteriores IS NOT NULL OR a.datos_nuevos IS NOT NULL) AS tiene_detalle,
                       a.detalle
                FROM auditoria_log a
                LEFT JOIN usuarios u ON a.id_usuario = u.id_usuario
                {where_sql}
                ORDER BY a.fecha_evento DESC
                LIMIT %s OFFSET %s
                """,
                params + [AUDITORIA_PAGE_SIZE, offset],
            )
            eventos = cur.fetchall()

            cur.execute(
                """
                SELECT username, ip_address, exitoso, motivo, fecha_intento
                FROM intentos_login
                ORDER BY fecha_intento DESC
                LIMIT 25
                """
            )
            intentos = cur.fetchall()

            # ── Sesiones: vigentes / vencidas / cerradas (clasificadas en SQL) ──
            filtro_sesion = request.args.get("estado_sesion", "vigente")
            if filtro_sesion not in sesiones.FILTROS:
                filtro_sesion = "vigente"
            busqueda_sesion = request.args.get("qs", "").strip()
            token_actual = session.get("sess_token")
            lista_sesiones = sesiones.listar(
                cur, filtro_sesion, hash_token(token_actual) if token_actual else None,
                busqueda=busqueda_sesion,
            )
            sesiones_por_usuario = sesiones.por_usuario(cur) if tab == "sesiones" else []
            zona_sesiones = sesiones.zona_horaria(cur)

    return render_template(
        "auditoria.html",
        tab=tab,
        eventos=eventos,
        intentos=intentos,
        sesiones=lista_sesiones,
        sesiones_por_usuario=sesiones_por_usuario,
        resumen_sesiones=resumen_sesiones,
        filtro_sesion=filtro_sesion,
        busqueda_sesion=busqueda_sesion,
        zona_sesiones=zona_sesiones,
        acciones_disponibles=acciones_disponibles,
        filtro_accion=filtro_accion,
        filtro_resultado=filtro_resultado,
        busqueda=busqueda,
        page=page,
        total_paginas=total_paginas,
        stats={
            "sesiones": n_s,
            "intentos": n_i,
            "fallidos": n_f,
            "eventos": n_e,
            "eventos_fallidos": n_fallidos,
        },
    )


@app.route("/auditoria/evento/<int:id_audit>")
@login_required
@role_required("admin")
def auditoria_evento_detalle(id_audit):
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT a.accion, a.tabla_afectada, a.fecha_evento,
                       a.datos_anteriores, a.datos_nuevos, a.detalle
                FROM auditoria_log a
                WHERE a.id_audit = %s
                """,
                (id_audit,),
            )
            r = cur.fetchone()
    if not r:
        return jsonify({"error": "No encontrado"}), 404
    return jsonify({
        "accion": r[0],
        "tabla": r[1],
        "fecha": r[2].strftime("%d/%m/%Y %H:%M:%S") if r[2] else None,
        "antes": r[3],
        "despues": r[4],
        "detalle": r[5],
    })


@app.route("/auditoria/sesiones/<int:id_sesion>/forzar", methods=["POST"])
@login_required
@role_required("admin")
def auditoria_forzar_logout(id_sesion):
    token_actual = session.get("sess_token")
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT token_hash FROM sesiones_usuario WHERE id_sesion = %s",
                        (id_sesion,))
            fila = cur.fetchone()
            if fila and token_actual and fila[0] == hash_token(token_actual):
                flash("Esa es tu sesión actual. Para cerrarla usa «Salir».", "warning")
                return redirect(url_for("auditoria_list", tab="sesiones"))
            # UPDATE condicionado: si otro admin la cerró o venció, no hace nada.
            r = sesiones.forzar_cierre(cur, id_sesion)
            if not r:
                conn.rollback()
                flash("La sesión ya no estaba vigente (se cerró o venció). No se cambió nada.",
                      "info")
                return redirect(url_for("auditoria_list", tab="sesiones"))
            username_target, _ = r
        conn.commit()
        _registrar_auditoria(
            conn, current_user.id_usuario, "FORZAR_LOGOUT", "sesiones_usuario",
            id_sesion,
            f"{current_user.username} forzó el cierre de sesión de {username_target}",
        )
    flash(f"Sesión de «{username_target}» cerrada. Quedó registrada en la auditoría.", "success")
    return redirect(url_for("auditoria_list", tab="sesiones"))


@app.route("/indicadores")
@login_required
@role_required("admin", "analista")
def indicadores_list():
    """Indicadores de riesgo con su procedencia.

    Se recalculan en vivo desde tamizaje_diabetes con las MISMAS fórmulas que
    usó la generación guardada (indicador_riesgo_anio), y se comparan con ese
    resumen guardado para avisar si quedó desactualizado.
    """
    try:
        anio_f = int(request.args.get("anio") or 0) or None
    except ValueError:
        anio_f = None
    try:
        clinica_f = int(request.args.get("clinica") or 0) or None
    except ValueError:
        clinica_f = None
    cond, params = ["TRUE"], []
    if anio_f:
        cond.append("t.anio_registro = %s"); params.append(anio_f)
    if clinica_f:
        cond.append("t.id_clinica = %s"); params.append(clinica_f)
    where = " AND ".join(cond)
    prediab = ("t.diabetes = 0 AND (t.glucosa BETWEEN 100 AND 125 OR t.hba1c BETWEEN 5.7 AND 6.4)")
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(f"""
                SELECT COUNT(*), COUNT(*) FILTER (WHERE {prediab}), COUNT(*) FILTER (WHERE t.diabetes = 1),
                       ROUND(AVG(t.glucosa)::numeric, 2), ROUND(AVG(t.hba1c)::numeric, 2),
                       MIN(t.anio_registro), MAX(t.anio_registro), COUNT(DISTINCT t.id_ubicacion)
                FROM tamizaje_diabetes t WHERE {where}""", params)
            vivo = cur.fetchone()
            cur.execute(f"""
                SELECT t.anio_registro, COUNT(*), COUNT(*) FILTER (WHERE {prediab}),
                       COUNT(*) FILTER (WHERE t.diabetes = 1), ROUND(AVG(t.glucosa)::numeric, 1),
                       ROUND(AVG(t.hba1c)::numeric, 2)
                FROM tamizaje_diabetes t WHERE {where}
                GROUP BY 1 ORDER BY 1""", params)
            por_anio = cur.fetchall()
            cur.execute(f"""
                SELECT COALESCE(c.nombre, 'Sin institución'), COUNT(*),
                       COUNT(*) FILTER (WHERE t.diabetes = 1)
                FROM tamizaje_diabetes t LEFT JOIN clinicas c ON c.id_clinica = t.id_clinica
                WHERE {where} GROUP BY 1 ORDER BY 2 DESC""", params)
            por_clinica = cur.fetchall()
            cur.execute(f"""
                SELECT COALESCE(u.nombre, 'Sin ubicación'), COUNT(*), COUNT(*) FILTER (WHERE t.diabetes = 1)
                FROM tamizaje_diabetes t LEFT JOIN cat_ubicacion u ON u.id_ubicacion = t.id_ubicacion
                WHERE {where} GROUP BY 1 ORDER BY 2 DESC LIMIT 40""", params)
            por_region = cur.fetchall()
            cur.execute("SELECT fuente, COUNT(*) FROM tamizaje_diabetes GROUP BY 1 ORDER BY 2 DESC")
            fuentes = cur.fetchall()
            cur.execute("""SELECT anio, total_tamizados, total_prediabetes, total_diabetes,
                                  glucosa_promedio, hba1c_promedio, generacion
                           FROM indicador_riesgo_anio ORDER BY generacion DESC LIMIT 1""")
            guardado = cur.fetchone()
            cur.execute("SELECT DISTINCT anio_registro FROM tamizaje_diabetes ORDER BY 1")
            anios = [r[0] for r in cur.fetchall() if r[0] is not None]
            cur.execute("SELECT id_clinica, nombre FROM clinicas WHERE id_clinica IN "
                        "(SELECT DISTINCT id_clinica FROM tamizaje_diabetes) ORDER BY nombre")
            clinicas = cur.fetchall()

    total = vivo[0] or 0
    coincide = None
    if guardado and not anio_f and not clinica_f:
        coincide = (guardado[1], guardado[2], guardado[3]) == (vivo[0], vivo[1], vivo[2]) and             float(guardado[4] or 0) == float(vivo[3] or 0) and float(guardado[5] or 0) == float(vivo[4] or 0)
    solo_semilla = bool(fuentes) and all((f or "").startswith("dataset") or f == "semilla" for f, _ in fuentes)
    return render_template(
        "indicadores.html",
        vivo={"total": total, "prediabetes": vivo[1], "diabetes": vivo[2], "glucosa": vivo[3],
              "hba1c": vivo[4], "desde": vivo[5], "hasta": vivo[6], "ubicaciones": vivo[7],
              "pct_diabetes": round(100 * vivo[2] / total, 1) if total else None,
              "pct_prediabetes": round(100 * vivo[1] / total, 1) if total else None},
        por_anio=por_anio, por_clinica=por_clinica, por_region=por_region, fuentes=fuentes,
        guardado=guardado, coincide=coincide, solo_semilla=solo_semilla,
        anios=anios, clinicas=clinicas, anio_f=anio_f, clinica_f=clinica_f,
    )


# ---------------------------------------------------------------------------
# Routes — Roles, permisos y usuarios
# ---------------------------------------------------------------------------

_ORDEN_ACCION = {"CREAR": 0, "LEER": 1, "EDITAR": 2, "ELIMINAR": 3}


@app.route("/usuarios")
@login_required
@role_required("admin")
def usuarios_list():
    busqueda = request.args.get("q", "").strip()
    filtro_estado = request.args.get("estado", "Todos")
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id_rol, codigo, nombre, estado FROM rol ORDER BY id_rol"
            )
            roles = [
                {"id": r[0], "codigo": r[1], "nombre": r[2], "estado": r[3]}
                for r in cur.fetchall()
            ]

            where = []
            params = []
            if busqueda:
                where.append("(username ILIKE %s OR nombre ILIKE %s)")
                like = f"%{busqueda}%"
                params += [like, like]
            if filtro_estado == "ACTIVO":
                where.append("activo = TRUE")
            elif filtro_estado == "INACTIVO":
                where.append("activo = FALSE")
            where_sql = ("WHERE " + " AND ".join(where)) if where else ""

            cur.execute(
                f"SELECT id_usuario, username, nombre, activo FROM usuarios "
                f"{where_sql} ORDER BY username",
                params,
            )
            usuarios_rows = cur.fetchall()
            cur.execute("SELECT id_usuario, id_rol FROM usuario_rol")
            roles_por_usuario = {}
            for id_usuario, id_rol in cur.fetchall():
                roles_por_usuario.setdefault(id_usuario, set()).add(id_rol)

            cur.execute("SELECT COUNT(*), COUNT(*) FILTER (WHERE activo), "
                        "COUNT(*) FILTER (WHERE NOT activo) FROM usuarios")
            n_total, n_activos, n_inactivos = cur.fetchone()

    usuarios = [
        {
            "id": r[0], "username": r[1], "nombre": r[2], "activo": r[3],
            "roles_ids": sorted(roles_por_usuario.get(r[0], set())),
        }
        for r in usuarios_rows
    ]
    return render_template(
        "usuarios.html",
        usuarios=usuarios,
        roles=roles,
        busqueda=busqueda,
        filtro_estado=filtro_estado,
        stats={"total": n_total, "activos": n_activos, "inactivos": n_inactivos},
    )


@app.route("/usuarios/<int:id_usuario>/editar", methods=["POST"])
@login_required
@role_required("admin")
def usuarios_editar(id_usuario):
    nombre = request.form.get("nombre", "").strip()
    password = request.form.get("password", "")
    if not nombre:
        flash("El nombre es obligatorio.", "error")
        return redirect(url_for("usuarios_list"))
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT username, nombre FROM usuarios WHERE id_usuario = %s",
                (id_usuario,),
            )
            r = cur.fetchone()
            if not r:
                flash("Usuario no encontrado.", "error")
                return redirect(url_for("usuarios_list"))
            username, nombre_antes = r
            if password:
                cur.execute(
                    "UPDATE usuarios SET nombre = %s, password_hash = %s "
                    "WHERE id_usuario = %s",
                    (nombre, generate_password_hash(password), id_usuario),
                )
            else:
                cur.execute(
                    "UPDATE usuarios SET nombre = %s WHERE id_usuario = %s",
                    (nombre, id_usuario),
                )
        conn.commit()
        _registrar_auditoria(
            conn, current_user.id_usuario, "EDITAR_USUARIO", "usuarios", id_usuario,
            f"Editó el usuario: {username}",
            datos_anteriores={"nombre": nombre_antes},
            datos_nuevos={
                "nombre": nombre,
                "password_cambiada": bool(password),
            },
        )
    flash(f"Usuario «{username}» actualizado.", "success")
    return redirect(url_for("usuarios_list"))


@app.route("/roles")
@login_required
@role_required("admin")
def roles_list():
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id_rol, codigo, nombre, descripcion, estado, fecha_creacion "
                "FROM rol ORDER BY id_rol"
            )
            roles_rows = cur.fetchall()

            cur.execute(
                """
                SELECT ur.id_rol, COUNT(*) FROM usuario_rol ur GROUP BY ur.id_rol
                """
            )
            n_usuarios_por_rol = dict(cur.fetchall())

            cur.execute(
                "SELECT id_modulo, codigo, nombre, orden FROM modulo ORDER BY orden"
            )
            modulos = [
                {"id": r[0], "codigo": r[1], "nombre": r[2], "orden": r[3]}
                for r in cur.fetchall()
            ]

            cur.execute(
                """
                SELECT id_permiso, codigo, nombre, modulo FROM permisos
                WHERE modulo IN (SELECT codigo FROM modulo)
                """
            )
            permisos_rows = cur.fetchall()
            permisos_por_modulo = {}
            for id_permiso, codigo, nombre, modulo_codigo in permisos_rows:
                accion = codigo.rsplit("_", 1)[-1]
                permisos_por_modulo.setdefault(modulo_codigo, []).append(
                    {"id": id_permiso, "codigo": codigo, "nombre": nombre, "accion": accion}
                )
            for lst in permisos_por_modulo.values():
                lst.sort(key=lambda p: _ORDEN_ACCION.get(p["accion"], 9))

            cur.execute("SELECT id_rol, id_permiso FROM rol_permiso")
            permisos_por_rol = {}
            for id_rol, id_permiso in cur.fetchall():
                permisos_por_rol.setdefault(id_rol, set()).add(id_permiso)

            cur.execute(
                "SELECT id_rol_bd, nombre_rol_bd, descripcion FROM rol_bd ORDER BY nombre_rol_bd"
            )
            roles_bd = [
                {"id": r[0], "nombre": r[1], "descripcion": r[2]} for r in cur.fetchall()
            ]

            cur.execute(
                "SELECT id_rol, id_rol_bd FROM rol_rol_bd WHERE vigente = TRUE"
            )
            rol_bd_por_rol = dict(cur.fetchall())

            cur.execute(
                """
                SELECT id_rol_bd, permiso_select, permiso_insert, permiso_update, permiso_delete
                FROM rol_bd_esquema_permiso WHERE nombre_esquema = 'public' AND vigente = TRUE
                """
            )
            esquema_permiso_por_rolbd = {
                r[0]: {"select": r[1], "insert": r[2], "update": r[3], "delete": r[4]}
                for r in cur.fetchall()
            }

            cur.execute(
                "SELECT id_usuario, username, nombre, activo FROM usuarios ORDER BY username"
            )
            usuarios_rows = cur.fetchall()
            cur.execute("SELECT id_usuario, id_rol FROM usuario_rol")
            roles_por_usuario = {}
            for id_usuario, id_rol in cur.fetchall():
                roles_por_usuario.setdefault(id_usuario, set()).add(id_rol)

    roles = []
    for id_rol, codigo, nombre, descripcion, estado, fecha_creacion in roles_rows:
        roles.append({
            "id": id_rol,
            "codigo": codigo,
            "nombre": nombre,
            "descripcion": descripcion,
            "estado": estado,
            "fecha_creacion": fecha_creacion,
            "n_usuarios": n_usuarios_por_rol.get(id_rol, 0),
            "permisos_ids": sorted(permisos_por_rol.get(id_rol, set())),
            "id_rol_bd": rol_bd_por_rol.get(id_rol),
        })

    usuarios = [
        {
            "id": r[0], "username": r[1], "nombre": r[2], "activo": r[3],
            "roles_ids": sorted(roles_por_usuario.get(r[0], set())),
        }
        for r in usuarios_rows
    ]

    return render_template(
        "roles.html",
        roles=roles,
        modulos=modulos,
        permisos_por_modulo=permisos_por_modulo,
        roles_bd=roles_bd,
        esquema_permiso_por_rolbd=esquema_permiso_por_rolbd,
        usuarios=usuarios,
        all_roles_min=[{"id": r["id"], "nombre": r["nombre"]} for r in roles],
    )


@app.route("/roles/crear", methods=["POST"])
@login_required
@role_required("admin")
def roles_crear():
    nombre = request.form.get("nombre", "").strip()
    descripcion = request.form.get("descripcion", "").strip()
    if not nombre:
        flash("El nombre del rol es obligatorio.", "error")
        return redirect(url_for("roles_list"))

    base_codigo = _slugify_codigo(nombre)
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            codigo = base_codigo
            i = 2
            while True:
                cur.execute("SELECT 1 FROM rol WHERE codigo = %s", (codigo,))
                if not cur.fetchone():
                    break
                codigo = f"{base_codigo}_{i}"
                i += 1
            cur.execute(
                "INSERT INTO rol (codigo, nombre, descripcion, estado, fecha_creacion) "
                "VALUES (%s, %s, %s, 'ACTIVO', CURRENT_DATE) RETURNING id_rol",
                (codigo, nombre, descripcion or None),
            )
            nuevo_id = cur.fetchone()[0]
        conn.commit()
        _registrar_auditoria(
            conn, current_user.id_usuario, "CREAR_ROL", "rol", nuevo_id,
            f"Creó el rol: {nombre}",
            datos_nuevos={"codigo": codigo, "nombre": nombre, "descripcion": descripcion},
        )
    flash(f"Rol «{nombre}» creado correctamente.", "success")
    return redirect(url_for("roles_list"))


@app.route("/roles/<int:id_rol>/editar", methods=["POST"])
@login_required
@role_required("admin")
def roles_editar(id_rol):
    nombre = request.form.get("nombre", "").strip()
    descripcion = request.form.get("descripcion", "").strip()
    if not nombre:
        flash("El nombre del rol es obligatorio.", "error")
        return redirect(url_for("roles_list"))

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT nombre, descripcion FROM rol WHERE id_rol = %s", (id_rol,)
            )
            antes = cur.fetchone()
            if not antes:
                flash("Rol no encontrado.", "error")
                return redirect(url_for("roles_list"))
            cur.execute(
                "UPDATE rol SET nombre = %s, descripcion = %s WHERE id_rol = %s",
                (nombre, descripcion or None, id_rol),
            )
        conn.commit()
        _registrar_auditoria(
            conn, current_user.id_usuario, "EDITAR_ROL", "rol", id_rol,
            f"Actualizó el rol: {nombre}",
            datos_anteriores={"nombre": antes[0], "descripcion": antes[1]},
            datos_nuevos={"nombre": nombre, "descripcion": descripcion},
        )
    flash("Rol actualizado.", "success")
    return redirect(url_for("roles_list"))


@app.route("/roles/<int:id_rol>/estado", methods=["POST"])
@login_required
@role_required("admin")
def roles_estado(id_rol):
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT codigo, nombre, estado FROM rol WHERE id_rol = %s", (id_rol,))
            r = cur.fetchone()
            if not r:
                flash("Rol no encontrado.", "error")
                return redirect(url_for("roles_list"))
            codigo, nombre, estado = r
            if codigo == "admin":
                flash("El rol «admin» no se puede desactivar.", "error")
                return redirect(url_for("roles_list"))
            nuevo_estado = "INACTIVO" if estado == "ACTIVO" else "ACTIVO"
            cur.execute(
                "UPDATE rol SET estado = %s WHERE id_rol = %s", (nuevo_estado, id_rol)
            )
        conn.commit()
        _registrar_auditoria(
            conn, current_user.id_usuario, "EDITAR_ROL", "rol", id_rol,
            f"Cambió el estado del rol {nombre}: {estado} -> {nuevo_estado}",
            datos_anteriores={"estado": estado}, datos_nuevos={"estado": nuevo_estado},
        )
    flash(f"Rol «{nombre}» {'activado' if nuevo_estado == 'ACTIVO' else 'desactivado'}.", "success")
    return redirect(url_for("roles_list"))


@app.route("/roles/<int:id_rol>/permisos", methods=["POST"])
@login_required
@role_required("admin")
def roles_permisos(id_rol):
    nuevos_ids = set(request.form.getlist("permisos", type=int))
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT nombre FROM rol WHERE id_rol = %s", (id_rol,))
            r = cur.fetchone()
            if not r:
                flash("Rol no encontrado.", "error")
                return redirect(url_for("roles_list"))
            nombre_rol = r[0]

            cur.execute("SELECT id_permiso FROM rol_permiso WHERE id_rol = %s", (id_rol,))
            antes_ids = {row[0] for row in cur.fetchall()}

            def _codigos(ids):
                if not ids:
                    return []
                cur.execute(
                    "SELECT codigo FROM permisos WHERE id_permiso = ANY(%s) ORDER BY codigo",
                    (list(ids),),
                )
                return [row[0] for row in cur.fetchall()]

            antes_codigos = _codigos(antes_ids)

            a_borrar = antes_ids - nuevos_ids
            a_agregar = nuevos_ids - antes_ids
            if a_borrar:
                cur.execute(
                    "DELETE FROM rol_permiso WHERE id_rol = %s AND id_permiso = ANY(%s)",
                    (id_rol, list(a_borrar)),
                )
            for id_permiso in a_agregar:
                cur.execute(
                    "INSERT INTO rol_permiso (id_rol, id_permiso) VALUES (%s, %s) "
                    "ON CONFLICT DO NOTHING",
                    (id_rol, id_permiso),
                )
            despues_codigos = _codigos(nuevos_ids)
        conn.commit()
        _registrar_auditoria(
            conn, current_user.id_usuario, "EDITAR_PERMISOS_ROL", "rol_permiso", id_rol,
            f"Actualizó permisos del rol: {nombre_rol}",
            datos_anteriores={"permisos": antes_codigos},
            datos_nuevos={"permisos": despues_codigos},
        )
    flash(f"Permisos del rol «{nombre_rol}» actualizados.", "success")
    return redirect(url_for("roles_list"))


@app.route("/roles/<int:id_rol>/rol_bd", methods=["POST"])
@login_required
@role_required("admin")
def roles_rol_bd(id_rol):
    modo = request.form.get("modo", "existente")
    p_select = request.form.get("p_select") == "on"
    p_insert = request.form.get("p_insert") == "on"
    p_update = request.form.get("p_update") == "on"
    p_delete = request.form.get("p_delete") == "on"

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT nombre FROM rol WHERE id_rol = %s", (id_rol,))
            r = cur.fetchone()
            if not r:
                flash("Rol no encontrado.", "error")
                return redirect(url_for("roles_list"))
            nombre_rol = r[0]

            if modo == "nuevo":
                nombre_nuevo = request.form.get("nombre_nuevo_rol_bd", "").strip()
                if not nombre_nuevo:
                    flash("Debes indicar un nombre para el nuevo rol de BD.", "error")
                    return redirect(url_for("roles_list"))
                nombre_rol_bd = "rolbd_" + _slugify_codigo(nombre_nuevo)
                descripcion_bd = request.form.get("descripcion_nuevo_rol_bd", "").strip()
                cur.execute(
                    "SELECT id_rol_bd FROM rol_bd WHERE nombre_rol_bd = %s", (nombre_rol_bd,)
                )
                existe = cur.fetchone()
                if existe:
                    id_rol_bd = existe[0]
                else:
                    cur.execute(
                        "INSERT INTO rol_bd (nombre_rol_bd, descripcion) VALUES (%s, %s) "
                        "RETURNING id_rol_bd",
                        (nombre_rol_bd, descripcion_bd or None),
                    )
                    id_rol_bd = cur.fetchone()[0]
            else:
                id_rol_bd = request.form.get("id_rol_bd", type=int)
                if not id_rol_bd:
                    flash("Selecciona un rol de BD existente.", "error")
                    return redirect(url_for("roles_list"))
                cur.execute(
                    "SELECT nombre_rol_bd FROM rol_bd WHERE id_rol_bd = %s", (id_rol_bd,)
                )
                r2 = cur.fetchone()
                if not r2:
                    flash("Rol de BD no encontrado.", "error")
                    return redirect(url_for("roles_list"))
                nombre_rol_bd = r2[0]

            cur.execute(
                "UPDATE rol_rol_bd SET vigente = FALSE WHERE id_rol = %s", (id_rol,)
            )
            cur.execute(
                """
                INSERT INTO rol_rol_bd (id_rol, id_rol_bd, vigente)
                VALUES (%s, %s, TRUE)
                ON CONFLICT (id_rol, id_rol_bd) DO UPDATE SET vigente = TRUE
                """,
                (id_rol, id_rol_bd),
            )
            cur.execute(
                """
                INSERT INTO rol_bd_esquema_permiso
                    (id_rol_bd, nombre_esquema, permiso_select, permiso_insert,
                     permiso_update, permiso_delete, vigente)
                VALUES (%s, 'public', %s, %s, %s, %s, TRUE)
                ON CONFLICT (id_rol_bd, nombre_esquema) DO UPDATE SET
                    permiso_select = EXCLUDED.permiso_select,
                    permiso_insert = EXCLUDED.permiso_insert,
                    permiso_update = EXCLUDED.permiso_update,
                    permiso_delete = EXCLUDED.permiso_delete,
                    vigente = TRUE
                """,
                (id_rol_bd, p_select, p_insert, p_update, p_delete),
            )
        conn.commit()

        # DDL real sobre PostgreSQL (requiere privilegios; si falla, se avisa
        # pero no se pierde el registro a nivel de aplicación).
        grant_ok = True
        grant_error = None
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT 1 FROM pg_roles WHERE rolname = %s", (nombre_rol_bd,)
                )
                if not cur.fetchone():
                    cur.execute(
                        psql.SQL("CREATE ROLE {} NOLOGIN").format(
                            psql.Identifier(nombre_rol_bd)
                        )
                    )
                privilegios = []
                if p_select:
                    privilegios.append(psql.SQL("SELECT"))
                if p_insert:
                    privilegios.append(psql.SQL("INSERT"))
                if p_update:
                    privilegios.append(psql.SQL("UPDATE"))
                if p_delete:
                    privilegios.append(psql.SQL("DELETE"))
                cur.execute(
                    psql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(
                        psql.Identifier(nombre_rol_bd)
                    )
                )
                if privilegios:
                    cur.execute(
                        psql.SQL(
                            "GRANT {} ON ALL TABLES IN SCHEMA public TO {}"
                        ).format(
                            psql.SQL(", ").join(privilegios),
                            psql.Identifier(nombre_rol_bd),
                        )
                    )
                else:
                    cur.execute(
                        psql.SQL(
                            "REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {}"
                        ).format(psql.Identifier(nombre_rol_bd))
                    )
            conn.commit()
        except Exception as e:
            conn.rollback()
            grant_ok = False
            grant_error = str(e)

        _registrar_auditoria(
            conn, current_user.id_usuario, "EDITAR_ROL_BD", "rol_bd", id_rol_bd,
            f"Asignó el rol de BD «{nombre_rol_bd}» al rol de app «{nombre_rol}»",
            datos_nuevos={
                "nombre_rol_bd": nombre_rol_bd,
                "select": p_select, "insert": p_insert,
                "update": p_update, "delete": p_delete,
                "grant_aplicado": grant_ok,
            },
            resultado="EXITOSO" if grant_ok else "FALLIDO",
        )

    if grant_ok:
        flash(
            f"Rol de BD «{nombre_rol_bd}» asignado a «{nombre_rol}» y permisos "
            f"aplicados en PostgreSQL (esquema public).",
            "success",
        )
    else:
        flash(
            f"Se guardó la asignación, pero el GRANT real en PostgreSQL falló "
            f"(requiere privilegios de superusuario): {grant_error}",
            "error",
        )
    return redirect(url_for("roles_list"))


@app.route("/usuarios/crear", methods=["POST"])
@login_required
@role_required("admin")
def usuarios_crear():
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    nombre = request.form.get("nombre", "").strip()
    roles_ids = request.form.getlist("roles", type=int)

    if not username or not password or not nombre:
        flash("Usuario, contraseña y nombre son obligatorios.", "error")
        return redirect(url_for("usuarios_list"))
    if not roles_ids:
        flash("Debes asignar al menos un rol al usuario.", "error")
        return redirect(url_for("usuarios_list"))

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM usuarios WHERE username = %s", (username,))
            if cur.fetchone():
                flash(f"El usuario «{username}» ya existe.", "error")
                return redirect(url_for("usuarios_list"))
            cur.execute(
                "INSERT INTO usuarios (username, password_hash, nombre, activo) "
                "VALUES (%s, %s, %s, TRUE) RETURNING id_usuario",
                (username, generate_password_hash(password), nombre),
            )
            nuevo_id = cur.fetchone()[0]
            for id_rol in roles_ids:
                cur.execute(
                    "INSERT INTO usuario_rol (id_usuario, id_rol) VALUES (%s, %s) "
                    "ON CONFLICT DO NOTHING",
                    (nuevo_id, id_rol),
                )
        conn.commit()
        _registrar_auditoria(
            conn, current_user.id_usuario, "CREAR_USUARIO", "usuarios", nuevo_id,
            f"Creó el usuario: {username}",
            datos_nuevos={"username": username, "nombre": nombre, "roles": roles_ids},
        )
    flash(f"Usuario «{username}» creado correctamente.", "success")
    return redirect(url_for("usuarios_list"))


@app.route("/usuarios/<int:id_usuario>/roles", methods=["POST"])
@login_required
@role_required("admin")
def usuarios_roles(id_usuario):
    nuevos_ids = set(request.form.getlist("roles", type=int))
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT username FROM usuarios WHERE id_usuario = %s", (id_usuario,))
            r = cur.fetchone()
            if not r:
                flash("Usuario no encontrado.", "error")
                return redirect(url_for("usuarios_list"))
            username = r[0]
            cur.execute("SELECT id_rol FROM usuario_rol WHERE id_usuario = %s", (id_usuario,))
            antes_ids = {row[0] for row in cur.fetchall()}

            if not nuevos_ids:
                flash("Un usuario debe tener al menos un rol.", "error")
                return redirect(url_for("usuarios_list"))

            a_borrar = antes_ids - nuevos_ids
            a_agregar = nuevos_ids - antes_ids
            if a_borrar:
                cur.execute(
                    "DELETE FROM usuario_rol WHERE id_usuario = %s AND id_rol = ANY(%s)",
                    (id_usuario, list(a_borrar)),
                )
            for id_rol in a_agregar:
                cur.execute(
                    "INSERT INTO usuario_rol (id_usuario, id_rol) VALUES (%s, %s) "
                    "ON CONFLICT DO NOTHING",
                    (id_usuario, id_rol),
                )
        conn.commit()
        _registrar_auditoria(
            conn, current_user.id_usuario, "EDITAR_ROLES_USUARIO", "usuario_rol", id_usuario,
            f"Actualizó roles del usuario: {username}",
            datos_anteriores={"roles_ids": sorted(antes_ids)},
            datos_nuevos={"roles_ids": sorted(nuevos_ids)},
        )
    flash(f"Roles de «{username}» actualizados.", "success")
    return redirect(url_for("usuarios_list"))


@app.route("/usuarios/<int:id_usuario>/estado", methods=["POST"])
@login_required
@role_required("admin")
def usuarios_estado(id_usuario):
    if id_usuario == current_user.id_usuario:
        flash("No puedes desactivar tu propio usuario.", "error")
        return redirect(url_for("usuarios_list"))
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT username, activo FROM usuarios WHERE id_usuario = %s", (id_usuario,)
            )
            r = cur.fetchone()
            if not r:
                flash("Usuario no encontrado.", "error")
                return redirect(url_for("usuarios_list"))
            username, activo = r
            nuevo = not activo
            cur.execute(
                "UPDATE usuarios SET activo = %s WHERE id_usuario = %s", (nuevo, id_usuario)
            )
        conn.commit()
        _registrar_auditoria(
            conn, current_user.id_usuario, "EDITAR_USUARIO", "usuarios", id_usuario,
            f"Cambió el estado del usuario {username}: activo={activo} -> {nuevo}",
            datos_anteriores={"activo": activo}, datos_nuevos={"activo": nuevo},
        )
    flash(f"Usuario «{username}» {'activado' if nuevo else 'desactivado'}.", "success")
    return redirect(url_for("usuarios_list"))


# ---------------------------------------------------------------------------
# Suscripciones / cobros de licencia (flujo SaaS)
# ---------------------------------------------------------------------------
# Patrón profesional (Stripe / order-to-cash):
# - Tarjeta: cobro inmediato (aquí simulado) → PAGADA
# - Transferencia: cliente declara pago → ESPERA_TRANSFERENCIA → admin
#   concilia (o simula aviso bancario) → PAGADA
# - Efectivo: cliente solicita → ESPERA_EFECTIVO → SOLO admin confirma
#   (nadie puede "auto-confirmar" efectivo; no hay prueba digital)

_ESTADOS_ABIERTOS = ("PENDIENTE", "ESPERA_TRANSFERENCIA", "ESPERA_EFECTIVO", "RECHAZADA")
_ESTADOS_EN_REVISION = ("ESPERA_TRANSFERENCIA", "ESPERA_EFECTIVO")


def _puede_gestionar_factura(factura_row):
    """factura_row: dict con id_usuario_destino, id_medico, id_clinica (opcional)."""
    if current_user.is_admin:
        return True
    if factura_row.get("id_usuario_destino") == current_user.id_usuario:
        return True
    id_med = getattr(current_user, "id_medico", 0) or 0
    if id_med and factura_row.get("id_medico") == id_med:
        return True
    # Admin de clínica: facturas de su sede
    if getattr(current_user, "is_admin_clinica", False) and current_user.id_clinica:
        if factura_row.get("id_clinica") == current_user.id_clinica:
            return True
    return False


def _cargar_config_cobro(cur):
    cur.execute(
        """
        SELECT banco, tipo_cuenta, numero_cuenta, titular, ruc,
               email_cobros, instrucciones
        FROM config_cobro ORDER BY id_config LIMIT 1
        """
    )
    r = cur.fetchone()
    if not r:
        return {
            "banco": "Banco Pichincha",
            "tipo_cuenta": "Corriente",
            "numero_cuenta": "2100123456",
            "titular": "DiabetCare S.A.",
            "ruc": "1799999999001",
            "email_cobros": "cobros@diabetcare.local",
            "instrucciones": "Usa el número de factura como referencia.",
        }
    return {
        "banco": r[0],
        "tipo_cuenta": r[1],
        "numero_cuenta": r[2],
        "titular": r[3],
        "ruc": r[4] or "",
        "email_cobros": r[5] or "",
        "instrucciones": r[6] or "",
    }


def _emitir_primera_factura(cur, id_sus, id_cli, id_med, id_usr, monto, codigo_plan):
    """Crea la factura del mes actual si no existe. Devuelve (id_factura, numero) o None."""
    from datetime import date, timedelta
    from decimal import Decimal

    hoy = date.today()
    inicio = hoy.replace(day=1)
    if hoy.month == 12:
        fin = hoy.replace(year=hoy.year + 1, month=1, day=1) - timedelta(days=1)
    else:
        fin = hoy.replace(month=hoy.month + 1, day=1) - timedelta(days=1)
    venc = hoy + timedelta(days=10)
    cur.execute(
        """
        SELECT 1 FROM factura_suscripcion
        WHERE id_suscripcion = %s AND periodo_inicio = %s AND estado <> 'ANULADA'
        """,
        (id_sus, inicio),
    )
    if cur.fetchone():
        return None
    suf = f"CLI-{id_cli}" if id_cli else f"MED-{id_med}"
    numero = f"FAC-{hoy.strftime('%Y%m')}-{suf}"
    # Evitar choque de número si ya existe otro
    cur.execute("SELECT 1 FROM factura_suscripcion WHERE numero = %s", (numero,))
    if cur.fetchone():
        numero = f"{numero}-{id_sus}"
    cur.execute(
        """
        INSERT INTO factura_suscripcion
            (numero, id_suscripcion, id_clinica, id_medico, id_usuario_destino,
             periodo_inicio, periodo_fin, monto, estado,
             fecha_emision, fecha_vencimiento, notas)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'PENDIENTE',%s,%s,%s)
        RETURNING id_factura
        """,
        (
            numero,
            id_sus,
            id_cli,
            id_med,
            id_usr,
            inicio,
            fin,
            Decimal(str(monto)),
            hoy,
            venc,
            f"Primera cuota al contratar {codigo_plan} — DiabetCare S.A.",
        ),
    )
    return cur.fetchone()[0], numero


@app.route("/suscripciones")
@login_required
def suscripciones_list():
    if not (current_user.is_admin or current_user.has_perm("suscripciones", "LEER")):
        flash("No tienes permiso para acceder a suscripciones.", "error")
        return redirect(url_for("index"))

    es_admin = current_user.is_admin
    es_admin_clinica = (
        getattr(current_user, "is_admin_clinica", False) and not es_admin
    )
    planes = []
    suscripciones = []
    mis_suscripciones = []
    facturas = []
    config_cobro = {}
    clinicas_opts = []
    medicos_opts = []
    mi_plan_id = None
    clinica_cubre = None  # plan de clínica que cubre al médico
    stats = {
        "planes": 0,
        "suscripciones": 0,
        "pendientes": 0,
        "en_revision": 0,
        "monto_pendiente": 0.0,
    }

    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                config_cobro = _cargar_config_cobro(cur)
                cur.execute(
                    """
                    SELECT id_plan, codigo, nombre, descripcion, precio_mensual, destinatario
                    FROM plan_suscripcion WHERE activo = TRUE
                    ORDER BY destinatario, precio_mensual
                    """
                )
                for r in cur.fetchall():
                    planes.append(
                        {
                            "id": r[0],
                            "codigo": r[1],
                            "nombre": r[2],
                            "descripcion": r[3] or "",
                            "precio": float(r[4]),
                            "destinatario": r[5],
                        }
                    )

                # ¿La clínica del usuario tiene licencia activa? (cubre a sus médicos)
                if current_user.id_clinica:
                    cur.execute(
                        """
                        SELECT p.nombre, c.nombre, p.codigo
                        FROM suscripcion s
                        JOIN plan_suscripcion p ON p.id_plan = s.id_plan
                        JOIN clinicas c ON c.id_clinica = s.id_clinica
                        WHERE s.id_clinica = %s AND s.estado = 'ACTIVA'
                          AND p.destinatario = 'clinica'
                        ORDER BY p.precio_mensual DESC
                        LIMIT 1
                        """,
                        (current_user.id_clinica,),
                    )
                    row_c = cur.fetchone()
                    if row_c:
                        clinica_cubre = {
                            "plan": row_c[0],
                            "clinica": row_c[1],
                            "codigo": row_c[2],
                        }

                # Suscripciones del usuario actual (médico / admin_clinica / titular)
                if es_admin_clinica and current_user.id_clinica:
                    cur.execute(
                        """
                        SELECT s.id_suscripcion, s.estado, s.fecha_inicio,
                               p.id_plan, p.nombre, p.precio_mensual, p.destinatario,
                               c.nombre, m.nombre
                        FROM suscripcion s
                        JOIN plan_suscripcion p ON p.id_plan = s.id_plan
                        LEFT JOIN clinicas c ON c.id_clinica = s.id_clinica
                        LEFT JOIN medicos m ON m.id_medico = s.id_medico
                        WHERE s.estado = 'ACTIVA' AND s.id_clinica = %s
                        ORDER BY s.id_suscripcion
                        """,
                        (current_user.id_clinica,),
                    )
                else:
                    cur.execute(
                        """
                        SELECT s.id_suscripcion, s.estado, s.fecha_inicio,
                               p.id_plan, p.nombre, p.precio_mensual, p.destinatario,
                               c.nombre, m.nombre
                        FROM suscripcion s
                        JOIN plan_suscripcion p ON p.id_plan = s.id_plan
                        LEFT JOIN clinicas c ON c.id_clinica = s.id_clinica
                        LEFT JOIN medicos m ON m.id_medico = s.id_medico
                        WHERE s.estado = 'ACTIVA'
                          AND (
                            s.id_usuario = %s
                            OR (%s > 0 AND s.id_medico = %s)
                          )
                        ORDER BY s.id_suscripcion
                        """,
                        (
                            current_user.id_usuario,
                            getattr(current_user, "id_medico", 0) or 0,
                            getattr(current_user, "id_medico", 0) or 0,
                        ),
                    )
                for r in cur.fetchall():
                    mis_suscripciones.append(
                        {
                            "id": r[0],
                            "estado": r[1],
                            "fecha_inicio": r[2],
                            "id_plan": r[3],
                            "plan": r[4],
                            "precio": float(r[5]),
                            "destinatario": r[6],
                            "titular": r[7] or r[8] or current_user.nombre,
                        }
                    )
                if mis_suscripciones:
                    mi_plan_id = mis_suscripciones[0]["id_plan"]

                if es_admin:
                    cur.execute(
                        """
                        SELECT s.id_suscripcion, s.estado, s.fecha_inicio,
                               p.nombre, p.precio_mensual,
                               c.nombre, m.nombre,
                               CASE
                                 WHEN s.id_clinica IS NOT NULL THEN 'Clínica'
                                 ELSE 'Médico'
                               END
                        FROM suscripcion s
                        JOIN plan_suscripcion p ON p.id_plan = s.id_plan
                        LEFT JOIN clinicas c ON c.id_clinica = s.id_clinica
                        LEFT JOIN medicos m ON m.id_medico = s.id_medico
                        WHERE s.estado = 'ACTIVA'
                        ORDER BY s.id_suscripcion
                        """
                    )
                    for r in cur.fetchall():
                        titular = r[5] or r[6] or "—"
                        suscripciones.append(
                            {
                                "id": r[0],
                                "estado": r[1],
                                "fecha_inicio": r[2],
                                "plan": r[3],
                                "precio": float(r[4]),
                                "titular": titular,
                                "tipo": r[7],
                            }
                        )
                    cur.execute(
                        """
                        SELECT f.id_factura, f.numero, f.periodo_inicio, f.periodo_fin,
                               f.monto, f.estado, f.fecha_vencimiento, f.fecha_pago,
                               f.metodo_pago, f.id_usuario_destino, f.id_medico,
                               COALESCE(c.nombre, m.nombre, '—'),
                               f.referencia_pago, f.fecha_declaracion, f.id_usuario_confirmo,
                               f.id_clinica
                        FROM factura_suscripcion f
                        LEFT JOIN clinicas c ON c.id_clinica = f.id_clinica
                        LEFT JOIN medicos m ON m.id_medico = f.id_medico
                        ORDER BY
                          CASE f.estado
                            WHEN 'ESPERA_TRANSFERENCIA' THEN 0
                            WHEN 'ESPERA_EFECTIVO' THEN 1
                            WHEN 'PENDIENTE' THEN 2
                            WHEN 'RECHAZADA' THEN 3
                            ELSE 4
                          END,
                          f.fecha_emision DESC, f.id_factura DESC
                        LIMIT 100
                        """
                    )
                elif es_admin_clinica and current_user.id_clinica:
                    cur.execute(
                        """
                        SELECT f.id_factura, f.numero, f.periodo_inicio, f.periodo_fin,
                               f.monto, f.estado, f.fecha_vencimiento, f.fecha_pago,
                               f.metodo_pago, f.id_usuario_destino, f.id_medico,
                               COALESCE(c.nombre, 'Mi clínica'),
                               f.referencia_pago, f.fecha_declaracion, f.id_usuario_confirmo,
                               f.id_clinica
                        FROM factura_suscripcion f
                        LEFT JOIN clinicas c ON c.id_clinica = f.id_clinica
                        WHERE f.id_clinica = %s
                           OR f.id_usuario_destino = %s
                        ORDER BY f.fecha_emision DESC, f.id_factura DESC
                        LIMIT 50
                        """,
                        (current_user.id_clinica, current_user.id_usuario),
                    )
                else:
                    cur.execute(
                        """
                        SELECT f.id_factura, f.numero, f.periodo_inicio, f.periodo_fin,
                               f.monto, f.estado, f.fecha_vencimiento, f.fecha_pago,
                               f.metodo_pago, f.id_usuario_destino, f.id_medico,
                               COALESCE(m.nombre, 'Mi licencia'),
                               f.referencia_pago, f.fecha_declaracion, f.id_usuario_confirmo,
                               f.id_clinica
                        FROM factura_suscripcion f
                        LEFT JOIN medicos m ON m.id_medico = f.id_medico
                        WHERE f.id_usuario_destino = %s
                           OR (%s > 0 AND f.id_medico = %s)
                        ORDER BY f.fecha_emision DESC, f.id_factura DESC
                        LIMIT 50
                        """,
                        (
                            current_user.id_usuario,
                            getattr(current_user, "id_medico", 0) or 0,
                            getattr(current_user, "id_medico", 0) or 0,
                        ),
                    )

                for r in cur.fetchall():
                    row = {
                        "id": r[0],
                        "numero": r[1],
                        "periodo_inicio": r[2],
                        "periodo_fin": r[3],
                        "monto": float(r[4]),
                        "estado": r[5],
                        "fecha_vencimiento": r[6],
                        "fecha_pago": r[7],
                        "metodo_pago": r[8],
                        "id_usuario_destino": r[9],
                        "id_medico": r[10],
                        "titular": r[11],
                        "referencia_pago": r[12],
                        "fecha_declaracion": r[13],
                        "id_usuario_confirmo": r[14],
                        "id_clinica": r[15],
                    }
                    row["puede_pagar"] = _puede_gestionar_factura(row) and row[
                        "estado"
                    ] in ("PENDIENTE", "RECHAZADA")
                    row["en_revision"] = row["estado"] in _ESTADOS_EN_REVISION
                    facturas.append(row)

                if es_admin:
                    cur.execute(
                        "SELECT id_clinica, nombre FROM clinicas WHERE activa = TRUE" + espacios.condicion_instituciones(cur) + " ORDER BY nombre"
                    )
                    clinicas_opts = cur.fetchall()
                    cur.execute(
                        "SELECT id_medico, nombre FROM medicos WHERE activo = TRUE ORDER BY nombre"
                    )
                    medicos_opts = cur.fetchall()

                stats["planes"] = len(planes)
                stats["suscripciones"] = (
                    len(suscripciones) if es_admin else len(mis_suscripciones)
                )
                abiertas = [f for f in facturas if f["estado"] in _ESTADOS_ABIERTOS]
                revision = [f for f in facturas if f["estado"] in _ESTADOS_EN_REVISION]
                stats["pendientes"] = len(
                    [f for f in facturas if f["estado"] in ("PENDIENTE", "RECHAZADA")]
                )
                stats["en_revision"] = len(revision)
                stats["monto_pendiente"] = sum(f["monto"] for f in abiertas)
    except Exception as e:
        flash(
            "Módulo de suscripciones no inicializado. "
            "Ejecuta: python init_suscripciones.py",
            "error",
        )
        app.logger.warning(f"suscripciones_list: {e}")

    # Médico solo contrata individual si NO lo cubre ya un plan de clínica
    puede_contratar_medico = bool(
        getattr(current_user, "id_medico", 0)
        and current_user.is_medico
        and not es_admin
        and not clinica_cubre
        and not mi_plan_id
    )
    puede_contratar_clinica = bool(
        es_admin_clinica and current_user.id_clinica and not clinica_cubre
    )

    return render_template(
        "suscripciones.html",
        es_admin=es_admin,
        es_admin_clinica=es_admin_clinica,
        planes=planes,
        suscripciones=suscripciones,
        mis_suscripciones=mis_suscripciones,
        mi_plan_id=mi_plan_id,
        clinica_cubre=clinica_cubre,
        facturas=facturas,
        stats=stats,
        config_cobro=config_cobro,
        clinicas_opts=clinicas_opts,
        medicos_opts=medicos_opts,
        puede_contratar_medico=puede_contratar_medico,
        puede_contratar_clinica=puede_contratar_clinica,
        id_medico_user=getattr(current_user, "id_medico", 0) or 0,
    )


@app.route("/suscripciones/contratar/<int:id_plan>", methods=["POST"])
@login_required
def suscripciones_contratar(id_plan):
    """Self-service: médico sin plan contrata Plan Médico Individual.
    Admin también puede asignar plan a un médico o a una clínica."""
    if not (
        current_user.is_admin
        or current_user.has_perm("suscripciones", "EDITAR")
        or current_user.has_perm("suscripciones", "LEER")
    ):
        flash("No tienes permiso para contratar.", "error")
        return redirect(url_for("index"))

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id_plan, codigo, nombre, precio_mensual, destinatario, activo
                FROM plan_suscripcion WHERE id_plan = %s
                """,
                (id_plan,),
            )
            plan = cur.fetchone()
            if not plan or not plan[5]:
                flash("Plan no disponible.", "error")
                return redirect(url_for("suscripciones_list"))
            _, codigo, nombre_plan, precio, destinatario, _ = plan

            id_cli = None
            id_med = None
            id_usr = None

            if current_user.is_admin and request.form.get("modo_admin") == "1":
                tipo = (request.form.get("tipo_titular") or "").strip().lower()
                if destinatario == "clinica" or tipo == "clinica":
                    try:
                        id_cli = int(request.form.get("id_clinica") or 0)
                    except (TypeError, ValueError):
                        id_cli = 0
                    if not id_cli:
                        flash("Selecciona una clínica.", "error")
                        return redirect(url_for("suscripciones_list"))
                    if destinatario != "clinica":
                        flash("Este plan es para médicos, no para clínicas.", "error")
                        return redirect(url_for("suscripciones_list"))
                    cur.execute(
                        """
                        SELECT 1 FROM suscripcion
                        WHERE id_clinica = %s AND estado = 'ACTIVA'
                        """,
                        (id_cli,),
                    )
                    if cur.fetchone():
                        flash("Esa clínica ya tiene una suscripción activa.", "info")
                        return redirect(url_for("suscripciones_list"))
                    # Contacto de cobros de esa sede (si existe)
                    cur.execute(
                        """
                        SELECT u.id_usuario FROM usuarios u
                        JOIN usuario_rol ur ON ur.id_usuario = u.id_usuario
                        JOIN rol r ON r.id_rol = ur.id_rol
                        WHERE u.id_clinica = %s AND r.codigo = 'admin_clinica'
                          AND u.activo = TRUE
                        LIMIT 1
                        """,
                        (id_cli,),
                    )
                    urow = cur.fetchone()
                    id_usr = urow[0] if urow else None
                else:
                    try:
                        id_med = int(request.form.get("id_medico") or 0)
                    except (TypeError, ValueError):
                        id_med = 0
                    if not id_med:
                        flash("Selecciona un médico.", "error")
                        return redirect(url_for("suscripciones_list"))
                    if destinatario != "medico":
                        flash("Este plan es para clínicas, no para médicos.", "error")
                        return redirect(url_for("suscripciones_list"))
                    cur.execute(
                        "SELECT id_usuario FROM usuarios WHERE id_medico = %s LIMIT 1",
                        (id_med,),
                    )
                    urow = cur.fetchone()
                    id_usr = urow[0] if urow else None
                    cur.execute(
                        """
                        SELECT 1 FROM suscripcion
                        WHERE id_medico = %s AND estado = 'ACTIVA'
                        """,
                        (id_med,),
                    )
                    if cur.fetchone():
                        flash("Ese médico ya tiene una suscripción activa.", "info")
                        return redirect(url_for("suscripciones_list"))
            elif getattr(current_user, "is_admin_clinica", False):
                # Self-service sede: contrata plan de clínica para SU clínica
                if destinatario != "clinica":
                    flash(
                        "Como administrador de clínica solo puedes contratar planes de sede. "
                        "El plan médico individual es para médicos sin cobertura de clínica.",
                        "info",
                    )
                    return redirect(url_for("suscripciones_list"))
                id_cli = current_user.id_clinica
                if not id_cli:
                    flash("Tu usuario no tiene clínica asignada.", "error")
                    return redirect(url_for("suscripciones_list"))
                id_usr = current_user.id_usuario
                cur.execute(
                    """
                    SELECT 1 FROM suscripcion
                    WHERE id_clinica = %s AND estado = 'ACTIVA'
                    """,
                    (id_cli,),
                )
                if cur.fetchone():
                    flash("Tu clínica ya tiene una suscripción activa.", "info")
                    return redirect(url_for("suscripciones_list"))
            else:
                # Self-service médico: plan individual (si la clínica no lo cubre)
                if destinatario != "medico":
                    flash(
                        "Los planes de clínica los contrata el administrador de la sede "
                        "(o el admin del sistema). Tú puedes usar el Plan Médico Individual "
                        "solo si tu clínica aún no tiene licencia.",
                        "info",
                    )
                    return redirect(url_for("suscripciones_list"))
                id_med = getattr(current_user, "id_medico", 0) or 0
                if not id_med:
                    flash(
                        "Tu usuario no está vinculado a un médico. "
                        "Pide a administración que asocie tu cuenta (usuarios.id_medico).",
                        "error",
                    )
                    return redirect(url_for("suscripciones_list"))
                if current_user.id_clinica:
                    cur.execute(
                        """
                        SELECT 1 FROM suscripcion s
                        JOIN plan_suscripcion p ON p.id_plan = s.id_plan
                        WHERE s.id_clinica = %s AND s.estado = 'ACTIVA'
                          AND p.destinatario = 'clinica'
                        """,
                        (current_user.id_clinica,),
                    )
                    if cur.fetchone():
                        flash(
                            "Tu clínica ya tiene licencia activa: estás cubierto. "
                            "No necesitas el plan individual.",
                            "info",
                        )
                        return redirect(url_for("suscripciones_list"))
                id_usr = current_user.id_usuario
                cur.execute(
                    """
                    SELECT 1 FROM suscripcion
                    WHERE estado = 'ACTIVA'
                      AND (id_medico = %s OR id_usuario = %s)
                    """,
                    (id_med, id_usr),
                )
                if cur.fetchone():
                    flash("Ya tienes una suscripción activa.", "info")
                    return redirect(url_for("suscripciones_list"))

            cur.execute(
                """
                INSERT INTO suscripcion
                    (id_plan, id_clinica, id_medico, id_usuario, estado, fecha_inicio)
                VALUES (%s, %s, %s, %s, 'ACTIVA', CURRENT_DATE)
                RETURNING id_suscripcion
                """,
                (id_plan, id_cli, id_med, id_usr),
            )
            id_sus = cur.fetchone()[0]
            fac = _emitir_primera_factura(
                cur, id_sus, id_cli, id_med, id_usr, precio, codigo
            )
            conn.commit()
            _registrar_auditoria(
                conn,
                current_user.id_usuario,
                "CONTRATAR_SUSCRIPCION",
                "suscripcion",
                id_sus,
                f"Contrató {nombre_plan} (${precio}/mes)",
                datos_nuevos={
                    "id_plan": id_plan,
                    "id_medico": id_med,
                    "id_clinica": id_cli,
                },
            )
    if fac:
        flash(
            f"Suscripción activada: {nombre_plan}. "
            f"Se generó la factura {fac[1]} por ${precio}. Págala abajo.",
            "success",
        )
    else:
        flash(f"Suscripción activada: {nombre_plan}.", "success")
    return redirect(url_for("suscripciones_list"))


@app.route("/suscripciones/planes/<int:id_plan>/editar", methods=["POST"])
@login_required
@role_required("admin")
def suscripciones_editar_plan(id_plan):
    from decimal import Decimal, InvalidOperation

    nombre = (request.form.get("nombre") or "").strip()
    descripcion = (request.form.get("descripcion") or "").strip()
    try:
        precio = Decimal((request.form.get("precio_mensual") or "").strip())
        if precio <= 0 or precio > Decimal("999999.99"):
            raise InvalidOperation
    except (InvalidOperation, ValueError):
        flash("Precio inválido.", "error")
        return redirect(url_for("suscripciones_list"))
    if not nombre:
        flash("El nombre del plan es obligatorio.", "error")
        return redirect(url_for("suscripciones_list"))

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT nombre, precio_mensual FROM plan_suscripcion WHERE id_plan = %s",
                (id_plan,),
            )
            ant = cur.fetchone()
            if not ant:
                flash("Plan no encontrado.", "error")
                return redirect(url_for("suscripciones_list"))
            cur.execute(
                """
                UPDATE plan_suscripcion
                SET nombre = %s, descripcion = %s, precio_mensual = %s
                WHERE id_plan = %s
                """,
                (nombre[:120], descripcion or None, precio, id_plan),
            )
            conn.commit()
            _registrar_auditoria(
                conn,
                current_user.id_usuario,
                "EDITAR_PLAN_SUSCRIPCION",
                "plan_suscripcion",
                id_plan,
                f"Plan {nombre}: ${ant[1]} → ${precio}",
                datos_anteriores={"nombre": ant[0], "precio": float(ant[1])},
                datos_nuevos={"nombre": nombre, "precio": float(precio)},
            )
    flash(f"Plan «{nombre}» actualizado (${precio}/mes).", "success")
    return redirect(url_for("suscripciones_list"))


@app.route("/suscripciones/planes/crear", methods=["POST"])
@login_required
@role_required("admin")
def suscripciones_crear_plan():
    from decimal import Decimal, InvalidOperation

    codigo = re.sub(
        r"[^a-z0-9_]+",
        "_",
        (request.form.get("codigo") or "").strip().lower(),
    ).strip("_")[:40]
    nombre = (request.form.get("nombre") or "").strip()[:120]
    descripcion = (request.form.get("descripcion") or "").strip()
    destinatario = (request.form.get("destinatario") or "medico").strip().lower()
    if destinatario not in ("clinica", "medico"):
        destinatario = "medico"
    try:
        precio = Decimal((request.form.get("precio_mensual") or "").strip())
        if precio <= 0 or precio > Decimal("999999.99"):
            raise InvalidOperation
    except (InvalidOperation, ValueError):
        flash("Precio inválido.", "error")
        return redirect(url_for("suscripciones_list"))
    if not codigo or len(codigo) < 2:
        flash("Código de plan inválido (usa letras/números, ej: clinica_plus).", "error")
        return redirect(url_for("suscripciones_list"))
    if not nombre:
        flash("El nombre del plan es obligatorio.", "error")
        return redirect(url_for("suscripciones_list"))

    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT 1 FROM plan_suscripcion WHERE codigo = %s",
                    (codigo,),
                )
                if cur.fetchone():
                    flash(f"Ya existe un plan con código «{codigo}».", "error")
                    return redirect(url_for("suscripciones_list"))
                cur.execute(
                    """
                    INSERT INTO plan_suscripcion
                      (codigo, nombre, descripcion, precio_mensual, destinatario, activo)
                    VALUES (%s, %s, %s, %s, %s, TRUE)
                    RETURNING id_plan
                    """,
                    (codigo, nombre, descripcion or None, precio, destinatario),
                )
                id_plan = cur.fetchone()[0]
                conn.commit()
                _registrar_auditoria(
                    conn,
                    current_user.id_usuario,
                    "CREAR_PLAN_SUSCRIPCION",
                    "plan_suscripcion",
                    id_plan,
                    f"Nuevo plan {codigo}: {nombre} (${precio}/{destinatario})",
                )
        flash(f"Plan «{nombre}» creado (${precio}/mes).", "success")
    except Exception as e:
        app.logger.error(f"crear plan: {e}")
        flash(f"No se pudo crear el plan: {e}", "error")
    return redirect(url_for("suscripciones_list"))


@app.route("/suscripciones/planes/<int:id_plan>/eliminar", methods=["POST"])
@login_required
@role_required("admin")
def suscripciones_eliminar_plan(id_plan):
    """Desactiva el plan (deja de ofrecerse). Las suscripciones ya activas se mantienen."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT codigo, nombre, activo FROM plan_suscripcion WHERE id_plan = %s",
                (id_plan,),
            )
            plan = cur.fetchone()
            if not plan:
                flash("Plan no encontrado.", "error")
                return redirect(url_for("suscripciones_list"))
            if not plan[2]:
                flash("Ese plan ya estaba eliminado.", "info")
                return redirect(url_for("suscripciones_list"))

            cur.execute(
                """
                SELECT COUNT(*) FROM suscripcion
                WHERE id_plan = %s AND estado = 'ACTIVA'
                """,
                (id_plan,),
            )
            activas = cur.fetchone()[0]
            cur.execute(
                "UPDATE plan_suscripcion SET activo = FALSE WHERE id_plan = %s",
                (id_plan,),
            )
            conn.commit()
            _registrar_auditoria(
                conn,
                current_user.id_usuario,
                "ELIMINAR_PLAN_SUSCRIPCION",
                "plan_suscripcion",
                id_plan,
                f"Plan desactivado {plan[0]} ({plan[1]})",
            )
    msg = f"Plan «{plan[1]}» eliminado del catálogo."
    if activas:
        msg += f" Quedan {activas} suscripción(es) activa(s) con ese plan hasta que se cancelen."
    flash(msg, "success")
    return redirect(url_for("suscripciones_list"))


@app.route("/suscripciones/config-cobro", methods=["POST"])
@login_required
@role_required("admin")
def suscripciones_config_cobro():
    campos = {
        "banco": (request.form.get("banco") or "").strip()[:120],
        "tipo_cuenta": (request.form.get("tipo_cuenta") or "Corriente").strip()[:40],
        "numero_cuenta": (request.form.get("numero_cuenta") or "").strip()[:60],
        "titular": (request.form.get("titular") or "").strip()[:160],
        "ruc": (request.form.get("ruc") or "").strip()[:20],
        "email_cobros": (request.form.get("email_cobros") or "").strip()[:120],
        "instrucciones": (request.form.get("instrucciones") or "").strip(),
    }
    if not campos["banco"] or not campos["numero_cuenta"] or not campos["titular"]:
        flash("Banco, cuenta y titular son obligatorios.", "error")
        return redirect(url_for("suscripciones_list"))

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id_config FROM config_cobro ORDER BY id_config LIMIT 1")
            row = cur.fetchone()
            if row:
                cur.execute(
                    """
                    UPDATE config_cobro SET
                      banco=%s, tipo_cuenta=%s, numero_cuenta=%s, titular=%s,
                      ruc=%s, email_cobros=%s, instrucciones=%s, updated_at=NOW()
                    WHERE id_config=%s
                    """,
                    (
                        campos["banco"],
                        campos["tipo_cuenta"],
                        campos["numero_cuenta"],
                        campos["titular"],
                        campos["ruc"] or None,
                        campos["email_cobros"] or None,
                        campos["instrucciones"] or None,
                        row[0],
                    ),
                )
            else:
                cur.execute(
                    """
                    INSERT INTO config_cobro
                      (banco, tipo_cuenta, numero_cuenta, titular, ruc, email_cobros, instrucciones)
                    VALUES (%s,%s,%s,%s,%s,%s,%s)
                    """,
                    (
                        campos["banco"],
                        campos["tipo_cuenta"],
                        campos["numero_cuenta"],
                        campos["titular"],
                        campos["ruc"] or None,
                        campos["email_cobros"] or None,
                        campos["instrucciones"] or None,
                    ),
                )
            conn.commit()
            _registrar_auditoria(
                conn,
                current_user.id_usuario,
                "EDITAR_CONFIG_COBRO",
                "config_cobro",
                None,
                "Actualizó datos bancarios de cobro",
            )
    flash("Datos bancarios de cobro actualizados.", "success")
    return redirect(url_for("suscripciones_list"))


@app.route("/suscripciones/emitir", methods=["POST"])
@login_required
@role_required("admin")
def suscripciones_emitir():
    from datetime import date, timedelta
    from decimal import Decimal

    try:
        id_sus = int(request.form.get("id_suscripcion", 0))
    except (TypeError, ValueError):
        flash("Suscripción inválida.", "error")
        return redirect(url_for("suscripciones_list"))

    hoy = date.today()
    inicio = hoy.replace(day=1)
    if hoy.month == 12:
        fin = hoy.replace(year=hoy.year + 1, month=1, day=1) - timedelta(days=1)
    else:
        fin = hoy.replace(month=hoy.month + 1, day=1) - timedelta(days=1)
    venc = hoy + timedelta(days=10)

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT s.id_suscripcion, s.id_clinica, s.id_medico, s.id_usuario,
                       p.precio_mensual, p.codigo
                FROM suscripcion s
                JOIN plan_suscripcion p ON p.id_plan = s.id_plan
                WHERE s.id_suscripcion = %s AND s.estado = 'ACTIVA'
                """,
                (id_sus,),
            )
            row = cur.fetchone()
            if not row:
                flash("Suscripción no encontrada o inactiva.", "error")
                return redirect(url_for("suscripciones_list"))
            _, id_cli, id_med, id_usr, monto, codigo_plan = row
            cur.execute(
                """
                SELECT 1 FROM factura_suscripcion
                WHERE id_suscripcion = %s AND periodo_inicio = %s AND estado <> 'ANULADA'
                """,
                (id_sus, inicio),
            )
            if cur.fetchone():
                flash("Ya existe una factura para este periodo.", "info")
                return redirect(url_for("suscripciones_list"))
            suf = f"CLI-{id_cli}" if id_cli else f"MED-{id_med}"
            numero = f"FAC-{hoy.strftime('%Y%m')}-{suf}"
            cur.execute(
                """
                INSERT INTO factura_suscripcion
                    (numero, id_suscripcion, id_clinica, id_medico, id_usuario_destino,
                     periodo_inicio, periodo_fin, monto, estado,
                     fecha_emision, fecha_vencimiento, notas)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'PENDIENTE',%s,%s,%s)
                RETURNING id_factura
                """,
                (
                    numero,
                    id_sus,
                    id_cli,
                    id_med,
                    id_usr,
                    inicio,
                    fin,
                    Decimal(str(monto)),
                    hoy,
                    venc,
                    f"Cuota {codigo_plan} — DiabetCare S.A.",
                ),
            )
            id_fac = cur.fetchone()[0]
            conn.commit()
            _registrar_auditoria(
                conn,
                current_user.id_usuario,
                "EMITIR_FACTURA_SUSCRIPCION",
                "factura_suscripcion",
                id_fac,
                f"Emitió {numero} por ${monto}",
            )
    flash(f"Factura {numero} emitida.", "success")
    return redirect(url_for("suscripciones_list"))


@app.route("/suscripciones/pagar/<int:id_factura>", methods=["POST"])
@login_required
def suscripciones_pagar(id_factura):
    """Inicia o completa un pago según método (patrón SaaS)."""
    if not (
        current_user.is_admin
        or current_user.has_perm("suscripciones", "EDITAR")
        or current_user.has_perm("suscripciones", "LEER")
    ):
        flash("No tienes permiso para pagar.", "error")
        return redirect(url_for("index"))

    metodo = (request.form.get("metodo_pago") or "").strip().upper()
    alias = {
        "TARJETA": "Tarjeta",
        "TRANSFERENCIA": "Transferencia",
        "EFECTIVO": "Efectivo",
        "CARD": "Tarjeta",
    }
    if metodo not in alias and metodo not in ("Tarjeta", "Transferencia", "Efectivo"):
        # aceptar valores del select en título
        metodo_norm = (request.form.get("metodo_pago") or "").strip()
        if metodo_norm not in ("Tarjeta", "Transferencia", "Efectivo"):
            flash("Método de pago no válido.", "error")
            return redirect(url_for("suscripciones_list"))
        metodo_label = metodo_norm
    else:
        metodo_label = alias.get(metodo, metodo)

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id_factura, numero, estado, monto,
                       id_usuario_destino, id_medico, id_clinica
                FROM factura_suscripcion WHERE id_factura = %s
                """,
                (id_factura,),
            )
            row = cur.fetchone()
            if not row:
                flash("Factura no encontrada.", "error")
                return redirect(url_for("suscripciones_list"))
            _, numero, estado, monto, id_dest, id_med, _id_cli = row
            factura = {
                "id_usuario_destino": id_dest,
                "id_medico": id_med,
            }
            if not _puede_gestionar_factura(factura):
                flash("Solo puedes pagar tus propias facturas.", "error")
                return redirect(url_for("suscripciones_list"))
            if estado not in ("PENDIENTE", "RECHAZADA"):
                flash(
                    f"La factura {numero} no admite un nuevo pago (estado: {estado}).",
                    "info",
                )
                return redirect(url_for("suscripciones_list"))

            if metodo_label == "Tarjeta":
                # Simulación de pasarela: autorización inmediata
                import secrets

                auth = f"AUTH-{secrets.token_hex(4).upper()}"
                cur.execute(
                    """
                    UPDATE factura_suscripcion
                    SET estado = 'PAGADA',
                        fecha_pago = NOW(),
                        metodo_pago = 'Tarjeta',
                        referencia_pago = %s,
                        fecha_declaracion = NOW(),
                        id_usuario_confirmo = %s,
                        notas = COALESCE(notas,'') || %s
                    WHERE id_factura = %s
                    """,
                    (
                        auth,
                        current_user.id_usuario,
                        f"\n[tarjeta] Cobro simulado autorizado ({auth}).",
                        id_factura,
                    ),
                )
                conn.commit()
                _registrar_auditoria(
                    conn,
                    current_user.id_usuario,
                    "PAGO_TARJETA_SUSCRIPCION",
                    "factura_suscripcion",
                    id_factura,
                    f"Pago con tarjeta simulado {numero} ({auth})",
                    datos_anteriores={"estado": estado},
                    datos_nuevos={"estado": "PAGADA", "referencia": auth},
                )
                flash(
                    f"Pago con tarjeta aprobado. Factura {numero} liquidada ({auth}).",
                    "success",
                )
                return redirect(url_for("suscripciones_list"))

            if metodo_label == "Transferencia":
                # Como Stripe bank transfer: queda abierta hasta conciliación
                cur.execute(
                    """
                    UPDATE factura_suscripcion
                    SET estado = 'ESPERA_TRANSFERENCIA',
                        metodo_pago = 'Transferencia',
                        referencia_pago = %s,
                        fecha_declaracion = NOW(),
                        fecha_pago = NULL,
                        id_usuario_confirmo = NULL,
                        notas = COALESCE(notas,'') || %s
                    WHERE id_factura = %s
                    """,
                    (
                        numero,
                        "\n[transferencia] Cliente declaró haber transferido. "
                        "Esperando conciliación bancaria.",
                        id_factura,
                    ),
                )
                conn.commit()
                _registrar_auditoria(
                    conn,
                    current_user.id_usuario,
                    "DECLARAR_TRANSFERENCIA",
                    "factura_suscripcion",
                    id_factura,
                    f"Declaró transferencia {numero} — en revisión",
                    datos_anteriores={"estado": estado},
                    datos_nuevos={"estado": "ESPERA_TRANSFERENCIA", "ref": numero},
                )
                flash(
                    f"Transferencia declarada para {numero}. "
                    f"Usa la referencia «{numero}». Queda en revisión hasta que "
                    "administración confirme el depósito (o simule el aviso bancario).",
                    "info",
                )
                return redirect(url_for("suscripciones_list"))

            # Efectivo: NUNCA se marca PAGADA aquí (ni el admin "pagando como médico")
            # Si admin registra efectivo recibido, usa /confirmar
            if current_user.is_admin and request.form.get("confirmar_inmediato") == "1":
                cur.execute(
                    """
                    UPDATE factura_suscripcion
                    SET estado = 'PAGADA',
                        fecha_pago = NOW(),
                        metodo_pago = 'Efectivo',
                        referencia_pago = %s,
                        fecha_declaracion = NOW(),
                        id_usuario_confirmo = %s,
                        notas = COALESCE(notas,'') || %s
                    WHERE id_factura = %s
                    """,
                    (
                        f"EFECT-{numero}",
                        current_user.id_usuario,
                        "\n[efectivo] Cobro en caja confirmado por administración.",
                        id_factura,
                    ),
                )
                conn.commit()
                _registrar_auditoria(
                    conn,
                    current_user.id_usuario,
                    "CONFIRMAR_EFECTIVO",
                    "factura_suscripcion",
                    id_factura,
                    f"Confirmó efectivo {numero}",
                )
                flash(f"Efectivo confirmado. Factura {numero} liquidada.", "success")
                return redirect(url_for("suscripciones_list"))

            cur.execute(
                """
                UPDATE factura_suscripcion
                SET estado = 'ESPERA_EFECTIVO',
                    metodo_pago = 'Efectivo',
                    referencia_pago = %s,
                    fecha_declaracion = NOW(),
                    fecha_pago = NULL,
                    id_usuario_confirmo = NULL,
                    notas = COALESCE(notas,'') || %s
                WHERE id_factura = %s
                """,
                (
                    f"EFECT-{numero}",
                    "\n[efectivo] Cliente solicitó pagar en efectivo. "
                    "Pendiente de confirmación en caja por administración.",
                    id_factura,
                ),
            )
            conn.commit()
            _registrar_auditoria(
                conn,
                current_user.id_usuario,
                "SOLICITAR_EFECTIVO",
                "factura_suscripcion",
                id_factura,
                f"Solicitó pago en efectivo {numero}",
                datos_anteriores={"estado": estado},
                datos_nuevos={"estado": "ESPERA_EFECTIVO"},
            )
    flash(
        f"Pago en efectivo solicitado para {numero}. "
        "Un administrador debe confirmarlo cuando reciba el dinero "
        "(no se puede auto-confirmar: no hay comprobante digital).",
        "info",
    )
    return redirect(url_for("suscripciones_list"))


@app.route("/suscripciones/confirmar/<int:id_factura>", methods=["POST"])
@login_required
@role_required("admin")
def suscripciones_confirmar(id_factura):
    """Admin concilia transferencia o confirma efectivo recibido."""
    accion = (request.form.get("accion") or "confirmar").strip().lower()

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT numero, estado, monto, metodo_pago
                FROM factura_suscripcion WHERE id_factura = %s
                """,
                (id_factura,),
            )
            row = cur.fetchone()
            if not row:
                flash("Factura no encontrada.", "error")
                return redirect(url_for("suscripciones_list"))
            numero, estado, monto, metodo = row
            if estado not in _ESTADOS_EN_REVISION:
                flash(
                    f"Solo se confirman facturas en revisión (actual: {estado}).",
                    "error",
                )
                return redirect(url_for("suscripciones_list"))

            if accion == "rechazar":
                cur.execute(
                    """
                    UPDATE factura_suscripcion
                    SET estado = 'RECHAZADA',
                        id_usuario_confirmo = %s,
                        notas = COALESCE(notas,'') || %s
                    WHERE id_factura = %s
                    """,
                    (
                        current_user.id_usuario,
                        "\n[revision] Pago rechazado por administración "
                        "(no se encontró depósito / no se recibió efectivo).",
                        id_factura,
                    ),
                )
                conn.commit()
                _registrar_auditoria(
                    conn,
                    current_user.id_usuario,
                    "RECHAZAR_PAGO_SUSCRIPCION",
                    "factura_suscripcion",
                    id_factura,
                    f"Rechazó pago {numero}",
                    datos_anteriores={"estado": estado},
                    datos_nuevos={"estado": "RECHAZADA"},
                )
                flash(
                    f"Pago de {numero} rechazado. El cliente puede intentar de nuevo.",
                    "info",
                )
                return redirect(url_for("suscripciones_list"))

            cur.execute(
                """
                UPDATE factura_suscripcion
                SET estado = 'PAGADA',
                    fecha_pago = NOW(),
                    id_usuario_confirmo = %s,
                    notas = COALESCE(notas,'') || %s
                WHERE id_factura = %s
                """,
                (
                    current_user.id_usuario,
                    f"\n[revision] Conciliación manual por admin "
                    f"({metodo or 'pago'}, ${monto}).",
                    id_factura,
                ),
            )
            conn.commit()
            _registrar_auditoria(
                conn,
                current_user.id_usuario,
                "CONCILIAR_PAGO_SUSCRIPCION",
                "factura_suscripcion",
                id_factura,
                f"Confirmó/concilió {numero} (${monto})",
                datos_anteriores={"estado": estado},
                datos_nuevos={"estado": "PAGADA"},
            )
    flash(f"Pago confirmado. Factura {numero} liquidada.", "success")
    return redirect(url_for("suscripciones_list"))


@app.route("/suscripciones/simular-transferencia/<int:id_factura>", methods=["POST"])
@login_required
@role_required("admin")
def suscripciones_simular_transferencia(id_factura):
    """Simula el webhook bancario: el banco avisa que llegó el depósito
    con la referencia de la factura (como reconciliación automática de Stripe)."""
    import secrets

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT numero, estado, monto, referencia_pago
                FROM factura_suscripcion WHERE id_factura = %s
                """,
                (id_factura,),
            )
            row = cur.fetchone()
            if not row:
                flash("Factura no encontrada.", "error")
                return redirect(url_for("suscripciones_list"))
            numero, estado, monto, ref = row
            if estado not in ("ESPERA_TRANSFERENCIA", "PENDIENTE"):
                flash(
                    "Solo se simula transferencia sobre facturas pendientes "
                    f"o en espera (actual: {estado}).",
                    "error",
                )
                return redirect(url_for("suscripciones_list"))

            bank_ref = f"BNK-{secrets.token_hex(3).upper()}"
            cur.execute(
                """
                UPDATE factura_suscripcion
                SET estado = 'PAGADA',
                    fecha_pago = NOW(),
                    metodo_pago = 'Transferencia',
                    referencia_pago = COALESCE(referencia_pago, %s),
                    fecha_declaracion = COALESCE(fecha_declaracion, NOW()),
                    id_usuario_confirmo = %s,
                    notas = COALESCE(notas,'') || %s
                WHERE id_factura = %s
                """,
                (
                    numero,
                    current_user.id_usuario,
                    f"\n[banco-sim] Aviso bancario simulado {bank_ref}: "
                    f"depósito ${monto} conciliado por referencia {ref or numero}.",
                    id_factura,
                ),
            )
            conn.commit()
            _registrar_auditoria(
                conn,
                current_user.id_usuario,
                "SIMULAR_TRANSFERENCIA_BANCO",
                "factura_suscripcion",
                id_factura,
                f"Simuló aviso bancario {bank_ref} para {numero}",
                datos_anteriores={"estado": estado},
                datos_nuevos={"estado": "PAGADA", "bank_ref": bank_ref},
            )
    flash(
        f"Simulación bancaria OK ({bank_ref}): depósito conciliado → {numero} PAGADA.",
        "success",
    )
    return redirect(url_for("suscripciones_list"))


# ---------------------------------------------------------------------------
# Portal del paciente (Mi salud)
# ---------------------------------------------------------------------------


def _portal_cita_tuple(cur, row):
    return (
        row[0],
        _nombre_medico_lookup(cur, row[1]),
        _nombre_clinica_lookup(cur, row[2]),
        row[3],
        row[4],
        row[5],
    )


def _portal_cita_destacada(cur, id_pac):
    """Próxima cita futura PROG/CONF; si no hay, la más reciente del historial."""
    if not _pg_table_exists(cur, "citas"):
        return None, None
    cur.execute(
        """
        SELECT ci.fecha_hora, ci.id_medico, ci.id_clinica,
               e.nombre, e.codigo, ci.motivo
        FROM citas ci
        LEFT JOIN cat_estado_cita e ON e.id_estado_cita = ci.id_estado_cita
        WHERE ci.id_paciente = %s AND ci.fecha_hora >= NOW()
          AND e.codigo IN ('PROG', 'CONF')
        ORDER BY ci.fecha_hora ASC LIMIT 1
        """,
        (id_pac,),
    )
    row = cur.fetchone()
    if row:
        return _portal_cita_tuple(cur, row), "proxima"
    cur.execute(
        """
        SELECT ci.fecha_hora, ci.id_medico, ci.id_clinica,
               e.nombre, e.codigo, ci.motivo
        FROM citas ci
        LEFT JOIN cat_estado_cita e ON e.id_estado_cita = ci.id_estado_cita
        WHERE ci.id_paciente = %s
        ORDER BY ci.fecha_hora DESC LIMIT 1
        """,
        (id_pac,),
    )
    row = cur.fetchone()
    if row:
        return _portal_cita_tuple(cur, row), "ultima"
    return None, None


def _portal_guard():
    """None si el usuario es un paciente con expediente; si no, la respuesta a devolver.

    Antes se redirigía siempre a "/" y "/" vuelve a mandar al paciente a
    "/mi-salud": un paciente sin expediente vinculado quedaba en un bucle de
    redirecciones (ERR_TOO_MANY_REDIRECTS).
    """
    if not getattr(current_user, "is_paciente", False):
        flash("Esta sección es solo para pacientes.", "error")
        return redirect(url_for("index"))
    if not _id_paciente_actual():
        return render_template(
            "portal_home.html",
            sin_expediente=True,
            cita_destacada=None,
            cita_tipo=None,
            notif_count=0,
            resumen={"citas": 0, "diagnosticos": 0, "recetas": 0},
        )
    return None


def _portal_db_error(conn, contexto):
    """Registra el error y limpia la transacción abortada para las consultas siguientes."""
    app.logger.exception("Portal paciente: error en %s", contexto)
    try:
        conn.rollback()
    except Exception:
        pass


@app.route("/mi-salud")
@login_required
def portal_home():
    guard = _portal_guard()
    if guard is not None:
        return guard
    id_pac = _id_paciente_actual()
    cita_destacada = None
    cita_tipo = None
    notif_count = 0
    resumen = {"citas": 0, "diagnosticos": 0, "recetas": 0}
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            try:
                if _pg_table_exists(cur, "citas"):
                    cita_destacada, cita_tipo = _portal_cita_destacada(cur, id_pac)
                    cur.execute(
                        "SELECT COUNT(*) FROM citas WHERE id_paciente = %s",
                        (id_pac,),
                    )
                    resumen["citas"] = cur.fetchone()[0]
            except Exception:
                _portal_db_error(conn, "inicio: citas")
            try:
                if _pg_table_exists(cur, "notificacion_paciente"):
                    cur.execute(
                        "SELECT COUNT(*) FROM notificacion_paciente "
                        "WHERE id_paciente = %s AND leida = FALSE",
                        (id_pac,),
                    )
                    notif_count = cur.fetchone()[0]
            except Exception:
                _portal_db_error(conn, "inicio: notificaciones")
            try:
                cur.execute(
                    """
                    SELECT COUNT(*) FROM diagnosticos d
                    JOIN historias_clinicas h ON h.id_historia = d.id_historia
                    WHERE h.id_paciente = %s AND d.visible_paciente = TRUE
                    """,
                    (id_pac,),
                )
                resumen["diagnosticos"] = cur.fetchone()[0]
                cur.execute(
                    """
                    SELECT COUNT(*) FROM prescripciones
                    WHERE id_paciente = %s AND visible_paciente = TRUE
                    """,
                    (id_pac,),
                )
                resumen["recetas"] = cur.fetchone()[0]
            except Exception:
                _portal_db_error(conn, "inicio: diagnósticos/recetas")
    return render_template(
        "portal_home.html",
        cita_destacada=cita_destacada,
        cita_tipo=cita_tipo,
        notif_count=notif_count,
        resumen=resumen,
    )


@app.route("/mi-salud/citas")
@login_required
def portal_citas():
    guard = _portal_guard()
    if guard is not None:
        return guard
    id_pac = _id_paciente_actual()
    citas = []
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            try:
                if _pg_table_exists(cur, "citas"):
                    cur.execute(
                        """
                        SELECT ci.id_cita, ci.fecha_hora, ci.id_medico, ci.id_clinica,
                               e.nombre, e.codigo, ci.motivo
                        FROM citas ci
                        LEFT JOIN cat_estado_cita e ON e.id_estado_cita = ci.id_estado_cita
                        WHERE ci.id_paciente = %s
                        ORDER BY ci.fecha_hora DESC
                        LIMIT 80
                        """,
                        (id_pac,),
                    )
                    for r in cur.fetchall():
                        citas.append((
                            r[0],
                            r[1],
                            _nombre_medico_lookup(cur, r[2]),
                            _nombre_clinica_lookup(cur, r[3]),
                            r[4],
                            r[5],
                            r[6],
                        ))
            except Exception:
                _portal_db_error(conn, "citas")
                citas = []
    return render_template("portal_citas.html", citas=citas)


@app.route("/mi-salud/citas/<int:id_cita>/accion", methods=["POST"])
@login_required
def portal_cita_accion(id_cita):
    """El paciente solo consulta citas; cambios de estado los hace el personal clínico."""
    guard = _portal_guard()
    if guard is not None:
        return guard
    flash(
        "Solo tu médico o la clínica pueden confirmar, cancelar o cambiar el estado de la cita.",
        "info",
    )
    return redirect(url_for("portal_citas"))


@app.route("/mi-salud/diagnosticos")
@login_required
def portal_diagnosticos():
    guard = _portal_guard()
    if guard is not None:
        return guard
    id_pac = _id_paciente_actual()
    rows = []
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            try:
                med_join = (
                    "LEFT JOIN medicos m ON d.id_medico = m.id_medico"
                    if _pg_table_exists(cur, "medicos")
                    else ""
                )
                med_col = "m.nombre" if med_join else "CAST(d.id_medico AS TEXT)"
                cur.execute(
                    f"""
                    SELECT d.fecha_diagnostico, td.nombre, cie.codigo,
                           d.descripcion, {med_col}, d.id_medico
                    FROM diagnosticos d
                    JOIN historias_clinicas h ON h.id_historia = d.id_historia
                    LEFT JOIN cat_tipo_diabetes td ON d.id_tipo_diabetes = td.id_tipo_diabetes
                    LEFT JOIN cat_codigo_cie10 cie ON d.id_cie10 = cie.id_cie10
                    {med_join}
                    WHERE h.id_paciente = %s AND d.visible_paciente = TRUE
                    ORDER BY d.fecha_diagnostico DESC
                    """,
                    (id_pac,),
                )
                raw = cur.fetchall()
                rows = []
                for r in raw:
                    nom_med = r[4] if med_join else _nombre_medico_lookup(cur, r[5])
                    rows.append((r[0], r[1], r[2], r[3], nom_med))
            except Exception:
                _portal_db_error(conn, "diagnósticos")
                rows = []
    return render_template("portal_diagnosticos.html", rows=rows)


@app.route("/mi-salud/recetas")
@login_required
def portal_recetas():
    guard = _portal_guard()
    if guard is not None:
        return guard
    id_pac = _id_paciente_actual()
    rows = []
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            try:
                med_join = (
                    "LEFT JOIN medicos m ON m.id_medico = pr.id_medico"
                    if _pg_table_exists(cur, "medicos")
                    else ""
                )
                med_col = "m.nombre" if med_join else "CAST(pr.id_medico AS TEXT)"
                cur.execute(
                    f"""
                    SELECT pr.fecha_prescripcion, med.nombre_generico, pr.dosis,
                           pr.frecuencia, pr.duracion_dias, pr.indicaciones,
                           {med_col}, pr.estado, pr.id_medico
                    FROM prescripciones pr
                    JOIN medicamentos med ON med.id_medicamento = pr.id_medicamento
                    {med_join}
                    WHERE pr.id_paciente = %s AND pr.visible_paciente = TRUE
                    ORDER BY pr.fecha_prescripcion DESC
                    """,
                    (id_pac,),
                )
                raw = cur.fetchall()
                rows = []
                for r in raw:
                    nom_med = r[6] if med_join else _nombre_medico_lookup(cur, r[8])
                    rows.append((r[0], r[1], r[2], r[3], r[4], r[5], nom_med, r[7]))
            except Exception:
                _portal_db_error(conn, "recetas")
                rows = []
    return render_template("portal_recetas.html", rows=rows)


@app.route("/mi-salud/notificaciones")
@login_required
def portal_notificaciones():
    guard = _portal_guard()
    if guard is not None:
        return guard
    id_pac = _id_paciente_actual()
    rows = []
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            try:
                if _pg_table_exists(cur, "notificacion_paciente"):
                    cur.execute(
                        """
                        SELECT id_notificacion, tipo, titulo, mensaje, enlace, leida, created_at
                        FROM notificacion_paciente
                        WHERE id_paciente = %s
                        ORDER BY created_at DESC LIMIT 100
                        """,
                        (id_pac,),
                    )
                    rows = cur.fetchall()
                    cur.execute(
                        """
                        UPDATE notificacion_paciente SET leida = TRUE
                        WHERE id_paciente = %s AND leida = FALSE
                        """,
                        (id_pac,),
                    )
                    conn.commit()
            except Exception:
                _portal_db_error(conn, "notificaciones")
                rows = []
    return render_template("portal_notificaciones.html", rows=rows)


@app.route("/registro-paciente", methods=["GET", "POST"])
def registro_paciente():
    """Único punto donde el paciente crea usuario/contraseña (con código PAC)."""
    if current_user.is_authenticated:
        if getattr(current_user, "is_paciente", False):
            return redirect(url_for("portal_home"))
        return redirect(url_for("index"))

    error = None
    form = {
        "username": "",
        "codigo_paciente": (request.args.get("codigo") or "").strip().upper(),
        "nombre": "",
    }
    if request.method == "POST":
        username = (request.form.get("username") or "").strip().lower()
        password = request.form.get("password") or ""
        password2 = request.form.get("password2") or ""
        codigo = (request.form.get("codigo_paciente") or "").strip().upper()
        form = {
            "username": username,
            "codigo_paciente": codigo,
            "nombre": (request.form.get("nombre") or "").strip(),
        }
        if not re.match(r"^[a-z0-9_]{3,30}$", username):
            error = "Usuario inválido (3–30: minúsculas, números o _)."
        elif len(password) < 6:
            error = "Contraseña mínima 6 caracteres."
        elif password != password2:
            error = "Las contraseñas no coinciden."
        elif not codigo:
            error = "Indica tu código de paciente (ej. PAC-0001)."
        else:
            try:
                with get_db_connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            "SELECT 1 FROM usuarios WHERE username = %s", (username,)
                        )
                        if cur.fetchone():
                            error = "Ese usuario ya existe."
                        else:
                            cur.execute(
                                """
                                SELECT id_paciente, nombres, apellidos, id_clinica
                                FROM pacientes
                                WHERE UPPER(codigo_paciente) = %s AND activo = TRUE
                                """,
                                (codigo,),
                            )
                            pac = cur.fetchone()
                            if not pac:
                                error = (
                                    "No encontramos ese código. Pídelo en recepción "
                                    "de tu clínica."
                                )
                            else:
                                id_pac, nombres, apellidos, id_cli = pac
                                cur.execute(
                                    "SELECT 1 FROM usuarios WHERE id_paciente = %s",
                                    (id_pac,),
                                )
                                if cur.fetchone():
                                    error = (
                                        "Este expediente ya tiene cuenta. "
                                        "Inicia sesión o recupera tu acceso en clínica."
                                    )
                                else:
                                    cur.execute(
                                        "SELECT id_rol FROM rol WHERE codigo = 'paciente' "
                                        "ORDER BY id_rol LIMIT 1"
                                    )
                                    rol = cur.fetchone()
                                    if not rol:
                                        error = "Rol paciente no configurado. Ejecuta init_portal_paciente.py"
                                    else:
                                        nombre = form["nombre"] or (
                                            f"{nombres or ''} {apellidos or ''}".strip()
                                            or codigo
                                        )
                                        cur.execute(
                                            """
                                            INSERT INTO usuarios
                                              (username, password_hash, nombre, id_clinica,
                                               id_paciente, activo)
                                            VALUES (%s,%s,%s,%s,%s,TRUE)
                                            RETURNING id_usuario
                                            """,
                                            (
                                                username,
                                                generate_password_hash(password),
                                                nombre[:150],
                                                id_cli,
                                                id_pac,
                                            ),
                                        )
                                        id_usr = cur.fetchone()[0]
                                        cur.execute(
                                            "INSERT INTO usuario_rol (id_usuario, id_rol) "
                                            "VALUES (%s,%s)",
                                            (id_usr, rol[0]),
                                        )
                                        conn.commit()
                                        _notificar_paciente(
                                            conn,
                                            id_pac,
                                            "INFO",
                                            "Bienvenido a DiabetCare",
                                            "Tu portal está listo: citas, diagnósticos y recetas.",
                                            "/mi-salud",
                                        )
                                        user = load_user_from_db(conn, id_usr)
                                        if user and _abrir_sesion(conn, user):
                                            flash(
                                                "Cuenta creada. Este es tu portal de paciente.",
                                                "success",
                                            )
                                            return redirect(url_for("portal_home"))
                                        flash(
                                            "Cuenta creada. Inicia sesión con tu usuario "
                                            "y contraseña.",
                                            "success",
                                        )
                                        return redirect(url_for("login"))
            except Exception as e:
                app.logger.exception("registro_paciente: %s", e)
                error = (
                    "No se pudo completar el registro en este momento. "
                    "Inténtalo de nuevo o pide ayuda en recepción."
                )

    return render_template(
        "registro_paciente.html", error=error, form=form, stats=_login_stats()
    )


# ---------------------------------------------------------------------------
# Informes tácticos (matriz del documento técnico)
# ---------------------------------------------------------------------------


@app.route("/informes")
@login_required
@roles_acceso.personal_required
def informes_list():
    busqueda = request.args.get("q", "").strip().lower()
    filtro_tipo = request.args.get("tipo", "Todos")
    por_depto = listar_por_departamento(current_user)

    if busqueda or filtro_tipo != "Todos":
        filtrado = {}
        for depto, items in por_depto.items():
            kept = []
            for inf in items:
                if filtro_tipo != "Todos" and inf["tipo"] != filtro_tipo:
                    continue
                if busqueda and busqueda not in inf["titulo"].lower() and busqueda not in depto.lower():
                    continue
                kept.append(inf)
            if kept:
                filtrado[depto] = kept
        por_depto = filtrado

    visibles = [inf for items in por_depto.values() for inf in items]
    stats = {
        "total": len(visibles),
        "simples": sum(1 for i in visibles if i["tipo"] == "simple"),
        "compuestos": sum(1 for i in visibles if i["tipo"] == "compuesto"),
        "ambos": sum(1 for i in visibles if i["tipo"] == "ambos"),
        "ejecutables": sum(1 for i in visibles if i.get("runner")),
    }
    # Fase 3: el catálogo visible se organiza por propósito (sin "simple/
    # compuesto" ni motores); el tipo técnico sigue en informes.CATALOGO.
    import informes_presentacion

    grupos, atajos = informes_presentacion.agrupar(
        [inf for items in listar_por_departamento(current_user).values() for inf in items],
        request.args.get("q", ""))
    return render_template(
        "informes.html",
        por_depto=por_depto,
        busqueda=request.args.get("q", "").strip(),
        filtro_tipo=filtro_tipo,
        stats=stats,
        grupos=grupos,
        atajos=atajos,
    )


def _ejecutar_informe_filtrado(informe_id, params, para_pdf=False):
    """Ejecuta un informe con sus filtros validados (pantalla y PDF usan esto).

    Devuelve (resultado, campos_filtro, descripcion_filtros, error_filtro).
    Los filtros se activan solo durante esta ejecución (ContextVar)."""
    import informes_filtros as inf_f

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            campos = inf_f.campos(informe_id, current_user, cur, request.args)
            try:
                filtros = inf_f.leer(informe_id, current_user, cur, request.args)
            except inf_f.FiltroInvalido as e:
                return None, campos, {}, str(e)
        conn.rollback()
        try:
            ch = get_ch_client()
        except Exception:
            ch = None
        token = inf_f.ACTIVOS.set(filtros)
        try:
            resultado = ejecutar_informe(informe_id, conn=conn, ch=ch, params=params, user=current_user)
        finally:
            inf_f.ACTIVOS.reset(token)
    desc = inf_f.descripcion(filtros, campos)
    meta = resultado.setdefault("meta", {})
    if desc.get("Período"):
        meta["periodo"] = desc["Período"]
        # Los textos fijos del informe no deben contradecir el filtro aplicado.
        for sec in resultado.get("sections") or []:
            if sec.get("title"):
                sec["title"] = (sec["title"].replace("todo el histórico", "período elegido"))
        if meta.get("nota"):
            meta["nota"] = meta["nota"].replace(" Sin filtro de periodo.", "")
    if filtros.get("anio") and not desc.get("Período"):
        meta["periodo"] = f"Año del registro: {filtros['anio']}"
    # En pantalla el aviso va junto al filtro de año; en el PDF, en la nota.
    if para_pdf and "anio" in inf_f.POR_INFORME.get(informe_id, []):
        meta["nota"] = ((meta.get("nota") or "") + " " + inf_f.NOTA_ANIO).strip()
    return resultado, campos, desc, None


@app.route("/informes/<informe_id>")
@login_required
@roles_acceso.personal_required
def informe_detalle(informe_id):
    informe = get_informe(informe_id)
    if not informe:
        flash("Informe no encontrado.", "error")
        return redirect(url_for("informes_list"))

    roles_ok = set(informe.get("roles") or [])
    if not current_user.is_admin and not (current_user.roles & roles_ok):
        flash("No tienes permiso para este informe.", "error")
        return redirect(url_for("informes_list"))

    params = {p["name"]: request.args.get(p["name"], p.get("default", ""))
              for p in (informe.get("params") or [])}

    error = None
    resultado = None
    campos_filtro, filtros_desc = [], {}
    if informe.get("runner") is None:
        resultado = {
            "enlace": informe.get("enlace"),
            "nota": informe.get("nota") or "Este objetivo se cubre en la pantalla operativa indicada.",
            "sections": [],
            "meta": {"motor": informe.get("motor")},
        }
    else:
        try:
            resultado, campos_filtro, filtros_desc, error = _ejecutar_informe_filtrado(informe_id, params)
        except Exception as e:
            app.logger.exception("Error ejecutando informe %s", informe_id)
            error = ("No se pudo ejecutar el informe con los datos disponibles. "
                     "El detalle técnico quedó en el registro de la aplicación.")

    import informes_presentacion

    return render_template(
        "informe_detalle.html",
        presentacion=informes_presentacion.presentar(informe),
        informe=informe,
        resultado=resultado,
        params=params,
        error=error,
        ambito=_ambito_informe(current_user),
        campos_filtro=campos_filtro,
        filtros_desc=filtros_desc,
        instantanea=__import__("informes_filtros").INSTANTANEA.get(informe_id),
        nota_anio=(__import__("informes_filtros").NOTA_ANIO
                   if any(c["name"] == "anio" for c in campos_filtro) else None),
    )


def _ambito_informe(user) -> str:
    """Texto del ámbito de datos de un informe (pantalla y PDF), sin nombres
    de personas: el consultorio de un médico se muestra como 'Consultorio propio'."""
    if user.is_admin or (user.has_role("analista")
                         and not (user.roles & {"medico", "admin_clinica"})):
        return "Todas las clínicas y consultorios"
    if not getattr(user, "id_clinica", 0):
        return "Sin ámbito asignado"
    if getattr(user, "en_consultorio", False):
        return "Consultorio propio"
    for e in getattr(user, "espacios", None) or []:
        if e.id_clinica == user.id_clinica:
            return f"Institución: {e.nombre}"
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT nombre FROM clinicas WHERE id_clinica = %s", (user.id_clinica,))
                fila = cur.fetchone()
                if fila:
                    return f"Institución: {fila[0]}"
    except Exception:
        pass
    return f"Clínica #{user.id_clinica}"


def _entorno_datos() -> str | None:
    nombre = str(DB_CONFIG.get("dbname", ""))
    return "ensayo" if any(m in nombre for m in ("ensayo", "pruebas", "_pytest")) else None


@app.route("/informes/<informe_id>/pdf")
@login_required
@roles_acceso.personal_required
def informe_pdf(informe_id):
    informe = get_informe(informe_id)
    if not informe:
        flash("Informe no encontrado.", "error")
        return redirect(url_for("informes_list"))

    roles_ok = set(informe.get("roles") or [])
    if not current_user.is_admin and not (current_user.roles & roles_ok):
        flash("No tienes permiso para este informe.", "error")
        return redirect(url_for("informes_list"))

    if not informe.get("runner"):
        flash("Este informe no tiene datos exportables.", "error")
        return redirect(url_for("informe_detalle", informe_id=informe_id))

    params = {p["name"]: request.args.get(p["name"], p.get("default", ""))
              for p in (informe.get("params") or [])}

    try:
        resultado, _campos, filtros_desc, error_filtro = _ejecutar_informe_filtrado(informe_id, params, para_pdf=True)
        if error_filtro:
            flash(error_filtro, "error")
            return redirect(url_for("informe_detalle", informe_id=informe_id))
        etiquetas = {p["name"]: p.get("label") or p["name"] for p in (informe.get("params") or [])}
        contexto = {
            "ambito": _ambito_informe(current_user),
            "filtros": {**{etiquetas[k]: v for k, v in params.items() if str(v).strip()},
                        **{k: v for k, v in filtros_desc.items() if k != "Período"}},
            "entorno": _entorno_datos(),
        }
        pdf_bytes = build_informe_pdf(informe, resultado, contexto)
    except Exception as e:
        app.logger.exception("Error generando PDF %s", informe_id)
        flash("No se pudo generar el PDF. El detalle técnico quedó en el registro de la aplicación.",
              "error")
        return redirect(url_for("informe_detalle", informe_id=informe_id))

    from io import BytesIO

    safe_name = "".join(c if c.isalnum() else "_" for c in informe.get("titulo", "informe"))[:60]
    return send_file(
        BytesIO(pdf_bytes),
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"{safe_name}.pdf",
    )


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Rutas en módulos propios (Fase 3). Las dependencias de este módulo se
# resuelven en tiempo de llamada vía app.extensions["diabetcare"].
# ---------------------------------------------------------------------------
app.extensions["diabetcare"] = sys.modules[__name__]
app.jinja_env.globals["gestion_huella"] = lambda nombre, ciudad: gestion_reglas.huella(
    {"nombre": nombre, "ciudad": ciudad})
import rutas_espacios  # noqa: E402
import rutas_facturas  # noqa: E402
import rutas_gestion  # noqa: E402

rutas_espacios.registrar(app)
rutas_gestion.registrar(app)
rutas_facturas.registrar(app)


if __name__ == "__main__":
    # debug desactivado por defecto: el depurador de Werkzeug permite ejecutar
    # código. Activar solo en local con FLASK_DEBUG=1 en .env.
    app.run(
        debug=flag("FLASK_DEBUG", False),
        host=opcional("FLASK_RUN_HOST", "127.0.0.1"),
        port=int(opcional("FLASK_RUN_PORT", "5000")),
    )
