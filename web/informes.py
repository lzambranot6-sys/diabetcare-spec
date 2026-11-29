"""Catálogo y ejecución de informes tácticos (TA / documento técnico).

Cada entrada corresponde a un objetivo de la matriz departamento–objetivo–
simple/compuesto. Los de tipo 'enlace' apuntan a pantallas operativas ya
existentes; el resto ejecutan consultas sobre PostgreSQL y/o ClickHouse.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Callable

import sesiones as _sesiones


def _rows_pg(cur) -> tuple[list[str], list[tuple]]:
    cols = [d[0] for d in cur.description] if cur.description else []
    return cols, cur.fetchall()


def _serialize(val: Any) -> Any:
    from decimal import Decimal

    if isinstance(val, Decimal):
        # PostgreSQL round()/avg() devuelven Decimal: se mostraban como "0.0".
        val = int(val) if val == val.to_integral_value() else float(val)
    if isinstance(val, (datetime, date)):
        return val.isoformat(sep=" ", timespec="seconds") if isinstance(val, datetime) else val.isoformat()
    if isinstance(val, float):
        return round(val, 2)
    return val


def _pack(cols, rows, meta=None):
    return {
        "columns": cols,
        "rows": [[_serialize(c) for c in r] for r in rows],
        "meta": meta or {},
    }


def _require_ch(ch):
    if ch is None:
        raise RuntimeError(
            "ClickHouse no está disponible. Inicia el contenedor clickhouse-server "
            "para ejecutar informes compuestos."
        )


def _es_medico_clinico(user) -> bool:
    return "medico" in user.roles and not user.is_admin


def _codigo_especialidad(user, cur) -> str | None:
    esp = getattr(user, "codigo_especialidad", None)
    if esp:
        return esp
    id_med = getattr(user, "id_medico", None) or 0
    if not id_med:
        return None
    cur.execute(
        "SELECT codigo_especialidad FROM medicos WHERE id_medico = %s AND activo = TRUE",
        (id_med,),
    )
    row = cur.fetchone()
    return row[0] if row else None


def _ambito_clinica_pg(user, alias: str = "ci", col: str = "id_clinica") -> tuple[str, list]:
    """Restringe consultas operativas a la sede del usuario (médico / admin_clinica)."""
    if user.is_admin:
        return "", []
    if "admin_clinica" in user.roles or "medico" in user.roles:
        # Fase 3: sin clínica asignada no ve nada (antes no se filtraba).
        if getattr(user, "id_clinica", None):
            return f" AND {alias}.{col} = %s", [user.id_clinica]
        return " AND 1 = 0", []
    return "", []



def _filtro_clinica_pg(user, alias: str = "ci", col: str = "id_clinica") -> tuple[str, list]:
    """Ámbito de clínica + filtro de institución elegido (ya validado contra el ámbito)."""
    import informes_filtros as inf_f

    frag, args = _ambito_clinica_pg(user, alias, col)
    frag2, args2 = inf_f.pg_clinica(alias, col)
    return frag + frag2, args + args2

def _filtro_citas_medico(user, cur) -> tuple[str, list]:
    """Ámbito de citas del médico + filtros del informe (período, médico, estado)."""
    import informes_filtros as inf_f

    frag, args = _ambito_citas_medico(user, cur)
    frag2, args2 = inf_f.pg_citas()
    return frag + frag2, args + args2


def _cf(user, alias="dc") -> str:
    """ClickHouse: ámbito del usuario + filtros validados del informe."""
    from auth import clinic_filter_clause
    import informes_filtros as inf_f

    return clinic_filter_clause(user.roles, user.id_clinica, alias) + inf_f.ch(alias)


def _ambito_citas_medico(user, cur) -> tuple[str, list]:
    """Médico general: su agenda; endocrinólogo: pacientes derivados/confirmados."""
    if not _es_medico_clinico(user):
        return "", []
    id_med = getattr(user, "id_medico", None) or 0
    if not id_med:
        return "", []
    esp = _codigo_especialidad(user, cur)
    if esp == "ENDOCRINOLOGIA":
        return (
            """
            AND (
                ci.id_paciente IN (
                    SELECT DISTINCT d.id_paciente
                    FROM derivaciones d
                    JOIN pacientes px ON px.id_paciente = d.id_paciente
                    WHERE d.id_medico_destino = %s
                       OR (
                           d.id_medico_destino IS NULL
                           AND d.estado = 'PENDIENTE'
                           AND px.id_clinica = %s
                       )
                )
                OR ci.id_paciente IN (
                    SELECT DISTINCT hc.id_paciente
                    FROM diagnosticos dg
                    JOIN historias_clinicas hc ON hc.id_historia = dg.id_historia
                    WHERE dg.id_medico = %s
                      AND dg.estado_diagnostico IN (
                          'SOSPECHA', 'EN_EVALUACION', 'CONFIRMADO'
                      )
                )
            )
            """,
            [id_med, user.id_clinica, id_med],
        )
    return " AND ci.id_medico = %s", [id_med]


def _ids_ch_paciente_medico(conn, user) -> list[int] | None:
    """IDs analíticos (ClickHouse) visibles para el médico según especialidad."""
    if not _es_medico_clinico(user):
        return None
    id_med = getattr(user, "id_medico", None) or 0
    if not id_med:
        return []
    with conn.cursor() as cur:
        esp = _codigo_especialidad(user, cur)
        if esp == "ENDOCRINOLOGIA":
            cur.execute(
                """
                SELECT DISTINCT p.id_registro_tamizaje
                FROM derivaciones d
                JOIN pacientes p ON p.id_paciente = d.id_paciente
                WHERE d.id_medico_destino = %s
                  AND p.id_registro_tamizaje IS NOT NULL
                UNION
                SELECT DISTINCT p.id_registro_tamizaje
                FROM diagnosticos dg
                JOIN historias_clinicas hc ON hc.id_historia = dg.id_historia
                JOIN pacientes p ON p.id_paciente = hc.id_paciente
                WHERE dg.id_medico = %s
                  AND p.id_registro_tamizaje IS NOT NULL
                  AND dg.estado_diagnostico IN (
                      'SOSPECHA', 'EN_EVALUACION', 'CONFIRMADO'
                  )
                """,
                (id_med, id_med),
            )
        else:
            cur.execute(
                """
                SELECT DISTINCT p.id_registro_tamizaje
                FROM pacientes p
                JOIN citas ci ON ci.id_paciente = p.id_paciente
                WHERE ci.id_medico = %s
                  AND p.id_registro_tamizaje IS NOT NULL
                UNION
                SELECT DISTINCT p.id_registro_tamizaje
                FROM pacientes p
                JOIN historias_clinicas hc ON hc.id_paciente = p.id_paciente
                WHERE hc.id_medico_titular = %s
                  AND p.id_registro_tamizaje IS NOT NULL
                """,
                (id_med, id_med),
            )
        return [int(r[0]) for r in cur.fetchall() if r[0] is not None]


# ---------------------------------------------------------------------------
# Rankings coherentes con el modelo de espacios (Fase 3)
# ---------------------------------------------------------------------------
_SITUACION = {
    "consultorio": "Consultorio independiente",
    "verificacion": "En verificación (posible consultorio)",
    "baja": "Dado de baja",
    "sin_registro": "Sin registro operativo",
}


def _clasificar_espacios(conn) -> dict:
    """id_clinica -> (categoria, etiqueta). Solo las instituciones activas se
    muestran con su nombre; el resto con un identificador neutro (sin nombres
    de personas). No reclasifica nada: usa clinicas.tipo (si pg_004 está
    aplicada), clinicas.activa y la lista AFILIACION_EXCLUIR_CLINICAS."""
    import espacios

    excl = espacios.clinicas_excluidas()
    with conn.cursor() as cur:
        cur.execute("SELECT EXISTS (SELECT 1 FROM information_schema.columns "
                    "WHERE table_name = 'clinicas' AND column_name = 'tipo')")
        tiene_tipo = cur.fetchone()[0]
        cur.execute("SELECT id_clinica, nombre, activa, "
                    + ("tipo" if tiene_tipo else "'institucion'") + " FROM clinicas")
        out = {}
        for idc, nombre, activa, tipo in cur.fetchall():
            if tipo == "consultorio_independiente":
                out[idc] = ("consultorio", f"Consultorio independiente #{idc}")
            elif idc in excl:
                out[idc] = ("verificacion", f"Espacio #{idc} (en verificación)")
            elif activa is False:
                out[idc] = ("baja", f"Espacio dado de baja #{idc}")
            else:
                out[idc] = ("institucion", nombre)
    conn.rollback()
    return out


def _clinica_de_medicos(conn) -> dict:
    with conn.cursor() as cur:
        cur.execute("SELECT id_medico, nombre, id_clinica FROM medicos")
        filas = {r[0]: (r[1], r[2]) for r in cur.fetchall()}
    conn.rollback()
    return filas


def _etiqueta_medico(id_medico, nombre, id_clinica, clas: dict, user=None) -> str:
    """Nombre del médico solo si trabaja en una institución activa (o es el
    propio usuario); si no, identificador neutro con la situación del espacio,
    igual que en los rankings."""
    if id_medico is None:
        return nombre or "Sin médico"
    propio = user is not None and int(getattr(user, "id_medico", 0) or 0) == int(id_medico)
    cat = clas.get(int(id_clinica), ("sin_registro", ""))[0] if id_clinica is not None else "sin_registro"
    if (cat == "institucion" or propio) and nombre:
        return nombre
    corta = {"consultorio": "consultorio", "verificacion": "en verificación",
             "baja": "dado de baja"}.get(cat, "sin registro")
    return f"Médico #{id_medico} · {corta}"


def _rankings(ch, conn, cf: str) -> list[dict]:
    """Secciones de ranking por clínica y por médico, separando instituciones
    de otros espacios. Las sumas de ambas partes = total del ámbito."""
    clas = _clasificar_espacios(conn)
    medicos = _clinica_de_medicos(conn)
    por_cli = ch.query(
        f"SELECT dc.id_clinica, COUNT(*) FROM diabetcare.diabetes_clinical dc "
        f"WHERE 1=1{cf} GROUP BY dc.id_clinica ORDER BY 2 DESC").result_rows
    por_med = ch.query(
        f"SELECT dc.id_medico, dc.id_clinica, COUNT(*) FROM diabetcare.diabetes_clinical dc "
        f"WHERE 1=1{cf} GROUP BY dc.id_medico, dc.id_clinica ORDER BY 3 DESC").result_rows
    total = sum(int(n) for _, n in por_cli)
    inst, otros = [], []
    for idc, n in por_cli:
        cat, et = clas.get(int(idc), ("sin_registro", f"Clínica #{idc}"))
        if cat == "institucion":
            inst.append([et, int(n)])
        else:
            otros.append([et, _SITUACION[cat], int(n)])
    med_inst, med_otros = {}, {}
    for idm, idc, n in por_med:
        cat = clas.get(int(idc), ("sin_registro", ""))[0]
        nombre = medicos.get(int(idm), (None, None))[0]
        if cat == "institucion" and nombre:
            med_inst[nombre] = med_inst.get(nombre, 0) + int(n)
        else:
            clave = (f"Médico #{idm}", _SITUACION.get(cat, cat))
            med_otros[clave] = med_otros.get(clave, 0) + int(n)
    suma_otros = sum(r[-1] for r in otros)
    secciones = [
        {"title": "Ranking de instituciones (pacientes)", "columns": ["clinica", "pacientes"],
         "rows": inst},
    ]
    if otros:
        secciones.append({
            "title": "Otros espacios (no son instituciones)",
            "columns": ["espacio", "situacion", "pacientes"], "rows": otros, "chart": False,
            "nota": (f"Consultorios, espacios en verificación o dados de baja: {fmt_celda(suma_otros)} "
                     f"pacientes. Se muestran sin nombres de personas. Instituciones + otros "
                     f"espacios = {fmt_celda(total)} (total del ámbito)."),
        })
    secciones.append({
        "title": "Ranking de médicos de instituciones (pacientes)", "columns": ["medico", "pacientes"],
        "rows": sorted(([k, v] for k, v in med_inst.items()), key=lambda r: -r[1]),
    })
    if med_otros:
        secciones.append({
            "title": "Médicos de otros espacios", "columns": ["medico", "situacion", "pacientes"],
            "rows": sorted(([k[0], k[1], v] for k, v in med_otros.items()), key=lambda r: -r[2]),
            "chart": False,
            "nota": "Identificados solo por número: pertenecen a consultorios o espacios fuera de operación.",
        })
    return secciones


def _seccion_procedencia(ch, cf: str) -> dict:
    """Desglose del ámbito: rango del dataset público vs registros adicionales."""
    import procedencia

    est = procedencia.estado(ch)
    ref, total = ch.query(
        f"SELECT countIf({procedencia.condicion_referencia(est, 'dc')}), COUNT(*) "
        f"FROM diabetcare.diabetes_clinical dc WHERE 1=1{cf}").result_rows[0]
    return {
        "title": "Procedencia de los registros",
        "columns": ["origen", "registros"],
        "rows": [[procedencia.etiqueta(est), int(ref)],
                 ["Registros adicionales (generados para pruebas de volumen o altas en la app)",
                  int(total) - int(ref)]],
        "chart": False,
        "nota": (est["detalle"] + " Los porcentajes de este informe describen el conjunto "
                 "completo del ámbito (mezcla) y no son una prevalencia clínica."),
    }


def _filtro_derivaciones_medico(user, cur) -> tuple[str, list]:
    if not _es_medico_clinico(user):
        return "", []
    id_med = getattr(user, "id_medico", None) or 0
    if not id_med:
        return " AND 1=0", []
    esp = _codigo_especialidad(user, cur)
    if esp == "ENDOCRINOLOGIA":
        return (
            """
            AND (
                d.id_medico_destino = %s
                OR (
                    d.id_medico_destino IS NULL
                    AND d.estado = 'PENDIENTE'
                    AND p.id_clinica = %s
                )
            )
            """,
            [id_med, user.id_clinica],
        )
    return " AND d.id_medico_origen = %s", [id_med]


def r_dir_estado_operativo(conn, ch, params, user):
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT c.nombre AS clinica,
                   CASE WHEN c.activa THEN 'ACTIVA' ELSE 'INACTIVA' END AS estado,
                   COUNT(DISTINCT m.id_medico) AS medicos,
                   COUNT(DISTINCT p.id_paciente) AS pacientes_op
            FROM clinicas c
            LEFT JOIN medicos m ON m.id_clinica = c.id_clinica AND m.activo = TRUE
            LEFT JOIN pacientes p ON p.id_clinica = c.id_clinica AND p.activo = TRUE
            GROUP BY c.id_clinica, c.nombre, c.activa
            ORDER BY c.nombre
            """
        )
        cols1, rows1 = _rows_pg(cur)
        cur.execute(
            """
            SELECT r.nombre AS rol, COUNT(ur.id_usuario) AS usuarios
            FROM rol r
            LEFT JOIN usuario_rol ur ON ur.id_rol = r.id_rol
            LEFT JOIN usuarios u ON u.id_usuario = ur.id_usuario AND u.activo = TRUE
            WHERE r.estado = 'ACTIVO'
            GROUP BY r.id_rol, r.nombre
            ORDER BY r.nombre
            """
        )
        cols2, rows2 = _rows_pg(cur)
    return {
        "sections": [
            {"title": "Clínicas, médicos y pacientes operativos", "columns": cols1, "rows": [[_serialize(c) for c in r] for r in rows1]},
            {"title": "Usuarios activos por rol", "columns": cols2, "rows": [[_serialize(c) for c in r] for r in rows2]},
        ],
        "meta": {"motor": "PostgreSQL"},
    }


