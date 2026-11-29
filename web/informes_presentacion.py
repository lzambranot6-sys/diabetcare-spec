"""Presentación de los informes para las personas que usan la app (Fase 3).

`informes.CATALOGO` conserva los datos técnicos (tipo simple/compuesto,
motor, departamento del documento técnico, roles, runner). Aquí está lo que
se MUESTRA: propósito, nombre claro, qué muestra, período y cómo leerlo.
Ninguna ruta, permiso ni cálculo depende de este módulo.
"""

from __future__ import annotations

GRUPOS = [
    ("agenda", "Agenda y atención", "calendar-check",
     "Citas, cumplimiento de la agenda y derivaciones."),
    ("pacientes", "Pacientes", "users",
     "Localizar pacientes, padrones y comparación de un paciente con su grupo."),
    ("clinico", "Perfil clínico y riesgo", "activity",
     "Distribuciones y riesgo metabólico de los registros analíticos."),
    ("direccion", "Dirección y desempeño", "trending-up",
     "Volumen, carga y desempeño entre instituciones y sedes."),
    ("calidad", "Calidad de datos y seguridad", "shield-check",
     "Coherencia de catálogos, trazabilidad, accesos y sesiones."),
]

_TODO = "Todo el histórico disponible."
_ANALITICO = "Todos los registros analíticos de tu ámbito (sin filtro de fecha)."
_MIXTO = ("En este entorno de ensayo los registros analíticos mezclan el dataset "
          "público con registros generados: describen el conjunto, no una prevalencia clínica.")

