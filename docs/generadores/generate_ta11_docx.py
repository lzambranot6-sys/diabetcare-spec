"""Genera informe TA 11 completo en Descargas (no va al repo)."""
if __package__ in (None, ""):  # ejecución directa (python docs/generadores/generate_ta11_docx.py): carpetas del proyecto
    import sys as _sys, pathlib as _pl
    _sys.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))
    import _rutas  # noqa: E402,F401


from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml.ns import qn
from docx.shared import Inches, Pt

OUTPUT = Path.home() / "Downloads" / "TA11_DiabetCare_Objetivos_Tacticos.docx"
OUTPUT_ALT = Path.home() / "Downloads" / "TA11_DiabetCare_TNR.docx"

# Objetivos tácticos: columnas simple/compuesto pueden ser ambas Sí en el mismo objetivo
TABLE_ROWS = [
    (
        "Dirección General",
        "Conocer en tiempo real qué clínicas están activas, cuántos médicos "
        "tiene cada una y qué usuarios acceden al sistema por rol.",
        "Sí — SELECT/JOIN sobre clinicas, medicos, usuarios, rol en PostgreSQL.",
        "No",
    ),
    (
        "Dirección General",
        "Disponer de un panel ejecutivo con volumen total de pacientes "
        "registrados, prevalencia de hipertensión y prediabetes, y ranking "
        "de clínicas y médicos por carga asistencial.",
        "No",
        "Sí — agregaciones COUNT/GROUP BY sobre diabetes_clinical (ClickHouse) "
        "alimentado por ETL/ELT.",
    ),
    (
        "Dirección General",
        "Comparar desempeño entre clínicas usando datos operativos (citas, "
        "estados) y datos clínicos masivos del padrón analítico.",
        "Sí — listados y conteos de citas por clínica/estado en PostgreSQL.",
        "Sí — KPIs clínicos agregados por clínica vía pipeline ETL → columnar.",
    ),
    (
        "Consulta Externa / Endocrinología",
        "Visualizar la agenda del día y de la semana por médico: pacientes "
        "programados, motivo de consulta y clínica.",
        "Sí — consultas SELECT con JOIN citas, pacientes, medicos, cat_estado_cita.",
        "No",
    ),
    (
        "Consulta Externa / Endocrinología",
        "Registrar y consultar el cambio de estado de una cita (programada → "
        "atendida, cancelada, no asistió).",
        "Sí — UPDATE/SELECT sobre citas y cat_estado_cita en base operativa.",
        "No",
    ),
    (
        "Consulta Externa / Endocrinología",
        "Medir cumplimiento de la agenda: citas atendidas frente a "
        "programadas, canceladas y no asistidas, por médico y periodo.",
        "Sí — conteos puntuales del periodo actual con SELECT en PostgreSQL.",
        "Sí — series históricas, tasas y tendencias con agregación ETL en ClickHouse.",
    ),
    (
        "Consulta Externa / Endocrinología",
        "Contrastar el perfil metabólico (glucosa, HbA1c, BMI) de pacientes "
        "atendidos con la población de referencia de su clínica.",
        "No",
        "Sí — estadísticas y cruces dimensionales; más complejo que un SELECT directo.",
    ),
    (
        "Admisiones / Registro de Pacientes",
        "Localizar un paciente por código, nombre o documento para agendar "
        "cita o validar datos demográficos.",
        "Sí — SELECT sobre pacientes y catálogos en PostgreSQL.",
        "No",
    ),
    (
        "Admisiones / Registro de Pacientes",
        "Mantener el padrón operativo alineado a la clínica de adscripción "
        "y al médico de referencia.",
        "Sí — altas/consultas transaccionales en tablas operativas.",
        "No",
    ),
    (
        "Admisiones / Registro de Pacientes",
        "Gestionar el padrón analítico masivo (tamizajes, variables clínicas) "
        "para estudios de cohorte y seguimiento poblacional.",
        "No",
        "Sí — carga y consulta sobre diabetes_clinical con ETL/ELT.",
    ),
    (
        "Admisiones / Registro de Pacientes",
        "Cruzar identidad del paciente operativo (PostgreSQL) con su historial "
        "de variables clínicas en analítica.",
        "Sí — lectura del paciente en BDR operativa.",
        "Sí — join analítico en ClickHouse tras sincronización/ETL.",
    ),
    (
        "Gestión Clínica / Inteligencia de Datos",
        "Listar y filtrar registros clínicos individuales con paginación "
        "para revisión detallada.",
        "No",
        "Sí — consultas analíticas con JOINs a dimensiones en ClickHouse.",
    ),
    (
        "Gestión Clínica / Inteligencia de Datos",
        "Explorar el dataset con filtros cruzados (género, ubicación, edad, "
        "diabetes, hipertensión, fumado, año).",
        "No",
        "Sí — agregaciones y transformaciones vía capa OLAP/ETL.",
    ),
    (
        "Gestión Clínica / Inteligencia de Datos",
        "Generar gráficas de distribución por edad, ubicación y tipo de "
        "diabetes para apoyo a decisiones tácticas.",
        "No",
        "Sí — GROUP BY y materialización en BD columnar.",
    ),
    (
        "Gestión Clínica / Inteligencia de Datos",
        "Permitir alta, eliminación masiva y recarga controlada del dataset "
        "clínico desde la aplicación.",
        "No",
        "Sí — operaciones masivas y pipeline de carga (ETL) hacia ClickHouse.",
    ),
    (
        "Epidemiología / Calidad Clínica",
        "Conocer la distribución de pacientes por tipo de diabetes, rango "
        "de edad, género y región geográfica.",
        "No",
        "Sí — agregaciones multidimensionales en ClickHouse.",
    ),
    (
        "Epidemiología / Calidad Clínica",
        "Monitorear indicadores de riesgo metabólico por año y región "
        "(umbrales de HbA1c, glucosa, BMI).",
        "No",
        "Sí — reglas de transformación en ETL + agregaciones temporales/geo.",
    ),
    (
        "Epidemiología / Calidad Clínica",
        "Identificar cohortes de riesgo (prediabetes, hipertensión asociada) "
        "para programas de prevención.",
        "No",
        "Sí — informes compuestos con métricas derivadas.",
    ),
    (
        "Epidemiología / Calidad Clínica",
        "Validar consistencia de catálogos demográficos usados en analítica "
        "(ubicación, raza, rangos de edad, años).",
        "Sí — consulta de catálogos operativos en PostgreSQL cuando aplica.",
        "Sí — mantenimiento de dimensiones en ClickHouse vía ETL/sync.",
    ),
    (
        "Administración de Clínicas y Médicos",
        "Administrar clínicas y médicos (alta, edición, baja) con reglas "
        "de negocio (no eliminar si hay pacientes asignados).",
        "Sí — CRUD transaccional en PostgreSQL + sync hacia dimensiones.",
        "No",
    ),
    (
        "Administración de Clínicas y Médicos",
        "Reportar cuántos pacientes del padrón analítico tiene asignada "
        "cada clínica y cada médico.",
        "No",
        "Sí — COUNT por dim_clinica/dim_medico en ClickHouse.",
    ),
    (
        "Administración de Clínicas y Médicos",
        "Asegurar que los nombres de clínicas y médicos en dashboards "
        "coincidan con los maestros operativos.",
        "Sí — fuente de verdad en PostgreSQL (lectura simple).",
        "Sí — dim_clinica/dim_medico en ClickHouse vía ETL (operativo_sync).",
    ),
    (
        "Infraestructura Hospitalaria",
        "Consultar inventario de hospitales, sucursales, consultorios y "
        "camas con su estado (disponible, ocupada, etc.).",
        "Sí — SELECT sobre tablas de infraestructura en PostgreSQL.",
        "No",
    ),
    (
        "Infraestructura Hospitalaria",
        "Registrar nuevas sedes, consultorios y camas desde la consola "
        "de administración.",
        "Sí — INSERT transaccional en PostgreSQL.",
        "No",
    ),
    (
        "Infraestructura Hospitalaria",
        "Analizar ocupación histórica de camas y relación con demanda "
        "de citas por sucursal.",
        "Sí — snapshot operativo del día (conteos simples).",
        "Sí — series agregadas y proyección con ETL hacia columnar.",
    ),
    (
        "Tecnología / Seguridad de la Información",
        "Revisar intentos de login fallidos, sesiones activas y eventos "
        "relevantes de autenticación.",
        "Sí — SELECT sobre intentos_login, sesiones_usuario, auditoria_log.",
        "No",
    ),
    (
        "Tecnología / Seguridad de la Información",
        "Restringir vistas por rol (admin, médico, analista) y por clínica "
        "del médico autenticado.",
        "Sí — lógica de aplicación + consultas filtradas en BDR/CH.",
        "Sí — filtros analíticos por clínica en consultas compuestas al dashboard.",
    ),
    (
        "Tecnología / Datos e Integración",
        "Extraer maestros operativos (clínicas, médicos) y cargarlos en "
        "dimensiones analíticas.",
        "Sí — extract con SELECT desde PostgreSQL.",
        "Sí — transform/load en ClickHouse; orquestación Airflow.",
    ),
    (
        "Tecnología / Datos e Integración",
        "Ejecutar el pipeline clínico completo: extract (CSV/staging) → "
        "transform (dimensiones, hechos) → load (ClickHouse).",
        "No",
        "Sí — proceso ETL/ELT; no equivale a un SELECT operativo.",
    ),
    (
        "Tecnología / Datos e Integración",
        "Programar recargas, reintentos y validaciones de calidad de datos "
        "en el lote analítico.",
        "No",
        "Sí — tareas Airflow (quality checks, notify, dependencias DAG).",
    ),
    (
        "Tecnología / Datos e Integración",
        "Mantener trazabilidad entre cambios operativos (CRUD clínica/médico) "
        "y lo que ve el usuario en Dashboard y Análisis.",
        "Sí — registro del cambio en PostgreSQL.",
        "Sí — sync_operativo_ch / ETL hacia dim_clinica y dim_medico.",
    ),
    (
        "Análisis y Reporting",
        "Exportar o consultar totales de registros clínicos bajo filtros "
        "para informes internos.",
        "No",
        "Sí — agregaciones sobre diabetes_clinical.",
    ),
    (
        "Análisis y Reporting",
        "Comparar un paciente concreto con la distribución de su cohorte "
        "(edad, ubicación, tipo de diabetes).",
        "No",
        "Sí — consultas compuestas paciente vs población en ClickHouse.",
    ),
    (
        "Análisis y Reporting",
        "Actualizar dimensiones analíticas (ubicación, raza, año) desde "
        "la interfaz de Dimensiones.",
        "No",
        "Sí — escritura en dimensiones CH; puede complementarse con "
        "catálogos operativos en PG cuando corresponda.",
    ),
]


