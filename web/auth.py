"""Autenticación con Flask-Login y usuarios en PostgreSQL (capa operativa).

Roles en tablas rol + usuario_rol (un usuario puede tener varios roles).
Permisos finos en permisos + rol_permiso (códigos "{MODULO}_{ACCION}",
p.ej. PACIENTES_CREAR); el menú dinámico se arma a partir de los módulos
donde el usuario tiene al menos el permiso "*_LEER" (ver modulo.py / app.py).
"""

import hashlib
import logging
import secrets
from functools import wraps

from psycopg2 import errors as pg_errors

import espacios
from flask import flash, redirect, request, url_for
from flask_login import LoginManager, UserMixin, current_user
from werkzeug.security import check_password_hash, generate_password_hash

_log = logging.getLogger(__name__)

login_manager = LoginManager()
login_manager.login_view = "login"


@login_manager.unauthorized_handler
def _no_autenticado():
    from flask import request
    from seguridad import error_json, peticion_json

    if peticion_json():
        return error_json("sesion", "Tu sesión expiró. Inicia sesión de nuevo.", 401)
    return redirect(url_for("login", next=request.url))
login_manager.login_message = "Inicia sesión para acceder al sistema."


# Freemium: gratis para todos los roles de negocio; premium exige licencia.
MODULOS_GRATIS = frozenset(
    {"dashboard", "pacientes", "citas", "recetas", "suscripciones"}
)
MODULOS_PREMIUM = frozenset(
    {"registros", "analisis", "informes", "dimensiones"}
)
# Prefijos de URL que requieren licencia (si el usuario no es admin).
RUTAS_PREMIUM = (
    "/registros",
    "/analisis",
    "/informes",
    "/dimensiones",
)


class User(UserMixin):
    def __init__(self, id_usuario, username, roles, nombre, id_clinica=0,
                 permisos=None, modulos=None, id_medico=0, tiene_licencia=False,
                 origen_licencia=None, modulos_bloqueados=None, id_paciente=0,
                 codigo_especialidad=None):
        self.id = str(id_usuario)
        self.id_usuario = id_usuario
        self.username = username
        self.roles = set(roles or [])
        self.nombre = nombre
        self.id_clinica = id_clinica or 0
        # Médico vinculado (agenda propia). 0 = sin vínculo.
        self.id_medico = id_medico or 0
        # Paciente vinculado (portal Mi salud). 0 = sin vínculo.
        self.id_paciente = id_paciente or 0
        # Permisos finos: set de códigos "{MODULO}_{ACCION}" (p.ej. "CITAS_CREAR")
        self.permisos = set(permisos or [])
        # Módulos accesibles (para menú dinámico): lista de dicts
        # {codigo, nombre, ruta, orden}
        self.modulos = modulos or []
        # Freemium: True si admin, plan individual o plan de clínica que lo cubre
        self.tiene_licencia = bool(tiene_licencia)
        self.origen_licencia = origen_licencia  # 'admin' | 'individual' | 'clinica' | None
        # Módulos premium que el rol tendría pero están bloqueados sin licencia
        self.modulos_bloqueados = modulos_bloqueados or []
        # Especialidad del médico vinculado (GENERAL, ENDOCRINOLOGIA, …)
        self.codigo_especialidad = codigo_especialidad
        # Modelo de espacios (pg_004): espacios permitidos y tipo del activo.
        self.espacios = []
        self.ambito_tipo = None

    @property
    def rol(self):
        """Etiqueta para navbar: roles unidos por coma."""
        order = ["admin", "admin_clinica", "medico", "analista", "paciente"]
        ordered = [r for r in order if r in self.roles]
        extra = sorted(self.roles - set(order))
        return ", ".join(ordered + extra) if (ordered or extra) else "sin rol"

    def has_role(self, *codigos):
        return bool(self.roles & set(codigos))

    def has_perm(self, codigo_modulo, accion="LEER"):
        """¿Tiene el usuario el permiso {MODULO}_{ACCION}? admin siempre True
        (salvo en modo clínico: ver roles_acceso)."""
        if self.is_admin:
            return True
        return f"{codigo_modulo.upper()}_{accion.upper()}" in self.permisos

    @property
    def is_admin(self):
        """Administrador global. En "modo clínico" (acto clínico ejecutado
        con el rol médico) devuelve False: el usuario actúa como médico y
        dentro de su ámbito, sin privilegios globales."""
        if "admin" not in self.roles:
            return False
        from roles_acceso import modo_clinico_activo
        return not modo_clinico_activo()

    @property
    def is_admin_clinica(self):
        """Contacto de cobros de una clínica/sede (sin ser admin global)."""
        return "admin_clinica" in self.roles

    @property
    def is_medico(self):
        return "medico" in self.roles

    @property
    def is_analista(self):
        return "analista" in self.roles

    @property
    def is_paciente(self):
        return "paciente" in self.roles

    @property
    def sin_ambito(self):
        """Personal clínico (médico / admin de clínica) sin clínica asignada.

        Hasta que exista el modelo de médico independiente (pendiente de
        aprobación), no hay forma segura de acotar qué datos puede ver: se
        aplica cierre seguro y no accede a datos clínicos ni de pacientes.
        """
        if self.is_admin:
            return False
        return bool(self.roles & {"medico", "admin_clinica"}) and not self.id_clinica

    @property
    def en_consultorio(self):
        """Trabaja ahora en su consultorio independiente (no en una institución)."""
        return self.ambito_tipo == "consultorio_independiente"

    @property
    def es_freemium(self):
        """Usuario de negocio en capa gratuita (sin licencia de pago)."""
        if self.is_admin or self.is_paciente:
            return False
        return not self.tiene_licencia


