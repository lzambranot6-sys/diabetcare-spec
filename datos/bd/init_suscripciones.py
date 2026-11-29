"""Crea tablas de suscripción/cobro y vincula usuarios médicos con medicos.id_medico.

Uso: python init_suscripciones.py
"""
if __package__ in (None, ""):  # ejecución directa (python datos/bd/init_suscripciones.py): carpetas del proyecto
    import sys as _sys, pathlib as _pl
    _sys.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))
    import _rutas  # noqa: E402,F401


import sys
from datetime import date, timedelta
from decimal import Decimal

import psycopg2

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


def main():
    verificar_passwords_demo("clinica")
    print("Inicializando suscripciones y vinculo usuario-medico...")
    try:
        conn = psycopg2.connect(**DB_CONFIG)
    except Exception as e:
        print(f"ERROR: {e}")
        sys.exit(1)

    with conn.cursor() as cur:
        if not col_exists(cur, "usuarios", "id_medico"):
            cur.execute(
                "ALTER TABLE usuarios ADD COLUMN id_medico INTEGER "
                "REFERENCES medicos(id_medico)"
            )
            print("OK Columna usuarios.id_medico")

        # Vincular usuarios demo con médicos concretos (agenda filtrada)
        links = [
            ("medico", "%Carlos Pérez%"),
            ("jefe", "%Ana Rodríguez%"),
        ]
        linked = 0
        for username, patron in links:
            cur.execute(
                """
                UPDATE usuarios u
                SET id_medico = m.id_medico
                FROM medicos m
                WHERE u.username = %s
                  AND m.nombre ILIKE %s
                  AND (u.id_medico IS NULL OR u.id_medico <> m.id_medico)
                """,
                (username, patron),
            )
            linked += cur.rowcount
        # Fallback: primer médico activo si 'medico' sigue sin vínculo
        cur.execute(
            """
            UPDATE usuarios
            SET id_medico = (SELECT id_medico FROM medicos WHERE activo ORDER BY id_medico LIMIT 1)
            WHERE username = 'medico' AND id_medico IS NULL
              AND EXISTS (SELECT 1 FROM medicos WHERE activo)
            """
        )
        linked += cur.rowcount
        print(f"OK Usuarios vinculados a médico: {linked}")

        cur.execute("""
            CREATE TABLE IF NOT EXISTS plan_suscripcion (
                id_plan SERIAL PRIMARY KEY,
                codigo VARCHAR(40) NOT NULL UNIQUE,
                nombre VARCHAR(120) NOT NULL,
                descripcion TEXT,
                precio_mensual NUMERIC(10,2) NOT NULL,
                destinatario VARCHAR(20) NOT NULL DEFAULT 'clinica',
                -- clinica | medico
                activo BOOLEAN NOT NULL DEFAULT TRUE,
                created_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS suscripcion (
                id_suscripcion SERIAL PRIMARY KEY,
                id_plan INTEGER NOT NULL REFERENCES plan_suscripcion(id_plan),
                id_clinica INTEGER REFERENCES clinicas(id_clinica),
                id_medico INTEGER REFERENCES medicos(id_medico),
                id_usuario INTEGER REFERENCES usuarios(id_usuario),
                estado VARCHAR(20) NOT NULL DEFAULT 'ACTIVA',
                -- ACTIVA | SUSPENDIDA | CANCELADA
                fecha_inicio DATE NOT NULL DEFAULT CURRENT_DATE,
                fecha_fin DATE,
                created_at TIMESTAMP NOT NULL DEFAULT NOW(),
                CHECK (
                    (id_clinica IS NOT NULL AND id_medico IS NULL)
                    OR (id_clinica IS NULL AND id_medico IS NOT NULL)
                )
            )
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS factura_suscripcion (
                id_factura SERIAL PRIMARY KEY,
                numero VARCHAR(40) NOT NULL UNIQUE,
                id_suscripcion INTEGER NOT NULL REFERENCES suscripcion(id_suscripcion),
                id_clinica INTEGER REFERENCES clinicas(id_clinica),
                id_medico INTEGER REFERENCES medicos(id_medico),
                id_usuario_destino INTEGER REFERENCES usuarios(id_usuario),
                periodo_inicio DATE NOT NULL,
                periodo_fin DATE NOT NULL,
                monto NUMERIC(10,2) NOT NULL,
                estado VARCHAR(20) NOT NULL DEFAULT 'PENDIENTE',
                -- PENDIENTE | ESPERA_TRANSFERENCIA | ESPERA_EFECTIVO
                -- | PAGADA | VENCIDA | ANULADA | RECHAZADA
                fecha_emision DATE NOT NULL DEFAULT CURRENT_DATE,
                fecha_vencimiento DATE NOT NULL,
                fecha_pago TIMESTAMP,
                metodo_pago VARCHAR(40),
                referencia_pago VARCHAR(80),
                fecha_declaracion TIMESTAMP,
                id_usuario_confirmo INTEGER REFERENCES usuarios(id_usuario),
                notas TEXT,
                created_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)

        # Migraciones suaves si la tabla ya existía
        for col, ddl in [
            ("referencia_pago", "ALTER TABLE factura_suscripcion ADD COLUMN referencia_pago VARCHAR(80)"),
            ("fecha_declaracion", "ALTER TABLE factura_suscripcion ADD COLUMN fecha_declaracion TIMESTAMP"),
            ("id_usuario_confirmo",
             "ALTER TABLE factura_suscripcion ADD COLUMN id_usuario_confirmo INTEGER REFERENCES usuarios(id_usuario)"),
        ]:
            if not col_exists(cur, "factura_suscripcion", col):
                cur.execute(ddl)
                print(f"OK Columna factura_suscripcion.{col}")

        # Datos bancarios para transferencia (config editable por admin)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS config_cobro (
                id_config SERIAL PRIMARY KEY,
                banco VARCHAR(120) NOT NULL,
                tipo_cuenta VARCHAR(40) NOT NULL DEFAULT 'Corriente',
                numero_cuenta VARCHAR(60) NOT NULL,
                titular VARCHAR(160) NOT NULL,
                ruc VARCHAR(20),
                email_cobros VARCHAR(120),
                instrucciones TEXT,
                updated_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)
        cur.execute("SELECT COUNT(*) FROM config_cobro")
        if cur.fetchone()[0] == 0:
            cur.execute(
                """
                INSERT INTO config_cobro
                    (banco, tipo_cuenta, numero_cuenta, titular, ruc, email_cobros, instrucciones)
                VALUES (%s,%s,%s,%s,%s,%s,%s)
                """,
                (
                    "Banco Pichincha",
                    "Corriente",
                    "2100123456",
                    "DiabetCare S.A.",
                    "1799999999001",
                    "cobros@diabetcare.local",
                    "Usa el numero de factura como referencia/concepto. "
                    "El pago queda en revision hasta que administracion lo confirme "
                    "(igual que la conciliacion bancaria de Stripe/SaaS).",
                ),
            )
            print("OK Config cobro (datos bancarios demo)")

        # Planes base — no pisa precios editados por admin
        planes = [
            (
                "CLINICA_BASICO",
                "Plan Clínica Básico",
                "Licencia de la SEDE: cubre a todos los médicos/usuarios de esa clínica. "
                "Incluye pacientes, citas, registros e informes simples. "
                "Ideal para una clínica pequeña que ya opera con DiabetCare.",
                Decimal("49.00"),
                "clinica",
            ),
            (
                "CLINICA_PRO",
                "Plan Clínica Pro",
                "Todo lo del Básico, más analítica avanzada, dimensiones, "
                "informes compuestos y prioridad de soporte. "
                "Para clínicas/hospitales que necesitan BI y reportes tácticos.",
                Decimal("99.00"),
                "clinica",
            ),
            (
                "MEDICO_INDIVIDUAL",
                "Plan Médico Individual",
                "Licencia personal de UN médico (consultorio propio o si su clínica "
                "aún no contrató plan). Agenda, pacientes e informes propios. "
                "Si la clínica ya tiene plan activo, el médico queda cubierto y "
                "NO necesita este plan.",
                Decimal("19.00"),
                "medico",
            ),
        ]
        for codigo, nombre, desc, precio, dest in planes:
            cur.execute(
                """
                INSERT INTO plan_suscripcion
                    (codigo, nombre, descripcion, precio_mensual, destinatario)
                VALUES (%s,%s,%s,%s,%s)
                ON CONFLICT (codigo) DO UPDATE SET
                    nombre = EXCLUDED.nombre,
                    descripcion = EXCLUDED.descripcion,
                    destinatario = EXCLUDED.destinatario,
                    activo = TRUE
                """,
                (codigo, nombre, desc, precio, dest),
            )

        # Rol + usuario demo: contacto de facturación de la clínica
        from werkzeug.security import generate_password_hash

        if col_exists(cur, "rol", "estado"):
            cur.execute(
                """
                INSERT INTO rol (codigo, nombre, estado)
                VALUES ('admin_clinica', 'Administrador de Clínica', 'ACTIVO')
                ON CONFLICT (codigo) DO UPDATE SET
                    nombre = EXCLUDED.nombre, estado = 'ACTIVO'
                """
            )
        else:
            cur.execute(
                """
                INSERT INTO rol (codigo, nombre)
                VALUES ('admin_clinica', 'Administrador de Clínica')
                ON CONFLICT (codigo) DO UPDATE SET nombre = EXCLUDED.nombre
                """
            )

        cur.execute("SELECT id_rol FROM rol WHERE codigo = 'admin_clinica'")
        id_rol_ac = cur.fetchone()[0]
        cur.execute(
            """
            INSERT INTO usuarios (username, password_hash, nombre, id_clinica, activo)
            SELECT 'clinica', %s, 'Gestión Clínica Sur (cobros)', 1, TRUE
            WHERE NOT EXISTS (SELECT 1 FROM usuarios WHERE username = 'clinica')
            """,
            (generate_password_hash(password_demo("clinica")),),
        )
        cur.execute("SELECT id_usuario FROM usuarios WHERE username = 'clinica'")
        row_cli_usr = cur.fetchone()
        if row_cli_usr:
            id_usr_cli = row_cli_usr[0]
            cur.execute(
                "UPDATE usuarios SET id_clinica = 1, nombre = %s WHERE id_usuario = %s",
                ("Gestión Clínica Sur (cobros)", id_usr_cli),
            )
            cur.execute(
                """
                INSERT INTO usuario_rol (id_usuario, id_rol)
                VALUES (%s, %s) ON CONFLICT DO NOTHING
                """,
                (id_usr_cli, id_rol_ac),
            )
            print("OK Usuario clinica (contraseña en DEMO_CLINICA_PASSWORD; admin_clinica, sede id=1)")
            # Asociar facturas de clínica 1 a este contacto de cobros
            cur.execute(
                """
                UPDATE factura_suscripcion
                SET id_usuario_destino = %s
                WHERE id_clinica = 1 AND id_usuario_destino IS NULL
                """,
                (id_usr_cli,),
            )

        # Suscripción demo: clínica 1 + médico Carlos
        cur.execute("SELECT id_plan FROM plan_suscripcion WHERE codigo='CLINICA_BASICO'")
        id_plan_cli = cur.fetchone()[0]
        cur.execute("SELECT id_plan FROM plan_suscripcion WHERE codigo='MEDICO_INDIVIDUAL'")
        id_plan_med = cur.fetchone()[0]

        cur.execute(
            """
            INSERT INTO suscripcion (id_plan, id_clinica, estado, fecha_inicio)
            SELECT %s, 1, 'ACTIVA', CURRENT_DATE
            WHERE NOT EXISTS (
                SELECT 1 FROM suscripcion WHERE id_clinica = 1 AND estado = 'ACTIVA'
            )
            """,
            (id_plan_cli,),
        )
        cur.execute(
            """
            INSERT INTO suscripcion (id_plan, id_medico, id_usuario, estado, fecha_inicio)
            SELECT %s, u.id_medico, u.id_usuario, 'ACTIVA', CURRENT_DATE
            FROM usuarios u
            WHERE u.username = 'medico' AND u.id_medico IS NOT NULL
              AND NOT EXISTS (
                  SELECT 1 FROM suscripcion s
                  WHERE s.id_medico = u.id_medico AND s.estado = 'ACTIVA'
              )
            """,
            (id_plan_med,),
        )

        # Factura pendiente de demo para el médico (mes actual)
        hoy = date.today()
        inicio = hoy.replace(day=1)
        if hoy.month == 12:
            fin = hoy.replace(year=hoy.year + 1, month=1, day=1) - timedelta(days=1)
        else:
            fin = hoy.replace(month=hoy.month + 1, day=1) - timedelta(days=1)
        venc = hoy + timedelta(days=10)

        cur.execute(
            """
            SELECT s.id_suscripcion, s.id_medico, s.id_usuario, p.precio_mensual
            FROM suscripcion s
            JOIN plan_suscripcion p ON p.id_plan = s.id_plan
            JOIN usuarios u ON u.id_usuario = s.id_usuario
            WHERE u.username = 'medico' AND s.estado = 'ACTIVA'
            """
        )
        row = cur.fetchone()
        if row:
            id_sus, id_med, id_usr, monto = row
            cur.execute(
                """
                SELECT 1 FROM factura_suscripcion
                WHERE id_suscripcion = %s AND periodo_inicio = %s AND estado <> 'ANULADA'
                """,
                (id_sus, inicio),
            )
            if not cur.fetchone():
                numero = f"FAC-{hoy.strftime('%Y%m')}-MED-{id_med}"
                cur.execute(
                    """
                    INSERT INTO factura_suscripcion
                        (numero, id_suscripcion, id_medico, id_usuario_destino,
                         periodo_inicio, periodo_fin, monto, estado,
                         fecha_emision, fecha_vencimiento, notas)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,'PENDIENTE',%s,%s,%s)
                    """,
                    (
                        numero, id_sus, id_med, id_usr, inicio, fin, monto,
                        hoy, venc,
                        "Cuota mensual licencia médico — DiabetCare S.A.",
                    ),
                )
                print(f"OK Factura demo creada: {numero}")

        # Factura pendiente clínica 1
        cur.execute(
            """
            SELECT s.id_suscripcion, s.id_clinica, p.precio_mensual
            FROM suscripcion s
            JOIN plan_suscripcion p ON p.id_plan = s.id_plan
            WHERE s.id_clinica = 1 AND s.estado = 'ACTIVA'
            """
        )
        row = cur.fetchone()
        if row:
            id_sus, id_cli, monto = row
            cur.execute(
                """
                SELECT 1 FROM factura_suscripcion
                WHERE id_suscripcion = %s AND periodo_inicio = %s AND estado <> 'ANULADA'
                """,
                (id_sus, inicio),
            )
            if not cur.fetchone():
                numero = f"FAC-{hoy.strftime('%Y%m')}-CLI-{id_cli}"
                cur.execute(
                    """
                    INSERT INTO factura_suscripcion
                        (numero, id_suscripcion, id_clinica,
                         periodo_inicio, periodo_fin, monto, estado,
                         fecha_emision, fecha_vencimiento, notas)
                    VALUES (%s,%s,%s,%s,%s,%s,'PENDIENTE',%s,%s,%s)
                    """,
                    (
                        numero, id_sus, id_cli, inicio, fin, monto,
                        hoy, venc,
                        "Cuota mensual clínica — DiabetCare S.A.",
                    ),
                )
                print(f"OK Factura demo clínica: {numero}")

    conn.commit()
    conn.close()
    print("Listo.")


if __name__ == "__main__":
    main()