def r_dir_panel_ejecutivo(conn, ch, params, user):
    from auth import clinic_filter_clause
    _require_ch(ch)
    cf = _cf(user)
    total, htn, pre = ch.query(
        f"""
        SELECT COUNT(*),
               countIf(hypertension = 1),
               -- Fase 3: antes "glucosa BETWEEN .. OR (hba1c ..){cf}" sin paréntesis:
               -- el filtro de ámbito solo afectaba a la segunda condición.
               countIf((blood_glucose_level BETWEEN 100 AND 125)
                       OR (hba1c_level >= 5.7 AND hba1c_level < 6.5))
        FROM diabetcare.diabetes_clinical dc WHERE 1=1{cf}
        """
    ).result_rows[0]
    kpis = {
        "title": "Indicadores generales del ámbito",
        "columns": ["metrica", "valor"],
        "rows": [
            ["Registros analíticos", total],
            ["Registros con hipertensión", htn],
            ["% con hipertensión", round(100 * htn / total, 1) if total else 0],
            ["Registros en rango de prediabetes", pre],
            ["% en rango de prediabetes", round(100 * pre / total, 1) if total else 0],
        ],
    }
    return {
        "sections": [kpis, _seccion_procedencia(ch, cf), *_rankings(ch, conn, cf)],
        "meta": {
            "motor": "ClickHouse",
            "nota": ("Rango de prediabetes: glucosa 100–125 mg/dL o HbA1c 5,7–6,4 % (puede "
                     "incluir personas ya diagnosticadas). Conjunto mixto: no es prevalencia clínica."),
        },
    }