def _consultar_licencia(cur, id_usuario, id_clinica, id_medico, roles):
    """Devuelve (tiene_licencia: bool, origen: str|None).

    - admin / analista (staff DiabetCare): acceso completo sin pagar
    - paciente: acceso a su portal (no paga licencia SaaS del staff)
    - plan individual ACTIVO del médico/usuario
    - plan de clínica ACTIVO de su sede (cubre a todo el staff de esa clínica)
    """
    role_set = set(roles or [])
    if "admin" in role_set:
        return True, "admin"
    staff = {"medico", "admin_clinica", "analista"}
    if "paciente" in role_set and not (role_set & staff):
        return True, "paciente"
    # Analista interno de la plataforma: no es cliente de cobro
    if "analista" in role_set and "medico" not in role_set and "admin_clinica" not in role_set:
        return True, "staff"

    try:
        with _savepoint(cur):
            if id_medico:
                cur.execute(
                    """
                    SELECT 1 FROM suscripcion
                    WHERE estado = 'ACTIVA' AND id_medico = %s
                    LIMIT 1
                    """,
                    (id_medico,),
                )
                if cur.fetchone():
                    return True, "individual"
            cur.execute(
                """
                SELECT 1 FROM suscripcion
                WHERE estado = 'ACTIVA' AND id_usuario = %s AND id_medico IS NOT NULL
                LIMIT 1
                """,
                (id_usuario,),
            )
            if cur.fetchone():
                return True, "individual"
            if id_clinica:
                cur.execute(
                    """
                    SELECT 1 FROM suscripcion s
                    JOIN plan_suscripcion p ON p.id_plan = s.id_plan
                    WHERE s.estado = 'ACTIVA' AND s.id_clinica = %s
                      AND p.destinatario = 'clinica'
                    LIMIT 1
                    """,
                    (id_clinica,),
                )
                if cur.fetchone():
                    return True, "clinica"
    except Exception as e:
        # Cierre seguro (Fase 2, decisión J): si no se puede comprobar la
        # licencia, el usuario queda en capa gratuita (antes se concedía).
        _log.warning("No se pudo comprobar la licencia del usuario %s: %s",
                     id_usuario, type(e).__name__)
        return False, None
    return False, None


class _savepoint:
    """SAVEPOINT alrededor de una consulta opcional.

    En PostgreSQL un error aborta toda la transacción: sin savepoint, la
    consulta de respaldo y las siguientes fallarían con
    InFailedSqlTransaction. Con él, el error se revierte solo hasta aquí.
    """

    def __init__(self, cur):
        self.cur = cur

    def __enter__(self):
        self.cur.execute("SAVEPOINT dc_auth")
        return self

    def __exit__(self, tipo, *a):
        if tipo is None:
            self.cur.execute("RELEASE SAVEPOINT dc_auth")
        else:
            self.cur.execute("ROLLBACK TO SAVEPOINT dc_auth")
        return False


_COLUMNAS_USUARIO = (
    "id_usuario, username, password_hash, nombre, id_clinica, id_medico, id_paciente",
    "id_usuario, username, password_hash, nombre, id_clinica, id_medico",
    "id_usuario, username, password_hash, nombre, id_clinica",
)


