"""Catálogos (listas de referencia) del registro operativo (Fase 3).

Para cada lista: para qué se usa, qué registros dependen de ella (calculado
desde las claves foráneas reales de PostgreSQL) y si se puede ampliar sin
riesgo o requiere especial cuidado. Solo lectura: esta pantalla no cambia
ningún valor.
"""

from __future__ import annotations

ADMINISTRABLE = "administrable"
CUIDADO = "cuidado"

CATALOGOS = [
    # (tabla, título, para qué, nivel, motivo del nivel, grupo)
    ("cat_estado_cita", "Estados de cita", "Estados por los que pasa una cita (programada, confirmada, atendida…).",
     CUIDADO, "La agenda y los permisos dependen de sus códigos (PROG, CONF, ATEN, NOAS, CANC).", "atencion"),
    ("cat_codigo_cie10", "Diagnósticos CIE-10", "Códigos de la Clasificación Internacional de Enfermedades usados al registrar diagnósticos.",
     CUIDADO, "Es una clasificación oficial: se amplía con códigos nuevos, pero no se cambia el significado de uno existente.", "atencion"),
    ("cat_tipo_diagnostico", "Tipos de diagnóstico", "Si un diagnóstico es presuntivo, definitivo, etc.", CUIDADO,
     "Cambiar un tipo cambia cómo se leen los diagnósticos ya registrados.", "atencion"),
    ("cat_estado_diagnostico", "Estados de diagnóstico", "Situación de un diagnóstico (activo, resuelto…).", CUIDADO,
     "Usado en el historial clínico.", "atencion"),
    ("cat_especialidad", "Especialidades", "Especialidades médicas disponibles para los médicos.", ADMINISTRABLE,
     "Se pueden añadir especialidades nuevas sin afectar a nadie.", "atencion"),
    ("cat_tipo_examen_lab", "Exámenes de laboratorio", "Exámenes que se pueden pedir en una orden de laboratorio.", ADMINISTRABLE,
     "Se pueden añadir exámenes nuevos; no renombres uno que ya tiene órdenes.", "atencion"),
    ("medicamentos", "Medicamentos", "Medicamentos que se pueden recetar y tener en farmacia.", ADMINISTRABLE,
     "Se pueden añadir medicamentos; no cambies uno con recetas o interacciones registradas.", "atencion"),
    ("cat_via_administracion", "Vías de administración", "Cómo se administra un medicamento (oral, subcutánea…).", ADMINISTRABLE,
     "Ampliable.", "atencion"),
    ("cat_unidad_medida", "Unidades de medida", "Unidades de dosis y resultados (mg, mg/dL…).", CUIDADO,
     "Cambiar una unidad alteraría la lectura de resultados ya guardados.", "atencion"),
    ("cat_genero", "Sexo", "Sexo del paciente y del tamizaje; también define rangos de referencia de laboratorio.", CUIDADO,
     "Lo usan pacientes, tamizajes y rangos de laboratorio.", "persona"),
    ("cat_raza", "Origen étnico", "Categoría étnica del paciente y del tamizaje.", CUIDADO,
     "Lo usan pacientes y tamizajes.", "persona"),
    ("cat_estado_civil", "Estado civil", "Dato demográfico del paciente.", ADMINISTRABLE, "Ampliable.", "persona"),
    ("cat_parentesco", "Parentesco", "Relación de un contacto o familiar con el paciente.", ADMINISTRABLE, "Ampliable.", "persona"),
    ("cat_tipo_sangre", "Tipo de sangre", "Grupo sanguíneo del paciente.", CUIDADO, "Lista cerrada: no debería cambiar.", "persona"),
    ("cat_tabaquismo", "Tabaquismo", "Hábito de fumar del paciente y del tamizaje.", CUIDADO,
     "Lo usan hábitos de pacientes y tamizajes.", "persona"),
    ("cat_ubicacion", "Ubicaciones", "Lugar de procedencia de pacientes y tamizajes.", CUIDADO,
     "Lo usan pacientes, tamizajes e indicadores por región.", "persona"),
    ("cat_tipo_diabetes", "Tipos de diabetes", "Clasificación usada en diagnósticos y tamizajes.", CUIDADO,
     "Cambiarla reclasificaría diagnósticos y tamizajes existentes.", "clasificacion"),
    ("cat_categoria_riesgo", "Categorías de riesgo", "Nivel de riesgo asignado a cada tamizaje.", CUIDADO,
     "Cambiarla reclasificaría tamizajes existentes.", "clasificacion"),
    ("cat_nivel_glucosa", "Niveles de glucosa", "Umbrales para clasificar la glucosa.", CUIDADO,
     "Cambiar un umbral reclasifica todos los tamizajes que lo usan.", "clasificacion"),
    ("cat_nivel_hba1c", "Niveles de HbA1c", "Umbrales para clasificar la HbA1c.", CUIDADO,
     "Cambiar un umbral reclasifica todos los tamizajes que lo usan.", "clasificacion"),
    ("cat_nivel_bmi", "Niveles de IMC", "Umbrales para clasificar el índice de masa corporal.", CUIDADO,
     "Cambiar un umbral reclasifica los registros que lo usan.", "clasificacion"),
    ("cat_rango_edad", "Rangos de edad", "Grupos de edad para informes.", CUIDADO,
     "Cambiar un rango altera los informes por edad.", "clasificacion"),
]

