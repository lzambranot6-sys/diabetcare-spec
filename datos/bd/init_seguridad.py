"""
init_seguridad.py — Amplía la capa operativa (PostgreSQL) con un sistema de
roles y auditoría completo, inspirado en el esquema `usuarios` de CLAB.

IMPORTANTE: init_hospital.py YA crea `permisos` (codigo, nombre, modulo) y
`rol_permiso` (id_rol, id_permiso) con un puñado de permisos de ejemplo
(PAC_VER, PAC_EDIT, LAB_ORD, RX_EMIT, FAC_VER, AUD_VER). Este script NO
duplica esas tablas: las AMPLÍA con un código sistemático
"{MODULO}_{ACCION}" (p.ej. PACIENTES_CREAR, PACIENTES_LEER...) para
cubrir los 18 módulos reales de la app, dejando intactos los códigos
legado.

Tablas nuevas:
  - modulo             (secciones de la aplicación, para menú dinámico)
  - rol_bd             (roles reales de PostgreSQL, para acceso directo a la BD)
  - rol_rol_bd         (relación rol de app -> rol de BD)
  - rol_bd_esquema_permiso (permisos GRANT por esquema para cada rol de BD)

También amplía tablas ya existentes:
  - rol            -> descripcion, estado, fecha_creacion
  - sesiones_usuario -> expira_en (para poder expirar/forzar sesiones)
  - auditoria_log  -> resultado, datos_anteriores, datos_nuevos
  - permisos       -> se insertan códigos sistemáticos por módulo (no se borra nada)

Uso: python init_seguridad.py
"""
if __package__ in (None, ""):  # ejecución directa (python datos/bd/init_seguridad.py): carpetas del proyecto
    import sys as _sys, pathlib as _pl
    _sys.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))
    import _rutas  # noqa: E402,F401


import sys

import psycopg2

from config import DB_CONFIG

# ---------------------------------------------------------------------------
# Módulos de la aplicación (código, nombre, descripción, ruta, orden)
# ---------------------------------------------------------------------------
# Solo módulos del producto usable (alineados con Accesos rápidos).
# Historias/Lab/Farmacia/Seguros/Personal/Catálogos/Indicadores quedan fuera del menú.
MODULOS = [
    ("dashboard", "Dashboard", "Panel principal con métricas e indicadores", "/", 1),
    ("registros", "Registros", "Listado de registros clínicos (ClickHouse)", "/registros", 2),
    ("analisis", "Análisis", "Análisis y perfiles clínicos", "/analisis", 3),
    ("pacientes", "Pacientes", "Gestión de pacientes", "/pacientes", 4),
    ("citas", "Citas", "Agenda y citas médicas", "/citas", 5),
    ("recetas", "Recetas", "Emitir recetas al paciente con control de alergias", "/recetas", 6),
    ("dimensiones", "Dimensiones", "Dimensiones del modelo analítico", "/dimensiones", 7),
    ("informes", "Informes", "Informes tácticos simples y compuestos", "/informes", 8),
    ("clinicas", "Clínicas", "Gestión de clínicas", "/clinicas", 9),
    ("medicos", "Médicos", "Gestión de médicos", "/medicos", 10),
    ("infraestructura", "Infraestructura", "Hospitales y camas", "/infraestructura", 11),
    ("suscripciones", "Suscripciones", "Planes, cobros y pagos de licencia", "/suscripciones", 12),
    ("portal_paciente", "Mi salud", "Portal del paciente: citas, diagnósticos y recetas", "/mi-salud", 13),
    ("usuarios", "Usuarios", "Alta, edición y activación de usuarios", "/usuarios", 14),
    ("roles", "Roles", "Roles, permisos y roles de base de datos", "/roles", 15),
    ("auditoria", "Auditoría", "Sesiones, intentos de login y bitácora", "/auditoria", 16),
    ("derivaciones", "Derivaciones", "Referencias a endocrinología y seguimiento especializado", "/derivaciones", 17),
    ("laboratorio", "Laboratorio", "Órdenes y resultados de laboratorio clínico", "/laboratorio", 18),
]