def r_dir_desempeno_clinicas(conn, ch, params, user):
    """Citas (PostgreSQL) y perfil clínico (ClickHouse) por clínica.

    Fase 3: aplica el ámbito del usuario (antes ninguno: un analista+médico
    veía todas las clínicas), incluye todos los estados (las columnas suman
    el total) y calcula el % de atención solo sobre citas ya vencidas.
    """
    from auth import clinic_filter_clause

    clas = _clasificar_espacios(conn)
    frag, fargs = _filtro_clinica_pg(user, alias="c")
    if not user.is_admin and not ambito_global(user) and not fargs:
        frag, fargs = " AND 1 = 0", []
    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT c.id_clinica,
                   COUNT(ci.id_cita) AS citas,
                   COUNT(*) FILTER (WHERE e.codigo = 'ATEN') AS atendidas,
                   COUNT(*) FILTER (WHERE e.codigo IN ('PROG', 'CONF')) AS pendientes,
                   COUNT(*) FILTER (WHERE e.codigo = 'CANC') AS canceladas,
                   COUNT(*) FILTER (WHERE e.codigo = 'NOAS') AS no_asistio,
                   COUNT(*) FILTER (WHERE ci.id_cita IS NOT NULL
                                    AND e.codigo NOT IN ('ATEN', 'PROG', 'CONF', 'CANC', 'NOAS')) AS otros,
                   ROUND(100.0 * COUNT(*) FILTER (WHERE e.codigo = 'ATEN')
                         / NULLIF(COUNT(*) FILTER (WHERE ci.fecha_hora < NOW()), 0), 1)
                         AS pct_atencion_vencidas
            FROM clinicas c
            LEFT JOIN citas ci ON ci.id_clinica = c.id_clinica
            LEFT JOIN cat_estado_cita e ON e.id_estado_cita = ci.id_estado_cita
            WHERE 1=1{frag}{_rango_sql("ci.fecha_hora")[0]}
            GROUP BY c.id_clinica
            HAVING COUNT(ci.id_cita) > 0
            ORDER BY citas DESC
            """,
            fargs + _rango_sql("ci.fecha_hora")[1],
        )
        filas_pg = cur.fetchall()
    rows_pg = [[clas.get(r[0], ("", f"Clínica #{r[0]}"))[1], *[_serialize(x) for x in r[1:]]]
               for r in filas_pg]
    secciones = [{
        "title": "Citas por clínica (operativo, todo el histórico)",
        "columns": ["clinica", "citas", "atendidas", "pendientes", "canceladas", "no_asistio",
                    "otros", "pct_atencion_vencidas"],
        "rows": rows_pg,
        "nota": ("Pendientes = programadas + confirmadas. % atención = atendidas / citas cuya "
                 "fecha ya pasó (las futuras aún no pueden estar atendidas). Solo clínicas con citas."),
    }]
    if ch is not None:
        cf = _cf(user)
        filas_ch = ch.query(
            f"""
            SELECT dc.id_clinica, COUNT(*) AS pacientes,
                   round(avg(dc.blood_glucose_level), 1), round(avg(dc.hba1c_level), 2),
                   round(avg(dc.bmi), 1)
            FROM diabetcare.diabetes_clinical dc WHERE 1=1{cf}
            GROUP BY dc.id_clinica ORDER BY pacientes DESC
            """
        ).result_rows
        secciones.append({
            "title": "Perfil clínico por clínica (analítico, conjunto mixto)",
            "columns": ["clinica", "pacientes", "glucosa_prom", "hba1c_prom", "bmi_prom"],
            "rows": [[clas.get(int(r[0]), ("", f"Clínica #{r[0]}"))[1], *[_serialize(x) for x in r[1:]]]
                     for r in filas_ch],
            "chart": False,
            "nota": ("Promedios sobre el conjunto mixto (dataset público + registros generados); "
                     "no son indicadores clínicos de la población atendida."),
        })
    else:
        secciones.append({"title": "Perfil clínico por clínica (analítico)", "columns": [],
                          "rows": [], "nota": "ClickHouse no disponible."})
    return {"sections": secciones, "meta": {"motor": "PostgreSQL + ClickHouse"}}


def ambito_global(user) -> bool:
    import ambitos

    return ambitos.es_global(user)


def r_consult_agenda(conn, ch, params, user):
    dias = int(params.get("dias") or 7)
    desde = date.today()
    hasta = desde + timedelta(days=dias)
    with conn.cursor() as cur:
        sql = """
            SELECT ci.fecha_hora, e.nombre AS estado, e.codigo AS cod_estado,
                   p.codigo_paciente, p.nombres || ' ' || p.apellidos AS paciente,
                   m.nombre AS medico, c.nombre AS clinica, ci.motivo
            FROM citas ci
            JOIN pacientes p ON p.id_paciente = ci.id_paciente
            LEFT JOIN medicos m ON m.id_medico = ci.id_medico
            LEFT JOIN clinicas c ON c.id_clinica = ci.id_clinica
            LEFT JOIN cat_estado_cita e ON e.id_estado_cita = ci.id_estado_cita
            WHERE ci.fecha_hora::date BETWEEN %s AND %s
        """
        args: list[Any] = [desde, hasta]
        frag, fargs = _filtro_clinica_pg(user)
        sql += frag
        args.extend(fargs)
        frag, fargs = _filtro_citas_medico(user, cur)
        sql += frag
        args.extend(fargs)
        sql += " ORDER BY ci.fecha_hora"
        cur.execute(sql, args)
        cols, rows = _rows_pg(cur)
    return _pack(cols, rows, {"motor": "PostgreSQL", "periodo": f"{desde} → {hasta}"})


def r_consult_estados_cita(conn, ch, params, user):
    with conn.cursor() as cur:
        sql = """
            SELECT e.codigo, e.nombre AS estado, COUNT(ci.id_cita) AS citas
            FROM cat_estado_cita e
            LEFT JOIN citas ci ON ci.id_estado_cita = e.id_estado_cita
            LEFT JOIN pacientes p ON p.id_paciente = ci.id_paciente
            WHERE 1=1
        """
        args: list[Any] = []
        frag, fargs = _filtro_clinica_pg(user, alias="ci")
        sql += frag
        args.extend(fargs)
        frag, fargs = _filtro_citas_medico(user, cur)
        sql += frag
        args.extend(fargs)
        sql += " GROUP BY e.id_estado_cita, e.codigo, e.nombre ORDER BY citas DESC"
        cur.execute(sql, args)
        return _pack(*_rows_pg(cur), {"motor": "PostgreSQL",
                                      "nota": "El cambio de estado se gestiona en /citas (Marcar atendida)."})


def r_consult_cumplimiento(conn, ch, params, user):
    with conn.cursor() as cur:
        sql = """
            SELECT ci.id_medico, m.nombre, m.id_clinica,
                   COUNT(*) AS total,
                   COUNT(*) FILTER (WHERE e.codigo = 'ATEN') AS atendidas,
                   COUNT(*) FILTER (WHERE e.codigo = 'PROG') AS programadas,
                   COUNT(*) FILTER (WHERE e.codigo = 'CONF') AS confirmadas,
                   COUNT(*) FILTER (WHERE e.codigo = 'CANC') AS canceladas,
                   COUNT(*) FILTER (WHERE e.codigo = 'NOAS') AS no_asistio,
                   COUNT(*) FILTER (WHERE ci.fecha_hora < NOW()) AS vencidas,
                   COUNT(*) FILTER (WHERE ci.fecha_hora < NOW()
                                    AND e.codigo IN ('PROG', 'CONF')) AS vencidas_sin_cerrar,
                   ROUND(100.0 * COUNT(*) FILTER (WHERE e.codigo = 'ATEN')
                         / NULLIF(COUNT(*) FILTER (WHERE ci.fecha_hora < NOW()), 0), 1)
                         AS pct_atencion_vencidas
            FROM citas ci
            LEFT JOIN medicos m ON m.id_medico = ci.id_medico
            LEFT JOIN cat_estado_cita e ON e.id_estado_cita = ci.id_estado_cita
            WHERE 1=1
        """
        args: list[Any] = []
        frag, fargs = _filtro_clinica_pg(user, alias="ci")
        sql += frag
        args.extend(fargs)
        frag, fargs = _filtro_citas_medico(user, cur)
        sql += frag
        args.extend(fargs)
        sql += " GROUP BY ci.id_medico, m.nombre, m.id_clinica ORDER BY total DESC"
        cur.execute(sql, args)
        cols, rows = _rows_pg(cur)
    # Mismo criterio que los rankings: solo médicos de instituciones activas
    # (o el propio usuario) con nombre; los demás, "Médico #N (situación)".
    clas = _clasificar_espacios(conn)
    cols = ["medico"] + list(cols[3:])
    rows = [[_etiqueta_medico(r[0], r[1], r[2], clas, user)] + list(r[3:]) for r in rows]
    with conn.cursor() as cur:
        sql2 = """
            SELECT to_char(date_trunc('month', ci.fecha_hora), 'YYYY-MM') AS periodo,
                   COUNT(*) AS total,
                   COUNT(*) FILTER (WHERE e.codigo = 'ATEN') AS atendidas,
                   COUNT(*) FILTER (WHERE ci.fecha_hora < NOW()) AS vencidas,
                   ROUND(100.0 * COUNT(*) FILTER (WHERE e.codigo = 'ATEN')
                         / NULLIF(COUNT(*) FILTER (WHERE ci.fecha_hora < NOW()), 0), 1)
                         AS pct_atencion_vencidas
            FROM citas ci
            LEFT JOIN cat_estado_cita e ON e.id_estado_cita = ci.id_estado_cita
            WHERE 1=1
        """
        args2: list[Any] = []
        frag, fargs = _filtro_clinica_pg(user, alias="ci")
        sql2 += frag
        args2.extend(fargs)
        frag, fargs = _filtro_citas_medico(user, cur)
        sql2 += frag
        args2.extend(fargs)
        sql2 += " GROUP BY 1 ORDER BY 1"
        cur.execute(sql2, args2)
        cols2, rows2 = _rows_pg(cur)
        alcance = ""
        if _es_medico_clinico(user) and getattr(user, "id_medico", None):
            if _codigo_especialidad(user, cur) == "ENDOCRINOLOGIA":
                alcance = ("Incluye solo las citas de los pacientes derivados a usted o en evaluación "
                           "con usted, en su institución; no es el total de la agenda de cada médico "
                           "ni de la clínica. ")
            else:
                alcance = "Incluye solo las citas de su agenda en su institución. "
    return {
        "sections": [
            {"title": "Cumplimiento por médico (todo el histórico)",
             "columns": cols, "rows": [[_serialize(c) for c in r] for r in rows]},
            {"title": "Tendencia mensual (citas por mes de la cita)", "columns": cols2,
             "rows": [[_serialize(c) for c in r] for r in rows2], "chart": False},
        ],
        "meta": {"motor": "PostgreSQL (operativo)",
                 "nota": (alcance + "% atención = atendidas / citas cuya fecha ya pasó (vencidas); "
                          "las citas futuras no cuentan como incumplidas. 'Vencidas sin cerrar' = "
                          "citas pasadas que siguen programadas o confirmadas (resultado sin "
                          "registrar): reflejan calidad de registro, no necesariamente inasistencia. "
                          "Sin filtro de periodo. Médicos de consultorios o espacios en "
                          "verificación o dados de baja se identifican solo por número.")},
    }


def r_consult_perfil_metabolico(conn, ch, params, user):
    _require_ch(ch)
    from auth import clinic_filter_clause

    cf = _cf(user)
    ids_ch = _ids_ch_paciente_medico(conn, user)
    extra = ""
    if ids_ch is not None:
        if not ids_ch:
            return _pack(
                ["clinica", "n", "glucosa_prom", "hba1c_prom", "bmi_prom",
                 "glucosa_mediana", "hba1c_mediana"],
                [],
                {"motor": "ClickHouse", "nota": "Sin pacientes vinculados para su especialidad."},
            )
        extra = f" AND dc.id_paciente IN ({','.join(str(i) for i in ids_ch)})"
    elif _es_medico_clinico(user) and getattr(user, "id_medico", None):
        extra = f" AND dc.id_medico = {int(user.id_medico)}"

    rows = ch.query(
        f"""
        SELECT dc.id_clinica AS clinica,
               COUNT(*) AS n,
               round(avg(dc.blood_glucose_level), 1) AS glucosa_prom,
               round(avg(dc.hba1c_level), 2) AS hba1c_prom,
               round(avg(dc.bmi), 1) AS bmi_prom,
               quantile(0.5)(dc.blood_glucose_level) AS glucosa_mediana,
               quantile(0.5)(dc.hba1c_level) AS hba1c_mediana
        FROM diabetcare.diabetes_clinical dc
        WHERE 1=1{cf}{extra}
        GROUP BY clinica
        ORDER BY n DESC
        """
    ).result_rows
    clas = _clasificar_espacios(conn)
    rows = [[clas.get(int(r[0]), ("", f"Clínica #{r[0]}"))[1], *r[1:]] for r in rows]
    cols = ["clinica", "n", "glucosa_prom", "hba1c_prom", "bmi_prom",
            "glucosa_mediana", "hba1c_mediana"]
    res = _pack(cols, rows, {"motor": "ClickHouse"})
    if extra:
        res["meta"]["nota"] = ("Incluye solo los pacientes vinculados a su práctica, "
                               "no el total de la clínica.")
    # Población de referencia: procedencia.condicion_referencia (rango del dataset
    # público, sin los IDs excluidos si está verificada); agregados, no identifica a nadie.
    try:
        import procedencia

        est = procedencia.estado(ch)
        cref = procedencia.condicion_referencia(est)
        ref = ch.query(
            f"""
            SELECT '{procedencia.etiqueta(est)}' AS poblacion, COUNT(*) AS n,
                   round(avg(blood_glucose_level), 1), round(avg(hba1c_level), 2),
                   round(avg(bmi), 1), quantile(0.5)(blood_glucose_level),
                   quantile(0.5)(hba1c_level)
            FROM diabetcare.diabetes_clinical WHERE {cref}
            """
        ).result_rows
        res["sections"] = [
            {"title": "Perfil de su ámbito (conjunto mixto)", **{k: res[k] for k in ("columns", "rows")},
             "nota": "Incluye registros generados para pruebas de volumen: no es un perfil clínico real."},
            {"title": ("Población de comparación: dataset público (verificado fila a fila)"
                       if est["verificada"] else
                       "Población de comparación: rango del dataset público"),
             "columns": ["poblacion"] + cols[1:],
             "rows": [[_serialize(c) for c in r] for r in ref], "chart": False,
             "nota": est["detalle"] + " No cambia con los filtros: es una referencia fija." + (
                 "" if est["verificada"] else
                 " Se usa como referencia orientativa; no debe presentarse como población confirmada.")},
        ]
    except Exception:
        res["meta"]["nota"] = (res["meta"].get("nota", "") +
                               " Población de referencia no disponible.").strip()
    return res


def _filtro_derivacion_informe() -> tuple[str, list]:
    """Período (fecha de derivación) y estado elegidos en el informe."""
    import informes_filtros as inf_f

    frag, args = inf_f.pg_rango("d.fecha_derivacion")
    est = inf_f.ACTIVOS.get().get("estado_derivacion")
    if est:
        frag += " AND d.estado = %s"
        args.append(est)
    return frag, args


def r_consult_derivaciones(conn, ch, params, user):
    with conn.cursor() as cur:
        sql = """
            SELECT d.id_derivacion,
                   p.codigo_paciente,
                   p.nombres || ' ' || p.apellidos AS paciente,
                   mo.nombre AS medico_origen,
                   md.nombre AS endocrinologo,
                   d.motivo,
                   d.fecha_derivacion,
                   d.estado,
                   d.fecha_atencion,
                   CASE
                     WHEN d.estado = 'ATENDIDA' AND d.fecha_atencion IS NOT NULL
                       THEN (d.fecha_atencion - d.fecha_derivacion)
                     WHEN d.estado = 'ACEPTADA'
                       THEN (CURRENT_DATE - d.fecha_derivacion)
                     ELSE NULL
                   END AS dias_hasta_gestion
            FROM derivaciones d
            JOIN pacientes p ON p.id_paciente = d.id_paciente
            LEFT JOIN medicos mo ON mo.id_medico = d.id_medico_origen
            LEFT JOIN medicos md ON md.id_medico = d.id_medico_destino
            WHERE 1=1
        """
        args: list[Any] = []
        frag, fargs = _filtro_clinica_pg(user, alias="p", col="id_clinica")
        sql += frag
        args.extend(fargs)
        frag, fargs = _filtro_derivaciones_medico(user, cur)
        sql += frag
        args.extend(fargs)
        frag, fargs = _filtro_derivacion_informe()
        sql += frag
        args.extend(fargs)
        sql += " ORDER BY d.fecha_derivacion DESC, d.id_derivacion DESC"
        cur.execute(sql, args)
        cols, rows = _rows_pg(cur)

        sql2 = """
            SELECT d.estado,
                   COUNT(*) AS total,
                   ROUND(AVG(
                     CASE
                       WHEN d.estado = 'ATENDIDA' AND d.fecha_atencion IS NOT NULL
                         THEN (d.fecha_atencion - d.fecha_derivacion)
                       WHEN d.estado = 'ACEPTADA'
                         THEN (CURRENT_DATE - d.fecha_derivacion)
                       ELSE NULL
                     END
                   ), 1) AS dias_promedio_gestion
            FROM derivaciones d
            JOIN pacientes p ON p.id_paciente = d.id_paciente
            WHERE 1=1
        """
        args2: list[Any] = []
        frag, fargs = _filtro_clinica_pg(user, alias="p", col="id_clinica")
        sql2 += frag
        args2.extend(fargs)
        frag, fargs = _filtro_derivaciones_medico(user, cur)
        sql2 += frag
        args2.extend(fargs)
        frag, fargs = _filtro_derivacion_informe()
        sql2 += frag
        args2.extend(fargs)
        sql2 += " GROUP BY d.estado ORDER BY d.estado"
        cur.execute(sql2, args2)
        cols2, rows2 = _rows_pg(cur)

    return {
        "sections": [
            {
                "title": "Derivaciones por estado y tiempo de respuesta",
                "columns": cols2,
                "rows": [[_serialize(c) for c in r] for r in rows2],
            },
            {
                "title": "Detalle de derivaciones",
                "columns": cols,
                "rows": [[_serialize(c) for c in r] for r in rows],
            },
        ],
        "meta": {
            "motor": "PostgreSQL",
            "nota": "Días hasta gestión: ATENDIDA usa fecha_atencion; ACEPTADA usa días desde derivación.",
        },
    }


def r_adm_buscar_paciente(conn, ch, params, user):
    q = (params.get("q") or "").strip()
    frag, fargs = _filtro_clinica_pg(user, alias="p", col="id_clinica")
    with conn.cursor() as cur:
        if q:
            cur.execute(
                f"""
                SELECT p.codigo_paciente, p.nombres, p.apellidos, p.documento_identidad,
                       c.nombre AS clinica, p.telefono, p.email,
                       CASE WHEN p.activo THEN 'ACTIVO' ELSE 'INACTIVO' END AS estado
                FROM pacientes p
                LEFT JOIN clinicas c ON c.id_clinica = p.id_clinica
                WHERE (p.codigo_paciente ILIKE %s
                   OR p.nombres ILIKE %s OR p.apellidos ILIKE %s
                   OR coalesce(p.documento_identidad,'') ILIKE %s)
                   {frag}
                ORDER BY p.apellidos, p.nombres
                LIMIT 100
                """,
                (f"%{q}%", f"%{q}%", f"%{q}%", f"%{q}%", *fargs),
            )
        else:
            cur.execute(
                f"""
                SELECT p.codigo_paciente, p.nombres, p.apellidos, p.documento_identidad,
                       c.nombre AS clinica, p.telefono, p.email,
                       CASE WHEN p.activo THEN 'ACTIVO' ELSE 'INACTIVO' END AS estado
                FROM pacientes p
                LEFT JOIN clinicas c ON c.id_clinica = p.id_clinica
                WHERE 1=1 {frag}
                ORDER BY p.id_paciente DESC
                LIMIT 50
                """,
                fargs,
            )
        return _pack(*_rows_pg(cur), {"motor": "PostgreSQL", "filtro": q or "(últimos 50)"})


def r_adm_padron_operativo(conn, ch, params, user):
    frag, fargs = _filtro_clinica_pg(user, alias="c", col="id_clinica")
    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT c.nombre AS clinica,
                   COUNT(p.id_paciente) AS pacientes,
                   COUNT(p.id_paciente) FILTER (WHERE p.activo) AS activos,
                   COUNT(DISTINCT hc.id_medico_titular) AS medicos_ref
            FROM clinicas c
            LEFT JOIN pacientes p ON p.id_clinica = c.id_clinica
            LEFT JOIN historias_clinicas hc ON hc.id_paciente = p.id_paciente
            WHERE 1=1 {frag}
            GROUP BY c.id_clinica, c.nombre
            ORDER BY pacientes DESC
            """,
            fargs,
        )
        return _pack(*_rows_pg(cur), {"motor": "PostgreSQL"})