PRESENTACION: dict[str, dict] = {
    # ── Agenda y atención ────────────────────────────────────────────────
    "consult_agenda": {
        "grupo": "agenda", "nombre": "Agenda de los próximos días",
        "resumen": "Citas programadas desde hoy hasta los días que indiques, con paciente, médico y estado.",
        "periodo": "Desde hoy hasta N días hacia adelante (7 por defecto).",
        "lectura": "Cada fila es una cita. Úsalo para preparar la jornada o la semana."},
    "consult_estados_cita": {
        "grupo": "agenda", "nombre": "Citas por estado",
        "resumen": "Cuántas citas hay en cada estado: programada, confirmada, atendida, no asistió y cancelada.",
        "periodo": _TODO,
        "lectura": "Una proporción alta de «programadas» con fecha pasada indica citas sin cerrar."},
    "consult_cumplimiento": {
        "grupo": "agenda", "nombre": "Cumplimiento de la agenda",
        "resumen": "Por médico y por mes: citas atendidas frente a las que ya vencieron, y citas pasadas sin cerrar.",
        "periodo": _TODO,
        "lectura": "El % de atención se calcula sobre citas cuya fecha ya pasó. «Vencidas sin cerrar» refleja "
                   "registro pendiente, no necesariamente inasistencia."},
    "consult_derivaciones": {
        "grupo": "agenda", "nombre": "Derivaciones pendientes",
        "resumen": "Derivaciones a especialista por estado y días que llevan esperando respuesta.",
        "periodo": "Derivaciones abiertas; los días se cuentan hasta hoy.",
        "lectura": "Prioriza las que más días llevan pendientes."},
    # ── Pacientes ────────────────────────────────────────────────────────
    "adm_buscar_paciente": {
        "grupo": "pacientes", "nombre": "Listado de expedientes (exportable)",
        "resumen": ("Lista de expedientes de tu ámbito con datos de contacto, filtrable por código, "
                    "nombre o documento, para descargar en PDF. Para buscar un paciente y trabajar "
                    "con él, usa el buscador de la pantalla Pacientes."),
        "periodo": "Datos actuales.",
        "lectura": "Muestra como máximo 100 coincidencias (o los 50 expedientes más recientes sin búsqueda)."},
    "adm_padron_operativo": {
        "grupo": "pacientes", "nombre": "Padrón de pacientes por clínica y médico",
        "resumen": "Cuántos pacientes con expediente tiene cada clínica y cada médico de referencia.",
        "periodo": "Datos actuales.",
        "lectura": "Cuenta expedientes activos (no registros analíticos)."},
    "adm_padron_analitico": {
        "grupo": "pacientes", "nombre": "Padrón analítico",
        "resumen": "Volumen de registros analíticos con sus variables clínicas principales.",
        "periodo": _ANALITICO,
        "lectura": _MIXTO},
    "adm_cruce_identidad": {
        "grupo": "pacientes", "nombre": "Expediente y registro analítico de un paciente",
        "resumen": "Relaciona el expediente operativo de un paciente con su registro analítico.",
        "periodo": "Datos actuales.",
        "lectura": "Sirve para comprobar que ambos datos corresponden a la misma persona."},
    "report_paciente_cohorte": {
        "grupo": "pacientes", "nombre": "Paciente frente a su grupo",
        "resumen": "Compara las mediciones de un paciente de tu ámbito con las de su grupo: mismo género, misma "
                   "condición de diabetes y edad ±5 años.",
        "periodo": _ANALITICO,
        "lectura": "Orientativo: el grupo de comparación es el conjunto de ensayo, no una población clínica."},
    "gest_listar_registros": {
        "grupo": "pacientes", "nombre": "Registros clínicos individuales",
        "resumen": "Lista filtrable de registros clínicos en la pantalla de Registros analíticos.",
        "periodo": _ANALITICO, "lectura": "Se consulta en su propia pantalla."},
    # ── Perfil clínico y riesgo ──────────────────────────────────────────
    "consult_perfil_metabolico": {
        "grupo": "clinico", "nombre": "Perfil metabólico frente a la población de referencia",
        "resumen": "Glucosa, HbA1c e IMC promedio y mediana de tu ámbito, comparados con el dataset público verificado.",
        "periodo": _ANALITICO,
        "lectura": "La referencia son las filas del dataset público verificadas una a una. " + _MIXTO},
    "epi_distribucion": {
        "grupo": "clinico", "nombre": "Distribución por tipo de diabetes, edad, género y región",
        "resumen": "Cómo se reparten los registros según tipo de diabetes, rango de edad, género y región.",
        "periodo": _ANALITICO, "lectura": _MIXTO},
    "epi_riesgo_metabolico": {
        "grupo": "clinico", "nombre": "Riesgo metabólico por año",
        "resumen": "Indicadores de tamizaje por año y por región, y cuántos registros caen en cada combinación de "
                   "niveles de HbA1c, glucosa e IMC.",
        "periodo": "Por año del indicador; los niveles usan todos los registros analíticos.",
        "lectura": "Niveles: HbA1c ≥ 6,5 % alto y 5,7–6,4 % prediabetes; glucosa ≥ 126 alta y 100–125 alterada; "
                   "IMC ≥ 30 obesidad y 25–29,9 sobrepeso. Muestra las 50 combinaciones más frecuentes. " + _MIXTO},
    "epi_cohortes_riesgo": {
        "grupo": "clinico", "nombre": "Grupos de riesgo",
        "resumen": "Tamaño de los grupos con prediabetes, hipertensión y obesidad, y sus combinaciones.",
        "periodo": _ANALITICO, "lectura": "Un registro puede estar en varios grupos. " + _MIXTO},
    "gest_filtros_cruzados": {
        "grupo": "clinico", "nombre": "Recuento con filtros combinados",
        "resumen": "Registros que cumplen a la vez género, diabetes, edad e hipertensión.",
        "periodo": _ANALITICO, "lectura": "Muestra hasta 100 combinaciones. " + _MIXTO},
    "gest_graficas_distribucion": {
        "grupo": "clinico", "nombre": "Gráficas de distribución",
        "resumen": "Distribución por edad, ubicación y tipo de diabetes, como en el Inicio.",
        "periodo": _ANALITICO, "lectura": "Se muestran las 20 ubicaciones con más registros. " + _MIXTO},
    "report_totales_filtrados": {
        "grupo": "clinico", "nombre": "Totales por filtro",
        "resumen": "Total de registros, con hipertensión y con enfermedad cardíaca, y promedios de edad, glucosa, "
                   "HbA1c e IMC para el género elegido (o todos).",
        "periodo": _ANALITICO, "lectura": _MIXTO},
    # ── Dirección y desempeño ────────────────────────────────────────────
    "dir_panel_ejecutivo": {
        "grupo": "direccion", "nombre": "Panel ejecutivo",
        "resumen": "Volumen total, indicadores clave, procedencia de los datos y ranking de instituciones y médicos.",
        "periodo": _ANALITICO,
        "lectura": "Consultorios, espacios en verificación y dados de baja aparecen aparte y sin nombres. " + _MIXTO},
    "dir_desempeno_clinicas": {
        "grupo": "direccion", "nombre": "Desempeño entre clínicas",
        "resumen": "Citas atendidas, pendientes y canceladas por clínica, junto con su perfil clínico promedio.",
        "periodo": _TODO,
        "lectura": "El % de atención usa solo citas cuya fecha ya pasó. Los promedios clínicos son del conjunto mixto."},
    "dir_estado_operativo": {
        "grupo": "direccion", "nombre": "Estado operativo de la red",
        "resumen": "Clínicas y médicos activos e inactivos y usuarios por rol.",
        "periodo": "Datos actuales.", "lectura": "Útil para revisar altas y bajas pendientes."},
    "admin_carga_pacientes": {
        "grupo": "direccion", "nombre": "Carga de pacientes por clínica y médico",
        "resumen": "Registros analíticos asignados a cada clínica y médico.",
        "periodo": _ANALITICO, "lectura": "Muestra las 30 combinaciones con más carga. " + _MIXTO},
    "infra_ocupacion": {
        "grupo": "direccion", "nombre": "Ocupación de camas y demanda de citas",
        "resumen": "Camas ocupadas y disponibles por sucursal, y citas totales y de hoy por clínica.",
        "periodo": "Ocupación actual; citas de hoy y totales.", "lectura": "El % de ocupación es sobre las camas registradas."},
    "infra_inventario": {
        "grupo": "direccion", "nombre": "Inventario de infraestructura",
        "resumen": "Hospitales, sucursales, consultorios y camas registrados.",
        "periodo": "Datos actuales.", "lectura": "Para altas y cambios usa la pantalla de Infraestructura."},
    # ── Calidad de datos y seguridad ─────────────────────────────────────
    "epi_catalogos": {
        "grupo": "calidad", "nombre": "Coherencia de catálogos",
        "resumen": "Revisa que los catálogos demográficos (género, raza, ubicación…) estén completos y sin huérfanos.",
        "periodo": "Datos actuales.", "lectura": "Cualquier valor distinto de 0 en «huérfanos» requiere revisión."},
    "admin_sync_nombres": {
        "grupo": "calidad", "nombre": "Nombres de clínicas y médicos sincronizados",
        "resumen": "Compara los nombres operativos con los de la capa analítica.",
        "periodo": "Datos actuales.", "lectura": "Las diferencias indican una sincronización pendiente."},
    "tech_extract_dims": {
        "grupo": "calidad", "nombre": "Maestros operativos y dimensiones analíticas",
        "resumen": "Compara clínicas y médicos de la base operativa con sus dimensiones analíticas.",
        "periodo": "Datos actuales.", "lectura": "Útil tras altas de clínicas o médicos."},
    "tech_trazabilidad": {
        "grupo": "calidad", "nombre": "Trazabilidad de cambios",
        "resumen": "Últimos cambios en clínicas, médicos y usuarios registrados en la auditoría.",
        "periodo": "Los 80 eventos más recientes.", "lectura": "Cada fila es un evento de auditoría."},
    "seg_login_sesiones": {
        "grupo": "calidad", "nombre": "Accesos y sesiones",
        "resumen": "Últimos intentos de inicio de sesión, sesiones vigentes (sin contar las vencidas) y eventos de los últimos 30 días.",
        "periodo": "Últimos 50 intentos; eventos de los últimos 30 días.",
        "lectura": "Varios intentos fallidos seguidos del mismo usuario merecen revisión."},
    "seg_matriz_acceso": {
        "grupo": "calidad", "nombre": "Permisos por rol",
        "resumen": "Qué módulos y acciones tiene cada rol.",
        "periodo": "Configuración actual.", "lectura": "Para cambiarla usa Roles y permisos."},
    # ── Atajos a pantallas (no generan informe aquí) ─────────────────────
    "gest_carga_dataset": {"grupo": "pacientes", "nombre": "Alta y carga del dataset clínico",
                           "resumen": "Generación, eliminación masiva y recarga de registros, en Pacientes y Registros.",
                           "periodo": "—", "lectura": "Herramienta de administración."},
    "admin_crud_clinicas_medicos": {"grupo": "direccion", "nombre": "Administrar instituciones y médicos",
                                    "resumen": "Altas, cambios y bajas de instituciones y médicos.",
                                    "periodo": "—", "lectura": "Se gestiona en Instituciones y Médicos."},
    "infra_alta": {"grupo": "direccion", "nombre": "Registrar sedes, consultorios y camas",
                   "resumen": "Altas de infraestructura.", "periodo": "—", "lectura": "Se gestiona en Infraestructura."},
    "tech_pipeline": {"grupo": "calidad", "nombre": "Recarga de datos analíticos",
                      "resumen": "Carga y recarga de la capa analítica.", "periodo": "—",
                      "lectura": "Se gestiona en Registros analíticos."},
    "tech_airflow": {"grupo": "calidad", "nombre": "Recargas programadas (Airflow)",
                     "resumen": "Las recargas automáticas y sus reintentos se gestionan en la consola de Airflow, fuera de la app.",
                     "periodo": "—", "lectura": "No hay pantalla en la app para esta función."},
    "report_actualizar_dims": {"grupo": "calidad", "nombre": "Actualizar dimensiones analíticas",
                               "resumen": "Altas de ubicaciones, razas y años del catálogo analítico.",
                               "periodo": "—", "lectura": "Se gestiona en Dimensiones."},
}