PERMISOS = ["CREAR", "LEER", "EDITAR", "ELIMINAR"]

# codigo_rol -> {codigo_modulo: [permisos]}
# "*" como lista de permisos = los 4 permisos completos.
ROL_PERMISOS = {
    "admin": {m[0]: PERMISOS for m in MODULOS},
    "medico": {
        "dashboard": ["LEER"],
        "registros": ["LEER"],
        "analisis": ["LEER"],
        "pacientes": ["CREAR", "LEER", "EDITAR"],
        "citas": ["CREAR", "LEER", "EDITAR"],
        "recetas": ["CREAR", "LEER", "EDITAR"],
        "informes": ["LEER"],
        "suscripciones": ["LEER", "EDITAR"],  # plan individual (si no lo cubre la clínica)
        "derivaciones": ["CREAR", "LEER", "EDITAR"],
        "laboratorio": ["LEER", "CREAR", "EDITAR"],
    },
    # Contacto de facturación de una sede (modelo SaaS clínico habitual)
    "admin_clinica": {
        "dashboard": ["LEER"],
        "registros": ["LEER"],
        "pacientes": ["LEER"],
        "citas": ["LEER"],
        "informes": ["LEER"],
        "suscripciones": ["LEER", "EDITAR", "CREAR"],
    },
    "analista": {
        "dashboard": ["LEER"],
        "registros": ["LEER"],
        "analisis": ["LEER", "CREAR"],
        "dimensiones": ["LEER", "CREAR", "EDITAR"],
        "informes": ["LEER", "CREAR"],
        "derivaciones": ["LEER"],
        "laboratorio": ["LEER"],
    },
    # Paciente: solo su portal (no ve módulos clínicos del staff)
    "paciente": {
        "portal_paciente": ["LEER", "EDITAR"],  # ver + confirmar citas
    },
}

# Médicos pueden publicar contenido al portal del paciente
ROL_PERMISOS["medico"]["portal_paciente"] = ["LEER", "EDITAR"]

# Asegura que admin tenga siempre Usuarios / Roles / Auditoría aunque
# se amplíe la lista MODULOS más adelante.
for _mod in ("usuarios", "roles", "auditoria"):
    ROL_PERMISOS.setdefault("admin", {})
    ROL_PERMISOS["admin"][_mod] = list(PERMISOS)

# Roles reales de PostgreSQL (solo para acceso directo opcional a la BD,
# independiente de los permisos de la aplicación).
ROLES_BD = [
    ("diabetcare_admin", "Acceso completo de lectura/escritura en el esquema public"),
    ("diabetcare_medico", "Lectura/escritura clínica limitada"),
    ("diabetcare_analista", "Solo lectura para análisis y reportes"),
]

# codigo_rol_app -> (nombre_rol_bd, permisos sobre esquema public)
ROL_ROL_BD = {
    "admin": ("diabetcare_admin", dict(select=True, insert=True, update=True, delete=True)),
    "medico": ("diabetcare_medico", dict(select=True, insert=True, update=True, delete=False)),
    "analista": ("diabetcare_analista", dict(select=True, insert=False, update=False, delete=False)),
}


def run(cur, sql, params=None):
    cur.execute(sql, params)


def col_exists(cur, table, column):
    cur.execute(
        """
        SELECT 1 FROM information_schema.columns
        WHERE table_name = %s AND column_name = %s
        """,
        (table, column),
    )
    return cur.fetchone() is not None


def table_exists(cur, table):
    cur.execute(
        "SELECT 1 FROM information_schema.tables WHERE table_name = %s",
        (table,),
    )
    return cur.fetchone() is not None


