"""
seed_hospital_ops.py — Semilla de laboratorio, farmacia y citas sobre pacientes existentes.

Uso: python seed_hospital_ops.py
"""

from __future__ import annotations
if __package__ in (None, ""):  # ejecución directa (python datos/bd/seed_hospital_ops.py): carpetas del proyecto
    import sys as _sys, pathlib as _pl
    _sys.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))
    import _rutas  # noqa: E402,F401


import sys
from datetime import datetime, timedelta

import psycopg2
from psycopg2.extras import execute_batch

from config import DB_CONFIG


def main():
    print("Sembrando laboratorio, farmacia y citas...")
    try:
        conn = psycopg2.connect(**DB_CONFIG)
    except Exception as e:
        print(f"ERROR: {e}")
        sys.exit(1)

    try:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM ordenes_laboratorio")
            if cur.fetchone()[0] > 0:
                print("Ya hay ordenes de laboratorio; no se re-siembra (idempotente).")
                return

            cur.execute(
                "SELECT p.id_paciente, p.id_clinica, t.glucosa, t.hba1c, t.bmi, t.diabetes "
                "FROM pacientes p "
                "JOIN tamizaje_diabetes t ON t.id_paciente = p.id_paciente "
                "ORDER BY p.id_paciente LIMIT 200"
            )
            pacientes = cur.fetchall()
            if not pacientes:
                print("No hay pacientes. Corre primero: python init_hospital.py")
                sys.exit(1)

            cur.execute("SELECT id_medico, id_clinica FROM medicos WHERE activo = TRUE")
            medicos = cur.fetchall()
            cur.execute("SELECT id_tipo_examen, codigo FROM cat_tipo_examen_lab")
            examenes = {r[1]: r[0] for r in cur.fetchall()}
            cur.execute("SELECT id_unidad FROM cat_unidad_medida WHERE codigo='MGDL'")
            u_mgdl = cur.fetchone()[0]
            cur.execute("SELECT id_unidad FROM cat_unidad_medida WHERE codigo='PCT'")
            u_pct = cur.fetchone()[0]
            cur.execute("SELECT id_unidad FROM cat_unidad_medida WHERE codigo='KGM2'")
            u_bmi = cur.fetchone()[0]
            cur.execute("SELECT id_estado_cita FROM cat_estado_cita WHERE codigo='PROG'")
            est_prog = cur.fetchone()[0]
            cur.execute("SELECT id_estado_cita FROM cat_estado_cita WHERE codigo='ATEN'")
            est_aten = cur.fetchone()[0]
            cur.execute("SELECT id_medicamento, codigo FROM medicamentos")
            meds = {r[1]: r[0] for r in cur.fetchall()}

            # Inventario por clínica
            cur.execute("SELECT id_clinica FROM clinicas")
            for (id_clinica,) in cur.fetchall():
                for codigo, stock in [("MET500", 500), ("INSGLA", 120), ("GLI5", 200), ("SITA", 80), ("EMPA", 90)]:
                    cur.execute(
                        "INSERT INTO inventario_farmacia "
                        "(id_medicamento, id_clinica, lote, fecha_vencimiento, stock, stock_minimo) "
                        "SELECT %s, %s, %s, CURRENT_DATE + 365, %s, 20 "
                        "WHERE NOT EXISTS ("
                        "  SELECT 1 FROM inventario_farmacia "
                        "  WHERE id_medicamento=%s AND id_clinica=%s AND lote=%s"
                        ")",
                        (meds[codigo], id_clinica, f"L-{id_clinica}-{codigo}", stock,
                         meds[codigo], id_clinica, f"L-{id_clinica}-{codigo}"),
                    )

            # Equipos lab
            for i, (cod, nom) in enumerate(
                [("EQ-GLU-01", "Analizador glucosa"), ("EQ-HBA-01", "HPLC HbA1c"), ("EQ-GEN-01", "Química clínica")],
                start=1,
            ):
                cur.execute(
                    "INSERT INTO equipos_laboratorio (codigo, nombre, marca, id_clinica) "
                    "VALUES (%s,%s,%s,%s) ON CONFLICT (codigo) DO NOTHING",
                    (cod, nom, "DiabetCare Lab", ((i - 1) % 5) + 1),
                )

            n_ord = n_rx = n_citas = 0
            base = datetime.now() - timedelta(days=60)

            for i, (id_pac, id_clin, glu, hba, bmi, diab) in enumerate(pacientes, start=1):
                id_medico, _ = medicos[i % len(medicos)]
                id_clinica = id_clin or 1

                # Cita
                fecha_cita = base + timedelta(days=(i % 45), hours=(i % 8) + 8)
                estado = est_aten if i % 3 else est_prog
                cur.execute(
                    """
                    INSERT INTO citas (
                        id_paciente, id_medico, id_clinica, id_estado_cita,
                        fecha_hora, motivo
                    ) VALUES (%s,%s,%s,%s,%s,%s)
                    """,
                    (
                        id_pac,
                        id_medico,
                        id_clinica,
                        estado,
                        fecha_cita,
                        "Control de diabetes / seguimiento metabólico",
                    ),
                )
                n_citas += 1

                # Orden lab
                num = f"LAB-{i:06d}"
                cur.execute(
                    """
                    INSERT INTO ordenes_laboratorio (
                        numero_orden, id_paciente, id_medico, id_clinica,
                        fecha_orden, prioridad, estado, indicaciones
                    ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                    RETURNING id_orden
                    """,
                    (
                        num,
                        id_pac,
                        id_medico,
                        id_clinica,
                        fecha_cita,
                        "urgente" if int(glu or 0) >= 200 else "normal",
                        "completada",
                        "Panel diabetes",
                    ),
                )
                id_orden = cur.fetchone()[0]
                n_ord += 1

                cur.execute(
                    "INSERT INTO muestras_laboratorio (codigo_muestra, id_paciente, tipo_muestra, fecha_toma, estado) "
                    "VALUES (%s,%s,%s,%s,%s) RETURNING id_muestra",
                    (f"MUE-{i:06d}", id_pac, "Sangre venosa", fecha_cita, "procesada"),
                )
                id_muestra = cur.fetchone()[0]

                for codigo_ex, valor, unidad, flag in [
                    ("GLU", glu, u_mgdl, int(glu or 0) >= 126),
                    ("HBA1C", hba, u_pct, float(hba or 0) >= 6.5),
                    ("BMI", bmi, u_bmi, float(bmi or 0) >= 30),
                ]:
                    if codigo_ex not in examenes:
                        continue
                    cur.execute(
                        "INSERT INTO orden_examen_detalle (id_orden, id_tipo_examen, id_muestra) "
                        "VALUES (%s,%s,%s) RETURNING id_detalle",
                        (id_orden, examenes[codigo_ex], id_muestra),
                    )
                    id_det = cur.fetchone()[0]
                    cur.execute(
                        "SELECT id_equipo FROM equipos_laboratorio ORDER BY id_equipo LIMIT 1"
                    )
                    id_eq = cur.fetchone()[0]
                    cur.execute(
                        """
                        INSERT INTO resultados_laboratorio (
                            id_detalle, valor_numerico, id_unidad, flag_anormal,
                            fecha_resultado, id_equipo
                        ) VALUES (%s,%s,%s,%s,%s,%s)
                        """,
                        (id_det, valor, unidad, flag, fecha_cita + timedelta(hours=2), id_eq),
                    )

                # Prescripción si diabetes o prediabetes
                if int(diab or 0) == 1 or float(hba or 0) >= 5.7 or int(glu or 0) >= 100:
                    med_code = "MET500" if int(diab or 0) == 0 else ("INSGLA" if float(hba or 0) >= 8 else "EMPA")
                    if med_code not in meds:
                        med_code = "MET500"
                    cur.execute(
                        """
                        INSERT INTO planes_tratamiento (
                            id_paciente, id_medico, fecha_inicio, objetivo, estado
                        ) VALUES (%s,%s,%s,%s,%s) RETURNING id_plan
                        """,
                        (
                            id_pac,
                            id_medico,
                            fecha_cita.date(),
                            "Control glucémico y prevención de complicaciones",
                            "activo",
                        ),
                    )
                    id_plan = cur.fetchone()[0]
                    dosis = "10 UI nocturna" if med_code == "INSGLA" else "1 tableta"
                    frec = "cada 24h" if med_code == "INSGLA" else "cada 12h"
                    cur.execute(
                        """
                        INSERT INTO prescripciones (
                            id_plan, id_paciente, id_medico, id_medicamento,
                            dosis, frecuencia, duracion_dias, indicaciones, estado
                        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                        RETURNING id_prescripcion
                        """,
                        (
                            id_plan,
                            id_pac,
                            id_medico,
                            meds[med_code],
                            dosis,
                            frec,
                            90,
                            "Según indicación médica",
                            "activa",
                        ),
                    )
                    id_rx = cur.fetchone()[0]
                    cur.execute(
                        """
                        INSERT INTO recetas (numero_receta, id_prescripcion, id_paciente, fecha_emision, dispensada)
                        VALUES (%s,%s,%s,%s,%s)
                        """,
                        (f"RX-{i:06d}", id_rx, id_pac, fecha_cita.date(), i % 2 == 0),
                    )
                    n_rx += 1

                    if int(glu or 0) >= 200 or float(hba or 0) >= 8:
                        cur.execute(
                            """
                            INSERT INTO alertas_clinicas (
                                id_paciente, tipo_alerta, severidad, mensaje
                            ) VALUES (%s,%s,%s,%s)
                            """,
                            (
                                id_pac,
                                "glucosa_critica" if int(glu or 0) >= 200 else "hba1c_alta",
                                "alta",
                                f"Control crítico: glucosa={glu} HbA1c={hba}",
                            ),
                        )

                if i % 4 == 0:
                    cur.execute(
                        """
                        INSERT INTO citas_seguimiento (
                            id_paciente, id_medico, fecha_programada, tipo_seguimiento, cumplida
                        ) VALUES (%s,%s,%s,%s,%s)
                        """,
                        (
                            id_pac,
                            id_medico,
                            (fecha_cita + timedelta(days=30)).date(),
                            "Control metabólico 30 días",
                            False,
                        ),
                    )

            conn.commit()
            print(f"OK citas={n_citas}, ordenes_lab={n_ord}, recetas={n_rx}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
