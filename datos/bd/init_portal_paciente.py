"""Portal del paciente: vinculo usuario-paciente, visibilidad clinica y notificaciones.

Uso: python init_portal_paciente.py
Luego: python init_seguridad.py  (para permisos del rol paciente)
"""
if __package__ in (None, ""):  # ejecución directa (python datos/bd/init_portal_paciente.py): carpetas del proyecto
    import sys as _sys, pathlib as _pl
    _sys.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))
    import _rutas  # noqa: E402,F401


import sys
from datetime import datetime, timedelta

import psycopg2
from werkzeug.security import generate_password_hash

from config import DB_CONFIG
from env_config import password_demo, verificar_passwords_demo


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
        """
        SELECT 1 FROM information_schema.tables
        WHERE table_schema = 'public' AND table_name = %s
        """,
        (table,),
    )
    return cur.fetchone() is not None


def main():
    verificar_passwords_demo("paciente")
    print("Inicializando portal del paciente...")
    try:
        conn = psycopg2.connect(**DB_CONFIG)
    except Exception as e:
        print(f"ERROR: {e}")
        sys.exit(1)

    with conn.cursor() as cur:
        if not col_exists(cur, "usuarios", "id_paciente"):
            cur.execute(
                "ALTER TABLE usuarios ADD COLUMN id_paciente INTEGER "
                "REFERENCES pacientes(id_paciente)"
            )
            print("OK usuarios.id_paciente")

        if table_exists(cur, "diagnosticos") and not col_exists(
            cur, "diagnosticos", "visible_paciente"
        ):
            cur.execute(
                "ALTER TABLE diagnosticos ADD COLUMN visible_paciente "
                "BOOLEAN NOT NULL DEFAULT FALSE"
            )
            print("OK diagnosticos.visible_paciente")

        if table_exists(cur, "prescripciones") and not col_exists(
            cur, "prescripciones", "visible_paciente"
        ):
            cur.execute(
                "ALTER TABLE prescripciones ADD COLUMN visible_paciente "
                "BOOLEAN NOT NULL DEFAULT FALSE"
            )
            print("OK prescripciones.visible_paciente")

        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS notificacion_paciente (
                id_notificacion SERIAL PRIMARY KEY,
                id_paciente INTEGER NOT NULL REFERENCES pacientes(id_paciente)
                    ON DELETE CASCADE,
                tipo VARCHAR(40) NOT NULL DEFAULT 'INFO',
                -- CITA | DIAGNOSTICO | RECETA | INFO
                titulo VARCHAR(160) NOT NULL,
                mensaje TEXT,
                enlace VARCHAR(200),
                leida BOOLEAN NOT NULL DEFAULT FALSE,
                created_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
            """
        )
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_notif_pac_leida
            ON notificacion_paciente (id_paciente, leida, created_at DESC)
            """
        )
        print("OK notificacion_paciente")

        # Rol paciente
        if col_exists(cur, "rol", "estado"):
            cur.execute(
                """
                INSERT INTO rol (codigo, nombre, estado)
                VALUES ('paciente', 'Paciente', 'ACTIVO')
                ON CONFLICT (codigo) DO UPDATE SET
                    nombre = EXCLUDED.nombre, estado = 'ACTIVO'
                """
            )
        else:
            cur.execute(
                """
                INSERT INTO rol (codigo, nombre)
                VALUES ('paciente', 'Paciente')
                ON CONFLICT (codigo) DO UPDATE SET nombre = EXCLUDED.nombre
                """
            )
        cur.execute("SELECT id_rol FROM rol WHERE codigo = 'paciente'")
        id_rol = cur.fetchone()[0]

        # Usuario demo vinculado al primer paciente activo
        cur.execute(
            """
            SELECT id_paciente, codigo_paciente, nombres, apellidos, id_clinica
            FROM pacientes WHERE activo = TRUE
            ORDER BY id_paciente LIMIT 1
            """
        )
        pac = cur.fetchone()
        if not pac:
            print("AVISO: no hay pacientes; no se creo usuario demo")
        else:
            id_pac, codigo, nombres, apellidos, id_cli = pac
            nombre_u = f"{(nombres or '').strip()} {(apellidos or '').strip()}".strip()
            if not nombre_u:
                nombre_u = f"Paciente {codigo}"
            cur.execute(
                """
                INSERT INTO usuarios
                    (username, password_hash, nombre, id_clinica, id_paciente, activo)
                SELECT 'paciente', %s, %s, %s, %s, TRUE
                WHERE NOT EXISTS (SELECT 1 FROM usuarios WHERE username = 'paciente')
                """,
                (
                    generate_password_hash(password_demo("paciente")),
                    nombre_u[:150],
                    id_cli,
                    id_pac,
                ),
            )
            cur.execute("SELECT id_usuario FROM usuarios WHERE username = 'paciente'")
            id_usr = cur.fetchone()[0]
            cur.execute(
                """
                UPDATE usuarios
                SET id_paciente = %s, id_clinica = %s, nombre = %s
                WHERE id_usuario = %s
                """,
                (id_pac, id_cli, nombre_u[:150], id_usr),
            )
            cur.execute(
                """
                INSERT INTO usuario_rol (id_usuario, id_rol)
                VALUES (%s, %s) ON CONFLICT DO NOTHING
                """,
                (id_usr, id_rol),
            )
            print(f"OK usuario paciente (contraseña en DEMO_PACIENTE_PASSWORD) -> {codigo}")

            # Publicar algunos diagnosticos/recetas al portal
            if table_exists(cur, "diagnosticos"):
                cur.execute(
                    """
                    UPDATE diagnosticos d
                    SET visible_paciente = TRUE
                    FROM historias_clinicas h
                    WHERE d.id_historia = h.id_historia
                      AND h.id_paciente = %s
                    """,
                    (id_pac,),
                )
                print(f"OK diagnosticos visibles: {cur.rowcount}")
            if table_exists(cur, "prescripciones"):
                cur.execute(
                    """
                    UPDATE prescripciones
                    SET visible_paciente = TRUE
                    WHERE id_paciente = %s
                    """,
                    (id_pac,),
                )
                print(f"OK recetas/prescripciones visibles: {cur.rowcount}")

            # Notificaciones demo
            cur.execute(
                "SELECT COUNT(*) FROM notificacion_paciente WHERE id_paciente = %s",
                (id_pac,),
            )
            if cur.fetchone()[0] == 0:
                cur.execute(
                    """
                    SELECT ci.id_cita, ci.fecha_hora, m.nombre
                    FROM citas ci
                    LEFT JOIN medicos m ON m.id_medico = ci.id_medico
                    WHERE ci.id_paciente = %s
                    ORDER BY ci.fecha_hora DESC LIMIT 1
                    """,
                    (id_pac,),
                )
                cita = cur.fetchone()
                cur.execute(
                    """
                    INSERT INTO notificacion_paciente
                        (id_paciente, tipo, titulo, mensaje, enlace)
                    VALUES
                      (%s, 'INFO', 'Bienvenido al portal DiabetCare',
                       'Ya puedes ver tus citas, diagnosticos y recetas que tu medico publique.',
                       '/mi-salud'),
                      (%s, 'DIAGNOSTICO', 'Nuevo diagnostico disponible',
                       'Tu medico publico informacion de diagnostico en tu portal.',
                       '/mi-salud/diagnosticos'),
                      (%s, 'RECETA', 'Tienes una receta disponible',
                       'Revisa indicaciones y medicamentos en Mis recetas.',
                       '/mi-salud/recetas')
                    """,
                    (id_pac, id_pac, id_pac),
                )
                if cita:
                    cur.execute(
                        """
                        INSERT INTO notificacion_paciente
                            (id_paciente, tipo, titulo, mensaje, enlace)
                        VALUES (%s, 'CITA', %s, %s, '/mi-salud/citas')
                        """,
                        (
                            id_pac,
                            "Recordatorio de cita",
                            f"Tienes una cita con {cita[2] or 'tu medico'} "
                            f"el {cita[1]}. Puedes confirmarla desde Mis citas.",
                        ),
                    )
                print("OK notificaciones demo")

    conn.commit()
    conn.close()
    print("Listo. Ejecuta tambien: python init_seguridad.py")
    print("Login demo: paciente / (contraseña en DEMO_PACIENTE_PASSWORD)")


if __name__ == "__main__":
    main()
