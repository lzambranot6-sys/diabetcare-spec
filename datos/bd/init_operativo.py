"""
init_operativo.py — Inicializa la capa operativa en PostgreSQL.

Tablas:
  - clinicas, medicos, usuarios, rol, usuario_rol

Sincroniza clínicas/médicos hacia ClickHouse (dim_clinica / dim_medico).

Uso: python init_operativo.py
"""
if __package__ in (None, ""):  # ejecución directa (python datos/bd/init_operativo.py): carpetas del proyecto
    import sys as _sys, pathlib as _pl
    _sys.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))
    import _rutas  # noqa: E402,F401


import sys

import psycopg2
from werkzeug.security import generate_password_hash

from config import DB_CONFIG
from env_config import requerir, variable_password_demo, verificar_passwords_demo
from ch_config import get_ch_client

CLINICAS_SEED = [
    (1, "Clínica Central DiabetCare", "Guayaquil"),
    (2, "DiabetCare Norte", "Quito"),
    (3, "DiabetCare Sur", "Cuenca"),
    (4, "DiabetCare Oriente", "Ambato"),
    (5, "DiabetCare Costa", "Manta"),
]

MEDICOS_SEED = [
    (1, "Dr. Carlos Pérez", "Endocrinología", "ENDOCRINOLOGIA", 1),
    (2, "Dra. Ana Rodríguez", "Medicina Interna", "MEDICINA_INTERNA", 1),
    (3, "Dr. Luis Torres", "Endocrinología", "ENDOCRINOLOGIA", 2),
    (4, "Dra. María Gómez", "Medicina General", "GENERAL", 3),
    (5, "Dr. Jorge Herrera", "Endocrinología", "ENDOCRINOLOGIA", 4),
    (6, "Dra. Patricia Vega", "Medicina Interna", "MEDICINA_INTERNA", 5),
]

ROLES_SEED = [
    (1, "admin", "Administrador"),
    (2, "medico", "Médico"),
    (3, "analista", "Analista de Datos"),
    (4, "admin_clinica", "Administrador de Clínica"),
]

# username, variable de entorno con la contraseña (.env), nombre, id_clinica,
# id_medico (opcional), [codigos_rol...]. Sin contraseñas en el código.
USUARIOS_SEED = [
    ("admin", variable_password_demo("admin"), "Administrador del Sistema", None, None, ["admin"]),
    ("medico", variable_password_demo("medico"), "Dr. Carlos Pérez", 1, 1, ["medico"]),
    ("analista", variable_password_demo("analista"), "Analista de Datos", None, None, ["analista"]),
    # Ejemplo multi-rol: médico que también analiza
    ("jefe", variable_password_demo("jefe"), "Dra. Ana Rodríguez (Jefe clínico)", 1, 2, ["medico", "analista"]),
    # Contacto de cobros de la sede (contrata/paga plan de clínica)
    ("clinica", variable_password_demo("clinica"), "Gestión Clínica Sur (cobros)", 1, None, ["admin_clinica"]),
]