def r_adm_padron_analitico(conn, ch, params, user):
    _require_ch(ch)
    rows = ch.query(
        f"""
        SELECT
            COUNT(*) AS total,
            countIf(hypertension = 1) AS con_hipertension,
            countIf(heart_disease = 1) AS con_enf_cardiaca,
            round(avg(blood_glucose_level), 1) AS glucosa_prom,
            round(avg(hba1c_level), 2) AS hba1c_prom,
            round(avg(bmi), 1) AS bmi_prom
        FROM diabetcare.diabetes_clinical dc WHERE 1=1{_cf(user)}
        """
    ).result_rows
    return _pack(
        ["total", "con_hipertension", "con_enf_cardiaca", "glucosa_prom", "hba1c_prom", "bmi_prom"],
        rows,
        {"motor": "ClickHouse"},
    )


def r_adm_cruce_identidad(conn, ch, params, user):
    codigo = (params.get("q") or "").strip()
    # Fase 3 · roles: solo pacientes del ámbito del usuario (antes buscaba en
    # todas las clínicas y mostraba nombres y documentos ajenos).
    frag, fargs = _filtro_clinica_pg(user, alias="p")
    with conn.cursor() as cur:
        if codigo:
            cur.execute(
                f"""
                SELECT p.id_paciente, p.codigo_paciente, p.nombres, p.apellidos,
                       p.documento_identidad, p.id_clinica, p.id_registro_tamizaje
                FROM pacientes p
                WHERE (p.codigo_paciente ILIKE %s OR p.documento_identidad ILIKE %s
                   OR p.nombres ILIKE %s OR p.apellidos ILIKE %s){frag}
                LIMIT 20
                """,
                [f"%{codigo}%", f"%{codigo}%", f"%{codigo}%", f"%{codigo}%"] + fargs,
            )
        else:
            cur.execute(
                f"""
                SELECT p.id_paciente, p.codigo_paciente, p.nombres, p.apellidos,
                       p.documento_identidad, p.id_clinica, p.id_registro_tamizaje
                FROM pacientes p
                WHERE p.id_registro_tamizaje IS NOT NULL{frag}
                ORDER BY p.id_paciente DESC LIMIT 30
                """,
                fargs,
            )
        cols_pg, rows_pg = _rows_pg(cur)

    clin_rows = []
    if ch is not None:
        from auth import clinic_filter_clause

        # Además del expediente, el registro analítico enlazado debe estar en
        # el ámbito (en ensayo hay enlaces a registros de otras clínicas).
        cf_ch = _cf(user, "dc")
        for r in rows_pg[:10]:
            # El registro analítico se enlaza por id_registro_tamizaje (r[6]),
            # no por el id del expediente (antes se cruzaba con r[0] y podía
            # mostrar las mediciones de otra persona).
            id_pac = r[6]
            if not id_pac:
                continue
            try:
                ch_rows = ch.query(
                    f"""
                    SELECT dc.id_paciente, dc.age, g.genero, dc.blood_glucose_level, dc.hba1c_level, dc.bmi,
                           dc.diabetes, dc.hypertension, coalesce(c.nombre, '')
                    FROM diabetcare.diabetes_clinical dc
                    LEFT JOIN diabetcare.dim_genero g ON dc.id_genero = g.id_genero
                    LEFT JOIN diabetcare.dim_clinica c ON dc.id_clinica = c.id_clinica
                    WHERE dc.id_paciente = {int(id_pac)}{cf_ch}
                    LIMIT 1
                    """
                ).result_rows
                if ch_rows:
                    clin_rows.extend(ch_rows)
            except Exception:
                pass
    return {
        "sections": [
            {"title": "Expediente (registro operativo)", "columns": cols_pg,
             "rows": [[_serialize(c) for c in r] for r in rows_pg]},
            {"title": "Mediciones del registro analítico",
             "columns": ["id_paciente", "age", "gender", "glucosa", "hba1c", "bmi",
                         "diabetes", "hypertension", "clinica"],
             "rows": clin_rows or [("—", "—", "—", "—", "—", "—", "—", "—",
                                    "Sin match en CH o CH apagado")]},
        ],
        "meta": {"motor": "PostgreSQL + ClickHouse", "filtro": codigo or "(muestra)"},
    }


def r_gest_distribucion(conn, ch, params, user):
    _require_ch(ch)
    cf = _cf(user)
    edad = ch.query(
        f"""
        SELECT coalesce(r.descripcion, 'N/D') AS rango, COUNT(*) AS n
        FROM diabetcare.diabetes_clinical dc
        LEFT JOIN diabetcare.dim_rango_edad r ON dc.id_rango_edad = r.id_rango
        WHERE 1=1{cf}
        GROUP BY rango, r.id_rango
        ORDER BY r.id_rango
        """
    ).result_rows
    ubi = ch.query(
        f"""
        SELECT coalesce(u.ubicacion, 'N/D') AS ubicacion, COUNT(*) AS n
        FROM diabetcare.diabetes_clinical dc
        LEFT JOIN diabetcare.dim_ubicacion u ON dc.id_ubicacion = u.id_ubicacion
        WHERE 1=1{cf}
        GROUP BY ubicacion ORDER BY n DESC LIMIT 20
        """
    ).result_rows
    tipo = ch.query(
        f"""
        SELECT coalesce(t.tipo, toString(dc.diabetes)) AS tipo_diabetes, COUNT(*) AS n
        FROM diabetcare.diabetes_clinical dc
        LEFT JOIN diabetcare.dim_tipo_diabetes t ON dc.id_tipo_diabetes = t.id_tipo
        WHERE 1=1{cf}
        GROUP BY tipo_diabetes ORDER BY n DESC
        """
    ).result_rows
    return {
        "sections": [
            {"title": "Por rango de edad", "columns": ["rango", "n"], "rows": edad},
            {"title": "Por ubicación (top 20)", "columns": ["ubicacion", "n"], "rows": ubi},
            {"title": "Por tipo de diabetes", "columns": ["tipo_diabetes", "n"], "rows": tipo},
        ],
        "meta": {"motor": "ClickHouse"},
    }


def r_gest_filtros_cruzados(conn, ch, params, user):
    _require_ch(ch)
    gender = (params.get("gender") or "").strip()
    diabetes = (params.get("diabetes") or "").strip()
    where = ["1=1"]
    if gender:
        where.append(f"g.genero = '{gender.replace(chr(39), '')}'")
    if diabetes:
        where.append(f"toString(dc.diabetes) = '{diabetes.replace(chr(39), '')}'")
    w = " AND ".join(where) + _cf(user)
    rows = ch.query(
        f"""
        SELECT coalesce(g.genero, 'N/D') AS gender, toString(dc.diabetes) AS diabetes, dc.hypertension,
               multiIf(dc.age < 30, '<30', dc.age < 50, '30-49', dc.age < 70, '50-69', '70+') AS edad,
               COUNT(*) AS n,
               round(avg(dc.blood_glucose_level), 1) AS glucosa,
               round(avg(dc.hba1c_level), 2) AS hba1c
        FROM diabetcare.diabetes_clinical dc
        LEFT JOIN diabetcare.dim_genero g ON dc.id_genero = g.id_genero
        WHERE {w}
        GROUP BY gender, diabetes, hypertension, edad
        ORDER BY n DESC
        LIMIT 100
        """
    ).result_rows
    return _pack(
        ["gender", "diabetes", "hypertension", "edad", "n", "glucosa", "hba1c"],
        rows,
        {"motor": "ClickHouse", "filtros": {"gender": gender or "todos", "diabetes": diabetes or "todos"}},
    )


def r_epi_distribucion(conn, ch, params, user):
    return r_gest_distribucion(conn, ch, params, user)


def r_epi_riesgo(conn, ch, params, user):
    sections = []
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT anio, total_tamizados, total_prediabetes, total_diabetes,
                       glucosa_promedio, hba1c_promedio
                FROM indicador_riesgo_anio
                ORDER BY anio DESC
                """
            )
            cols, rows = _rows_pg(cur)
            if rows:
                sections.append({
                    "title": "Indicadores por año (registro operativo)",
                    "columns": cols,
                    "rows": [[_serialize(c) for c in r] for r in rows],
                })
            cur.execute(
                """
                SELECT * FROM indicador_riesgo_region
                ORDER BY 1 LIMIT 50
                """
            )
            if cur.description:
                cols2, rows2 = _rows_pg(cur)
                if rows2:
                    sections.append({
                        "title": "Indicadores por región (registro operativo)",
                        "columns": cols2,
                        "rows": [[_serialize(c) for c in r] for r in rows2],
                    })
    except Exception:
        conn.rollback()

    if ch is not None:
        ch_rows = ch.query(
            f"""
            SELECT
                multiIf(hba1c_level >= 6.5, 'Alto (HbA1c≥6.5)',
                        hba1c_level >= 5.7, 'Prediabetes (5.7-6.4)', 'Normal') AS riesgo_hba1c,
                multiIf(blood_glucose_level >= 126, 'Alto (≥126)',
                        blood_glucose_level >= 100, 'Alterada (100-125)', 'Normal') AS riesgo_glucosa,
                multiIf(bmi >= 30, 'Obesidad', bmi >= 25, 'Sobrepeso', 'Normal') AS riesgo_bmi,
                COUNT(*) AS n
            FROM diabetcare.diabetes_clinical dc WHERE 1=1{_cf(user)}
            GROUP BY riesgo_hba1c, riesgo_glucosa, riesgo_bmi
            ORDER BY n DESC
            LIMIT 50
            """
        ).result_rows
        sections.append({
            "title": "Umbrales metabólicos (registros analíticos)",
            "columns": ["riesgo_hba1c", "riesgo_glucosa", "riesgo_bmi", "n"],
            "rows": ch_rows,
        })
    else:
        sections.append({
            "title": "Umbrales metabólicos (registros analíticos)",
            "columns": ["mensaje"],
            "rows": [("ClickHouse no disponible",)],
        })
    return {"sections": sections, "meta": {"motor": "PostgreSQL + ClickHouse"}}


def r_epi_cohortes(conn, ch, params, user):
    _require_ch(ch)
    cf = _cf(user)
    rows = ch.query(
        f"""
        SELECT
            countIf(blood_glucose_level BETWEEN 100 AND 125 OR (hba1c_level >= 5.7 AND hba1c_level < 6.5)) AS prediabetes,
            countIf(hypertension = 1) AS hipertension,
            countIf(hypertension = 1 AND (blood_glucose_level >= 126 OR hba1c_level >= 6.5)) AS htn_y_diabetes,
            countIf(heart_disease = 1) AS enf_cardiaca,
            countIf(bmi >= 30) AS obesidad,
            COUNT(*) AS total
        FROM diabetcare.diabetes_clinical dc WHERE 1=1{cf}
        """
    ).result_rows[0]
    labels = ["prediabetes", "hipertension", "htn_y_diabetes", "enf_cardiaca", "obesidad", "total"]
    detail = ch.query(
        f"""
        SELECT coalesce(c.nombre, 'Sin clínica') AS clinica,
               countIf(dc.blood_glucose_level BETWEEN 100 AND 125 OR (dc.hba1c_level >= 5.7 AND dc.hba1c_level < 6.5)) AS prediabetes,
               countIf(dc.hypertension = 1) AS hipertension,
               countIf(dc.bmi >= 30) AS obesidad,
               COUNT(*) AS total
        FROM diabetcare.diabetes_clinical dc
        LEFT JOIN diabetcare.dim_clinica c ON dc.id_clinica = c.id_clinica
        WHERE 1=1{cf}
        GROUP BY clinica
        ORDER BY total DESC
        LIMIT 20
        """
    ).result_rows
    return {
        "sections": [
            {"title": "Cohortes globales", "columns": labels, "rows": [list(rows)]},
            {"title": "Cohortes por clínica",
             "columns": ["clinica", "prediabetes", "hipertension", "obesidad", "total"],
             "rows": detail},
        ],
        "meta": {"motor": "ClickHouse"},
    }


def r_epi_catalogos(conn, ch, params, user):
    with conn.cursor() as cur:
        cur.execute("SELECT 'ubicacion' AS catalogo, COUNT(*) FROM cat_ubicacion "
                    "UNION ALL SELECT 'raza', COUNT(*) FROM cat_raza "
                    "UNION ALL SELECT 'rango_edad', COUNT(*) FROM cat_rango_edad "
                    "UNION ALL SELECT 'tipo_diabetes', COUNT(*) FROM cat_tipo_diabetes "
                    "UNION ALL SELECT 'genero', COUNT(*) FROM cat_genero")
        cols_pg, rows_pg = _rows_pg(cur)
    dims = []
    if ch is None:
        dims = [("ClickHouse no disponible", "—")]
    else:
        for tabla in ("dim_ubicacion", "dim_raza", "dim_rango_edad", "dim_tipo_diabetes",
                      "dim_genero", "dim_anio", "dim_clinica", "dim_medico"):
            try:
                n = ch.query(f"SELECT COUNT(*) FROM diabetcare.{tabla}").result_rows[0][0]
                dims.append((tabla, n))
            except Exception:
                dims.append((tabla, "error"))
    return {
        "sections": [
            {"title": "Catálogos del registro operativo", "columns": cols_pg,
             "rows": [[_serialize(c) for c in r] for r in rows_pg]},
            {"title": "Dimensiones de los registros analíticos",
             "columns": ["dimension", "registros"], "rows": dims},
        ],
        "meta": {"motor": "PostgreSQL + ClickHouse"},
    }


def r_admin_carga_pacientes(conn, ch, params, user):
    _require_ch(ch)
    cf = _cf(user)
    clin = ch.query(
        f"""
        SELECT coalesce(c.nombre, 'Sin clínica') AS clinica, COUNT(*) AS pacientes
        FROM diabetcare.diabetes_clinical dc
        LEFT JOIN diabetcare.dim_clinica c ON dc.id_clinica = c.id_clinica
        WHERE 1=1{cf}
        GROUP BY clinica ORDER BY pacientes DESC
        """
    ).result_rows
    med = ch.query(
        f"""
        SELECT coalesce(m.nombre, 'Sin médico') AS medico, COUNT(*) AS pacientes
        FROM diabetcare.diabetes_clinical dc
        LEFT JOIN diabetcare.dim_medico m ON dc.id_medico = m.id_medico
        WHERE 1=1{cf}
        GROUP BY medico ORDER BY pacientes DESC
        LIMIT 30
        """
    ).result_rows
    return {
        "sections": [
            {"title": "Pacientes analíticos por clínica", "columns": ["clinica", "pacientes"], "rows": clin},
            {"title": "Pacientes analíticos por médico (top 30)", "columns": ["medico", "pacientes"], "rows": med},
        ],
        "meta": {"motor": "ClickHouse"},
    }


def r_admin_sync_nombres(conn, ch, params, user):
    with conn.cursor() as cur:
        cur.execute("SELECT id_clinica, nombre FROM clinicas ORDER BY id_clinica")
        clin_pg = {r[0]: r[1] for r in cur.fetchall()}
        cur.execute("SELECT id_medico, nombre FROM medicos ORDER BY id_medico")
        med_pg = {r[0]: r[1] for r in cur.fetchall()}
    clin_ch, med_ch = {}, {}
    if ch is not None:
        try:
            clin_ch = {
                int(r[0]): r[1]
                for r in ch.query(
                    "SELECT id_clinica, nombre FROM diabetcare.dim_clinica"
                ).result_rows
                if r[0] is not None
            }
        except Exception:
            clin_ch = {}
        try:
            med_ch = {
                int(r[0]): r[1]
                for r in ch.query(
                    "SELECT id_medico, nombre FROM diabetcare.dim_medico"
                ).result_rows
                if r[0] is not None
            }
        except Exception:
            med_ch = {}

    mismatches = []
    for i, n in clin_pg.items():
        chn = clin_ch.get(i)
        if chn is None:
            mismatches.append(("clinica", i, n, "(ausente en CH)", "FALTA_CH"))
        elif chn != n:
            mismatches.append(("clinica", i, n, chn, "DIFERENTE"))
    for i, n in clin_ch.items():
        if i not in clin_pg:
            mismatches.append(("clinica", i, "(ausente en PG)", n, "FALTA_PG"))
    for i, n in med_pg.items():
        chn = med_ch.get(i)
        if chn is None:
            mismatches.append(("medico", i, n, "(ausente en CH)", "FALTA_CH"))
        elif chn != n:
            mismatches.append(("medico", i, n, chn, "DIFERENTE"))
    for i, n in med_ch.items():
        if i not in med_pg:
            mismatches.append(("medico", i, "(ausente en PG)", n, "FALTA_PG"))

    return _pack(
        ["tipo", "id", "nombre_pg", "nombre_ch", "estado"],
        mismatches or [("—", "—", "—", "—", "SIN DIFERENCIAS")],
        {"motor": "PostgreSQL + ClickHouse",
         "clinicas_pg": len(clin_pg), "clinicas_ch": len(clin_ch),
         "medicos_pg": len(med_pg), "medicos_ch": len(med_ch)},
    )


def r_infra_inventario(conn, ch, params, user):
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT h.codigo AS hospital, h.nombre AS hospital_nombre,
                   s.codigo AS sucursal, s.nombre AS sucursal_nombre,
                   COUNT(DISTINCT co.id_consultorio) AS consultorios,
                   COUNT(DISTINCT ca.id_cama) AS camas,
                   COUNT(DISTINCT ca.id_cama) FILTER (WHERE ca.estado = 'disponible') AS camas_disponibles,
                   COUNT(DISTINCT ca.id_cama) FILTER (WHERE ca.estado = 'ocupada') AS camas_ocupadas
            FROM hospitales h
            LEFT JOIN sucursales s ON s.id_hospital = h.id_hospital
            LEFT JOIN consultorios co ON co.id_sucursal = s.id_sucursal
            LEFT JOIN camas ca ON ca.id_sucursal = s.id_sucursal
            GROUP BY h.id_hospital, h.codigo, h.nombre, s.id_sucursal, s.codigo, s.nombre
            ORDER BY h.nombre, s.nombre
            """
        )
        return _pack(*_rows_pg(cur), {"motor": "PostgreSQL"})


