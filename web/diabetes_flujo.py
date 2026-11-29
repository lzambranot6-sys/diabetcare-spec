"""Flujo clínico: detección, laboratorio, diagnóstico y derivación a endocrinología."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

ESTADOS_DIAGNOSTICO = ("SOSPECHA", "EN_EVALUACION", "CONFIRMADO", "DESCARTADO")
ESTADOS_DERIVACION = ("PENDIENTE", "ACEPTADA", "ATENDIDA", "RECHAZADA")
ESPECIALIDAD_GENERAL = frozenset({"GENERAL", "MEDICINA_INTERNA"})
CODIGOS_EXAMEN_DIABETES = ("GLU", "HBA1C", "OGTT")


def evaluar_examen(codigo_examen: str, valor: float | None) -> tuple[str, str, bool]:
    """Devuelve (clase_css, etiqueta, es_anormal) según rangos clínicos estándar."""
    if valor is None:
        return "muted", "Sin valor", False
    codigo = (codigo_examen or "").upper()
    v = float(valor)

    if codigo == "GLU":
        if v >= 126:
            return "danger", "Diabetes (ayunas)", True
        if v >= 100:
            return "warning", "Prediabetes (ayunas)", True
        return "normal", "Normal", False

    if codigo == "HBA1C":
        if v >= 6.5:
            return "danger", "Diabetes", True
        if v >= 5.7:
            return "warning", "Prediabetes", True
        return "normal", "Normal", False

    if codigo == "OGTT":
        if v >= 200:
            return "danger", "Diabetes (2h post-carga)", True
        if v >= 140:
            return "warning", "Intolerancia a la glucosa", True
        return "normal", "Normal", False

    return "muted", "Referencia local", False


def medico_es_endocrino(cur, id_medico: int) -> bool:
    if not id_medico:
        return False
    cur.execute(
        "SELECT codigo_especialidad FROM medicos WHERE id_medico = %s AND activo = TRUE",
        (id_medico,),
    )
    row = cur.fetchone()
    return bool(row and row[0] == "ENDOCRINOLOGIA")


def medico_puede_iniciar_flujo(cur, id_medico: int, is_admin: bool = False) -> bool:
    if is_admin:
        return True
    if not id_medico:
        return False
    cur.execute(
        "SELECT codigo_especialidad FROM medicos WHERE id_medico = %s AND activo = TRUE",
        (id_medico,),
    )
    row = cur.fetchone()
    if not row:
        return False
    return row[0] in ESPECIALIDAD_GENERAL or row[0] is None


def ensure_historia_clinica(cur, id_paciente: int) -> int:
    cur.execute(
        "SELECT id_historia FROM historias_clinicas WHERE id_paciente = %s ORDER BY id_historia LIMIT 1",
        (id_paciente,),
    )
    row = cur.fetchone()
    if row:
        return row[0]
    cur.execute(
        "SELECT codigo_paciente FROM pacientes WHERE id_paciente = %s",
        (id_paciente,),
    )
    cod = cur.fetchone()
    numero = f"HC-{cod[0]}" if cod else f"HC-{id_paciente:06d}"
    cur.execute(
        """
        INSERT INTO historias_clinicas (id_paciente, numero_historia, fecha_apertura, estado, resumen)
        VALUES (%s, %s, CURRENT_DATE, 'abierta', 'Seguimiento diabetes')
        RETURNING id_historia
        """,
        (id_paciente, numero),
    )
    return cur.fetchone()[0]


def get_ultimo_tamizaje(cur, id_paciente: int) -> dict[str, Any] | None:
    cur.execute(
        """
        SELECT id_tamizaje, fecha_tamizaje, glucosa, hba1c, bmi, estado_flujo, id_medico
        FROM tamizaje_diabetes
        WHERE id_paciente = %s
        ORDER BY id_tamizaje DESC
        LIMIT 1
        """,
        (id_paciente,),
    )
    row = cur.fetchone()
    if not row:
        return None
    return {
        "id_tamizaje": row[0],
        "fecha_tamizaje": row[1],
        "glucosa": row[2],
        "hba1c": row[3],
        "bmi": row[4],
        "estado_flujo": row[5] or "NORMAL",
        "id_medico": row[6],
    }


def crear_tamizaje_sospecha(
    cur,
    id_paciente: int,
    id_medico: int,
    id_clinica: int,
    motivo: str,
    glucosa: int | None = None,
    hba1c: float | None = None,
) -> int:
    cur.execute(
        """
        INSERT INTO tamizaje_diabetes (
            id_paciente, id_medico, id_clinica, glucosa, hba1c,
            estado_flujo, fuente, fecha_tamizaje
        ) VALUES (%s, %s, %s, %s, %s, 'SOSPECHA', 'consulta', CURRENT_DATE)
        RETURNING id_tamizaje
        """,
        (id_paciente, id_medico, id_clinica, glucosa, hba1c),
    )
    id_tamizaje = cur.fetchone()[0]
    id_historia = ensure_historia_clinica(cur, id_paciente)
    cur.execute(
        """
        INSERT INTO diagnosticos (
            id_historia, descripcion, es_principal, fecha_diagnostico,
            id_medico, estado_diagnostico, id_tamizaje, visible_paciente
        ) VALUES (%s, %s, TRUE, CURRENT_DATE, %s, 'SOSPECHA', %s, FALSE)
        """,
        (id_historia, motivo or "Sospecha de diabetes mellitus", id_medico, id_tamizaje),
    )
    return id_tamizaje


def marcar_tamizaje_sospecha(cur, id_tamizaje: int, motivo: str, id_medico: int) -> None:
    cur.execute(
        "UPDATE tamizaje_diabetes SET estado_flujo = 'SOSPECHA' WHERE id_tamizaje = %s",
        (id_tamizaje,),
    )
    cur.execute(
        "SELECT id_paciente FROM tamizaje_diabetes WHERE id_tamizaje = %s",
        (id_tamizaje,),
    )
    id_paciente = cur.fetchone()[0]
    id_historia = ensure_historia_clinica(cur, id_paciente)
    cur.execute(
        """
        SELECT id_diagnostico FROM diagnosticos
        WHERE id_tamizaje = %s AND estado_diagnostico = 'SOSPECHA'
        ORDER BY id_diagnostico DESC LIMIT 1
        """,
        (id_tamizaje,),
    )
    if cur.fetchone():
        return
    cur.execute(
        """
        INSERT INTO diagnosticos (
            id_historia, descripcion, es_principal, fecha_diagnostico,
            id_medico, estado_diagnostico, id_tamizaje, visible_paciente
        ) VALUES (%s, %s, TRUE, CURRENT_DATE, %s, 'SOSPECHA', %s, FALSE)
        """,
        (id_historia, motivo or "Sospecha de diabetes mellitus", id_medico, id_tamizaje),
    )


def obtener_tipos_examen_diabetes(cur) -> dict[str, int]:
    cur.execute(
        """
        SELECT id_tipo_examen, codigo FROM cat_tipo_examen_lab
        WHERE codigo = ANY(%s)
        """,
        (list(CODIGOS_EXAMEN_DIABETES),),
    )
    return {r[1]: r[0] for r in cur.fetchall()}


def crear_orden_laboratorio(
    cur,
    id_paciente: int,
    id_medico: int,
    id_clinica: int,
    id_tamizaje: int | None,
    examenes: list[str],
    indicaciones: str,
) -> int:
    tipos = obtener_tipos_examen_diabetes(cur)
    if not examenes:
        examenes = list(CODIGOS_EXAMEN_DIABETES)
    # ID reservado de la secuencia (atómico). Antes: MAX(id_orden)+1, que con
    # dos órdenes simultáneas repetía numero_orden (UNIQUE) y fallaba.
    cur.execute(
        "SELECT nextval(pg_get_serial_sequence('ordenes_laboratorio', 'id_orden'))"
    )
    seq = cur.fetchone()[0]
    numero = f"LAB-{datetime.now():%Y%m%d}-{seq:05d}"
    cur.execute(
        """
        INSERT INTO ordenes_laboratorio (
            id_orden, numero_orden, id_paciente, id_medico, id_clinica,
            prioridad, estado, indicaciones, id_tamizaje
        ) VALUES (%s, %s, %s, %s, %s, 'normal', 'pendiente', %s, %s)
        RETURNING id_orden
        """,
        (seq, numero, id_paciente, id_medico, id_clinica, indicaciones, id_tamizaje),
    )
    id_orden = cur.fetchone()[0]
    cur.execute(
        """
        INSERT INTO muestras_laboratorio (codigo_muestra, id_paciente, tipo_muestra, estado)
        VALUES (%s, %s, 'Sangre venosa', 'recibida')
        RETURNING id_muestra
        """,
        (f"MUE-{numero}", id_paciente),
    )
    id_muestra = cur.fetchone()[0]
    for cod in examenes:
        if cod not in tipos:
            continue
        cur.execute(
            """
            INSERT INTO orden_examen_detalle (id_orden, id_tipo_examen, id_muestra)
            VALUES (%s, %s, %s)
            """,
            (id_orden, tipos[cod], id_muestra),
        )
    if id_tamizaje:
        cur.execute(
            "UPDATE tamizaje_diabetes SET estado_flujo = 'EN_EVALUACION' WHERE id_tamizaje = %s",
            (id_tamizaje,),
        )
    return id_orden


def listar_resultados_paciente(cur, id_paciente: int) -> list[dict[str, Any]]:
    cur.execute(
        """
        SELECT o.numero_orden, o.fecha_orden, o.estado AS estado_orden,
               tel.codigo, tel.nombre, r.valor_numerico, u.codigo AS unidad,
               r.flag_anormal, r.fecha_resultado, r.id_resultado, d.id_detalle,
               o.id_orden, d.id_tipo_examen
        FROM ordenes_laboratorio o
        JOIN orden_examen_detalle d ON d.id_orden = o.id_orden
        JOIN cat_tipo_examen_lab tel ON tel.id_tipo_examen = d.id_tipo_examen
        LEFT JOIN resultados_laboratorio r ON r.id_detalle = d.id_detalle
        LEFT JOIN cat_unidad_medida u ON r.id_unidad = u.id_unidad
        WHERE o.id_paciente = %s
        ORDER BY o.fecha_orden DESC, tel.codigo
        """,
        (id_paciente,),
    )
    out = []
    for row in cur.fetchall():
        codigo = row[3]
        valor = row[5]
        css, label, abnormal = evaluar_examen(codigo, float(valor) if valor is not None else None)
        out.append({
            "numero_orden": row[0],
            "fecha_orden": row[1],
            "estado_orden": row[2],
            "codigo_examen": codigo,
            "nombre_examen": row[4],
            "valor": valor,
            "unidad": row[6],
            "flag_anormal": row[7],
            "fecha_resultado": row[8],
            "id_resultado": row[9],
            "id_detalle": row[10],
            "id_orden": row[11],
            "id_tipo_examen": row[12],
            "badge_class": css,
            "badge_label": label,
            "interpretacion_anormal": abnormal if valor is not None else row[7],
        })
    return out


# Valores físicamente posibles por examen (no «normales»): fuera de esto es un error de captura.
LIMITES_EXAMEN = {"GLU": (5, 3000), "OGTT": (5, 3000), "HBA1C": (2, 25)}


class ResultadoInvalido(ValueError):
    pass


def registrar_resultados_orden(
    cur,
    id_orden: int,
    valores: dict[int, float],
    id_usuario: int | None,
) -> dict:
    """Carga resultados de laboratorio. No crea diagnósticos.

    Fase 3: solo acepta exámenes de ESA orden, rechaza valores imposibles y
    no sobrescribe un resultado ya registrado (antes se borraba y reinsertaba
    sin rastro). La orden queda 'completada' solo cuando todos sus exámenes
    tienen resultado; si faltan, 'en_proceso'.
    Devuelve {"registrados": [...], "ya_tenian": [...]}.
    """
    cur.execute(
        """
        SELECT d.id_detalle, tel.codigo, tel.nombre,
               EXISTS (SELECT 1 FROM resultados_laboratorio r WHERE r.id_detalle = d.id_detalle)
        FROM orden_examen_detalle d
        JOIN cat_tipo_examen_lab tel ON tel.id_tipo_examen = d.id_tipo_examen
        WHERE d.id_orden = %s
        FOR UPDATE OF d
        """,
        (id_orden,),
    )
    rows = cur.fetchall()
    de_la_orden = {r[0] for r in rows}
    ajenos = set(valores) - de_la_orden
    if ajenos:
        raise ResultadoInvalido("Algún examen enviado no pertenece a esta orden. No se guardó nada.")
    for id_detalle, codigo, nombre, _ in rows:
        if id_detalle in valores:
            lo, hi = LIMITES_EXAMEN.get(codigo, (0, 100000))
            if not lo <= float(valores[id_detalle]) <= hi:
                raise ResultadoInvalido(f"{nombre}: {valores[id_detalle]:g} no es un valor posible "
                                        f"(admitido {lo}–{hi}). No se guardó nada.")
    unidad_map = {"GLU": "MGDL", "HBA1C": "PCT", "OGTT": "MGDL"}
    registrados, ya_tenian = [], []
    for id_detalle, codigo, nombre, tiene in rows:
        if id_detalle not in valores:
            continue
        if tiene:
            ya_tenian.append(nombre)
            continue
        valor = float(valores[id_detalle])
        _, _, abnormal = evaluar_examen(codigo, valor)
        cur.execute(
            "SELECT id_unidad FROM cat_unidad_medida WHERE codigo = %s LIMIT 1",
            (unidad_map.get(codigo, "MGDL"),),
        )
        urow = cur.fetchone()
        cur.execute(
            """
            INSERT INTO resultados_laboratorio (
                id_detalle, valor_numerico, id_unidad, flag_anormal,
                fecha_resultado, validado_por
            ) VALUES (%s, %s, %s, %s, NOW(), %s)
            """,
            (id_detalle, valor, urow[0] if urow else None, abnormal, id_usuario),
        )
        registrados.append({"examen": nombre, "codigo": codigo, "valor": valor, "anormal": bool(abnormal)})
    cur.execute(
        """UPDATE ordenes_laboratorio SET estado = CASE
               WHEN NOT EXISTS (SELECT 1 FROM orden_examen_detalle d
                                WHERE d.id_orden = %(o)s AND NOT EXISTS (
                                    SELECT 1 FROM resultados_laboratorio r WHERE r.id_detalle = d.id_detalle))
               THEN 'completada' ELSE 'en_proceso' END
           WHERE id_orden = %(o)s""",
        {"o": id_orden},
    )
    return {"registrados": registrados, "ya_tenian": ya_tenian}


def actualizar_estado_diagnostico(
    cur,
    id_paciente: int,
    estado: str,
    id_medico: int,
    id_diagnostico: int | None = None,
    descripcion: str | None = None,
    visible_paciente: bool = False,
) -> None:
    if estado not in ESTADOS_DIAGNOSTICO:
        raise ValueError(f"Estado inválido: {estado}")
    if id_diagnostico:
        cur.execute(
            """
            UPDATE diagnosticos SET estado_diagnostico = %s,
                descripcion = COALESCE(%s, descripcion),
                visible_paciente = %s,
                id_medico = COALESCE(id_medico, %s)
            WHERE id_diagnostico = %s
            """,
            (estado, descripcion, visible_paciente, id_medico, id_diagnostico),
        )
    else:
        id_historia = ensure_historia_clinica(cur, id_paciente)
        tam = get_ultimo_tamizaje(cur, id_paciente)
        id_tamizaje = tam["id_tamizaje"] if tam else None
        cur.execute(
            """
            INSERT INTO diagnosticos (
                id_historia, descripcion, es_principal, fecha_diagnostico,
                id_medico, estado_diagnostico, id_tamizaje, visible_paciente
            ) VALUES (%s, %s, TRUE, CURRENT_DATE, %s, %s, %s, %s)
            """,
            (
                id_historia,
                descripcion or f"Evaluación diabetes — {estado}",
                id_medico,
                estado,
                id_tamizaje,
                visible_paciente,
            ),
        )
    if tam := get_ultimo_tamizaje(cur, id_paciente):
        map_flujo = {
            "SOSPECHA": "SOSPECHA",
            "EN_EVALUACION": "EN_EVALUACION",
            "CONFIRMADO": "CONFIRMADO",
            "DESCARTADO": "DESCARTADO",
        }
        cur.execute(
            "UPDATE tamizaje_diabetes SET estado_flujo = %s WHERE id_tamizaje = %s",
            (map_flujo.get(estado, tam["estado_flujo"]), tam["id_tamizaje"]),
        )


def listar_diagnosticos_flujo(cur, id_paciente: int) -> list[tuple]:
    cur.execute(
        """
        SELECT d.id_diagnostico, d.fecha_diagnostico, d.estado_diagnostico,
               d.descripcion, m.nombre, COALESCE(d.visible_paciente, FALSE)
        FROM diagnosticos d
        JOIN historias_clinicas h ON d.id_historia = h.id_historia
        LEFT JOIN medicos m ON d.id_medico = m.id_medico
        WHERE h.id_paciente = %s
        ORDER BY d.fecha_diagnostico DESC, d.id_diagnostico DESC
        """,
        (id_paciente,),
    )
    return cur.fetchall()


def listar_endocrinologos(cur, id_clinica: int | None = None) -> list[tuple]:
    if id_clinica:
        cur.execute(
            """
            SELECT id_medico, nombre, id_clinica FROM medicos
            WHERE activo = TRUE AND codigo_especialidad = 'ENDOCRINOLOGIA'
              AND id_clinica = %s
            ORDER BY nombre
            """,
            (id_clinica,),
        )
    else:
        cur.execute(
            """
            SELECT id_medico, nombre, id_clinica FROM medicos
            WHERE activo = TRUE AND codigo_especialidad = 'ENDOCRINOLOGIA'
            ORDER BY nombre
            """
        )
    return cur.fetchall()


def crear_derivacion(
    cur,
    id_paciente: int,
    id_medico_origen: int,
    id_medico_destino: int | None,
    id_tamizaje: int | None,
    id_diagnostico: int | None,
    motivo: str,
    visible_paciente: bool = False,
) -> int:
    cur.execute(
        """
        INSERT INTO derivaciones (
            id_paciente, id_medico_origen, id_medico_destino,
            id_tamizaje, id_diagnostico, motivo, fecha_derivacion,
            estado, visible_paciente
        ) VALUES (%s, %s, %s, %s, %s, %s, CURRENT_DATE, 'PENDIENTE', %s)
        RETURNING id_derivacion
        """,
        (
            id_paciente,
            id_medico_origen,
            id_medico_destino,
            id_tamizaje,
            id_diagnostico,
            motivo,
            visible_paciente,
        ),
    )
    return cur.fetchone()[0]


def listar_derivaciones(
    cur,
    id_medico_destino: int | None = None,
    id_clinica: int | None = None,
    solo_pendientes: bool = False,
) -> list[tuple]:
    clauses = ["1=1"]
    params: list[Any] = []
    if id_medico_destino:
        clauses.append("d.id_medico_destino = %s")
        params.append(id_medico_destino)
    if id_clinica:
        clauses.append("p.id_clinica = %s")
        params.append(id_clinica)
    if solo_pendientes:
        clauses.append("d.estado IN ('PENDIENTE', 'ACEPTADA')")
    where = " AND ".join(clauses)
    cur.execute(
        f"""
        SELECT d.id_derivacion, p.codigo_paciente, p.nombres, p.apellidos,
               mo.nombre, md.nombre, d.motivo, d.fecha_derivacion, d.estado,
               d.visible_paciente, d.id_paciente, d.id_tamizaje, d.id_diagnostico,
               d.notas_atencion, d.id_medico_origen, d.id_medico_destino
        FROM derivaciones d
        JOIN pacientes p ON p.id_paciente = d.id_paciente
        LEFT JOIN medicos mo ON mo.id_medico = d.id_medico_origen
        LEFT JOIN medicos md ON md.id_medico = d.id_medico_destino
        WHERE {where}
        ORDER BY d.fecha_derivacion DESC, d.id_derivacion DESC
        """,
        params,
    )
    return cur.fetchall()


def listar_derivaciones_creadas(cur, id_medico_origen: int) -> list[tuple]:
    cur.execute(
        """
        SELECT d.id_derivacion, p.codigo_paciente, p.nombres, p.apellidos,
               mo.nombre, md.nombre, d.motivo, d.fecha_derivacion, d.estado,
               d.visible_paciente, d.id_paciente, d.id_tamizaje, d.id_diagnostico,
               d.notas_atencion, d.id_medico_origen, d.id_medico_destino
        FROM derivaciones d
        JOIN pacientes p ON p.id_paciente = d.id_paciente
        LEFT JOIN medicos mo ON mo.id_medico = d.id_medico_origen
        LEFT JOIN medicos md ON md.id_medico = d.id_medico_destino
        WHERE d.id_medico_origen = %s
        ORDER BY d.fecha_derivacion DESC, d.id_derivacion DESC
        """,
        (id_medico_origen,),
    )
    return cur.fetchall()


def listar_derivaciones_recibidas(
    cur,
    id_medico_destino: int,
    id_clinica: int | None = None,
) -> list[tuple]:
    clauses = [
        "(d.id_medico_destino = %s OR (d.id_medico_destino IS NULL AND d.estado = 'PENDIENTE'))"
    ]
    params: list[Any] = [id_medico_destino]
    if id_clinica:
        clauses.append("p.id_clinica = %s")
        params.append(id_clinica)
    where = " AND ".join(clauses)
    cur.execute(
        f"""
        SELECT d.id_derivacion, p.codigo_paciente, p.nombres, p.apellidos,
               mo.nombre, md.nombre, d.motivo, d.fecha_derivacion, d.estado,
               d.visible_paciente, d.id_paciente, d.id_tamizaje, d.id_diagnostico,
               d.notas_atencion, d.id_medico_origen, d.id_medico_destino
        FROM derivaciones d
        JOIN pacientes p ON p.id_paciente = d.id_paciente
        LEFT JOIN medicos mo ON mo.id_medico = d.id_medico_origen
        LEFT JOIN medicos md ON md.id_medico = d.id_medico_destino
        WHERE {where}
        ORDER BY d.fecha_derivacion DESC, d.id_derivacion DESC
        """,
        params,
    )
    return cur.fetchall()


def obtener_derivacion(cur, id_derivacion: int) -> dict[str, Any] | None:
    cur.execute(
        """
        SELECT d.id_derivacion, d.id_paciente, d.id_medico_origen, d.id_medico_destino,
               d.id_tamizaje, d.id_diagnostico, d.motivo, d.estado, d.notas_atencion,
               p.id_clinica, p.codigo_paciente, p.nombres, p.apellidos
        FROM derivaciones d
        JOIN pacientes p ON p.id_paciente = d.id_paciente
        WHERE d.id_derivacion = %s
        """,
        (id_derivacion,),
    )
    row = cur.fetchone()
    if not row:
        return None
    return {
        "id_derivacion": row[0],
        "id_paciente": row[1],
        "id_medico_origen": row[2],
        "id_medico_destino": row[3],
        "id_tamizaje": row[4],
        "id_diagnostico": row[5],
        "motivo": row[6],
        "estado": row[7],
        "notas_atencion": row[8],
        "id_clinica": row[9],
        "codigo_paciente": row[10],
        "nombres": row[11],
        "apellidos": row[12],
    }


def programar_seguimiento_post_cita(
    cur,
    id_cita: int,
    id_paciente: int,
    id_medico: int,
    id_clinica: int,
    motivo: str | None = None,
) -> tuple[int, int] | None:
    """Agenda siguiente control diabetes tras cita atendida (intervalos ADA simplificados)."""
    cur.execute(
        """
        SELECT d.estado_diagnostico
        FROM diagnosticos d
        JOIN historias_clinicas hc ON hc.id_historia = d.id_historia
        WHERE hc.id_paciente = %s
        ORDER BY d.id_diagnostico DESC
        LIMIT 1
        """,
        (id_paciente,),
    )
    diag = cur.fetchone()
    tam = get_ultimo_tamizaje(cur, id_paciente)
    motivo_l = (motivo or "").lower()
    es_diabetes = (
        (diag and diag[0] in ("CONFIRMADO", "SOSPECHA", "EN_EVALUACION"))
        or (tam and (tam.get("estado_flujo") or "") in ("SOSPECHA", "EN_EVALUACION", "CONFIRMADO"))
        or any(k in motivo_l for k in ("diabetes", "glucosa", "hba1c", "metab", "endocrin"))
    )
    if not es_diabetes:
        return None

    dias = 90 if diag and diag[0] == "CONFIRMADO" else 30
    if tam and (tam.get("estado_flujo") or "") == "SOSPECHA":
        dias = 30
    if any(k in motivo_l for k in ("urgente", "descompens", "insulin")):
        dias = min(dias, 15)

    cur.execute(
        """
        SELECT 1 FROM citas ci
        JOIN cat_estado_cita e ON e.id_estado_cita = ci.id_estado_cita
        WHERE ci.id_paciente = %s
          AND e.codigo IN ('PROG', 'CONF')
          AND ci.fecha_hora > NOW()
        LIMIT 1
        """,
        (id_paciente,),
    )
    if cur.fetchone():
        return None

    cur.execute("SELECT id_estado_cita FROM cat_estado_cita WHERE codigo = 'PROG' LIMIT 1")
    est = cur.fetchone()
    if not est:
        return None
    proxima = datetime.now() + timedelta(days=dias)
    cur.execute(
        """
        INSERT INTO citas (
            id_paciente, id_medico, id_clinica, id_estado_cita,
            fecha_hora, motivo, notas
        ) VALUES (%s, %s, %s, %s, %s, %s, %s)
        RETURNING id_cita
        """,
        (
            id_paciente,
            id_medico,
            id_clinica,
            est[0],
            proxima,
            "Control diabetes — seguimiento programado",
            f"Auto-agendada tras cita #{id_cita}. Intervalo: {dias} días.",
        ),
    )
    nueva = cur.fetchone()[0]
    try:
        cur.execute(
            """
            INSERT INTO citas_seguimiento (
                id_paciente, id_cita, id_medico, fecha_programada,
                tipo_seguimiento, cumplida, notas
            ) VALUES (%s, %s, %s, %s, 'diabetes', FALSE, %s)
            """,
            (
                id_paciente,
                nueva,
                id_medico,
                proxima.date(),
                f"Seguimiento automático (+{dias} días)",
            ),
        )
    except Exception:
        pass
    return nueva, dias


def registrar_valoracion_endocrino(
    cur,
    id_derivacion: int,
    id_medico: int,
    valoracion: str,
    confirmar_diagnostico: bool = False,
    descripcion_diag: str | None = None,
) -> None:
    deriv = obtener_derivacion(cur, id_derivacion)
    if not deriv:
        raise ValueError("Derivación no encontrada")
    cur.execute(
        """
        UPDATE derivaciones
        SET estado = 'ATENDIDA',
            notas_atencion = %s,
            fecha_atencion = CURRENT_DATE,
            id_medico_destino = COALESCE(id_medico_destino, %s)
        WHERE id_derivacion = %s
        """,
        (valoracion, id_medico, id_derivacion),
    )
    if confirmar_diagnostico:
        desc = descripcion_diag or "Diabetes mellitus confirmada — valoración endocrinológica"
        if deriv["id_diagnostico"]:
            actualizar_estado_diagnostico(
                cur,
                deriv["id_paciente"],
                "CONFIRMADO",
                id_medico,
                id_diagnostico=deriv["id_diagnostico"],
                descripcion=desc,
                visible_paciente=True,
            )
        else:
            actualizar_estado_diagnostico(
                cur,
                deriv["id_paciente"],
                "CONFIRMADO",
                id_medico,
                descripcion=desc,
                visible_paciente=True,
            )


# ═══════════════════════════════════════════════════════════════════════
# Fase 3 · etapas del seguimiento (qué está hecho, qué falta y quién actúa)
# ═══════════════════════════════════════════════════════════════════════
TRANSICIONES_DERIVACION = {
    "PENDIENTE": {"ACEPTADA", "RECHAZADA"},
    "ACEPTADA": {"ATENDIDA", "RECHAZADA"},
    "ATENDIDA": set(),      # cerrada: la valoración del especialista quedó registrada
    "RECHAZADA": set(),     # cerrada
}


def etapas_seguimiento(cur, id_paciente: int) -> list[dict]:
    """Etapas del flujo para un paciente, calculadas desde los datos reales.

    estado: 'hecho' | 'actual' (pendiente de acción) | 'pendiente' (más
    adelante) | 'no_aplica'. No inventa un cierre clínico: el modelo solo
    cierra la DERIVACIÓN (ATENDIDA/RECHAZADA); el seguimiento del paciente no
    tiene un estado propio de alta o control.
    """
    cur.execute("""SELECT count(*) FILTER (WHERE dg.estado_diagnostico = 'SOSPECHA'),
                          (array_agg(dg.estado_diagnostico ORDER BY dg.fecha_diagnostico DESC,
                                     dg.id_diagnostico DESC))[1]
                   FROM diagnosticos dg JOIN historias_clinicas hc ON hc.id_historia = dg.id_historia
                   WHERE hc.id_paciente = %s""", (id_paciente,))
    n_sospecha, ultimo_diag = cur.fetchone()
    cur.execute("""SELECT count(*),
                          count(*) FILTER (WHERE EXISTS (
                              SELECT 1 FROM orden_examen_detalle d WHERE d.id_orden = o.id_orden
                              AND NOT EXISTS (SELECT 1 FROM resultados_laboratorio r
                                              WHERE r.id_detalle = d.id_detalle)))
                   FROM ordenes_laboratorio o WHERE o.id_paciente = %s""", (id_paciente,))
    n_ordenes, n_sin_resultado = cur.fetchone()
    cur.execute("""SELECT estado FROM derivaciones WHERE id_paciente = %s
                   ORDER BY fecha_derivacion DESC, id_derivacion DESC LIMIT 1""", (id_paciente,))
    der = cur.fetchone()
    der = der[0] if der else None

    hay_inicio = bool(n_sospecha or ultimo_diag or n_ordenes)
    decidido = ultimo_diag in ("CONFIRMADO", "DESCARTADO")
    e = []
    e.append({"etapa": "Sospecha", "quien": "Médico tratante",
              "accion": "Registrar la sospecha de diabetes",
              "estado": "hecho" if hay_inicio else "actual",
              "detalle": "Registrada" if hay_inicio else "Aún no se ha registrado una sospecha."})
    e.append({"etapa": "Orden de laboratorio", "quien": "Médico tratante",
              "accion": "Pedir glucosa, HbA1c u OGTT",
              "estado": "hecho" if n_ordenes else ("actual" if hay_inicio else "pendiente"),
              "detalle": f"{n_ordenes} orden(es)" if n_ordenes else "Sin órdenes."})
    e.append({"etapa": "Resultados", "quien": "Médico de la institución (no existe rol de laboratorio)",
              "accion": "Registrar los valores en la orden",
              "estado": ("actual" if n_sin_resultado else "hecho") if n_ordenes else "pendiente",
              "detalle": (f"{n_sin_resultado} orden(es) sin todos sus resultados" if n_sin_resultado
                          else ("Resultados completos" if n_ordenes else "Esperando una orden."))})
    e.append({"etapa": "Diagnóstico", "quien": "Médico tratante",
              "accion": "Confirmar o descartar con los resultados",
              "estado": "hecho" if decidido else ("actual" if n_ordenes and not n_sin_resultado else "pendiente"),
              "detalle": {"CONFIRMADO": "Confirmado", "DESCARTADO": "Descartado",
                          "EN_EVALUACION": "En evaluación", "SOSPECHA": "Sospecha"}.get(ultimo_diag or "", "Sin diagnóstico")})
    if ultimo_diag == "DESCARTADO":
        e.append({"etapa": "Derivación", "quien": "—", "accion": "No corresponde (diagnóstico descartado)",
                  "estado": "no_aplica", "detalle": "No aplica"})
    else:
        e.append({"etapa": "Derivación a endocrinología", "quien": "Médico tratante (envía) · endocrinólogo (acepta)",
                  "accion": "Derivar si se confirma; el especialista la acepta o rechaza",
                  "estado": ("hecho" if der in ("ACEPTADA", "ATENDIDA") else
                             "actual" if (der == "PENDIENTE" or (ultimo_diag == "CONFIRMADO" and not der)) else
                             "hecho" if der == "RECHAZADA" else "pendiente"),
                  "detalle": {"PENDIENTE": "Enviada, esperando al especialista", "ACEPTADA": "Aceptada",
                              "ATENDIDA": "Atendida", "RECHAZADA": "Rechazada por el especialista"}.get(der or "", "Sin derivación")})
        e.append({"etapa": "Valoración del especialista", "quien": "Endocrinólogo",
                  "accion": "Registrar la valoración y marcarla como atendida (cierra la derivación)",
                  "estado": "hecho" if der == "ATENDIDA" else ("actual" if der == "ACEPTADA" else "pendiente"),
                  "detalle": "Derivación cerrada" if der == "ATENDIDA" else ("Esperando valoración" if der == "ACEPTADA" else "—")})
    return e
