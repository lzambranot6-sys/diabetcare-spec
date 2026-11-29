"""
seed_hospital_full.py — Completa la propuesta: geo, personal, seguros,
auditoría e indicadores (sobre init_hospital + seed_hospital_ops).

Idempotente: si ya hay hospitales, no re-siembra.

Uso:
  python init_hospital.py
  python seed_hospital_ops.py
  python seed_hospital_full.py
"""

from __future__ import annotations
if __package__ in (None, ""):  # ejecución directa (python datos/bd/seed_hospital_full.py): carpetas del proyecto
    import sys as _sys, pathlib as _pl
    _sys.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))
    import _rutas  # noqa: E402,F401


import json
import sys
from datetime import date, datetime, timedelta

import psycopg2

from config import DB_CONFIG


def main():
    print("Sembrando geo / personal / seguros / auditoría / indicadores...")
    try:
        conn = psycopg2.connect(**DB_CONFIG)
    except Exception as e:
        print(f"ERROR: {e}")
        sys.exit(1)

    try:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM hospitales")
            if cur.fetchone()[0] > 0:
                print("Ya hay hospitales; no se re-siembra (idempotente).")
                return

            cur.execute("SELECT COUNT(*) FROM pacientes")
            if cur.fetchone()[0] == 0:
                print("No hay pacientes. Corre primero: python init_hospital.py")
                sys.exit(1)

            # ── Geografía / infraestructura ──────────────────────────────
            cur.execute("SELECT id_pais FROM paises WHERE codigo_iso='ECU'")
            id_ecu = cur.fetchone()[0]
            cur.execute(
                "SELECT id_provincia, codigo FROM provincias_estados WHERE id_pais=%s",
                (id_ecu,),
            )
            provs = {r[1]: r[0] for r in cur.fetchall()}

            hospitales = [
                ("HOSP-GYE", "Hospital DiabetCare Guayaquil", "G", "Av. Principal 100"),
                ("HOSP-UIO", "Hospital DiabetCare Quito", "P", "Av. Amazonas 200"),
                ("HOSP-CUE", "Clínica DiabetCare Cuenca", "A", "Calle Larga 50"),
            ]
            hosp_ids = {}
            for cod, nom, prov, dir_ in hospitales:
                cur.execute(
                    "INSERT INTO hospitales (codigo, nombre, id_provincia, direccion) "
                    "VALUES (%s,%s,%s,%s) RETURNING id_hospital",
                    (cod, nom, provs.get(prov), dir_),
                )
                hosp_ids[cod] = cur.fetchone()[0]

            cur.execute("SELECT id_clinica, nombre FROM clinicas ORDER BY id_clinica")
            clinicas = cur.fetchall()
            if not clinicas:
                print("No hay clínicas. Corre: python init_operativo.py")
                sys.exit(1)

            # Map clínicas a hospitales en round-robin
            hosp_list = list(hosp_ids.values())
            suc_ids = []
            for i, (id_clinica, nom_cli) in enumerate(clinicas):
                id_hosp = hosp_list[i % len(hosp_list)]
                cod = f"SUC-{id_clinica:02d}"
                cur.execute(
                    "INSERT INTO sucursales (id_hospital, id_clinica, codigo, nombre, direccion) "
                    "VALUES (%s,%s,%s,%s,%s) RETURNING id_sucursal",
                    (id_hosp, id_clinica, cod, f"Sucursal {nom_cli}", f"Sede clínica {id_clinica}"),
                )
                suc_ids.append((cur.fetchone()[0], id_clinica))

            for id_suc, _ in suc_ids:
                for j, (ccod, cnom, piso) in enumerate(
                    [("C01", "Consultorio 1", 1), ("C02", "Consultorio 2", 1), ("C03", "Consultorio endocrino", 2)],
                    start=1,
                ):
                    cur.execute(
                        "INSERT INTO consultorios (id_sucursal, codigo, nombre, piso) "
                        "VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                        (id_suc, ccod, cnom, piso),
                    )
                for k in range(1, 9):
                    estado = "ocupada" if k % 4 == 0 else "disponible"
                    tipo = "UCI" if k <= 2 else ("aislamiento" if k == 3 else "general")
                    cur.execute(
                        "INSERT INTO camas (id_sucursal, codigo, tipo, estado) "
                        "VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                        (id_suc, f"CAMA-{k:02d}", tipo, estado),
                    )

            print(f"  OK geo: {len(hosp_ids)} hospitales, {len(suc_ids)} sucursales")

            # ── Personal ampliado ────────────────────────────────────────
            for id_clinica, nom_cli in clinicas:
                for cod, nom in [
                    ("END", "Endocrinología"),
                    ("LAB", "Laboratorio"),
                    ("FAR", "Farmacia"),
                    ("ENF", "Enfermería"),
                    ("ADM", "Administración"),
                ]:
                    cur.execute(
                        "INSERT INTO departamentos (codigo, nombre, id_clinica) "
                        "SELECT %s, %s, %s WHERE NOT EXISTS ("
                        "  SELECT 1 FROM departamentos WHERE codigo=%s AND id_clinica=%s)",
                        (f"{cod}-{id_clinica}", f"{nom} — {nom_cli}", id_clinica,
                         f"{cod}-{id_clinica}", id_clinica),
                    )

            cur.execute("SELECT id_cargo, codigo FROM cargos")
            cargos = {r[1]: r[0] for r in cur.fetchall()}
            cur.execute(
                "SELECT id_departamento, id_clinica FROM departamentos WHERE codigo LIKE 'ENF-%'"
            )
            depts_enf = cur.fetchall()

            enfermeras = []
            for i, (id_dep, id_clinica) in enumerate(depts_enf, start=1):
                for j in range(1, 4):
                    cur.execute(
                        "INSERT INTO enfermeras (nombres, apellidos, licencia, id_clinica, id_departamento) "
                        "VALUES (%s,%s,%s,%s,%s) RETURNING id_enfermera",
                        (f"Enf. {i}{j}", f"García {j}", f"LIC-ENF-{id_clinica}-{j}",
                         id_clinica, id_dep),
                    )
                    enfermeras.append((cur.fetchone()[0], id_clinica))

            cur.execute(
                "SELECT id_departamento, id_clinica FROM departamentos WHERE codigo LIKE 'ADM-%'"
            )
            for i, (id_dep, id_clinica) in enumerate(cur.fetchall(), start=1):
                cur.execute(
                    "INSERT INTO empleados (nombres, apellidos, id_cargo, id_departamento, id_clinica, fecha_ingreso) "
                    "VALUES (%s,%s,%s,%s,%s,%s)",
                    (f"Admin {i}", "Pérez", cargos.get("ADM"), id_dep, id_clinica,
                     date.today() - timedelta(days=365 * i)),
                )
                cur.execute(
                    "INSERT INTO empleados (nombres, apellidos, id_cargo, id_departamento, id_clinica, fecha_ingreso) "
                    "VALUES (%s,%s,%s,%s,%s,%s)",
                    (f"Asist {i}", "López", cargos.get("ASI"), id_dep, id_clinica,
                     date.today() - timedelta(days=200 * i)),
                )

            cur.execute("SELECT id_turno, nombre FROM turnos")
            turnos = {r[1]: r[0] for r in cur.fetchall()}
            cur.execute("SELECT id_medico, id_clinica FROM medicos WHERE activo = TRUE LIMIT 20")
            medicos = cur.fetchall()
            for idx, (id_med, id_clinica) in enumerate(medicos):
                tid = turnos.get("Mañana" if idx % 2 == 0 else "Tarde")
                cur.execute(
                    "INSERT INTO horarios_personal (id_medico, id_turno, dia_semana, id_clinica) "
                    "VALUES (%s,%s,%s,%s)",
                    (id_med, tid, (idx % 5) + 1, id_clinica),
                )
            for idx, (id_enf, id_clinica) in enumerate(enfermeras[:30]):
                tid = turnos.get(["Mañana", "Tarde", "Noche"][idx % 3])
                cur.execute(
                    "INSERT INTO horarios_personal (id_enfermera, id_turno, dia_semana, id_clinica) "
                    "VALUES (%s,%s,%s,%s)",
                    (id_enf, tid, (idx % 7) + 1, id_clinica),
                )

            # rol_permiso
            cur.execute("SELECT id_rol, codigo FROM rol")
            roles = {r[1]: r[0] for r in cur.fetchall()}
            cur.execute("SELECT id_permiso, codigo FROM permisos")
            perms = {r[1]: r[0] for r in cur.fetchall()}
            matrix = {
                "admin": list(perms.keys()),
                "medico": ["PAC_VER", "PAC_EDIT", "LAB_ORD", "RX_EMIT"],
                "analista": ["PAC_VER", "FAC_VER"],
            }
            for rol_cod, codes in matrix.items():
                id_rol = roles.get(rol_cod)
                if not id_rol:
                    continue
                for c in codes:
                    if c in perms:
                        cur.execute(
                            "INSERT INTO rol_permiso (id_rol, id_permiso) VALUES (%s,%s) "
                            "ON CONFLICT DO NOTHING",
                            (id_rol, perms[c]),
                        )

            print(f"  OK personal: {len(enfermeras)} enfermeras, horarios y permisos")

            # ── Seguros / facturación ────────────────────────────────────
            aseguradoras = [
                ("IESS", "IESS", "1800-000-000"),
                ("SALUD", "Salud S.A.", "042-555-1000"),
                ("PRIV", "Seguros Privados DiabetCare", "022-555-2000"),
            ]
            aseg_ids = {}
            for cod, nom, tel in aseguradoras:
                cur.execute(
                    "INSERT INTO aseguradoras (codigo, nombre, telefono) VALUES (%s,%s,%s) "
                    "RETURNING id_aseguradora",
                    (cod, nom, tel),
                )
                aseg_ids[cod] = cur.fetchone()[0]

            cob_ids = {}
            for acod, cob_list in {
                "IESS": [("BAS", "Básica", 70), ("AMP", "Ampliada", 90)],
                "SALUD": [("STD", "Estándar", 80), ("PRE", "Premium", 95)],
                "PRIV": [("FULL", "Full cover", 100)],
            }.items():
                for ccod, cnom, pct in cob_list:
                    cur.execute(
                        "INSERT INTO coberturas (id_aseguradora, codigo, nombre, porcentaje_cobertura) "
                        "VALUES (%s,%s,%s,%s) RETURNING id_cobertura",
                        (aseg_ids[acod], ccod, cnom, pct),
                    )
                    cob_ids[f"{acod}-{ccod}"] = cur.fetchone()[0]

            tarifas = [
                ("CONS-END", "Consulta endocrinología", 45.00),
                ("LAB-GLU", "Glucosa en ayunas", 12.50),
                ("LAB-HBA", "HbA1c", 28.00),
                ("RX-MET", "Dispensación metformina", 8.00),
                ("CIT-CTRL", "Cita de control", 30.00),
            ]
            tar_ids = {}
            for cod, desc, precio in tarifas:
                cur.execute(
                    "INSERT INTO tarifas (codigo_servicio, descripcion, precio) VALUES (%s,%s,%s) "
                    "RETURNING id_tarifa",
                    (cod, desc, precio),
                )
                tar_ids[cod] = cur.fetchone()[0]

            cur.execute(
                "SELECT p.id_paciente, p.id_clinica FROM pacientes p ORDER BY p.id_paciente LIMIT 150"
            )
            pacientes = cur.fetchall()
            aseg_cycle = list(aseg_ids.items())
            cob_cycle = list(cob_ids.items())

            for i, (id_pac, id_clinica) in enumerate(pacientes):
                acod, id_aseg = aseg_cycle[i % len(aseg_cycle)]
                # pick a cobertura of same aseguradora
                cob_key = next((k for k in cob_ids if k.startswith(acod + "-")), cob_cycle[0][0])
                id_cob = cob_ids[cob_key]
                num_pol = f"POL-{id_pac:05d}"
                cur.execute(
                    "INSERT INTO polizas (numero_poliza, id_paciente, id_aseguradora, id_cobertura, "
                    "fecha_inicio, fecha_fin, estado) VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id_poliza",
                    (num_pol, id_pac, id_aseg, id_cob,
                     date.today() - timedelta(days=180),
                     date.today() + timedelta(days=185),
                     "vigente"),
                )
                id_poliza = cur.fetchone()[0]

                if i % 3 == 0:
                    cur.execute(
                        "INSERT INTO autorizaciones_seguro "
                        "(id_poliza, numero_autorizacion, fecha_solicitud, fecha_respuesta, estado, monto_aprobado) "
                        "VALUES (%s,%s,%s,%s,%s,%s)",
                        (id_poliza, f"AUT-{id_pac:05d}",
                         date.today() - timedelta(days=i % 30),
                         date.today() - timedelta(days=max(0, (i % 30) - 2)),
                         "aprobada" if i % 5 else "pendiente",
                         120.00 + (i % 50)),
                    )

                if i < 80:
                    subtotal = 45.0 + (i % 7) * 12.5
                    desc = round(subtotal * 0.1, 2) if i % 4 == 0 else 0
                    total = round(subtotal - desc, 2)
                    estado = "pagada" if i % 2 == 0 else "pendiente"
                    cur.execute(
                        "INSERT INTO facturas (numero_factura, id_paciente, id_poliza, id_clinica, "
                        "fecha_emision, subtotal, descuento, total, estado) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id_factura",
                        (f"FAC-{id_pac:05d}", id_pac, id_poliza, id_clinica,
                         date.today() - timedelta(days=i % 60),
                         subtotal, desc, total, estado),
                    )
                    id_fac = cur.fetchone()[0]
                    tcod = ["CONS-END", "LAB-GLU", "LAB-HBA", "CIT-CTRL"][i % 4]
                    tdesc, tprecio = next(
                        (t[1], t[2]) for t in tarifas if t[0] == tcod
                    )
                    cur.execute(
                        "INSERT INTO detalle_factura "
                        "(id_factura, id_tarifa, descripcion, cantidad, precio_unitario, total_linea) "
                        "VALUES (%s,%s,%s,1,%s,%s)",
                        (id_fac, tar_ids[tcod], tdesc, tprecio, tprecio),
                    )
                    if estado == "pagada":
                        cur.execute(
                            "INSERT INTO pagos (id_factura, monto, metodo_pago, referencia) "
                            "VALUES (%s,%s,%s,%s)",
                            (id_fac, total,
                             ["efectivo", "tarjeta", "transferencia"][i % 3],
                             f"REF-{id_fac:05d}"),
                        )

            print(f"  OK seguros: {len(aseguradoras)} aseguradoras, pólizas/facturas/pagos")

            # ── Auditoría / seguridad ────────────────────────────────────
            cur.execute(
                "INSERT INTO politicas_seguridad (codigo, nombre, valor, descripcion) VALUES "
                "('MAX_INTENTOS','Máximo intentos login','5','Bloqueo tras N fallos'),"
                "('SESION_MIN','Timeout sesión (min)','60','Cierre automático'),"
                "('PWD_MIN','Longitud mínima password','8','Política de contraseñas') "
                "ON CONFLICT (codigo) DO NOTHING"
            )

            cur.execute("SELECT id_usuario, username FROM usuarios WHERE activo = TRUE")
            users = cur.fetchall()
            for i, (uid, uname) in enumerate(users):
                cur.execute(
                    "INSERT INTO sesiones_usuario (id_usuario, token_hash, ip_address, user_agent, inicio, activa) "
                    "VALUES (%s,%s,%s,%s,%s,%s)",
                    (uid, f"seed-token-{uid}", "127.0.0.1", "seed-script",
                     datetime.now() - timedelta(hours=i + 1), False),
                )
                cur.execute(
                    "INSERT INTO intentos_login (username, ip_address, exitoso, motivo) "
                    "VALUES (%s,%s,%s,%s)",
                    (uname, "127.0.0.1", True, "seed ok"),
                )
                cur.execute(
                    "INSERT INTO intentos_login (username, ip_address, exitoso, motivo) "
                    "VALUES (%s,%s,%s,%s)",
                    (uname + "_bad", "10.0.0.5", False, "usuario inexistente"),
                )
                cur.execute(
                    "INSERT INTO auditoria_log (id_usuario, accion, tabla_afectada, id_registro, detalle, ip_address) "
                    "VALUES (%s,%s,%s,%s,%s::jsonb,%s)",
                    (uid, "LOGIN", "usuarios", str(uid),
                     json.dumps({"origen": "seed"}), "127.0.0.1"),
                )
                cur.execute(
                    "INSERT INTO accesos_recurso (id_usuario, recurso, permitido) "
                    "VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
                    (uid, "/historias", True),
                )

            # bitácora ejemplo
            if pacientes:
                cur.execute(
                    "INSERT INTO bitacora_cambios "
                    "(tabla_afectada, id_registro, campo, valor_anterior, valor_nuevo, id_usuario) "
                    "VALUES (%s,%s,%s,%s,%s,%s)",
                    ("pacientes", str(pacientes[0][0]), "telefono", None, "0999999999",
                     users[0][0] if users else None),
                )

            print("  OK auditoría: sesiones, intentos, logs, políticas")

            # ── Indicadores / bridge analítico ───────────────────────────
            # dim_tiempo: últimos 90 días + año actual meses
            base = date.today() - timedelta(days=89)
            for d in range(90):
                f = base + timedelta(days=d)
                cur.execute(
                    "INSERT INTO dim_tiempo (fecha, anio, mes, dia, trimestre, nombre_mes) "
                    "VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (fecha) DO NOTHING",
                    (f, f.year, f.month, f.day, (f.month - 1) // 3 + 1,
                     f.strftime("%B")),
                )

            cur.execute(
                """
                INSERT INTO indicador_riesgo_anio
                  (anio, total_tamizados, total_prediabetes, total_diabetes, glucosa_promedio, hba1c_promedio)
                SELECT EXTRACT(YEAR FROM CURRENT_DATE)::INT,
                       COUNT(*),
                       COUNT(*) FILTER (WHERE diabetes = 0 AND (glucosa BETWEEN 100 AND 125 OR hba1c BETWEEN 5.7 AND 6.4)),
                       COUNT(*) FILTER (WHERE diabetes = 1),
                       ROUND(AVG(glucosa)::numeric, 2),
                       ROUND(AVG(hba1c)::numeric, 2)
                FROM tamizaje_diabetes
                ON CONFLICT (anio) DO UPDATE SET
                  total_tamizados = EXCLUDED.total_tamizados,
                  total_prediabetes = EXCLUDED.total_prediabetes,
                  total_diabetes = EXCLUDED.total_diabetes,
                  glucosa_promedio = EXCLUDED.glucosa_promedio,
                  hba1c_promedio = EXCLUDED.hba1c_promedio,
                  generacion = NOW()
                """
            )

            cur.execute(
                """
                INSERT INTO indicador_riesgo_region
                  (id_ubicacion, anio, total_tamizados, total_diabetes, pct_diabetes)
                SELECT t.id_ubicacion,
                       EXTRACT(YEAR FROM CURRENT_DATE)::INT,
                       COUNT(*),
                       COUNT(*) FILTER (WHERE t.diabetes = 1),
                       ROUND(
                         100.0 * COUNT(*) FILTER (WHERE t.diabetes = 1) / NULLIF(COUNT(*), 0),
                         2
                       )
                FROM tamizaje_diabetes t
                WHERE t.id_ubicacion IS NOT NULL
                GROUP BY t.id_ubicacion
                ON CONFLICT (id_ubicacion, anio) DO UPDATE SET
                  total_tamizados = EXCLUDED.total_tamizados,
                  total_diabetes = EXCLUDED.total_diabetes,
                  pct_diabetes = EXCLUDED.pct_diabetes,
                  generacion = NOW()
                """
            )

            cur.execute("SELECT COUNT(*) FROM bridge_tamizaje_ch")
            if cur.fetchone()[0] == 0:
                cur.execute(
                    """
                    INSERT INTO bridge_tamizaje_ch (id_tamizaje, id_paciente_ch, sincronizado, fecha_sync)
                    SELECT id_tamizaje, id_paciente, FALSE, NULL
                    FROM tamizaje_diabetes
                    ORDER BY id_tamizaje
                    LIMIT 100
                    """
                )

            print("  OK indicadores y dim_tiempo")

        conn.commit()
        print("Semilla completa OK.")
    except Exception as e:
        conn.rollback()
        print(f"ERROR sembrando: {e}")
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    main()