def r_infra_ocupacion(conn, ch, params, user):
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT s.nombre AS sucursal,
                   COUNT(ca.id_cama) AS total_camas,
                   COUNT(ca.id_cama) FILTER (WHERE ca.estado = 'ocupada') AS ocupadas,
                   COUNT(ca.id_cama) FILTER (WHERE ca.estado = 'disponible') AS disponibles,
                   ROUND(100.0 * COUNT(ca.id_cama) FILTER (WHERE ca.estado = 'ocupada')
                         / NULLIF(COUNT(ca.id_cama), 0), 1) AS pct_ocupacion
            FROM sucursales s
            LEFT JOIN camas ca ON ca.id_sucursal = s.id_sucursal
            GROUP BY s.id_sucursal, s.nombre
            ORDER BY pct_ocupacion DESC NULLS LAST
            """
        )
        cols1, rows1 = _rows_pg(cur)
        cur.execute(
            """
            SELECT c.nombre AS clinica, COUNT(ci.id_cita) AS citas_totales,
                   COUNT(ci.id_cita) FILTER (
                       WHERE ci.fecha_hora::date = CURRENT_DATE
                   ) AS citas_hoy
            FROM clinicas c
            LEFT JOIN citas ci ON ci.id_clinica = c.id_clinica
            GROUP BY c.id_clinica, c.nombre
            ORDER BY citas_totales DESC
            """
        )
        cols2, rows2 = _rows_pg(cur)
    return {
        "sections": [
            {"title": "Ocupación de camas (snapshot)", "columns": cols1,
             "rows": [[_serialize(c) for c in r] for r in rows1]},
            {"title": "Demanda de citas por clínica", "columns": cols2,
             "rows": [[_serialize(c) for c in r] for r in rows2]},
        ],
        "meta": {"motor": "PostgreSQL"},
    }


def _rango_sql(columna):
    import informes_filtros as inf_f

    return inf_f.pg_rango(columna)


def r_seg_login(conn, ch, params, user):
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT username, ip_address, exitoso, motivo, fecha_intento
            FROM intentos_login WHERE 1=1""" + _rango_sql("fecha_intento")[0] + """
            ORDER BY fecha_intento DESC
            LIMIT 50
            """, _rango_sql("fecha_intento")[1]
        )
        cols1, rows1 = _rows_pg(cur)
        cur.execute(
            """
            SELECT u.username, s.ip_address, s.inicio, s.expira_en,
                   'Vigente' AS estado
            FROM sesiones_usuario s
            JOIN usuarios u ON u.id_usuario = s.id_usuario
            WHERE """ + _sesiones.FILTROS["vigente"] + """
            ORDER BY s.inicio DESC
            """
        )
        cols2, rows2 = _rows_pg(cur)
        cur.execute(
            """
            SELECT a.accion, COUNT(*) AS eventos,
                   COUNT(*) FILTER (WHERE a.resultado = 'FALLIDO') AS fallidos
            FROM auditoria_log a
            WHERE a.fecha_evento >= NOW() - INTERVAL '30 days'
            GROUP BY a.accion
            ORDER BY eventos DESC
            LIMIT 30
            """
        )
        cols3, rows3 = _rows_pg(cur)
    return {
        "sections": [
            {"title": "Intentos de login recientes", "columns": cols1,
             "rows": [[_serialize(c) for c in r] for r in rows1]},
            {"title": "Sesiones vigentes (no vencidas ni cerradas)", "columns": cols2,
             "rows": [[_serialize(c) for c in r] for r in rows2]},
            {"title": "Eventos de auditoría (30 días)", "columns": cols3,
             "rows": [[_serialize(c) for c in r] for r in rows3]},
        ],
        "meta": {"motor": "PostgreSQL", "nota": "Detalle completo en /auditoria"},
    }


def r_seg_matriz_acceso(conn, ch, params, user):
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT r.nombre AS rol, m.nombre AS modulo, p.codigo AS permiso
            FROM rol r
            JOIN rol_permiso rp ON rp.id_rol = r.id_rol
            JOIN permisos p ON p.id_permiso = rp.id_permiso
            JOIN modulo m ON m.codigo = p.modulo
            WHERE r.estado = 'ACTIVO' AND p.codigo LIKE '%%_LEER'
            ORDER BY r.nombre, m.orden, p.codigo
            """
        )
        return _pack(*_rows_pg(cur), {"motor": "PostgreSQL",
                                      "nota": "Permisos LEER por rol (menú dinámico)."})


def r_tech_extract_dims(conn, ch, params, user):
    return r_admin_sync_nombres(conn, ch, params, user)


def r_tech_trazabilidad(conn, ch, params, user):
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT a.fecha_evento, u.username, a.accion, a.tabla_afectada,
                   a.id_registro, a.resultado,
                   coalesce(a.detalle::text, '') AS detalle
            FROM auditoria_log a
            LEFT JOIN usuarios u ON u.id_usuario = a.id_usuario
            WHERE (a.tabla_afectada IN ('clinicas', 'medicos', 'dim_clinica', 'dim_medico', 'usuarios')
               OR a.accion ILIKE '%%CLINICA%%' OR a.accion ILIKE '%%MEDICO%%'
               OR a.accion ILIKE '%%SYNC%%')""" + _rango_sql("a.fecha_evento")[0] + """
            ORDER BY a.fecha_evento DESC
            LIMIT 80
            """, _rango_sql("a.fecha_evento")[1]
        )
        return _pack(*_rows_pg(cur), {"motor": "PostgreSQL"})


def r_report_totales(conn, ch, params, user):
    _require_ch(ch)
    gender = (params.get("gender") or "").strip()
    where = "1=1"
    join = ""
    if gender:
        join = "LEFT JOIN diabetcare.dim_genero g ON dc.id_genero = g.id_genero"
        where = f"g.genero = '{gender.replace(chr(39), '')}'"
    where += _cf(user)
    rows = ch.query(
        f"""
        SELECT
            COUNT(*) AS total,
            countIf(dc.hypertension = 1) AS hipertension,
            countIf(dc.heart_disease = 1) AS enf_cardiaca,
            round(avg(dc.age), 1) AS edad_prom,
            round(avg(dc.blood_glucose_level), 1) AS glucosa_prom,
            round(avg(dc.hba1c_level), 2) AS hba1c_prom,
            round(avg(dc.bmi), 1) AS bmi_prom
        FROM diabetcare.diabetes_clinical dc
        {join}
        WHERE {where}
        """
    ).result_rows
    return _pack(
        ["total", "hipertension", "enf_cardiaca", "edad_prom", "glucosa_prom", "hba1c_prom", "bmi_prom"],
        rows,
        {"motor": "ClickHouse", "filtro_genero": gender or "todos"},
    )


