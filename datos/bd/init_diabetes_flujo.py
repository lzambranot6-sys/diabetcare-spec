"""
Migración: flujo clínico de detección y diagnóstico de diabetes.

- codigo_especialidad en medicos
- cat_estado_diagnostico + estado en diagnosticos
- estado_flujo en tamizaje_diabetes
- tabla derivaciones
- examen OGTT en catálogo
- id_tamizaje en ordenes_laboratorio

Uso: python init_diabetes_flujo.py
"""
if __package__ in (None, ""):  # ejecución directa (python datos/bd/init_diabetes_flujo.py): carpetas del proyecto
    import sys as _sys, pathlib as _pl
    _sys.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))
    import _rutas  # noqa: E402,F401


import sys

import psycopg2

from config import DB_CONFIG

MAPEO_ESPECIALIDAD = (
    ("Endocrinología", "ENDOCRINOLOGIA"),
    ("Endocrinologia", "ENDOCRINOLOGIA"),
    ("Medicina General", "GENERAL"),
    ("Medicina Interna", "MEDICINA_INTERNA"),
)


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


def main():
    print("Aplicando migración flujo diabetes...")
    try:
        conn = psycopg2.connect(**DB_CONFIG)
    except Exception as e:
        print(f"ERROR conexión: {e}")
        sys.exit(1)

    with conn.cursor() as cur:
        if not table_exists(cur, "medicos"):
            print("ERROR: Ejecuta init_operativo.py e init_hospital.py primero.")
            sys.exit(1)

        print("  cat_estado_diagnostico...")
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS cat_estado_diagnostico (
                id_estado SERIAL PRIMARY KEY,
                codigo VARCHAR(30) NOT NULL UNIQUE,
                nombre VARCHAR(80) NOT NULL
            )
            """
        )
        for codigo, nombre in [
            ("SOSPECHA", "Sospecha clínica"),
            ("EN_EVALUACION", "En evaluación"),
            ("CONFIRMADO", "Confirmado"),
            ("DESCARTADO", "Descartado"),
        ]:
            cur.execute(
                """
                INSERT INTO cat_estado_diagnostico (codigo, nombre)
                VALUES (%s, %s) ON CONFLICT (codigo) DO NOTHING
                """,
                (codigo, nombre),
            )

        print("  medicos.codigo_especialidad...")
        if not col_exists(cur, "medicos", "codigo_especialidad"):
            cur.execute(
                """
                ALTER TABLE medicos
                ADD COLUMN codigo_especialidad VARCHAR(40) NOT NULL DEFAULT 'GENERAL'
                """
            )
        for texto, codigo in MAPEO_ESPECIALIDAD:
            cur.execute(
                """
                UPDATE medicos SET codigo_especialidad = %s
                WHERE especialidad ILIKE %s AND codigo_especialidad = 'GENERAL'
                """,
                (codigo, texto),
            )
        cur.execute(
            """
            UPDATE medicos SET codigo_especialidad = 'ENDOCRINOLOGIA'
            WHERE especialidad ILIKE '%endocrin%'
              AND codigo_especialidad NOT IN ('ENDOCRINOLOGIA')
            """
        )

        print("  cat_especialidad (catálogo)...")
        if table_exists(cur, "cat_especialidad"):
            for codigo, nombre in [
                ("GENERAL", "Medicina general"),
                ("ENDOCRINOLOGIA", "Endocrinología"),
                ("MEDICINA_INTERNA", "Medicina interna"),
            ]:
                cur.execute(
                    """
                    INSERT INTO cat_especialidad (codigo, nombre)
                    VALUES (%s, %s) ON CONFLICT (codigo) DO NOTHING
                    """,
                    (codigo, nombre),
                )

        print("  tamizaje_diabetes.estado_flujo...")
        if table_exists(cur, "tamizaje_diabetes") and not col_exists(
            cur, "tamizaje_diabetes", "estado_flujo"
        ):
            cur.execute(
                """
                ALTER TABLE tamizaje_diabetes
                ADD COLUMN estado_flujo VARCHAR(30) NOT NULL DEFAULT 'NORMAL'
                """
            )

        print("  diagnosticos.estado_diagnostico / id_tamizaje...")
        if table_exists(cur, "diagnosticos"):
            if not col_exists(cur, "diagnosticos", "estado_diagnostico"):
                cur.execute(
                    """
                    ALTER TABLE diagnosticos
                    ADD COLUMN estado_diagnostico VARCHAR(30) DEFAULT 'EN_EVALUACION'
                    """
                )
            if not col_exists(cur, "diagnosticos", "id_tamizaje"):
                cur.execute(
                    """
                    ALTER TABLE diagnosticos
                    ADD COLUMN id_tamizaje INT REFERENCES tamizaje_diabetes(id_tamizaje)
                    """
                )

        print("  ordenes_laboratorio.id_tamizaje...")
        if table_exists(cur, "ordenes_laboratorio") and not col_exists(
            cur, "ordenes_laboratorio", "id_tamizaje"
        ):
            cur.execute(
                """
                ALTER TABLE ordenes_laboratorio
                ADD COLUMN id_tamizaje INT REFERENCES tamizaje_diabetes(id_tamizaje)
                """
            )

        print("  cat_tipo_examen_lab OGTT...")
        if table_exists(cur, "cat_tipo_examen_lab"):
            cur.execute(
                """
                INSERT INTO cat_tipo_examen_lab (codigo, nombre, area)
                VALUES ('OGTT', 'Curva de tolerancia a la glucosa (2h)', 'Química')
                ON CONFLICT (codigo) DO NOTHING
                """
            )

        print("  tabla derivaciones...")
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS derivaciones (
                id_derivacion SERIAL PRIMARY KEY,
                id_paciente INT NOT NULL REFERENCES pacientes(id_paciente) ON DELETE CASCADE,
                id_medico_origen INT REFERENCES medicos(id_medico),
                id_medico_destino INT REFERENCES medicos(id_medico),
                id_tamizaje INT REFERENCES tamizaje_diabetes(id_tamizaje),
                id_diagnostico INT REFERENCES diagnosticos(id_diagnostico),
                motivo TEXT NOT NULL,
                fecha_derivacion DATE NOT NULL DEFAULT CURRENT_DATE,
                fecha_atencion DATE,
                estado VARCHAR(20) NOT NULL DEFAULT 'PENDIENTE',
                visible_paciente BOOLEAN NOT NULL DEFAULT FALSE,
                notas_atencion TEXT,
                created_at TIMESTAMP NOT NULL DEFAULT NOW(),
                CONSTRAINT derivaciones_estado_chk CHECK (
                    estado IN ('PENDIENTE', 'ACEPTADA', 'ATENDIDA', 'RECHAZADA')
                )
            )
            """
        )

    conn.commit()
    conn.close()
    print("OK Migración flujo diabetes aplicada.")
    print("Siguiente: python init_seguridad.py  (módulo derivaciones)")


if __name__ == "__main__":
    main()