FONT = "Times New Roman"
SIZE_TITLE = 16   # como Subnetting.docx
SIZE_HEADING = 14
SIZE_BODY = 12
SIZE_TABLE = 10


def _set_run_font(run, size=SIZE_BODY, bold=False, color=None):
    run.font.name = FONT
    rPr = run._element.get_or_add_rPr()
    rFonts = rPr.get_or_add_rFonts()
    rFonts.set(qn("w:ascii"), FONT)
    rFonts.set(qn("w:hAnsi"), FONT)
    rFonts.set(qn("w:eastAsia"), FONT)
    rFonts.set(qn("w:cs"), FONT)
    run.font.size = Pt(size)
    run.bold = bold
    if color:
        run.font.color.rgb = color


def _set_doc_defaults(doc):
    """Tipografía por defecto = Times New Roman 12 (estilo Subnetting.docx)."""
    style = doc.styles["Normal"]
    style.font.name = FONT
    style.font.size = Pt(SIZE_BODY)
    rPr = style.element.get_or_add_rPr()
    rFonts = rPr.get_or_add_rFonts()
    rFonts.set(qn("w:ascii"), FONT)
    rFonts.set(qn("w:hAnsi"), FONT)
    rFonts.set(qn("w:eastAsia"), FONT)
    rFonts.set(qn("w:cs"), FONT)