def presentar(inf: dict) -> dict:
    """Datos visibles de un informe del catálogo (con valores por defecto)."""
    p = PRESENTACION.get(inf["id"], {})
    filtros = [x.get("label") or x.get("name") for x in (inf.get("params") or [])]
    genera = inf.get("runner") is not None
    return {
        "id": inf["id"],
        "grupo": p.get("grupo", "calidad"),
        "nombre": p.get("nombre", inf["titulo"]),
        "resumen": p.get("resumen", ""),
        "periodo": p.get("periodo", ""),
        "lectura": p.get("lectura", ""),
        "filtros": filtros,
        "genera": genera,
        "enlace": inf.get("enlace"),
        "pdf": genera,
    }


def agrupar(informes: list[dict], busqueda: str = "") -> tuple[list[dict], list[dict]]:
    """(grupos de informes que se generan, atajos a otras pantallas)."""
    q = (busqueda or "").strip().lower()
    vistos = [presentar(i) for i in informes]
    if q:
        vistos = [v for v in vistos if q in (v["nombre"] + " " + v["resumen"]).lower()]
    grupos = []
    for clave, titulo, icono, desc in GRUPOS:
        items = [v for v in vistos if v["genera"] and v["grupo"] == clave]
        if items:
            grupos.append({"clave": clave, "titulo": titulo, "icono": icono, "descripcion": desc,
                           "items": items})
    atajos = [v for v in vistos if not v["genera"]]
    return grupos, atajos