def crear_tablas(conn):
    with conn.cursor() as cur:
        print("Ampliando tabla rol...")
        if not col_exists(cur, "rol", "descripcion"):
            run(cur, "ALTER TABLE rol ADD COLUMN descripcion VARCHAR(200)")
        if not col_exists(cur, "rol", "estado"):
            run(cur, "ALTER TABLE rol ADD COLUMN estado VARCHAR(10) NOT NULL DEFAULT 'ACTIVO'")
        if not col_exists(cur, "rol", "fecha_creacion"):
            run(cur, "ALTER TABLE rol ADD COLUMN fecha_creacion DATE NOT NULL DEFAULT CURRENT_DATE")

        print("Ampliando tabla sesiones_usuario...")
        if not col_exists(cur, "sesiones_usuario", "expira_en"):
            run(
                cur,
                "ALTER TABLE sesiones_usuario ADD COLUMN expira_en TIMESTAMP "
                "NOT NULL DEFAULT (NOW() + INTERVAL '8 hours')",
            )

        print("Ampliando tabla auditoria_log...")
        if not col_exists(cur, "auditoria_log", "resultado"):
            run(
                cur,
                "ALTER TABLE auditoria_log ADD COLUMN resultado VARCHAR(20) "
                "NOT NULL DEFAULT 'EXITOSO'",
            )
        if not col_exists(cur, "auditoria_log", "datos_anteriores"):
            run(cur, "ALTER TABLE auditoria_log ADD COLUMN datos_anteriores JSONB")
        if not col_exists(cur, "auditoria_log", "datos_nuevos"):
            run(cur, "ALTER TABLE auditoria_log ADD COLUMN datos_nuevos JSONB")

        print("Creando tabla modulo...")
        run(cur, """
            CREATE TABLE IF NOT EXISTS modulo (
                id_modulo    SERIAL PRIMARY KEY,
                codigo       VARCHAR(40) NOT NULL UNIQUE,
                nombre       VARCHAR(100) NOT NULL,
                descripcion  VARCHAR(255),
                ruta         VARCHAR(120),
                orden        INTEGER NOT NULL DEFAULT 0
            )
        """)
        # permisos / rol_permiso YA existen (creados por init_hospital.py):
        #   permisos(id_permiso, codigo UNIQUE, nombre, modulo)
        #   rol_permiso(id_rol, id_permiso)  PK compuesta
        # Solo nos aseguramos de que existan por si se corre este script solo.
        run(cur, """
            CREATE TABLE IF NOT EXISTS permisos (
                id_permiso SERIAL PRIMARY KEY,
                codigo VARCHAR(50) NOT NULL UNIQUE,
                nombre VARCHAR(120) NOT NULL,
                modulo VARCHAR(60)
            )
        """)
        run(cur, """
            CREATE TABLE IF NOT EXISTS rol_permiso (
                id_rol INT NOT NULL REFERENCES rol(id_rol) ON DELETE CASCADE,
                id_permiso INT NOT NULL REFERENCES permisos(id_permiso) ON DELETE CASCADE,
                PRIMARY KEY (id_rol, id_permiso)
            )
        """)
        run(cur, """
            CREATE TABLE IF NOT EXISTS rol_bd (
                id_rol_bd     SERIAL PRIMARY KEY,
                nombre_rol_bd VARCHAR(60) NOT NULL UNIQUE,
                descripcion   VARCHAR(200),
                fecha_creacion DATE NOT NULL DEFAULT CURRENT_DATE
            )
        """)
        run(cur, """
            CREATE TABLE IF NOT EXISTS rol_rol_bd (
                id_rol_rol_bd  SERIAL PRIMARY KEY,
                id_rol         INTEGER NOT NULL REFERENCES rol(id_rol) ON DELETE CASCADE,
                id_rol_bd      INTEGER NOT NULL REFERENCES rol_bd(id_rol_bd) ON DELETE CASCADE,
                vigente        BOOLEAN NOT NULL DEFAULT TRUE,
                fecha_asignacion DATE NOT NULL DEFAULT CURRENT_DATE,
                UNIQUE (id_rol, id_rol_bd)
            )
        """)
        run(cur, """
            CREATE TABLE IF NOT EXISTS rol_bd_esquema_permiso (
                id_rbep        SERIAL PRIMARY KEY,
                id_rol_bd      INTEGER NOT NULL REFERENCES rol_bd(id_rol_bd) ON DELETE CASCADE,
                nombre_esquema VARCHAR(60) NOT NULL DEFAULT 'public',
                permiso_select BOOLEAN NOT NULL DEFAULT FALSE,
                permiso_insert BOOLEAN NOT NULL DEFAULT FALSE,
                permiso_update BOOLEAN NOT NULL DEFAULT FALSE,
                permiso_delete BOOLEAN NOT NULL DEFAULT FALSE,
                fecha_asignacion DATE NOT NULL DEFAULT CURRENT_DATE,
                vigente        BOOLEAN NOT NULL DEFAULT TRUE,
                UNIQUE (id_rol_bd, nombre_esquema)
            )
        """)
    conn.commit()
    print("OK Esquema de seguridad creado/ampliado.")