def add_centered(doc, text, *, size=SIZE_BODY, bold=False, space_after=6, space_before=0):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    pf = p.paragraph_format
    pf.space_after = Pt(space_after)
    pf.space_before = Pt(space_before)
    pf.line_spacing = 1.15
    lines = text.split("\n")
    for i, line in enumerate(lines):
        run = p.add_run(line)
        _set_run_font(run, size=size, bold=bold)
        if i < len(lines) - 1:
            run.add_break()
    return p


def add_para(doc, text, *, size=SIZE_BODY, bold=False, space_after=8, first_line=True):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    pf = p.paragraph_format
    pf.space_after = Pt(space_after)
    pf.line_spacing_rule = WD_LINE_SPACING.ONE_POINT_FIVE
    if first_line:
        pf.first_line_indent = Inches(0.3)
    run = p.add_run(text)
    _set_run_font(run, size=size, bold=bold)
    return p


def add_bullet(doc, text, size=SIZE_BODY):
    p = doc.add_paragraph(text, style="List Bullet")
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    for run in p.runs:
        _set_run_font(run, size=size)
    p.paragraph_format.space_after = Pt(4)
    return p


def add_heading_styled(doc, text, level=1):
    """Apartados como en Subnetting: Times New Roman 14 pt negrita, sin color."""
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    pf = p.paragraph_format
    pf.space_before = Pt(14 if level == 1 else 10)
    pf.space_after = Pt(8)
    run = p.add_run(text)
    size = SIZE_HEADING if level <= 2 else SIZE_BODY
    _set_run_font(run, size=size, bold=True)
    return p


def add_table(doc, headers, rows, col_widths=None):
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    hdr = table.rows[0].cells
    for i, text in enumerate(headers):
        hdr[i].text = ""
        p = hdr[i].paragraphs[0]
        run = p.add_run(text)
        _set_run_font(run, size=SIZE_TABLE, bold=True)
    for row_data in rows:
        cells = table.add_row().cells
        for i, text in enumerate(row_data):
            cells[i].text = ""
            p = cells[i].paragraphs[0]
            run = p.add_run(str(text))
            _set_run_font(run, size=SIZE_TABLE - 1)
    if col_widths:
        for row in table.rows:
            for i, w in enumerate(col_widths):
                row.cells[i].width = Inches(w)
    doc.add_paragraph()
    return table