def _fila_usuario(cur, condicion, valor):
    """Lee el usuario probando primero el esquema completo y, SOLO si faltan
    columnas (BD sin migrar), los esquemas antiguos. Cualquier otro error
    (conexión, permisos…) se propaga en lugar de ocultarse."""
    for i, columnas in enumerate(_COLUMNAS_USUARIO):
        try:
            with _savepoint(cur):
                cur.execute(
                    f"SELECT {columnas} FROM usuarios WHERE {condicion} AND activo = TRUE",
                    (valor,),
                )
                return cur.fetchone()
        except pg_errors.UndefinedColumn:
            if i == len(_COLUMNAS_USUARIO) - 1:
                raise
    return None


# Módulos visibles en el menú principal por rol (capa UX; no altera rol_permiso).
MENU_POR_ROL = {
    "admin": frozenset({
        "dashboard", "pacientes", "citas", "clinicas", "medicos",
        "infraestructura", "suscripciones",
    }),
    "medico": frozenset({
        "dashboard", "pacientes", "citas", "recetas", "analisis", "historias",
        "registros", "informes", "derivaciones", "laboratorio",
    }),
    "analista": frozenset({
        "dashboard", "registros", "analisis", "informes",
    }),
    "admin_clinica": frozenset({
        "dashboard", "pacientes", "citas", "suscripciones", "informes",
    }),
}

# Entrada de menú sintética (no requiere fila en modulo/rol_permiso).
MENU_HISTORIAS = {
    "codigo": "historias",
    "nombre": "Historias",
    "ruta": "/historias",
    "orden": 45,
}


def _codigo_especialidad_medico(cur, id_medico):
    if not id_medico:
        return None
    try:
        with _savepoint(cur):
            cur.execute(
                "SELECT codigo_especialidad FROM medicos WHERE id_medico = %s AND activo = TRUE",
                (id_medico,),
            )
            row = cur.fetchone()
            return row[0] if row else None
    except (pg_errors.UndefinedColumn, pg_errors.UndefinedTable):
        return None


def _filtrar_modulos_menu(modulos, codigos_rol, codigo_especialidad=None):
    """Filtra módulos del menú según rol/especialidad; permisos de ruta sin cambios."""
    role_set = set(codigos_rol or [])
    staff = {"admin", "medico", "admin_clinica", "analista"}
    if "paciente" in role_set and not (role_set & staff):
        return list(modulos)

    allowed = set()
    if "admin" in role_set:
        allowed |= MENU_POR_ROL["admin"]
    if "medico" in role_set:
        allowed |= MENU_POR_ROL["medico"]
    if "analista" in role_set:
        allowed |= MENU_POR_ROL["analista"]
    if "admin_clinica" in role_set:
        allowed |= MENU_POR_ROL["admin_clinica"]

    if not allowed:
        return list(modulos)

    filtered = [m for m in modulos if m.get("codigo") in allowed]

    if "medico" in role_set and "historias" in allowed:
        if not any(m.get("codigo") == "historias" for m in filtered):
            filtered.append(dict(MENU_HISTORIAS))

    filtered.sort(key=lambda m: (m.get("orden") or 999, m.get("nombre") or ""))
    return filtered


def _aplicar_freemium_modulos(modulos, tiene_licencia, is_admin):
    """Separa módulos visibles vs bloqueados por freemium."""
    if is_admin or tiene_licencia:
        return list(modulos), []
    visibles = []
    bloqueados = []
    for m in modulos:
        if m["codigo"] in MODULOS_PREMIUM:
            bloqueados.append(m)
        else:
            visibles.append(m)
    return visibles, bloqueados


def _roles_for_user(cur, id_usuario):
    """Devuelve [(id_rol, codigo), ...] para los roles activos del usuario."""
    cur.execute(
        """
        SELECT r.id_rol, r.codigo
        FROM usuario_rol ur
        JOIN rol r ON r.id_rol = ur.id_rol
        WHERE ur.id_usuario = %s AND r.estado = 'ACTIVO'
        """,
        (id_usuario,),
    )
    return cur.fetchall()