def _codigo_permiso(codigo_modulo: str, accion: str) -> str:
    """Código sistemático: PACIENTES_CREAR, PACIENTES_LEER, ..."""
    return f"{codigo_modulo.upper()}_{accion}"


def sembrar_modulos_permisos(conn):
    with conn.cursor() as cur:
        for codigo, nombre, desc, ruta, orden in MODULOS:
            cur.execute(
                """
                INSERT INTO modulo (codigo, nombre, descripcion, ruta, orden)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (codigo) DO UPDATE SET
                    nombre = EXCLUDED.nombre,
                    descripcion = EXCLUDED.descripcion,
                    ruta = EXCLUDED.ruta,
                    orden = EXCLUDED.orden
                """,
                (codigo, nombre, desc, ruta, orden),
            )
        # Un permiso sistemático por cada (módulo × acción). No se tocan los
        # códigos legado (PAC_VER, LAB_ORD, etc.) sembrados por init_hospital.py.
        total = 0
        for codigo_modulo, nombre_modulo, _desc, _ruta, _orden in MODULOS:
            for accion in PERMISOS:
                codigo_permiso = _codigo_permiso(codigo_modulo, accion)
                nombre = f"{accion.capitalize()} — {nombre_modulo}"
                cur.execute(
                    """
                    INSERT INTO permisos (codigo, nombre, modulo)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (codigo) DO UPDATE SET
                        nombre = EXCLUDED.nombre, modulo = EXCLUDED.modulo
                    """,
                    (codigo_permiso, nombre, codigo_modulo),
                )
                total += 1
    conn.commit()
    print(f"OK {len(MODULOS)} módulos, {total} permisos sistemáticos ({len(PERMISOS)} acciones c/u).")