def add_caratula(doc):
    """Carátula al estilo tipográfico de Subnetting.docx (TNR, título centrado)."""
    for _ in range(3):
        doc.add_paragraph()

    add_centered(doc, "UNIVERSIDAD TÉCNICA ESTATAL DE QUEVEDO", size=SIZE_TITLE, bold=True, space_after=4)
    add_centered(doc, "Facultad de Ciencias de la Ingeniería", size=SIZE_BODY, bold=False, space_after=2)
    add_centered(doc, "Carrera de Software", size=SIZE_BODY, bold=False, space_after=2)
    add_centered(doc, "Construcción del Software — Nivel 6, Paralelo A", size=SIZE_BODY, bold=False, space_after=18)

    add_centered(
        doc,
        "Informe técnico",
        size=SIZE_TITLE,
        bold=True,
        space_after=8,
    )
    add_centered(
        doc,
        "Transición de la fase operativa a la fase táctica",
        size=SIZE_HEADING,
        bold=True,
        space_after=6,
    )
    add_centered(
        doc,
        "Objetivos tácticos, informes simples y compuestos,\n"
        "y pipeline ETL/ELT hacia base de datos columnar\n"
        "(Apache Airflow + ClickHouse)",
        size=SIZE_BODY,
        bold=False,
        space_after=18,
    )

    add_centered(doc, "Proyecto", size=SIZE_BODY, bold=True, space_after=2)
    add_centered(doc, "DiabetCare S.A.", size=SIZE_HEADING, bold=True, space_after=4)
    add_centered(
        doc,
        "Plataforma de gestión e inteligencia clínica para pacientes diabéticos",
        size=SIZE_BODY,
        bold=False,
        space_after=24,
    )

    add_centered(doc, "Autor", size=SIZE_BODY, bold=True, space_after=2)
    add_centered(doc, "Vicuña Pino Ariosto Eugenio", size=SIZE_BODY, bold=False, space_after=16)

    add_centered(doc, "Quevedo — Ecuador", size=SIZE_BODY, bold=False, space_after=2)
    add_centered(doc, "Julio 2026", size=SIZE_BODY, bold=False, space_after=2)

    doc.add_page_break()