def r_report_paciente_cohorte(conn, ch, params, user):
    _require_ch(ch)
    from auth import clinic_filter_clause

    # Fase 3 · roles: el paciente consultado debe estar en el ámbito del
    # usuario (antes un médico podía ver las mediciones de cualquier ID).
    cf = _cf(user, "dc")
    ids_ch = _ids_ch_paciente_medico(conn, user)
    if ids_ch is not None:
        cf += (f" AND dc.id_paciente IN ({','.join(str(int(i)) for i in ids_ch)})"
               if ids_ch else " AND 1 = 0")
    q = (params.get("q") or "").strip()
    if not q.isdigit():
        sample = ch.query(
            f"SELECT dc.id_paciente FROM diabetcare.diabetes_clinical dc WHERE 1=1{cf} "
            f"ORDER BY dc.id_paciente LIMIT 1"
        ).result_rows
        pid = int(sample[0][0]) if sample else 0
    else:
        pid = int(q)
    pac = ch.query(
        f"""
        SELECT dc.id_paciente, dc.age, coalesce(g.genero, '') AS gender,
               toString(dc.diabetes) AS diabetes,
               dc.blood_glucose_level, dc.hba1c_level, dc.bmi,
               coalesce(c.nombre, '') AS clinica
        FROM diabetcare.diabetes_clinical dc
        LEFT JOIN diabetcare.dim_genero g ON dc.id_genero = g.id_genero
        LEFT JOIN diabetcare.dim_clinica c ON dc.id_clinica = c.id_clinica
        WHERE dc.id_paciente = {pid}{cf}
        LIMIT 1
        """
    ).result_rows
    if not pac:
        return _pack(["mensaje"], [("Paciente no encontrado en tu ámbito",)],
                     {"motor": "ClickHouse"})
    age, gender, diabetes = pac[0][1], pac[0][2], pac[0][3]
    cohort = ch.query(
        f"""
        SELECT
            COUNT(*) AS n_cohorte,
            round(avg(dc.blood_glucose_level), 1) AS glucosa_prom,
            round(avg(dc.hba1c_level), 2) AS hba1c_prom,
            round(avg(dc.bmi), 1) AS bmi_prom,
            round(avg(dc.age), 1) AS edad_prom
        FROM diabetcare.diabetes_clinical dc
        LEFT JOIN diabetcare.dim_genero g ON dc.id_genero = g.id_genero
        WHERE g.genero = '{str(gender).replace(chr(39), "")}'
          AND toString(dc.diabetes) = '{str(diabetes).replace(chr(39), "")}'
          AND dc.age BETWEEN {int(age) - 5} AND {int(age) + 5}
        """
    ).result_rows
    return {
        "sections": [
            {"title": f"Paciente {pid}",
             "columns": ["id_paciente", "age", "gender", "diabetes", "glucosa", "hba1c", "bmi", "clinica"],
             "rows": pac},
            {"title": "Cohorte (mismo género, diabetes, edad ±5)",
             "columns": ["n_cohorte", "glucosa_prom", "hba1c_prom", "bmi_prom", "edad_prom"],
             "rows": cohort},
        ],
        "meta": {"motor": "ClickHouse", "id_paciente": pid},
    }


# ---------------------------------------------------------------------------
# Catálogo (34 objetivos del documento)
# ---------------------------------------------------------------------------

CATALOGO: list[dict[str, Any]] = [
    {
        "id": "dir_estado_operativo",
        "departamento": "Dirección General",
        "titulo": "Estado operativo de clínicas, médicos y usuarios por rol",
        "tipo": "simple",
        "motor": "PostgreSQL",
        "roles": ["admin", "analista"],
        "runner": r_dir_estado_operativo,
    },
    {
        "id": "dir_panel_ejecutivo",
        "departamento": "Dirección General",
        "titulo": "Panel ejecutivo: volumen, indicadores y ranking de carga",
        "tipo": "compuesto",
        "motor": "ClickHouse",
        "roles": ["admin", "analista"],
        "runner": r_dir_panel_ejecutivo,
    },
    {
        "id": "dir_desempeno_clinicas",
        "departamento": "Dirección General",
        "titulo": "Desempeño entre clínicas (citas + KPIs clínicos)",
        "tipo": "ambos",
        "motor": "PostgreSQL + ClickHouse",
        "roles": ["admin", "analista"],
        "runner": r_dir_desempeno_clinicas,
    },
    {
        "id": "consult_agenda",
        "departamento": "Consulta Externa / Endocrinología",
        "titulo": "Agenda del día y de la semana por médico",
        "tipo": "simple",
        "motor": "PostgreSQL",
        "roles": ["admin", "medico", "admin_clinica"],
        "runner": r_consult_agenda,
        "params": [{"name": "dias", "label": "Días hacia adelante", "default": "7"}],
    },
    {
        "id": "consult_estados_cita",
        "departamento": "Consulta Externa / Endocrinología",
        "titulo": "Citas por estado (programada, atendida, cancelada…)",
        "tipo": "simple",
        "motor": "PostgreSQL",
        "roles": ["admin", "medico", "admin_clinica"],
        "runner": r_consult_estados_cita,
        "enlace": "/citas",
    },
    {
        "id": "consult_cumplimiento",
        "departamento": "Consulta Externa / Endocrinología",
        "titulo": "Cumplimiento de agenda: atendidas vs programadas",
        "tipo": "ambos",
        "motor": "PostgreSQL",
        "roles": ["admin", "medico", "analista", "admin_clinica"],
        "runner": r_consult_cumplimiento,
    },
    {
        "id": "consult_derivaciones",
        "departamento": "Consulta Externa / Endocrinología",
        "titulo": "Derivaciones pendientes y tiempo de respuesta",
        "tipo": "simple",
        "motor": "PostgreSQL",
        "roles": ["admin", "medico"],
        "runner": r_consult_derivaciones,
        "enlace": "/derivaciones",
    },
    {
        "id": "consult_perfil_metabolico",
        "departamento": "Consulta Externa / Endocrinología",
        "titulo": "Perfil metabólico por clínica vs población de referencia",
        "tipo": "compuesto",
        "motor": "ClickHouse",
        "roles": ["admin", "medico", "analista"],
        "runner": r_consult_perfil_metabolico,
    },
    {
        "id": "adm_buscar_paciente",
        "departamento": "Admisiones / Registro de Pacientes",
        "titulo": "Localizar paciente por código, nombre o documento",
        "tipo": "simple",
        "motor": "PostgreSQL",
        "roles": ["admin", "medico", "admin_clinica"],
        "runner": r_adm_buscar_paciente,
        "params": [{"name": "q", "label": "Buscar", "default": ""}],
        "enlace": "/pacientes",
    },
    {
        "id": "adm_padron_operativo",
        "departamento": "Admisiones / Registro de Pacientes",
        "titulo": "Padrón operativo por clínica y médico de referencia",
        "tipo": "simple",
        "motor": "PostgreSQL",
        "roles": ["admin", "medico", "admin_clinica"],
        "runner": r_adm_padron_operativo,
    },
    {
        "id": "adm_padron_analitico",
        "departamento": "Admisiones / Registro de Pacientes",
        "titulo": "Padrón analítico masivo (tamizajes y variables clínicas)",
        "tipo": "compuesto",
        "motor": "ClickHouse",
        "roles": ["admin", "analista"],
        "runner": r_adm_padron_analitico,
    },
    {
        "id": "adm_cruce_identidad",
        "departamento": "Admisiones / Registro de Pacientes",
        "titulo": "Cruce identidad operativa ↔ historial clínico analítico",
        "tipo": "ambos",
        "motor": "PostgreSQL + ClickHouse",
        "roles": ["admin", "medico", "analista"],
        "runner": r_adm_cruce_identidad,
        "params": [{"name": "q", "label": "Código / nombre / documento", "default": ""}],
    },
    {
        "id": "gest_listar_registros",
        "departamento": "Gestión Clínica / Inteligencia de Datos",
        "titulo": "Listar y filtrar registros clínicos individuales",
        "tipo": "compuesto",
        "motor": "ClickHouse",
        "roles": ["admin", "analista", "medico"],
        "enlace": "/registros",
        "runner": None,
    },
    {
        "id": "gest_filtros_cruzados",
        "departamento": "Gestión Clínica / Inteligencia de Datos",
        "titulo": "Filtros cruzados (género, diabetes, edad, hipertensión)",
        "tipo": "compuesto",
        "motor": "ClickHouse",
        "roles": ["admin", "analista"],
        "runner": r_gest_filtros_cruzados,
        "params": [
            {"name": "gender", "label": "Género (opcional)", "default": ""},
            {"name": "diabetes", "label": "Tipo diabetes (opcional)", "default": ""},
        ],
    },
    {
        "id": "gest_graficas_distribucion",
        "departamento": "Gestión Clínica / Inteligencia de Datos",
        "titulo": "Distribución por edad, ubicación y tipo de diabetes",
        "tipo": "compuesto",
        "motor": "ClickHouse",
        "roles": ["admin", "analista"],
        "runner": r_gest_distribucion,
    },
    {
        "id": "gest_carga_dataset",
        "departamento": "Gestión Clínica / Inteligencia de Datos",
        "titulo": "Alta, eliminación masiva y recarga del dataset clínico",
        "tipo": "compuesto",
        "motor": "ClickHouse / ETL",
        "roles": ["admin"],
        "enlace": "/registros",
        "runner": None,
    },
    {
        "id": "epi_distribucion",
        "departamento": "Epidemiología / Calidad Clínica",
        "titulo": "Distribución por tipo de diabetes, edad, género y región",
        "tipo": "compuesto",
        "motor": "ClickHouse",
        "roles": ["admin", "analista"],
        "runner": r_epi_distribucion,
    },
    {
        "id": "epi_riesgo_metabolico",
        "departamento": "Epidemiología / Calidad Clínica",
        "titulo": "Indicadores de riesgo metabólico por año y umbrales",
        "tipo": "compuesto",
        "motor": "PostgreSQL + ClickHouse",
        "roles": ["admin", "analista"],
        "runner": r_epi_riesgo,
    },
    {
        "id": "epi_cohortes_riesgo",
        "departamento": "Epidemiología / Calidad Clínica",
        "titulo": "Cohortes de riesgo (prediabetes, HTA, obesidad)",
        "tipo": "compuesto",
        "motor": "ClickHouse",
        "roles": ["admin", "analista"],
        "runner": r_epi_cohortes,
    },
    {
        "id": "epi_catalogos",
        "departamento": "Epidemiología / Calidad Clínica",
        "titulo": "Consistencia de catálogos y dimensiones demográficas",
        "tipo": "ambos",
        "motor": "PostgreSQL + ClickHouse",
        "roles": ["admin", "analista"],
        "runner": r_epi_catalogos,
    },
    {
        "id": "admin_crud_clinicas_medicos",
        "departamento": "Administración de Clínicas y Médicos",
        "titulo": "Administrar clínicas y médicos (CRUD operativo)",
        "tipo": "simple",
        "motor": "PostgreSQL",
        "roles": ["admin"],
        "enlace": "/clinicas",
        "runner": None,
    },
    {
        "id": "admin_carga_pacientes",
        "departamento": "Administración de Clínicas y Médicos",
        "titulo": "Carga de pacientes analíticos por clínica y médico",
        "tipo": "compuesto",
        "motor": "ClickHouse",
        "roles": ["admin", "analista"],
        "runner": r_admin_carga_pacientes,
    },
    {
        "id": "admin_sync_nombres",
        "departamento": "Administración de Clínicas y Médicos",
        "titulo": "Coherencia de nombres clínica/médico (PG ↔ CH)",
        "tipo": "ambos",
        "motor": "PostgreSQL + ClickHouse",
        "roles": ["admin"],
        "runner": r_admin_sync_nombres,
    },
    {
        "id": "infra_inventario",
        "departamento": "Infraestructura Hospitalaria",
        "titulo": "Inventario de hospitales, sucursales, consultorios y camas",
        "tipo": "simple",
        "motor": "PostgreSQL",
        "roles": ["admin"],
        "runner": r_infra_inventario,
        "enlace": "/infraestructura",
    },
    {
        "id": "infra_alta",
        "departamento": "Infraestructura Hospitalaria",
        "titulo": "Registrar sedes, consultorios y camas",
        "tipo": "simple",
        "motor": "PostgreSQL",
        "roles": ["admin"],
        "enlace": "/infraestructura",
        "runner": None,
    },
    {
        "id": "infra_ocupacion",
        "departamento": "Infraestructura Hospitalaria",
        "titulo": "Ocupación de camas y demanda de citas por sucursal",
        "tipo": "ambos",
        "motor": "PostgreSQL",
        "roles": ["admin", "analista"],
        "runner": r_infra_ocupacion,
    },
    {
        "id": "seg_login_sesiones",
        "departamento": "Tecnología / Seguridad de la Información",
        "titulo": "Intentos de login, sesiones activas y eventos de auth",
        "tipo": "simple",
        "motor": "PostgreSQL",
        "roles": ["admin"],
        "runner": r_seg_login,
        "enlace": "/auditoria",
    },
    {
        "id": "seg_matriz_acceso",
        "departamento": "Tecnología / Seguridad de la Información",
        "titulo": "Matriz de acceso por rol y módulo",
        "tipo": "ambos",
        "motor": "PostgreSQL",
        "roles": ["admin"],
        "runner": r_seg_matriz_acceso,
        "enlace": "/roles",
    },
    {
        "id": "tech_extract_dims",
        "departamento": "Tecnología / Datos e Integración",
        "titulo": "Extract de maestros operativos → dimensiones analíticas",
        "tipo": "ambos",
        "motor": "PostgreSQL + ClickHouse",
        "roles": ["admin"],
        "runner": r_tech_extract_dims,
    },
    {
        "id": "tech_pipeline",
        "departamento": "Tecnología / Datos e Integración",
        "titulo": "Pipeline clínico completo (ETL/ELT)",
        "tipo": "compuesto",
        "motor": "ETL / Airflow",
        "roles": ["admin"],
        "enlace": "/registros",
        "runner": None,
        "nota": "Orquestado fuera de la app (Airflow / scripts de carga).",
    },
    {
        "id": "tech_airflow",
        "departamento": "Tecnología / Datos e Integración",
        "titulo": "Recargas, reintentos y validaciones de calidad (Airflow)",
        "tipo": "compuesto",
        "motor": "Airflow",
        "roles": ["admin"],
        "enlace": None,
        "runner": None,
        "nota": "Se gestiona en el DAG de Airflow del proyecto.",
    },
    {
        "id": "tech_trazabilidad",
        "departamento": "Tecnología / Datos e Integración",
        "titulo": "Trazabilidad CRUD operativo → Dashboard / Análisis",
        "tipo": "ambos",
        "motor": "PostgreSQL",
        "roles": ["admin"],
        "runner": r_tech_trazabilidad,
    },
    {
        "id": "report_totales_filtrados",
        "departamento": "Análisis y Reporting",
        "titulo": "Totales de registros clínicos bajo filtros",
        "tipo": "compuesto",
        "motor": "ClickHouse",
        "roles": ["admin", "analista"],
        "runner": r_report_totales,
        "params": [{"name": "gender", "label": "Género (opcional)", "default": ""}],
    },
    {
        "id": "report_paciente_cohorte",
        "departamento": "Análisis y Reporting",
        "titulo": "Paciente concreto vs distribución de su cohorte",
        "tipo": "compuesto",
        "motor": "ClickHouse",
        "roles": ["admin", "analista", "medico"],
        "runner": r_report_paciente_cohorte,
        "params": [{"name": "q", "label": "ID paciente (analítico)", "default": ""}],
        "enlace": "/analisis",
    },
    {
        "id": "report_actualizar_dims",
        "departamento": "Análisis y Reporting",
        "titulo": "Actualizar dimensiones analíticas desde la interfaz",
        "tipo": "compuesto",
        "motor": "ClickHouse",
        "roles": ["admin", "analista"],
        "enlace": "/dimensiones",
        "runner": None,
    },
]