def sembrar_rol_permiso(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT id_rol, codigo FROM rol")
        rol_por_codigo = {codigo: id_rol for id_rol, codigo in cur.fetchall()}
        cur.execute("SELECT id_permiso, codigo FROM permisos")
        permiso_por_codigo = {codigo: id_permiso for id_permiso, codigo in cur.fetchall()}

        total = 0
        for codigo_rol, modulos_permisos in ROL_PERMISOS.items():
            id_rol = rol_por_codigo.get(codigo_rol)
            if not id_rol:
                continue
            for codigo_modulo, acciones in modulos_permisos.items():
                for accion in acciones:
                    codigo_permiso = _codigo_permiso(codigo_modulo, accion)
                    id_permiso = permiso_por_codigo.get(codigo_permiso)
                    if not id_permiso:
                        continue
                    cur.execute(
                        "INSERT INTO rol_permiso (id_rol, id_permiso) VALUES (%s, %s) "
                        "ON CONFLICT DO NOTHING",
                        (id_rol, id_permiso),
                    )
                    total += 1

        # Quitar del menú módulos que ya no forman parte del producto usable
        # (laboratorio, farmacia, seguros, historias, etc.)
        mods_ok = [m[0] for m in MODULOS]
        cur.execute(
            """
            DELETE FROM rol_permiso rp
            USING permisos p
            WHERE rp.id_permiso = p.id_permiso
              AND p.modulo IS NOT NULL
              AND NOT (p.modulo = ANY(%s))
            """,
            (mods_ok,),
        )
        print(f"OK Permisos de módulos fuera de menú eliminados: {cur.rowcount}")
        cur.execute(
            "DELETE FROM modulo WHERE NOT (codigo = ANY(%s))",
            (mods_ok,),
        )
        print(f"OK Módulos fuera de producto eliminados del menú: {cur.rowcount}")
    conn.commit()
    print(f"OK {total} asignaciones rol_permiso (códigos sistemáticos).")


def crear_roles_bd_reales(conn):
    """Crea roles reales de PostgreSQL (CREATE ROLE) y les otorga permisos
    sobre el esquema public, igual que sp_crear_rol_clab / sp_rol_bd_grant_esquema
    en CLAB. Estos roles son para acceso DIRECTO a la BD (psql), no para las
    conexiones de la app Flask (que siguen usando el usuario de DB_CONFIG).
    """
    with conn.cursor() as cur:
        for nombre_rol_bd, descripcion in ROLES_BD:
            cur.execute(
                "SELECT 1 FROM rol_bd WHERE nombre_rol_bd = %s", (nombre_rol_bd,)
            )
            if not cur.fetchone():
                cur.execute(
                    "INSERT INTO rol_bd (nombre_rol_bd, descripcion) VALUES (%s, %s)",
                    (nombre_rol_bd, descripcion),
                )
            cur.execute(
                "SELECT 1 FROM pg_roles WHERE rolname = %s", (nombre_rol_bd,)
            )
            if not cur.fetchone():
                cur.execute(f'CREATE ROLE "{nombre_rol_bd}" NOLOGIN')

        cur.execute("SELECT id_rol, codigo FROM rol")
        rol_por_codigo = {codigo: id_rol for id_rol, codigo in cur.fetchall()}
        cur.execute("SELECT id_rol_bd, nombre_rol_bd FROM rol_bd")
        rolbd_por_nombre = {nombre: id_rol_bd for id_rol_bd, nombre in cur.fetchall()}

        for codigo_rol, (nombre_rol_bd, permisos) in ROL_ROL_BD.items():
            id_rol = rol_por_codigo.get(codigo_rol)
            id_rol_bd = rolbd_por_nombre.get(nombre_rol_bd)
            if not id_rol or not id_rol_bd:
                continue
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
                (
                    id_rol_bd,
                    permisos["select"],
                    permisos["insert"],
                    permisos["update"],
                    permisos["delete"],
                ),
            )
            privilegios = []
            if permisos["select"]:
                privilegios.append("SELECT")
            if permisos["insert"]:
                privilegios.append("INSERT")
            if permisos["update"]:
                privilegios.append("UPDATE")
            if permisos["delete"]:
                privilegios.append("DELETE")
            if privilegios:
                priv_sql = ", ".join(privilegios)
                cur.execute(f'GRANT USAGE ON SCHEMA public TO "{nombre_rol_bd}"')
                cur.execute(
                    f'GRANT {priv_sql} ON ALL TABLES IN SCHEMA public TO "{nombre_rol_bd}"'
                )
    conn.commit()
    print(f"OK {len(ROLES_BD)} roles de BD reales creados/actualizados con GRANT.")


def main():
    print("Inicializando sistema de roles y auditoría (PostgreSQL)...")
    try:
        conn = psycopg2.connect(**DB_CONFIG)
    except Exception as e:
        print(f"ERROR: No se pudo conectar a PostgreSQL: {e}")
        sys.exit(1)

    try:
        crear_tablas(conn)
        sembrar_modulos_permisos(conn)
        sembrar_rol_permiso(conn)
        try:
            crear_roles_bd_reales(conn)
        except Exception as e:
            conn.rollback()
            print(f"AVISO: No se pudieron crear roles reales de PostgreSQL "
                  f"(requiere privilegios de superusuario): {e}")
    finally:
        conn.close()

    print("\nListo. Tablas modulo/permiso/rol_permiso/rol_bd/rol_rol_bd/"
          "rol_bd_esquema_permiso creadas y sembradas.")


if __name__ == "__main__":
    main()