GRUPOS = [("atencion", "Atención clínica"), ("persona", "Datos de la persona"),
          ("clasificacion", "Clasificaciones y umbrales")]

ETIQUETAS = {
    "codigo": "Código", "nombre": "Nombre", "descripcion": "Descripción", "valor_min": "Desde",
    "valor_max": "Hasta", "categoria": "Categoría", "area": "Área", "pais": "País",
    "nombre_generico": "Nombre genérico", "nombre_comercial": "Nombre comercial",
    "concentracion": "Concentración", "forma_farmaceutica": "Forma", "activo": "Activo",
    "edad_min": "Desde (años)", "edad_max": "Hasta (años)", "unidad": "Unidad", "simbolo": "Símbolo",
    "abreviatura": "Abreviatura", "orden": "Orden", "es_final": "Estado final",
}
TABLAS_LEGIBLES = {
    "pacientes": "pacientes", "tamizaje_diabetes": "tamizajes", "diagnosticos": "diagnósticos",
    "citas": "citas", "rangos_referencia_lab": "rangos de laboratorio",
    "orden_examen_detalle": "exámenes pedidos", "prescripciones": "recetas",
    "inventario_farmacia": "inventario de farmacia", "interacciones_medicamentosas": "interacciones",
    "habitos_paciente": "hábitos de pacientes", "indicador_riesgo_region": "indicadores por región",
    "medicos": "médicos",
}
OCULTAS = {"created_at", "updated_at", "fecha_creacion"}
LIMITE_FILAS = 300


def cargar(cur) -> list[dict]:
    from psycopg2 import sql

    cur.execute(
        """SELECT c.confrelid::regclass::text, c.conrelid::regclass::text, a.attname
           FROM pg_constraint c
           JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
           WHERE c.contype = 'f'"""
    )
    refs: dict[str, list[tuple[str, str]]] = {}
    for destino, origen, col in cur.fetchall():
        refs.setdefault(destino, []).append((origen, col))
    out = []
    for tabla, titulo, para, nivel, motivo, grupo in CATALOGOS:
        cur.execute("SELECT to_regclass(%s) IS NOT NULL", (f"public.{tabla}",))
        if not cur.fetchone()[0]:
            continue
        cur.execute("SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' "
                    "AND table_name = %s ORDER BY ordinal_position", (tabla,))
        cols_all = [r[0] for r in cur.fetchall()]
        cols = [c for c in cols_all if not c.startswith("id_") and c not in OCULTAS][:6]
        cur.execute(sql.SQL("SELECT COUNT(*) FROM {}").format(sql.Identifier(tabla)))
        total = cur.fetchone()[0]
        cur.execute(sql.SQL("SELECT {} FROM {} ORDER BY 1 LIMIT %s").format(
            sql.SQL(", ").join(map(sql.Identifier, cols)), sql.Identifier(tabla)), (LIMITE_FILAS,))
        filas = cur.fetchall()
        usos = []
        for origen, col in refs.get(tabla, []):
            cur.execute(sql.SQL("SELECT COUNT(*) FROM {} WHERE {} IS NOT NULL").format(
                sql.Identifier(origen), sql.Identifier(col)))
            usos.append((TABLAS_LEGIBLES.get(origen, origen.replace("_", " ")), cur.fetchone()[0]))
        out.append({"tabla": tabla, "titulo": titulo, "para": para, "nivel": nivel, "motivo": motivo,
                    "grupo": grupo, "columnas": [ETIQUETAS.get(c, c.replace("_", " ").capitalize()) for c in cols],
                    "filas": filas, "total": total, "usos": usos,
                    "registros_dependientes": sum(n for _, n in usos)})
    return out