def crear_tablas(conn):
    with conn.cursor() as cur:
        cur.execute("DROP TABLE IF EXISTS usuario_rol CASCADE")
        cur.execute("DROP TABLE IF EXISTS usuarios CASCADE")
        cur.execute("DROP TABLE IF EXISTS rol CASCADE")
        cur.execute("DROP TABLE IF EXISTS medicos CASCADE")
        cur.execute("DROP TABLE IF EXISTS clinicas CASCADE")

        cur.execute("""
            CREATE TABLE clinicas (
                id_clinica  SERIAL PRIMARY KEY,
                nombre      VARCHAR(150) NOT NULL,
                ciudad      VARCHAR(100) NOT NULL,
                activa      BOOLEAN NOT NULL DEFAULT TRUE,
                created_at  TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)

        cur.execute("""
            CREATE TABLE medicos (
                id_medico     SERIAL PRIMARY KEY,
                nombre        VARCHAR(150) NOT NULL,
                especialidad  VARCHAR(100) NOT NULL,
                codigo_especialidad VARCHAR(40) NOT NULL DEFAULT 'GENERAL',
                id_clinica    INTEGER NOT NULL REFERENCES clinicas(id_clinica),
                activo        BOOLEAN NOT NULL DEFAULT TRUE,
                created_at    TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)

        cur.execute("""
            CREATE TABLE rol (
                id_rol   SERIAL PRIMARY KEY,
                codigo   VARCHAR(20) NOT NULL UNIQUE,
                nombre   VARCHAR(100) NOT NULL
            )
        """)

        cur.execute("""
            CREATE TABLE usuarios (
                id_usuario    SERIAL PRIMARY KEY,
                username      VARCHAR(50) NOT NULL UNIQUE,
                password_hash VARCHAR(255) NOT NULL,
                nombre        VARCHAR(150) NOT NULL,
                id_clinica    INTEGER REFERENCES clinicas(id_clinica),
                id_medico     INTEGER REFERENCES medicos(id_medico),
                activo        BOOLEAN NOT NULL DEFAULT TRUE,
                created_at    TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)

        cur.execute("""
            CREATE TABLE usuario_rol (
                id_usuario INTEGER NOT NULL REFERENCES usuarios(id_usuario) ON DELETE CASCADE,
                id_rol     INTEGER NOT NULL REFERENCES rol(id_rol) ON DELETE CASCADE,
                PRIMARY KEY (id_usuario, id_rol)
            )
        """)
    conn.commit()
    print("OK Tablas: clinicas, medicos, usuarios, rol, usuario_rol")


def sembrar_datos(conn):
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO clinicas (id_clinica, nombre, ciudad) VALUES (%s, %s, %s)",
            CLINICAS_SEED,
        )
        cur.execute(
            "SELECT setval(pg_get_serial_sequence('clinicas', 'id_clinica'), "
            "(SELECT MAX(id_clinica) FROM clinicas))"
        )

        cur.executemany(
            "INSERT INTO medicos (id_medico, nombre, especialidad, codigo_especialidad, id_clinica) "
            "VALUES (%s, %s, %s, %s, %s)",
            MEDICOS_SEED,
        )
        cur.execute(
            "SELECT setval(pg_get_serial_sequence('medicos', 'id_medico'), "
            "(SELECT MAX(id_medico) FROM medicos))"
        )

        cur.executemany(
            "INSERT INTO rol (id_rol, codigo, nombre) VALUES (%s, %s, %s)",
            ROLES_SEED,
        )
        cur.execute(
            "SELECT setval(pg_get_serial_sequence('rol', 'id_rol'), "
            "(SELECT MAX(id_rol) FROM rol))"
        )

        cur.execute("SELECT codigo, id_rol FROM rol")
        rol_map = {codigo: id_rol for codigo, id_rol in cur.fetchall()}

        for username, var_password, nombre, id_clinica, id_medico, roles in USUARIOS_SEED:
            cur.execute(
                "INSERT INTO usuarios (username, password_hash, nombre, id_clinica, id_medico) "
                "VALUES (%s, %s, %s, %s, %s) RETURNING id_usuario",
                (username, generate_password_hash(requerir(var_password)), nombre, id_clinica, id_medico),
            )
            id_usuario = cur.fetchone()[0]
            for codigo in roles:
                cur.execute(
                    "INSERT INTO usuario_rol (id_usuario, id_rol) VALUES (%s, %s)",
                    (id_usuario, rol_map[codigo]),
                )
    conn.commit()
    print("OK Datos demo: 5 clinicas, 6 medicos, roles y usuarios")
    print("   admin / (contraseña en DEMO_ADMIN_PASSWORD)")
    print("   medico / (contraseña en DEMO_MEDICO_PASSWORD)")
    print("   analista / (contraseña en DEMO_ANALISTA_PASSWORD)")
    print("   jefe / (contraseña en DEMO_JEFE_PASSWORD)  (roles: medico + analista)")
    print("   clinica / (contraseña en DEMO_CLINICA_PASSWORD)  (admin_clinica — cobros de sede)")


def sincronizar_clickhouse():
    """Copia clinicas/medicos de PG → dim_clinica / dim_medico en ClickHouse."""
    try:
        ch = get_ch_client()
    except ImportError:
        print("AVISO: clickhouse-connect no instalado; se omite sync.")
        return False
    except Exception as e:
        print(f"AVISO: ClickHouse no disponible ({e}); sync pendiente.")
        print("   Cuando levantes ClickHouse corre: python sync_operativo_ch.py")
        return False

    conn = psycopg2.connect(**DB_CONFIG)
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id_clinica, nombre, ciudad FROM clinicas ORDER BY id_clinica"
            )
            clinicas = cur.fetchall()
            cur.execute(
                "SELECT id_medico, nombre, especialidad, id_clinica "
                "FROM medicos ORDER BY id_medico"
            )
            medicos = cur.fetchall()
    finally:
        conn.close()

    ch.command("DROP TABLE IF EXISTS diabetcare.dim_clinica")
    ch.command("""
        CREATE TABLE diabetcare.dim_clinica (
            id_clinica UInt32,
            nombre     String,
            ciudad     String
        ) ENGINE = MergeTree() ORDER BY id_clinica
    """)
    if clinicas:
        ch.insert(
            "diabetcare.dim_clinica",
            [list(r) for r in clinicas],
            column_names=["id_clinica", "nombre", "ciudad"],
        )

    ch.command("DROP TABLE IF EXISTS diabetcare.dim_medico")
    ch.command("""
        CREATE TABLE diabetcare.dim_medico (
            id_medico    UInt32,
            nombre       String,
            especialidad String,
            id_clinica   UInt32
        ) ENGINE = MergeTree() ORDER BY id_medico
    """)
    if medicos:
        ch.insert(
            "diabetcare.dim_medico",
            [list(r) for r in medicos],
            column_names=["id_medico", "nombre", "especialidad", "id_clinica"],
        )

    print(f"OK Sync ClickHouse: {len(clinicas)} clinicas, {len(medicos)} medicos")
    return True


def main():
    from guardia_bd import exigir_base_desechable
    exigir_base_desechable(DB_CONFIG, "init_operativo.py (DROP/recreación de tablas)")
    # Antes de tocar la BD (este script BORRA y recrea tablas): si falta
    # alguna contraseña demo, se detiene sin hacer nada.
    verificar_passwords_demo(*(u[0] for u in USUARIOS_SEED))
    print("Inicializando capa operativa (PostgreSQL)...")
    try:
        conn = psycopg2.connect(**DB_CONFIG)
    except Exception as e:
        print(f"ERROR: No se pudo conectar a PostgreSQL: {e}")
        print(f"   Config: {DB_CONFIG['host']}:{DB_CONFIG['port']}/{DB_CONFIG['dbname']}")
        sys.exit(1)

    try:
        crear_tablas(conn)
        sembrar_datos(conn)
    finally:
        conn.close()

    sincronizar_clickhouse()
    print("\nListo. Login y CRUD de clinicas/medicos usan PostgreSQL.")
    print("Dashboard, registros y analisis siguen en ClickHouse.")


if __name__ == "__main__":
    main()