def _permisos_modulos_for_roles(cur, id_roles):
    """Permisos finos (set de códigos) + módulos accesibles (lista ordenada)
    para una lista de id_rol. Un módulo es accesible si el usuario tiene el
    permiso "{MODULO}_LEER" en alguno de sus roles."""
    if not id_roles:
        return set(), []

    cur.execute(
        """
        SELECT DISTINCT p.codigo
        FROM rol_permiso rp
        JOIN permisos p ON p.id_permiso = rp.id_permiso
        WHERE rp.id_rol = ANY(%s)
        """,
        (list(id_roles),),
    )
    permisos = {row[0] for row in cur.fetchall()}

    cur.execute(
        """
        SELECT DISTINCT m.codigo, m.nombre, m.ruta, m.orden
        FROM rol_permiso rp
        JOIN permisos p ON p.id_permiso = rp.id_permiso
        JOIN modulo m ON m.codigo = p.modulo
        WHERE rp.id_rol = ANY(%s) AND p.codigo LIKE '%%_LEER'
        ORDER BY m.orden
        """,
        (list(id_roles),),
    )
    modulos = [
        {"codigo": r[0], "nombre": r[1], "ruta": r[2], "orden": r[3]}
        for r in cur.fetchall()
    ]
    return permisos, modulos


def _user_from_row(cur, row):
    """row: id_usuario, username, password_hash, nombre, id_clinica
    [, id_medico [, id_paciente]]"""
    roles_rows = _roles_for_user(cur, row[0])
    if not roles_rows:
        return None
    id_roles = [r[0] for r in roles_rows]
    codigos_rol = [r[1] for r in roles_rows]
    try:
        with _savepoint(cur):
            permisos, modulos = _permisos_modulos_for_roles(cur, id_roles)
    except (pg_errors.UndefinedTable, pg_errors.UndefinedColumn):
        # Si las tablas de permisos/módulos aún no existen (BD no migrada),
        # el login sigue funcionando solo con roles (sin permisos finos).
        permisos, modulos = set(), []
    id_medico = row[5] if len(row) > 5 else 0
    id_paciente = row[6] if len(row) > 6 else 0
    id_clinica = row[4] or 0
    codigo_especialidad = None
    if id_medico and "medico" in codigos_rol:
        codigo_especialidad = _codigo_especialidad_medico(cur, id_medico)
    # Fase 3 (modelo de espacios, pg_004): el ámbito activo sale de los
    # espacios permitidos (consultorio propio + afiliaciones aprobadas), se
    # revalida en cada carga y, ante cualquier error, queda vacío (cierre seguro).
    espacios_usuario, ambito_tipo = [], None
    if set(codigos_rol) & {"medico", "admin_clinica"} and "admin" not in codigos_rol:
        try:
            with _savepoint(cur):
                if espacios.modelo_activo(cur):
                    espacios_usuario = espacios.espacios_permitidos(
                        cur, codigos_rol, id_medico, id_clinica)
                    activo = espacios.resolver_activo(
                        espacios_usuario, espacios.preferido_en_sesion(), id_clinica)
                    id_clinica = activo.id_clinica if activo else 0
                    ambito_tipo = activo.tipo if activo else None
        except Exception as e:
            _log.warning("No se pudo resolver el ámbito del usuario %s: %s",
                         row[0], type(e).__name__)
            espacios_usuario, id_clinica, ambito_tipo = [], 0, None
    tiene_lic, origen = _consultar_licencia(
        cur, row[0], id_clinica, id_medico, codigos_rol
    )
    is_admin = "admin" in codigos_rol
    # Paciente puro: solo módulos de portal (aunque el menú venga vacío por seed)
    if "paciente" in codigos_rol and not (
        {"medico", "admin", "admin_clinica", "analista"} & set(codigos_rol)
    ):
        modulos = [m for m in modulos if m["codigo"] == "portal_paciente"]
        if not modulos:
            modulos = [
                {
                    "codigo": "portal_paciente",
                    "nombre": "Mi salud",
                    "ruta": "/mi-salud",
                    "orden": 1,
                }
            ]
        modulos_vis, modulos_bloq = modulos, []
        tiene_lic, origen = True, "paciente"
    else:
        modulos_vis, modulos_bloq = _aplicar_freemium_modulos(
            modulos, tiene_lic, is_admin
        )
        modulos_vis = _filtrar_modulos_menu(
            modulos_vis, codigos_rol, codigo_especialidad
        )
        modulos_bloq = _filtrar_modulos_menu(
            modulos_bloq, codigos_rol, codigo_especialidad
        )
        # _filtrar_modulos_menu añade "Historias" a cualquier lista del médico;
        # en la de bloqueados no corresponde (Historias no es premium y ya
        # está entre los visibles).
        visibles = {m.get("codigo") for m in modulos_vis}
        modulos_bloq = [m for m in modulos_bloq if m.get("codigo") not in visibles]
    usuario = User(
        row[0],
        row[1],
        codigos_rol,
        row[3],
        id_clinica,
        permisos=permisos,
        modulos=modulos_vis,
        id_medico=id_medico,
        tiene_licencia=tiene_lic,
        origen_licencia=origen,
        modulos_bloqueados=modulos_bloq,
        id_paciente=id_paciente,
        codigo_especialidad=codigo_especialidad,
    )
    usuario.espacios = espacios_usuario
    usuario.ambito_tipo = ambito_tipo
    return usuario