def get_informe(informe_id: str) -> dict | None:
    for inf in CATALOGO:
        if inf["id"] == informe_id:
            return inf
    return None


def listar_por_departamento(user) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for inf in CATALOGO:
        roles = set(inf.get("roles") or [])
        if not (user.roles & roles) and not user.is_admin:
            continue
        out.setdefault(inf["departamento"], []).append(inf)
    return out


# ---------------------------------------------------------------------------
# Presentación: encabezados legibles, gráficos con sentido y PDF
# ---------------------------------------------------------------------------

_COL_LABELS = {
    "hypertension": "Hipertensión",
    "heart_disease": "Enf. cardíaca",
    "diabetes": "Diabetes",
    "id_clinica": "Clínica (ID)",
    "id_medico": "Médico (ID)",
    "id_paciente": "ID paciente",
    "id_registro_tamizaje": "Registro analítico",
    "documento_identidad": "Documento",
    "codigo_paciente": "Código",
    "n": "Pacientes",
    "n_cohorte": "Pacientes en cohorte",
    "total": "Total",
    "pacientes": "Pacientes",
    "pacientes_op": "Pacientes operativos",
    "medicos": "Médicos",
    "usuarios": "Usuarios",
    "citas": "Citas",
    "metrica": "Métrica",
    "valor": "Valor",
    "clinica": "Clínica",
    "medico": "Médico",
    "rol": "Rol",
    "estado": "Estado",
    "codigo": "Código",
    "pct_atencion": "% atención",
    "no_asistio": "No asistió",
    "glucosa_mediana": "Glucosa mediana (mg/dL)",
    "hba1c_mediana": "HbA1c mediana (%)",
    "poblacion": "Población",
    "descripcion": "Descripción",
    "clinica_nombre": "Clínica",
    "medico_nombre": "Médico",
    "porcentaje": "%",
    "pct": "%",
    "cod_estado": "Código estado",
    "fecha_hora": "Fecha y hora",
    "codigo_paciente": "Código paciente",
    "id_paciente": "ID paciente",
    "age": "Edad",
    "gender": "Género",
    "bmi": "IMC",
    "hba1c": "HbA1c",
    "glucosa": "Glucosa",
    "glucosa_prom": "Glucosa prom. (mg/dL)",
    "hba1c_prom": "HbA1c prom. (%)",
    "bmi_prom": "IMC prom.",
    "edad_prom": "Edad prom.",
    "tipo_diabetes": "Tipo de diabetes",
    "ubicacion": "Ubicación",
    "rango": "Rango de edad",
    "riesgo_hba1c": "Riesgo HbA1c",
    "riesgo_glucosa": "Riesgo glucosa",
    "riesgo_bmi": "Riesgo IMC",
    "dimension": "Dimensión",
    "registros": "Registros",
    "pct_atencion_vencidas": "% atención (vencidas)",
    "vencidas": "Vencidas",
    "pendientes": "Pendientes",
    "confirmadas": "Confirmadas",
    "otros": "Otros",
    "situacion": "Situación",
    "espacio": "Espacio",
    "origen": "Origen",
    "vencidas_sin_cerrar": "Vencidas sin cerrar",
}


def humanizar_columna(col) -> str:
    key = str(col).strip()
    if key in _COL_LABELS:
        return _COL_LABELS[key]
    txt = key.replace("_", " ")
    if txt.endswith(" prom"):
        txt += "."
    return txt[:1].upper() + txt[1:]


# Columnas que nunca deben graficarse como magnitud ni usarse como categoría.
_NO_VALOR = ("id_", "codigo", "cod_", "anio", "year")
# Columnas que son conteos (sumables → admiten gráfico de dona).
_CONTEOS = {"n", "n_cohorte", "total", "pacientes", "pacientes_op", "medicos",
            "usuarios", "citas", "atendidas", "programadas", "canceladas",
            "registros", "camas", "intentos", "sesiones", "eventos"}


def _es_numero(v) -> bool:
    if isinstance(v, bool) or v is None or v == "":
        return False
    if isinstance(v, (int, float)):
        return True
    try:
        float(str(v))
        return True
    except (TypeError, ValueError):
        return False


def _es_kpi(sec: dict) -> bool:
    cols = [str(c).lower() for c in (sec.get("columns") or [])]
    return cols == ["metrica", "valor"]


def _chart_for_section(sec: dict, idx: int) -> dict | None:
    """Solo grafica tablas agregadas categoría → número con varias filas.

    Antes se graficaba cualquier tabla con una columna numérica: listados de
    pacientes (edad por paciente), filas únicas (torta de una sola porción),
    tablas de KPIs que mezclan conteos y porcentajes, o columnas id_*.
    """
    if sec.get("chart") is False or _es_kpi(sec):
        return None
    cols = [str(c) for c in (sec.get("columns") or [])]
    rows = sec.get("rows") or []
    if len(cols) < 2 or len(rows) < 2 or len(cols) > 6:
        return None
    c0 = cols[0].lower()
    etiqueta_idx = 0
    # Fase 3: si la primera columna es un código (p. ej. PROG) y la segunda una
    # etiqueta legible (Programada), se grafica con la etiqueta en vez de
    # descartar el gráfico.
    if c0.startswith(("codigo", "cod_")) and len(cols) > 2 and not all(
            _es_numero(r[1]) for r in rows[:10] if len(r) > 1):
        etiqueta_idx = 1
    elif c0.startswith(_NO_VALOR) or c0.startswith("fecha"):
        return None
    if all(_es_numero(r[etiqueta_idx]) for r in rows[:10] if r):
        return None
    num_idx = None
    for j in range(etiqueta_idx + 1, len(cols)):
        if cols[j].lower().startswith(_NO_VALOR):
            continue
        muestra = [r[j] for r in rows[:10] if len(r) > j]
        if muestra and all(_es_numero(v) for v in muestra):
            num_idx = j
            break
    if num_idx is None:
        return None
    lim = rows[:15]
    labels = [str(r[etiqueta_idx]) for r in lim]
    values = [float(r[num_idx]) if _es_numero(r[num_idx]) else 0.0 for r in lim]
    es_conteo = cols[num_idx].lower() in _CONTEOS
    chart_type = "doughnut" if es_conteo and len(labels) <= 6 else "bar"
    return {
        "id": f"chart-{idx}",
        "title": sec.get("title") or f"Gráfico {idx + 1}",
        "type": chart_type,
        "horizontal": chart_type == "bar" and (len(labels) > 6 or max(len(l) for l in labels) > 14),
        "labels": labels,
        "values": values,
        "value_label": humanizar_columna(cols[num_idx]),
        "truncado": len(rows) > len(lim),
    }


def _infer_charts(sections: list[dict]) -> list[dict]:
    charts = []
    for idx, sec in enumerate(sections):
        ch = _chart_for_section(sec, idx)
        # False (no None) para que el PDF no vuelva a generar un gráfico que
        # la sección desactivó o que no procede.
        sec["chart"] = ch or False
        if ch:
            charts.append(ch)
    return charts


def _columnas_numericas(cols, rows) -> list[bool]:
    out = []
    for j in range(len(cols)):
        vals = [r[j] for r in rows if len(r) > j and r[j] not in (None, "")]
        out.append(bool(vals) and all(_es_numero(v) for v in vals)
                   and not str(cols[j]).lower().startswith(_NO_VALOR))
    return out


def enrich_result_with_charts(result: dict) -> dict:
    sections = result.get("sections") or []
    for sec in sections:
        cols = sec.get("columns") or []
        ids = [j for j, c in enumerate(cols) if str(c).lower().startswith(_NO_VALOR)]
        if ids:  # 4512, no "4.512": los identificadores no llevan separador de miles
            sec["rows"] = [
                [str(v) if j in ids and v is not None else v for j, v in enumerate(r)]
                for r in (sec.get("rows") or [])
            ]
        sec["labels"] = [humanizar_columna(c) for c in cols]
        sec["numeric"] = _columnas_numericas(cols, sec.get("rows") or [])
        sec["kpi"] = _es_kpi(sec)
    result["charts"] = _infer_charts(sections)
    return result


def fmt_celda(v) -> str:
    """Formato es-EC: miles con punto, decimales con coma."""
    if v is None or v == "":
        return "—"
    if isinstance(v, bool):
        return "Sí" if v else "No"
    if isinstance(v, int):
        return f"{v:,}".replace(",", ".")
    if isinstance(v, float):
        if v == int(v):
            return f"{int(v):,}".replace(",", ".")
        txt = f"{v:,.2f}".rstrip("0")
        return txt.replace(",", "X").replace(".", ",").replace("X", ".")
    return str(v)


PDF_MAX_FILAS = 300