def main():
    doc = Document()
    _set_doc_defaults(doc)
    # Márgenes 1" como Subnetting.docx
    section = doc.sections[0]
    section.top_margin = Inches(1)
    section.bottom_margin = Inches(1)
    section.left_margin = Inches(1)
    section.right_margin = Inches(1)

    add_caratula(doc)

    # ── 1. Introducción ──
    add_heading_styled(doc, "1. Introducción y justificación", 1)
    add_para(
        doc,
        "DiabetCare S.A. es una plataforma web orientada a la gestión operativa "
        "y al análisis clínico de pacientes con diabetes. Durante la fase "
        "operativa se consolidaron los procesos transaccionales del día a día: "
        "autenticación con roles, mantenimiento de clínicas y médicos, agenda "
        "de citas (programar y confirmar atención), padrón operativo de "
        "pacientes e inventario de infraestructura hospitalaria. Estos procesos "
        "viven de forma natural en una base de datos relacional (BDR), porque "
        "exigen integridad referencial, actualizaciones frecuentes y tiempos "
        "de respuesta bajos por registro.",
    )
    add_para(
        doc,
        "Al cerrar esa fase, DiabetCare avanza a la fase táctica. Ya no "
        "basta con registrar transacciones: cada jefe de departamento necesita "
        "objetivos medibles de dirección y control, expresados como informes. "
        "Algunos de esos informes se obtienen con consultas simples sobre la "
        "BDR; otros requieren agregaciones, cruces multidimensionales y "
        "transformaciones de datos. Para estos últimos se deja de depender "
        "solo de la BDR y se incorpora una base de datos columnar alimentada "
        "por un proceso ETL/ELT orquestado con Apache Airflow.",
    )
    add_para(
        doc,
        "En este documento se documentan (i) los objetivos tácticos por "
        "departamento, (ii) la clasificación de cada objetivo como informe "
        "simple o compuesto, (iii) qué reportes permanecen en PostgreSQL y "
        "cuáles migran a ClickHouse, y (iv) el diseño del pipeline ETL "
        "alineado con el sistema ya implementado.",
    )

    # ── 2. Objetivos ──
    add_heading_styled(doc, "2. Objetivos del informe", 1)
    add_heading_styled(doc, "2.1 Objetivo general", 2)
    add_para(
        doc,
        "Formalizar la transición de DiabetCare desde una arquitectura "
        "predominantemente operativa (OLTP) hacia una arquitectura híbrida "
        "OLTP + OLAP, identificando los informes tácticos y su fuente de datos "
        "(BDR o BD columnar) mediante un proceso ETL orquestado.",
    )
    add_heading_styled(doc, "2.2 Objetivos específicos", 2)
    for item in [
        "Mapear los departamentos funcionales de la plataforma y sus objetivos tácticos.",
        "Clasificar cada objetivo como informe simple o informe compuesto.",
        "Justificar qué consultas permanecen en PostgreSQL y cuáles se resuelven en ClickHouse.",
        "Diseñar el flujo ETL/ELT (extract–transform–load) y su orquestación con Airflow.",
        "Documentar la sincronización de maestros operativos hacia dimensiones analíticas.",
    ]:
        add_bullet(doc, item)

    # ── 3. Marco conceptual ──
    add_heading_styled(doc, "3. Marco conceptual", 1)
    add_heading_styled(doc, "3.1 Fase operativa vs fase táctica", 2)
    add_para(
        doc,
        "La fase operativa se centra en la ejecución correcta de transacciones: "
        "crear una cita, marcarla como atendida, autenticar un usuario, "
        "registrar una clínica. El valor aquí es la consistencia y la "
        "disponibilidad inmediata del dato unitario.",
    )
    add_para(
        doc,
        "La fase táctica se centra en el control gerencial del departamento: "
        "tendencias, tasas, distribuciones, comparaciones entre clínicas o "
        "periodos. El valor aquí es la capacidad de transformar muchos "
        "registros en indicadores accionables para jefes de área.",
    )
    add_heading_styled(doc, "3.2 Informe simple", 2)
    add_para(
        doc,
        "Se considera informe simple aquel que puede obtenerse desde la "
        "base de datos operativa (PostgreSQL en DiabetCare) mediante "
        "consultas SELECT —con JOINs acotados cuando haga falta— sin pasar "
        "por agregaciones masivas ni por un pipeline ETL/ELT. Es el caso "
        "análogo a un listado de ventas por vendedor: el dato ya está en "
        "las tablas transaccionales y basta consultarlo. Ejemplos en la "
        "plataforma: agenda de citas del día, listado de clínicas y médicos, "
        "búsqueda de paciente, inventario de camas, usuarios por rol, "
        "auditoría de accesos del periodo.",
    )
    add_heading_styled(doc, "3.3 Informe compuesto", 2)
    add_para(
        doc,
        "Un informe compuesto requiere agregación, transformación de datos "
        "y, en general, apoyarse en procesos ETL o ELT hacia la base "
        "columnar (ClickHouse). Es más complejo que un SELECT directo sobre "
        "la operativa: implica COUNT/AVG/GROUP BY sobre grandes volúmenes, "
        "cruces con dimensiones, métricas derivadas y, muchas veces, "
        "orquestación con Airflow. Ejemplos: dashboard ejecutivo, "
        "distribuciones por región y año, análisis con filtros cruzados, "
        "recarga masiva del dataset clínico.",
    )
    add_heading_styled(doc, "3.4 Un objetivo puede exigir ambos tipos de informe", 2)
    add_para(
        doc,
        "Un mismo objetivo táctico no se limita a ser solo simple o solo "
        "compuesto. Puede requerir informes simples, compuestos, o ambos a "
        "la vez —e incluso más de un informe de cada tipo— según lo que el "
        "jefe de departamento necesite para dirigir y controlar su área. "
        "Por ejemplo, el cumplimiento de citas puede apoyarse en un listado "
        "operativo del día (simple) y, además, en tasas históricas agregadas "
        "(compuesto). En la tabla de la sección 5 se marca Sí en una o en "
        "ambas columnas cuando corresponda.",
    )
    add_heading_styled(doc, "3.5 BDR vs BD columnar", 2)
    add_para(
        doc,
        "PostgreSQL (BDR) está optimizada para OLTP: filas completas, "
        "actualizaciones, claves foráneas y transacciones ACID. ClickHouse "
        "(BD columnar) está optimizada para OLAP: lectura de columnas "
        "específicas, compresión y agregaciones sobre volúmenes grandes. "
        "Mantener ambos motores —y no forzar la BDR a responder consultas "
        "analíticas pesadas— es una decisión de arquitectura que reduce "
        "latencia táctica y protege el rendimiento operativo.",
    )

    # ── 4. Arquitectura ──
    add_heading_styled(doc, "4. Arquitectura actual de DiabetCare", 1)
    add_para(
        doc,
        "El sistema implementado adopta una arquitectura híbrida de dos "
        "capas de persistencia, expuestas por una aplicación Flask + Jinja2:",
    )
    add_bullet(
        doc,
        "Capa operativa (PostgreSQL): usuarios, roles, clínicas, médicos, "
        "citas y estados (PROG/ATEN/CANC/NOAS), pacientes operativos, "
        "infraestructura (hospitales, sucursales, consultorios, camas), "
        "auditoría de login y sesiones.",
    )
    add_bullet(
        doc,
        "Capa táctica/analítica (ClickHouse): tabla de hechos "
        "diabetes_clinical y dimensiones (género, ubicación, raza, rango "
        "de edad, clínica, médico, tipo de diabetes, niveles de glucosa/"
        "BMI/HbA1c, año, etc.). Consumida por Dashboard, Registros, "
        "Análisis, Gestión masiva de pacientes y Dimensiones.",
    )
    add_bullet(
        doc,
        "Capa de integración: scripts de extracción/transformación/carga "
        "(P5_pipeline_etl) y sincronización de maestros "
        "(operativo_sync / sync_operativo_ch), orquestables con Airflow.",
    )
    add_para(
        doc,
        "Módulos activos en la interfaz alineados a esta arquitectura: "
        "Dashboard, Registros, Análisis, Citas, Pacientes, Dimensiones, "
        "Clínicas, Médicos e Infraestructura. Los módulos fuera del alcance "
        "táctico inmediato (laboratorio, farmacia, seguros, etc.) no entran "
        "en la matriz de objetivos de este informe.",
    )

    # ── 5. Tabla ──
    add_heading_styled(
        doc, "5. Tabla de objetivos tácticos por departamento", 1
    )
    add_para(
        doc,
        "En la tabla siguiente se listan los objetivos tácticos por "
        "departamento relevantes para DiabetCare. No existe un tope "
        "artificial de filas: se incluyen todos los que aportan dirección "
        "y control en la fase táctica. Las columnas «¿Es un informe simple?» "
        "y «¿Es un informe compuesto?» son independientes: un objetivo puede "
        "marcar Sí en una, en la otra o en ambas.",
        first_line=False,
    )
    add_table(
        doc,
        [
            "DEPARTAMENTO",
            "OBJETIVOS TÁCTICOS",
            "¿ES UN INFORME SIMPLE?",
            "¿ES UN INFORME COMPUESTO?",
        ],
        TABLE_ROWS,
        col_widths=[1.4, 2.6, 1.5, 1.7],
    )

    # ── 6. Análisis BDR vs Columnar ──
    add_heading_styled(
        doc, "6. Identificación de origen: BDR vs BD columnar", 1
    )
    add_para(
        doc,
        "Para cada objetivo táctico se indicó si el informe asociado es "
        "simple (consulta operativa), compuesto (ETL/ELT + columnar), o "
        "ambos. A continuación se resume la decisión de diseño en "
        "DiabetCare.",
    )

    add_heading_styled(doc, "6.1 Informes que permanecen en PostgreSQL (BDR)", 2)
    add_para(
        doc,
        "Se mantienen en la BDR los listados operativos que el jefe de "
        "departamento necesita para controlar el día a día, sin agregaciones "
        "históricas pesadas:",
        first_line=False,
    )
    for item in [
        "Clínicas y médicos activos; asignación médico–clínica.",
        "Agenda de citas por estado (programada, atendida, cancelada, no asistió).",
        "Búsqueda de paciente operativo para agendar o confirmar atención.",
        "Inventario de hospitales, sucursales, consultorios y camas.",
        "Auditoría de intentos de login y sesiones de usuario.",
        "Catálogos mínimos asociados al padrón operativo (género, ubicación, raza).",
    ]:
        add_bullet(doc, item)
    add_para(
        doc,
        "Criterio: si la consulta se responde con SELECT/JOIN sobre pocas "
        "tablas y el resultado es un listado o un conteo puntual del día, "
        "su fuente es la BDR. Forzar estos listados a pasar por ETL "
        "añadiría latencia innecesaria.",
    )

    add_heading_styled(doc, "6.2 Informes que se resuelven en ClickHouse (columnar)", 2)
    add_para(
        doc,
        "Se mueven a la BD columnar —vía pipeline ETL— todos los objetivos "
        "que dependen de volumen, agregación o transformación:",
        first_line=False,
    )
    for item in [
        "Dashboard ejecutivo (totales, hipertensión, prediabetes, top clínicas/médicos).",
        "Distribuciones por edad, ubicación geográfica y tipo de diabetes (gráficas).",
        "Análisis exploratorio con filtros cruzados y comparación paciente vs población.",
        "Indicadores de riesgo metabólico por año y región.",
        "Gestión masiva del dataset clínico (alta/eliminación masiva, recargas).",
        "Dimensiones analíticas usadas como ejes de slice-and-dice.",
        "Tasas históricas de cumplimiento de citas y ocupación proyectada (agregados).",
    ]:
        add_bullet(doc, item)
    add_para(
        doc,
        "Criterio: si el informe necesita COUNT/AVG/GROUP BY sobre decenas o "
        "cientos de miles de filas, o cruces con varias dimensiones, su "
        "fuente es la BD columnar. La BDR deja de ser el motor de ese "
        "reporte, aunque pueda ser el origen del extract.",
    )

    add_table(
        doc,
        ["Tipo de informe", "Motor", "Ejemplo DiabetCare", "Justificación"],
        [
            (
                "Simple",
                "PostgreSQL",
                "Citas programadas del médico X",
                "Consulta transaccional, baja cardinalidad",
            ),
            (
                "Simple",
                "PostgreSQL",
                "Camas disponibles por sucursal",
                "Estado actual, sin serie histórica",
            ),
            (
                "Compuesto",
                "ClickHouse",
                "Pacientes diabéticos por región y año",
                "Agregación + transformación dimensional",
            ),
            (
                "Compuesto",
                "ClickHouse",
                "% hipertensos por clínica",
                "KPI sobre hechos masivos",
            ),
            (
                "Híbrido",
                "PG → ETL → CH",
                "Maestros clínica/médico en dashboard",
                "Origen BDR; consumo analítico columnar",
            ),
        ],
        col_widths=[1.2, 1.2, 2.4, 2.4],
    )

    # ── 7. Pipeline ETL ──
    add_heading_styled(
        doc, "7. Diseño del proceso ETL/ELT orquestado con Airflow", 1
    )
    add_para(
        doc,
        "El procesamiento hacia la BD columnar se organizó como un pipeline "
        "ETL orquestado con Airflow. En DiabetCare el flujo reutiliza los "
        "componentes ya disponibles en P5_pipeline_etl y la sincronización "
        "operativa hacia ClickHouse.",
    )

    add_heading_styled(doc, "7.1 Etapas del pipeline", 2)
    add_para(
        doc,
        "Extract (E). Se extraen dos familias de orígenes: (a) datos clínicos "
        "masivos (CSV/origen tipo PocketBase u otro staging) que alimentan "
        "el hecho diabetes_clinical; (b) maestros operativos desde PostgreSQL "
        "(clínicas, médicos, y a futuro agregados de citas). La extracción "
        "es incremental cuando el origen lo permite (por fecha o id).",
        first_line=False,
    )
    add_para(
        doc,
        "Transform (T). Se normalizan catálogos a dimensiones (género, "
        "ubicación, raza, rangos de edad, niveles de glucosa/BMI/HbA1c, "
        "tipo de diabetes, año). Se calculan campos derivados (categoría de "
        "riesgo, flags de hipertensión/prediabetes) y se validan tipos y "
        "rangos. Los formatos intermedios (p. ej. Parquet) permiten "
        "reprocesar sin volver a golpear el origen.",
        first_line=False,
    )
    add_para(
        doc,
        "Load (L) / ELT. La carga hacia ClickHouse inserta hechos y "
        "dimensiones en el esquema diabetcare. En algunos pasos se aplica "
        "ELT ligero: se carga primero y se completan transformaciones "
        "analíticas dentro del motor columnar (más eficiente para agregados).",
        first_line=False,
    )

    add_heading_styled(doc, "7.2 Orquestación con Apache Airflow", 2)
    add_para(
        doc,
        "Airflow modela el pipeline como un DAG (Directed Acyclic Graph) con "
        "tareas dependientes. Una propuesta de DAG diaria/nocturna para "
        "DiabetCare es:",
        first_line=False,
    )
    for item in [
        "task_extract_clinical — extrae lote clínico (CSV/API/staging).",
        "task_extract_masters_pg — lee clinicas y medicos desde PostgreSQL.",
        "task_transform_dimensions — construye/actualiza dimensiones.",
        "task_transform_facts — limpia y enriquece diabetes_clinical.",
        "task_load_clickhouse — inserta hechos y dimensiones.",
        "task_sync_operativo_ch — asegura que dim_clinica/dim_medico reflejen la BDR.",
        "task_quality_checks — valida conteos, nulos críticos y rangos clínicos.",
        "task_notify — alerta a TI si falla alguna tarea (reintentos Airflow).",
    ]:
        add_bullet(doc, item)
    add_para(
        doc,
        "Dependencias típicas: extract → transform → load → quality. "
        "La sincronización de maestros puede correr en paralelo al extract "
        "clínico, pero debe completar antes del load que alimenta el "
        "dashboard (JOINs con dim_clinica/dim_medico).",
    )

    add_heading_styled(doc, "7.3 Flujo lógico (resumen)", 2)
    add_para(
        doc,
        "Flujo resumido: (1) PostgreSQL aporta maestros operativos vía extract; "
        "(2) el origen clínico/CSV aporta el lote de hechos; (3) ambas ramas "
        "entran a Transform (dimensiones + hechos enriquecidos); (4) Load "
        "persiste en ClickHouse; (5) Flask consume Dashboard, Análisis y "
        "Dimensiones desde la BD columnar. Los informes simples no atraviesan "
        "este pipeline: la aplicación consulta PostgreSQL en tiempo real. "
        "Los informes compuestos sí: consumen el resultado materializado en "
        "ClickHouse.",
        first_line=False,
    )

    # ── 8. Detalle por departamento ──
    add_heading_styled(doc, "8. Análisis por departamento", 1)

    add_heading_styled(doc, "8.1 Dirección General", 2)
    add_para(
        doc,
        "El objetivo táctico principal es visibilidad institucional. El "
        "panel ejecutivo (totales, hipertensión, prediabetes, clínicas con "
        "mayor carga) es informe compuesto: sin ETL y sin columnar, "
        "recorrer cientos de miles de filas en PostgreSQL degradaría el "
        "OLTP. En cambio, el listado de clínicas/médicos/usuarios es "
        "informe simple y permanece en la BDR.",
    )

    add_heading_styled(doc, "8.2 Consulta Externa / Endocrinología", 2)
    add_para(
        doc,
        "El médico necesita, en el turno, la agenda (simple, BDR) y poder "
        "confirmar la cita como atendida (transacción UPDATE de estado). "
        "El jefe de consulta, en cambio, necesita tasas de cumplimiento y "
        "perfiles clínicos promedio: eso implica agregar estados a lo largo "
        "del tiempo y cruzarlos con hechos clínicos → informe compuesto → "
        "ClickHouse vía ETL.",
    )

    add_heading_styled(doc, "8.3 Admisiones / Registro", 2)
    add_para(
        doc,
        "La búsqueda de un paciente para agendar es operativa (simple). El "
        "padrón analítico masivo (tamizajes, variables clínicas) es táctico "
        "(compuesto). Mezclar ambos en un solo motor fue descartado: se "
        "separan responsabilidades BDR/columnar.",
    )

    add_heading_styled(doc, "8.4 Epidemiología / Calidad", 2)
    add_para(
        doc,
        "Este departamento es el mayor consumidor de informes compuestos: "
        "distribuciones, indicadores de riesgo, filtros cruzados. Toda su "
        "capa de reporting se diseña sobre ClickHouse y dimensiones "
        "mantenidas por el pipeline.",
    )

    add_heading_styled(doc, "8.5 Infraestructura", 2)
    add_para(
        doc,
        "El inventario actual es simple (BDR). La ocupación histórica y "
        "proyecciones de capacidad son compuestos (columnar), porque "
        "requieren series temporales y cruce con demanda de citas.",
    )

    add_heading_styled(doc, "8.6 Tecnología / Datos / Seguridad", 2)
    add_para(
        doc,
        "Seguridad opera con auditorías del día (simple, BDR). Datos "
        "opera el pipeline: extract de maestros, transform, load, "
        "quality checks y sincronización PG→CH. Sin esta área, la fase "
        "táctica no tiene alimento confiable.",
    )

    # ── 9. Criterios de decisión ──
    add_heading_styled(doc, "9. Criterios de ingeniería aplicados", 1)
    for item in [
        "Separación de responsabilidades: OLTP no compite con OLAP en el mismo motor.",
        "Fuente de verdad operativa en PostgreSQL; fuente de verdad analítica en ClickHouse.",
        "ETL como contrato entre capas: no se consulta la BDR para dashboards pesados.",
        "Airflow para reintentos, programación, dependencias y observabilidad del lote.",
        "Informes simples siguen en BDR para latencia baja y frescura inmediata.",
        "Informes compuestos se materializan en columnar para escalar el volumen clínico.",
        "Sincronización de maestros evita inconsistencias entre CRUD operativo y JOINs analíticos.",
    ]:
        add_bullet(doc, item)

    # ── 10. Conclusiones ──
    add_heading_styled(doc, "10. Conclusiones", 1)
    add_para(
        doc,
        "La transición a la fase táctica en DiabetCare no consiste en "
        "abandonar la base relacional, sino en delimitar su rol. La BDR "
        "sigue siendo el sistema de registro para citas, usuarios, "
        "infraestructura y maestros. La BD columnar, alimentada por "
        "ETL/ELT orquestado con Airflow, asume los objetivos tácticos que "
        "exigen agregación y transformación —es decir, los informes compuestos.",
    )
    add_para(
        doc,
        "La matriz departamento–objetivo–simple/compuesto de la sección 5 "
        "deja claro qué puede pedirse al sistema operativo y qué debe "
        "obtenerse del data warehouse columnar. Queda así una guía de "
        "implementación alineada al software real del proyecto.",
    )
    add_para(
        doc,
        "Como siguiente paso de ingeniería se recomienda formalizar el DAG "
        "de Airflow en el repositorio, parametrizar la ventana de extract "
        "incremental y añadir pruebas de calidad de datos como puerta de "
        "entrada antes de publicar métricas al Dashboard.",
    )

    # ── 11. Anexos ──
    add_heading_styled(doc, "11. Anexos técnicos", 1)
    add_heading_styled(doc, "11.1 Componentes relevantes del proyecto", 2)
    for item in [
        "PostgreSQL: capa operativa (init_operativo.py, init_hospital.py).",
        "ClickHouse: capa analítica (P5_pipeline_etl/clickhouse_*.py).",
        "Sync maestros: operativo_sync.py / sync_operativo_ch.py.",
        "Aplicación: Flask app.py — rutas Dashboard, Citas, Pacientes, Dimensiones, etc.",
        "Estados de cita: PROG (programada), ATEN (atendida), CANC, NOAS.",
    ]:
        add_bullet(doc, item)

    add_heading_styled(doc, "11.2 Glosario", 2)
    for item in [
        "OLTP: procesamiento de transacciones en línea (operativo).",
        "OLAP: procesamiento analítico en línea (táctico/estratégico).",
        "ETL: Extract, Transform, Load.",
        "ELT: Extract, Load, Transform (transformación en el destino).",
        "DAG: grafo acíclico dirigido de tareas en Airflow.",
        "Dimensión: tabla descriptiva que contextualiza hechos (ubicación, año, etc.).",
        "Hecho: tabla de métricas/medidas (diabetes_clinical).",
    ]:
        add_bullet(doc, item)

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    try:
        doc.save(str(OUTPUT))
        print(f"Generado: {OUTPUT}")
    except PermissionError:
        doc.save(str(OUTPUT_ALT))
        print(f"Archivo anterior abierto; generado: {OUTPUT_ALT}")
        print("Cierra el Word anterior y vuelve a abrir este.")


if __name__ == "__main__":
    main()