def load_user_from_db(conn, user_id):
    with conn.cursor() as cur:
        r = _fila_usuario(cur, "id_usuario = %s", int(user_id))
        if not r:
            return None
        return _user_from_row(cur, r)


_hash_ficticio = None


def _igualar_tiempo(password):
    """Verifica contra un hash aleatorio cuando el usuario no existe, para que
    el tiempo de respuesta no revele qué usuarios existen."""
    global _hash_ficticio
    if _hash_ficticio is None:
        _hash_ficticio = generate_password_hash(secrets.token_urlsafe(16))
    check_password_hash(_hash_ficticio, password or "")


def authenticate(conn, username, password):
    with conn.cursor() as cur:
        r = _fila_usuario(cur, "username = %s", username)
        if not r:
            _igualar_tiempo(password)
            return None
        if not r[2] or not check_password_hash(r[2], password or ""):
            return None
        return _user_from_row(cur, r)


def role_required(*roles):
    def decorator(f):
        @wraps(f)
        def wrapped(*args, **kwargs):
            from seguridad import error_json, peticion_json

            if not current_user.is_authenticated:
                if peticion_json():
                    return error_json("sesion", "Tu sesión expiró. Inicia sesión de nuevo.", 401)
                return redirect(url_for("login", next=request.url))
            if not current_user.has_role(*roles):
                if peticion_json():
                    return error_json("permiso", "Tu cuenta no tiene permiso para esta acción.", 403)
                flash("No tienes permiso para acceder a esta sección.", "error")
                return redirect(url_for("index"))
            return f(*args, **kwargs)

        return wrapped

    return decorator


def license_required(f):
    """Bloquea módulos premium si el usuario está en capa gratuita."""

    @wraps(f)
    def wrapped(*args, **kwargs):
        if not current_user.is_authenticated:
            return redirect(url_for("login", next=request.url))
        if current_user.is_admin or getattr(current_user, "tiene_licencia", False):
            return f(*args, **kwargs)
        flash(
            "Esta función es Premium. Activa un plan en Suscripciones "
            "(individual o que tu clínica contrate uno) para desbloquearla.",
            "info",
        )
        return redirect(url_for("suscripciones_list"))

    return wrapped


def ruta_requiere_licencia(path: str) -> bool:
    if not path:
        return False
    for prefijo in RUTAS_PREMIUM:
        if path == prefijo or path.startswith(prefijo + "/"):
            return True
    return False


FILTRO_SIN_ACCESO = " AND 0 = 1"


def clinic_filter_clause(roles, id_clinica, alias="dc"):
    """Filtro de clínica para consultas analíticas.

    - admin: ve todo.
    - médico / admin de clínica: solo su clínica; SIN clínica no ve nada
      (antes veía todas las clínicas).
    - analista (staff de la plataforma): ve todo.
    - cualquier otro rol: no ve nada (cierre seguro).
    """
    role_set = set(roles) if not isinstance(roles, set) else roles
    if "admin" in role_set:
        return ""
    if "medico" in role_set or "admin_clinica" in role_set:
        if id_clinica:
            return f" AND {alias}.id_clinica = {int(id_clinica)}"
        return FILTRO_SIN_ACCESO
    if "analista" in role_set:
        return ""
    return FILTRO_SIN_ACCESO


def esc_ch(value):
    """Escapa comillas simples para literales String en ClickHouse."""
    return str(value).replace("\\", "\\\\").replace("'", "''")


# ---------------------------------------------------------------------------
# Sesiones con token real (para poder "forzar cierre de sesión" desde
# /auditoria, igual que sp_registrar_sesion / sp_forzar_logout en CLAB).
# ---------------------------------------------------------------------------

def generate_session_token() -> str:
    """Token aleatorio que se guarda en la cookie de sesión de Flask."""
    return secrets.token_urlsafe(32)


def hash_token(raw_token: str) -> str:
    """Hash del token para guardar en BD (nunca el token en claro)."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