def build_informe_pdf(informe: dict, resultado: dict, contexto: dict | None = None) -> bytes:
    """PDF de presentación (Fase 3).

    - Franja de marca en la primera página; encabezado discreto en las demás.
    - Ficha con ámbito de datos (todas / institución / consultorio), filtros
      aplicados y fecha de generación.
    - Secciones de KPIs como tarjetas; rankings y distribuciones con gráfico
      de barras (solo si aporta: 2–12 categorías) además de la tabla completa.
    - Tablas con encabezado repetido, números alineados y "Página X de Y".
    - Pie: uso interno (contiene información clínica) y, en ensayo, la marca
      ENTORNO DE ENSAYO.
    `contexto` (opcional): {"ambito": str, "filtros": {etiqueta: valor},
    "entorno": "ensayo" | None}.
    """
    from io import BytesIO
    from xml.sax.saxutils import escape

    from reportlab.graphics.charts.barcharts import HorizontalBarChart
    from reportlab.graphics.shapes import Drawing
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_RIGHT
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.pdfgen import canvas as rl_canvas
    from reportlab.platypus import (
        KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
    )

    contexto = contexto or {}
    secciones = resultado.get("sections") or []
    max_cols = max((len(s.get("columns") or []) for s in secciones), default=0)
    pagesize = landscape(A4) if max_cols > 6 else A4
    margen = 1.5 * cm
    ancho_util = pagesize[0] - 2 * margen

    # Paleta DiabetCare (verde de marca, neutros pizarra)
    verde = colors.HexColor("#047857")
    verde_claro = colors.HexColor("#ecfdf5")
    verde_borde = colors.HexColor("#a7f3d0")
    tinta = colors.HexColor("#0f172a")
    gris = colors.HexColor("#475569")
    gris_claro = colors.HexColor("#64748b")
    linea = colors.HexColor("#e2e8f0")

    styles = getSampleStyleSheet()
    st_titulo = ParagraphStyle("t", parent=styles["Title"], fontSize=17, leading=21,
                               textColor=tinta, alignment=0, spaceAfter=2)
    st_meta = ParagraphStyle("m", parent=styles["Normal"], fontSize=9, leading=12, textColor=gris)
    st_ficha = ParagraphStyle("f", parent=styles["Normal"], fontSize=8.2, leading=11, textColor=tinta)
    st_h2 = ParagraphStyle("h2", parent=styles["Heading2"], fontSize=11.5, leading=14,
                           textColor=verde, spaceBefore=12, spaceAfter=6, keepWithNext=1)
    st_cell = ParagraphStyle("c", parent=styles["Normal"], fontSize=7.8, leading=9.8, textColor=tinta)
    st_num = ParagraphStyle("cn", parent=st_cell, alignment=TA_RIGHT)
    st_head = ParagraphStyle("ch", parent=st_cell, fontName="Helvetica-Bold", textColor=colors.white)
    st_head_num = ParagraphStyle("chn", parent=st_head, alignment=TA_RIGHT)
    st_nota = ParagraphStyle("n", parent=styles["Italic"], fontSize=8, leading=10.5, textColor=gris_claro)
    st_kpi_val = ParagraphStyle("kv", parent=styles["Normal"], fontName="Helvetica-Bold",
                                fontSize=16, leading=19, textColor=verde, alignment=TA_CENTER)
    st_kpi_lab = ParagraphStyle("kl", parent=styles["Normal"], fontSize=7.8, leading=10,
                                textColor=gris, alignment=TA_CENTER)

    generado = datetime.now().strftime("%d/%m/%Y %H:%M")
    import informes_presentacion

    presentacion = informes_presentacion.presentar(informe) if informe.get("id") else {}
    titulo_visible = presentacion.get("nombre") or informe.get("titulo", "Informe")
    ensayo = contexto.get("entorno") == "ensayo"
    pie_izq = "DiabetCare S.A. · Uso interno: contiene información clínica"
    if ensayo:
        pie_izq += " · ENTORNO DE ENSAYO (datos no productivos)"

    class _CanvasNumerado(rl_canvas.Canvas):
        """Dos pasadas para poder escribir 'Página X de Y'."""

        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._paginas = []

        def showPage(self):
            self._paginas.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total = len(self._paginas)
            for estado in self._paginas:
                self.__dict__.update(estado)
                self.setFont("Helvetica", 7.5)
                self.setFillColor(gris_claro)
                self.drawString(margen, 0.8 * cm, pie_izq)
                self.drawRightString(pagesize[0] - margen, 0.8 * cm,
                                     f"Página {self._pageNumber} de {total}")
                super().showPage()
            super().save()

    def _primera(canvas, doc):
        canvas.saveState()
        alto = 1.5 * cm
        canvas.setFillColor(verde)
        canvas.rect(0, pagesize[1] - alto, pagesize[0], alto, stroke=0, fill=1)
        canvas.setFillColor(colors.white)
        canvas.setFont("Helvetica-Bold", 13)
        canvas.drawString(margen, pagesize[1] - 0.95 * cm, "DiabetCare S.A.")
        canvas.setFont("Helvetica", 8.5)
        canvas.drawRightString(pagesize[0] - margen, pagesize[1] - 0.95 * cm,
                               "Informe de gestión clínica")
        canvas.restoreState()

    def _siguientes(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(gris_claro)
        canvas.drawString(margen, pagesize[1] - 1.0 * cm,
                          f"DiabetCare S.A. — {titulo_visible}"[:110])
        canvas.drawRightString(pagesize[0] - margen, pagesize[1] - 1.0 * cm, f"Generado: {generado}")
        canvas.setStrokeColor(linea)
        canvas.line(margen, pagesize[1] - 1.15 * cm, pagesize[0] - margen, pagesize[1] - 1.15 * cm)
        canvas.restoreState()

    story = [Spacer(1, 0.5 * cm), Paragraph(escape(titulo_visible), st_titulo)]
    meta = resultado.get("meta") or {}
    # Fase 3: sin tipo técnico ni motor; el mismo resumen que en pantalla.
    if presentacion.get("resumen"):
        story.append(Paragraph(escape(presentacion["resumen"]), st_meta))
    story.append(Spacer(1, 0.25 * cm))

    # Ficha: ámbito, periodo, filtros, fecha
    ficha = [("Ámbito de los datos", contexto.get("ambito") or "Según los permisos del usuario"),
             ("Generado", generado)]
    if meta.get("periodo"):
        ficha.append(("Periodo", str(meta["periodo"])))
    filtros = {k: v for k, v in (contexto.get("filtros") or {}).items() if str(v).strip()}
    if meta.get("filtro"):
        filtros.setdefault("Filtro", meta["filtro"])
    ficha.append(("Filtros aplicados",
                  "; ".join(f"{k}: {v}" for k, v in filtros.items()) if filtros else "Ninguno"))
    if not meta.get("periodo") and presentacion.get("periodo"):
        ficha.append(("Periodo", presentacion["periodo"]))
    if presentacion.get("lectura"):
        ficha.append(("Cómo leerlo", presentacion["lectura"]))
    filas_ficha = [[Paragraph(f"<b>{escape(k)}</b>", st_ficha), Paragraph(escape(str(v)), st_ficha)]
                   for k, v in ficha]
    t_ficha = Table(filas_ficha, colWidths=[4.2 * cm, ancho_util - 4.2 * cm])
    t_ficha.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOX", (0, 0), (-1, -1), 0.5, linea),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
    ]))
    story += [t_ficha, Spacer(1, 0.2 * cm)]
    for nota in (resultado.get("nota"), meta.get("nota")):
        if nota:
            story.append(Paragraph(escape(str(nota)), st_nota))

    def _tabla(cols, labels, filas):
        numericas = _columnas_numericas(cols, filas)
        data = [[Paragraph(escape(str(l)), st_head_num if numericas[j] else st_head)
                 for j, l in enumerate(labels)]]
        for r in filas:
            data.append([Paragraph(escape(fmt_celda(r[j] if j < len(r) else "")),
                                   st_num if numericas[j] else st_cell)
                         for j in range(len(cols))])
        if not filas:
            data.append([Paragraph("Sin datos para los filtros y el ámbito actuales.", st_nota)]
                        + [""] * (len(cols) - 1))

        def _peso(j):
            textos = [fmt_celda(r[j]) for r in filas[:50] if j < len(r)]
            prom = sum(len(x) for x in textos) / len(textos) if textos else 0
            palabra = max((len(w) for x in textos for w in x.split()), default=4) * 1.1
            palabra_enc = max((len(w) for w in str(labels[j]).split()), default=4) * 1.3
            return max(palabra, palabra_enc, min(prom, 40.0), 4.0)

        pesos = [_peso(j) for j in range(len(cols))]
        tot = sum(pesos)
        tbl = Table(data, colWidths=[ancho_util * p / tot for p in pesos], repeatRows=1)
        estilo = [
            ("BACKGROUND", (0, 0), (-1, 0), verde),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LINEBELOW", (0, 1), (-1, -1), 0.25, linea),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
            ("TOPPADDING", (0, 0), (-1, -1), 3.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ]
        if not filas:
            estilo.append(("SPAN", (0, 1), (-1, 1)))
        tbl.setStyle(TableStyle(estilo))
        return tbl

    def _kpis(rows):
        celdas = []
        for r in rows:
            etiqueta, valor = (r[0], r[1]) if len(r) > 1 else (r[0], "")
            etiqueta = str(etiqueta)
            texto_valor = fmt_celda(valor)
            if etiqueta.startswith("%") and _es_numero(valor):
                # "% hipertensión" + 48,6  ->  "48,6 %" / "Hipertensión"
                texto_valor += " %"
                etiqueta = etiqueta.lstrip("% ").capitalize()
            celdas.append([Paragraph(escape(texto_valor), st_kpi_val),
                           Paragraph(escape(etiqueta), st_kpi_lab)])
        por_fila = 3 if len(celdas) != 4 else 2
        filas, fila = [], []
        for c in celdas:
            fila.append(c)
            if len(fila) == por_fila:
                filas.append(fila)
                fila = []
        if fila:
            filas.append(fila + [""] * (por_fila - len(fila)))
        ancho = ancho_util / por_fila
        t = Table(filas, colWidths=[ancho] * por_fila)
        estilo = [("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                  ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]
        for i, f in enumerate(filas):
            for j, c in enumerate(f):
                if c != "":
                    estilo += [("BACKGROUND", (j, i), (j, i), verde_claro),
                               ("BOX", (j, i), (j, i), 0.6, verde_borde)]
        t.setStyle(TableStyle(estilo))
        return t

    def _grafico(chart):
        etiquetas = [str(x) for x in chart.get("labels") or []]
        valores = [float(v or 0) for v in (chart.get("datasets") or [{}])[0].get("data", [])] \
            if chart.get("datasets") else [float(v or 0) for v in chart.get("values") or []]
        if not (2 <= len(etiquetas) <= 12) or len(valores) != len(etiquetas) or max(valores) <= 0:
            return None
        alto_barra = 16
        alto = alto_barra * len(etiquetas) + 22
        d = Drawing(ancho_util, alto)
        hb = HorizontalBarChart()
        hb.x, hb.y = 150, 15
        hb.width, hb.height = ancho_util - 215, alto - 18
        hb.data = [list(reversed(valores))]
        hb.categoryAxis.categoryNames = [e if len(e) <= 34 else e[:33].rstrip() + "…"
                                         for e in reversed(etiquetas)]
        hb.categoryAxis.labels.fontSize = 7.5
        hb.categoryAxis.labels.fillColor = tinta
        hb.categoryAxis.strokeColor = linea
        hb.valueAxis.valueMin = 0
        # margen para que la cifra al final de la barra más larga no se monte
        hb.valueAxis.valueMax = max(valores) * 1.18
        hb.valueAxis.labels.fontSize = 7
        hb.valueAxis.labels.fillColor = gris_claro
        hb.valueAxis.strokeColor = linea
        hb.valueAxis.labelTextFormat = lambda v: fmt_celda(int(v)) if float(v).is_integer() else fmt_celda(v)
        hb.bars[0].fillColor = colors.HexColor("#10b981")
        hb.bars[0].strokeColor = None
        hb.barLabelFormat = lambda v: fmt_celda(int(v)) if float(v).is_integer() else fmt_celda(round(v, 1))
        hb.barLabels.fontSize = 7
        hb.barLabels.fillColor = tinta
        hb.barLabels.nudge = 14
        d.add(hb)
        return d

    for idx, sec in enumerate(secciones):
        cols = sec.get("columns") or []
        labels = sec.get("labels") or [humanizar_columna(c) for c in cols]
        rows = sec.get("rows") or []
        titulo = Paragraph(escape(str(sec.get("title", "Sección"))), st_h2)
        if not cols:
            story.append(KeepTogether([titulo, Paragraph(
                "Sin datos para los filtros y el ámbito actuales.", st_nota)]))
            continue
        if _es_kpi(sec) and rows and len(rows) <= 12:
            story.append(KeepTogether([titulo, _kpis(rows)]))
            continue
        filas = rows[:PDF_MAX_FILAS]
        bloque = [titulo]
        chart = sec["chart"] if "chart" in sec else _chart_for_section(sec, idx)
        dibujo = _grafico(chart) if isinstance(chart, dict) else None
        if dibujo is not None:
            bloque += [dibujo, Spacer(1, 0.15 * cm)]
        tbl = _tabla(cols, labels, filas)
        if len(filas) <= 25:
            story.append(KeepTogether(bloque + [tbl]))
        else:
            story.extend(bloque + [tbl])
        if len(rows) > PDF_MAX_FILAS:
            story.append(Spacer(1, 0.1 * cm))
            story.append(Paragraph(
                f"Se muestran {PDF_MAX_FILAS} de {fmt_celda(len(rows))} filas. "
                "Use los filtros del informe para acotar el resultado.", st_nota))
        if sec.get("nota"):
            story.append(Paragraph(escape(str(sec["nota"])), st_nota))
        story.append(Spacer(1, 0.2 * cm))

    if not secciones:
        story.append(Paragraph(escape(resultado.get("nota") or "Sin datos para exportar."), st_nota))

    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=pagesize, leftMargin=margen, rightMargin=margen,
        topMargin=1.7 * cm, bottomMargin=1.5 * cm,
        title=informe.get("titulo", "Informe"), author="DiabetCare S.A.",
        subject="Informe de gestión clínica",
    )
    doc.build(story, onFirstPage=_primera, onLaterPages=_siguientes, canvasmaker=_CanvasNumerado)
    return buf.getvalue()


def ejecutar_informe(informe_id: str, *, conn=None, ch=None, params=None, user=None) -> dict:
    inf = get_informe(informe_id)
    if not inf:
        raise ValueError("Informe no encontrado")
    if inf.get("runner") is None:
        return {
            "enlace": inf.get("enlace"),
            "nota": inf.get("nota") or "Este objetivo se cubre en la pantalla operativa indicada.",
            "sections": [],
            "meta": {"motor": inf.get("motor")},
        }
    result = inf["runner"](conn, ch, params or {}, user)
    if "sections" not in result and "columns" in result:
        result = {
            "sections": [{"title": inf["titulo"], "columns": result["columns"], "rows": result["rows"]}],
            "meta": result.get("meta", {}),
        }
    return enrich_result_with_charts(result)
