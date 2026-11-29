"""
Genera documentación completa de DiabetCare (Word) en Descargas.

Uso:
  python generate_documentacion_app.py
"""

from __future__ import annotations
if __package__ in (None, ""):  # ejecución directa (python docs/generadores/generate_documentacion_app.py): carpetas del proyecto
    import sys as _sys, pathlib as _pl
    _sys.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))
    import _rutas  # noqa: E402,F401


from datetime import date
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml.ns import qn
from docx.shared import Inches, Pt

from informes import CATALOGO

OUTPUT = Path.home() / "Downloads" / "DiabetCare_Documentacion_Implementacion_Completa.docx"

FONT = "Times New Roman"
SIZE_TITLE = 18
SIZE_HEADING = 14
SIZE_SUB = 12
SIZE_BODY = 11
SIZE_TABLE = 9


def _set_run_font(run, size=SIZE_BODY, bold=False):
    run.font.name = FONT
    rPr = run._element.get_or_add_rPr()
    rFonts = rPr.get_or_add_rFonts()
    rFonts.set(qn("w:ascii"), FONT)
    rFonts.set(qn("w:hAnsi"), FONT)
    run.font.size = Pt(size)
    run.bold = bold


def add_centered(doc, text, *, size=SIZE_BODY, bold=False):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(text)
    _set_run_font(run, size=size, bold=bold)
    return p


def add_para(doc, text, *, bold=False):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.ONE_POINT_FIVE
    run = p.add_run(text)
    _set_run_font(run, bold=bold)
    return p


def add_heading(doc, text, level=1):
    size = SIZE_HEADING if level == 1 else SIZE_SUB
    p = doc.add_paragraph()
    run = p.add_run(text)
    _set_run_font(run, size=size, bold=True)
    p.paragraph_format.space_before = Pt(10)
    p.paragraph_format.space_after = Pt(6)
    return p


def add_bullets(doc, items):
    for item in items:
        p = doc.add_paragraph(style="List Bullet")
        p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.ONE_POINT_FIVE
        run = p.add_run(item)
        _set_run_font(run)


def add_table(doc, headers, rows):
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    for i, h in enumerate(headers):
        table.rows[0].cells[i].text = h
        for run in table.rows[0].cells[i].paragraphs[0].runs:
            _set_run_font(run, size=SIZE_TABLE, bold=True)
    for row in rows:
        cells = table.add_row().cells
        for i, val in enumerate(row):
            cells[i].text = str(val)
            for run in cells[i].paragraphs[0].runs:
                _set_run_font(run, size=SIZE_TABLE)
    doc.add_paragraph()


def build_document() -> Document:
    doc = Document()
    for section in doc.sections:
        section.top_margin = Inches(1)
        section.bottom_margin = Inches(1)
        section.left_margin = Inches(1.1)
        section.right_margin = Inches(1.1)

    today = date.today().strftime("%d/%m/%Y")

    # ── Portada ──
    doc.add_paragraph()
    add_centered(doc, "DiabetCare S.A.", size=SIZE_TITLE, bold=True)
    add_centered(doc, "Documentación de implementación", size=SIZE_HEADING, bold=True)
    add_centered(doc, "Sistema de gestión clínica y análisis de datos de diabetes", size=SIZE_SUB)
    doc.add_paragraph()
    add_centered(doc, f"Fecha de generación: {today}")
    add_centered(doc, "Repositorio: diabetcare-spec")
    doc.add_page_break()

    # ── Índice ──
    add_heading(doc, "Índice", 1)
    indice = [
        "1. Resumen ejecutivo",
        "2. Arquitectura del sistema",
        "3. Autenticación, sesiones y seguridad",
        "4. Roles, permisos y control de acceso",
        "5. Modelo freemium / premium y suscripciones",
        "6. Módulos funcionales (detalle)",
        "7. Catálogo de rutas y endpoints",
        "8. Modelo de datos (PostgreSQL y ClickHouse)",
        "9. Pipeline ETL y orquestación Airflow",
        "10. Catálogo de informes tácticos",
        "11. Portal del paciente",
        "12. Scripts de inicialización y despliegue",
        "13. Pruebas automatizadas",
        "14. Interfaz de usuario y temas",
        "15. Credenciales de demostración",
        "16. Variables de entorno",
    ]
    add_bullets(doc, indice)
    doc.add_page_break()

    # ── 1. Resumen ──
    add_heading(doc, "1. Resumen ejecutivo", 1)
    add_para(
        doc,
        "DiabetCare S.A. es una aplicación web monolítica desarrollada en Flask que integra "
        "gestión clínica operativa (PostgreSQL) con un almacén analítico columnar (ClickHouse) "
        "para el seguimiento de pacientes con diabetes y comorbilidades asociadas. El sistema "
        "cubre el ciclo asistencial: registro de pacientes, agenda de citas, historias clínicas, "
        "recetas con control de alergias, análisis epidemiológico, informes tácticos por "
        "departamento, facturación por suscripción y un portal dedicado al paciente."
    )
    add_para(
        doc,
        "La aplicación implementa control de acceso basado en roles (RBAC) con permisos granulares "
        "por módulo y acción, auditoría de sesiones e intentos de login, y un modelo comercial "
        "freemium donde módulos básicos son gratuitos y los analíticos requieren licencia activa. "
        "Un pipeline ETL sincroniza maestros operativos hacia ClickHouse y puede orquestarse "
        "mediante Apache Airflow en Docker."
    )
    add_bullets(doc, [
        "Punto de entrada: app.py (Flask, ~6.800 líneas, todas las rutas en un solo archivo).",
        "Autenticación: auth.py con Flask-Login, usuarios en PostgreSQL.",
        "Informes: informes.py con 33 informes tácticos catalogados.",
        "Sincronización PG→CH: operativo_sync.py y sync_operativo_ch.py.",
        "Plantillas: templates/ + P1–P4_dashboard/registros/pacientes/dimensiones.",
    ])

    # ── 2. Arquitectura ──
    add_heading(doc, "2. Arquitectura del sistema", 1)
    add_heading(doc, "2.1 Componentes", 2)
    add_table(doc, ["Capa", "Tecnología", "Función", "Archivos clave"], [
        ("Presentación", "HTML/Jinja2 + CSS/JS", "UI web, temas claro/oscuro, Chart.js", "templates/, static/"),
        ("Aplicación", "Flask + Flask-Login", "Rutas, lógica de negocio, sesiones", "app.py, auth.py"),
        ("Operativo", "PostgreSQL", "Pacientes, citas, RBAC, hospital, cobros", "config.py, init_*.py"),
        ("Analítico", "ClickHouse", "100k+ registros clínicos, dimensiones", "ch_config.py, P5_pipeline_etl/"),
        ("ETL scripts", "Python + pandas", "Carga inicial, registros sintéticos", "P5_pipeline_etl/*.py"),
        ("Orquestación", "Airflow 2.10 (Docker)", "Sync diario, QA post-carga", "P6_airflow/"),
        ("Contenedores", "Docker Compose", "ClickHouse y Airflow locales", "docker-compose.clickhouse.yaml"),
    ])
    add_heading(doc, "2.2 Flujo de datos", 2)
    add_para(
        doc,
        "PostgreSQL almacena la operación diaria: clínicas, médicos, pacientes, citas, "
        "diagnósticos, prescripciones, usuarios, roles y suscripciones. ClickHouse almacena "
        "el padrón analítico masivo (tabla de hechos diabetes_clinical y dimensiones). "
        "Al crear o editar clínicas/médicos en PostgreSQL, operativo_sync.py actualiza las "
        "dimensiones correspondientes en ClickHouse. El dashboard, registros clínicos, análisis "
        "e informes compuestos consultan ClickHouse; citas, recetas y portal consultan PostgreSQL."
    )
    add_bullets(doc, [
        "Dashboard (/): KPIs y gráficas desde ClickHouse.",
        "Pacientes (/pacientes): alta operativa en PG; puede vincularse a registro analítico.",
        "Registros (/registros): consulta paginada sobre diabetes_clinical (CH).",
        "Informes: mezcla PG, CH o enlaces a pantallas existentes según el informe.",
    ])

    # ── 3. Autenticación ──
    add_heading(doc, "3. Autenticación, sesiones y seguridad", 1)
    add_heading(doc, "3.1 Proceso de login", 2)
    add_bullets(doc, [
        "Ruta pública: GET/POST /login.",
        "authenticate() en auth.py valida usuario/contraseña con Werkzeug (hash en usuarios.password_hash).",
        "Se cargan roles desde usuario_rol + rol y permisos desde rol_permiso + permisos.",
        "Se consulta licencia activa (_consultar_licencia) para módulos premium.",
        "Se genera token de sesión aleatorio; su hash SHA-256 se guarda en sesiones_usuario.",
        "Se registra intento exitoso/fallido en intentos_login y evento en auditoria_log.",
        "before_request valida que la sesión siga activa (admin puede forzar cierre desde /auditoria).",
    ])
    add_heading(doc, "3.2 Registro público", 2)
    add_bullets(doc, [
        "/registro: auto-registro de médicos. Crea clínica personal, médico, usuario y rol medico.",
        "/registro-paciente: auto-registro de pacientes con código PAC. Crea usuario con rol paciente vinculado a id_paciente.",
        "Sin registro previo el paciente no puede iniciar sesión aunque exista en el padrón clínico.",
    ])
    add_heading(doc, "3.3 Decoradores y controles", 2)
    add_table(doc, ["Mecanismo", "Descripción"], [
        ("@login_required", "Exige sesión Flask-Login activa."),
        ("@role_required(...)", "Verifica que el usuario tenga al menos uno de los roles indicados."),
        ("@license_required", "Bloquea módulos premium sin licencia activa."),
        ("_gate_freemium()", "before_request que redirige rutas premium (/registros, /analisis, /informes, /dimensiones)."),
        ("has_perm('MODULO','ACCION')", "Verificación fina, p.ej. SUSCRIPCIONES_EDITAR."),
    ])

    # ── 4. Roles ──
    add_heading(doc, "4. Roles, permisos y control de acceso", 1)
    add_heading(doc, "4.1 Roles del sistema", 2)
    add_table(doc, ["Código", "Nombre", "Alcance"], [
        ("admin", "Administrador", "Acceso total; no requiere licencia de pago."),
        ("medico", "Médico", "Clínico; filtrado por id_clinica e id_medico en agenda y pacientes."),
        ("analista", "Analista de Datos", "Analítica e informes; licencia de staff sin pago."),
        ("admin_clinica", "Administrador de Clínica", "Gestión de sede y suscripción clínica."),
        ("paciente", "Paciente", "Solo portal /mi-salud."),
    ])
    add_para(doc, "Usuarios demo con roles combinados:", bold=True)
    add_bullets(doc, [
        "jefe / (contraseña en DEMO_JEFE_PASSWORD, .env) → medico + analista (vista clínica y analítica).",
        "clinica / (contraseña en DEMO_CLINICA_PASSWORD, .env) → admin_clinica (contacto de facturación de la clínica id=1).",
    ])
    add_heading(doc, "4.2 Sistema de permisos", 2)
    add_para(
        doc,
        "init_seguridad.py define 16 módulos con 4 acciones cada uno (CREAR, LEER, EDITAR, ELIMINAR), "
        "generando 64 permisos con patrón {MODULO}_{ACCION}. El menú dinámico muestra módulos "
        "donde el usuario tiene al menos {MODULO}_LEER."
    )
    add_table(doc, ["Módulo", "Descripción breve"], [
        ("dashboard", "Panel principal con KPIs."),
        ("registros", "Registros clínicos analíticos (CH)."),
        ("analisis", "Perfil clínico individual."),
        ("pacientes", "Gestión operativa de pacientes."),
        ("citas", "Agenda y estados de cita."),
        ("recetas", "Prescripciones y alergias."),
        ("dimensiones", "Catálogos analíticos CH."),
        ("informes", "33 informes tácticos."),
        ("clinicas", "CRUD de clínicas."),
        ("medicos", "CRUD de médicos."),
        ("infraestructura", "Hospitales, camas, consultorios."),
        ("suscripciones", "Planes, facturas, pagos."),
        ("portal_paciente", "Acceso portal Mi salud."),
        ("usuarios", "Gestión de cuentas."),
        ("roles", "Matriz de permisos."),
        ("auditoria", "Sesiones, login, bitácora."),
    ])
    add_heading(doc, "4.3 Matriz resumida rol → módulos", 2)
    add_table(doc, ["Rol", "Módulos con acceso principal"], [
        ("admin", "Todos los módulos (64 permisos)."),
        ("medico", "dashboard, registros*, analisis*, pacientes, citas, recetas, informes (LEER), suscripciones (LEER/EDITAR), portal (LEER/EDITAR)."),
        ("admin_clinica", "dashboard, registros*, pacientes, citas, informes (LEER), suscripciones (LEER/EDITAR/CREAR)."),
        ("analista", "dashboard, registros*, analisis*, dimensiones*, informes."),
        ("paciente", "portal_paciente (LEER/EDITAR)."),
    ])
    add_para(doc, "* Módulos marcados con asterisco requieren licencia premium activa (salvo admin/analista staff).")

    # ── 5. Freemium ──
    add_heading(doc, "5. Modelo freemium / premium y suscripciones", 1)
    add_heading(doc, "5.1 Módulos gratuitos vs premium", 2)
    add_table(doc, ["Tipo", "Módulos"], [
        ("Gratuitos (MODULOS_GRATIS)", "dashboard, pacientes, citas, recetas, suscripciones"),
        ("Premium (MODULOS_PREMIUM)", "registros, analisis, informes, dimensiones"),
    ])
    add_heading(doc, "5.2 Cuándo se otorga licencia", 2)
    add_bullets(doc, [
        "admin: siempre tiene acceso completo.",
        "analista (sin rol medico ni admin_clinica): staff analítico, sin pago.",
        "paciente puro: acceso al portal.",
        "Suscripción ACTIVA en plan_suscripcion: individual (id_medico/id_usuario) o clínica (id_clinica + destinatario='clinica').",
    ])
    add_heading(doc, "5.3 Planes de suscripción", 2)
    add_table(doc, ["Código", "Nombre", "Precio/mes", "Destinatario"], [
        ("CLINICA_BASICO", "Plan Clínica Básico", "$49", "clinica"),
        ("CLINICA_PRO", "Plan Clínica Pro", "$99", "clinica"),
        ("MEDICO_INDIVIDUAL", "Plan Médico Individual", "$19", "medico"),
    ])
    add_heading(doc, "5.4 Flujo de cobro (implementado)", 2)
    add_bullets(doc, [
        "Contratar plan: POST /suscripciones/contratar/<id_plan> (médico o admin_clinica).",
        "Emitir factura: admin genera factura_suscripcion en estado PENDIENTE.",
        "Declarar pago: usuario o admin → ESPERA_TRANSFERENCIA o ESPERA_EFECTIVO.",
        "Confirmar pago: admin → PAGADA y suscripción pasa a ACTIVA (licencia habilitada).",
        "Simulación demo: /suscripciones/simular-transferencia/<id> para pruebas rápidas.",
        "Config bancaria en config_cobro (demo: Banco Pichincha).",
    ])
    add_para(doc, "Estados de suscripción: ACTIVA, SUSPENDIDA, CANCELADA.")
    add_para(doc, "Estados de factura: PENDIENTE, ESPERA_TRANSFERENCIA, ESPERA_EFECTIVO, PAGADA, VENCIDA, ANULADA, RECHAZADA.")

    # ── 6. Módulos funcionales ──
    add_heading(doc, "6. Módulos funcionales (detalle)", 1)

    modulos = [
        ("6.1 Dashboard (/)", [
            "Muestra KPIs desde ClickHouse: total pacientes, % diabetes, % hipertensión, % enfermedad cardíaca.",
            "Gráficas: distribución por edad, top 15 ubicaciones, tipos de diabetes (Chart.js).",
            "Tarjetas de accesos rápidos según rol y licencia del usuario.",
            "Médicos ven datos filtrados por su clínica (clinic_filter_clause).",
            "Degradación elegante si ClickHouse no está disponible (métricas en 0/N/D).",
            "Banner freemium si el usuario está en plan gratuito.",
        ]),
        ("6.2 Gestión de pacientes (/pacientes)", [
            "Listado con búsqueda y filtros sobre tabla pacientes (PostgreSQL).",
            "Alta individual con datos demográficos, clínica, médico de referencia.",
            "Opción de invitación al portal: genera archivo en outbox_portal/ con instrucciones.",
            "Importación masiva (admin) y eliminación individual o masiva.",
            "Vinculación opcional a registro analítico CH vía id_registro_tamizaje.",
        ]),
        ("6.3 Registros clínicos (/registros)", [
            "Consulta paginada (100/página) sobre diabetcare.diabetes_clinical en ClickHouse.",
            "Filtros: género, diabetes, hipertensión, tabaquismo.",
            "Nombres sintéticos deterministas (nombres_pacientes.py) para privacidad.",
            "Recarga asíncrona del dataset: POST /reload desde URL configurable (DATASET_URL).",
            "Módulo premium; requiere licencia activa.",
        ]),
        ("6.4 Citas (/citas)", [
            "Agenda filtrada: médico ve solo sus citas (id_medico); admin ve todas.",
            "Estados (cat_estado_cita): PROG Programada, CONF Confirmada, ATEN Atendida, CANC Cancelada, NOAS No asistió.",
            "Crear cita: selección de paciente (AJAX /citas/buscar-pacientes), fecha, motivo; notifica al paciente.",
            "Cambio de estado: POST /citas/<id>/estado; atajo /citas/<id>/atender → ATEN.",
            "Portal paciente puede confirmar (CONF) o cancelar (CANC) citas PROG/CONF.",
        ]),
        ("6.5 Análisis clínico (/analisis)", [
            "Búsqueda de paciente por ID PG o id_paciente analítico CH.",
            "Perfil: glucosa, HbA1c, BMI con badges de estado clínico.",
            "Comparación con cohorte (mismo género, diabetes, edad ±5 años).",
            "Puente PG↔CH: crea paciente operativo desde registro CH si no existe.",
            "Emisión de receta inline: POST /analisis/receta.",
            "Módulo premium.",
        ]),
        ("6.6 Recetas (/recetas)", [
            "Búsqueda de paciente, visualización de alergias registradas.",
            "Verificación de interacciones medicamentosas (semillas: MET500↔GLI5, INSGLA↔EMPA).",
            "Registro de alergias: POST /recetas/alergia.",
            "Emisión: crea prescripciones + recetas con numero_receta automático.",
            "Opción de publicar en portal (visible_paciente) + notificación.",
            "Módulo gratuito para médicos.",
        ]),
        ("6.7 Historias clínicas (/historias)", [
            "Listado de pacientes con número de historia clínica.",
            "Detalle: tamizaje, diagnósticos, prescripciones, signos vitales, alergias.",
            "Publicar/ocultar diagnóstico o prescripción al portal del paciente.",
        ]),
        ("6.8 Dimensiones (/dimensiones)", [
            "Visualización de dimensiones ClickHouse (conteos por catálogo).",
            "Alta de ubicación, raza y año (POST crear).",
            "Módulo premium.",
        ]),
        ("6.9 Clínicas y médicos", [
            "/clinicas: CRUD completo (solo admin). Sincroniza dim_clinica en CH.",
            "/medicos: CRUD completo (solo admin). Sincroniza dim_medico en CH.",
            "Eliminación bloqueada si existen pacientes analíticos asignados en CH.",
        ]),
        ("6.10 Infraestructura hospitalaria (/infraestructura)", [
            "Jerarquía: hospitales → sucursales → consultorios y camas.",
            "CRUD de cada nivel con formularios modales.",
            "Estadísticas de ocupación de camas y consultorios.",
        ]),
        ("6.11 Laboratorio, farmacia, catálogos", [
            "/laboratorio: órdenes de laboratorio y conteo de resultados anormales.",
            "/farmacia: prescripciones, inventario por clínica, alertas de stock.",
            "/catalogos: resumen de tablas catálogo (género, CIE-10, estados, etc.).",
            "/personal: departamentos, enfermería, horarios (datos semilla).",
            "/seguros: pólizas, facturas; carga XML SRI (sri_factura_xml.py).",
            "/indicadores: indicadores de riesgo por año y región.",
        ]),
        ("6.12 Usuarios, roles y auditoría", [
            "/usuarios: CRUD, asignación multi-rol, activar/desactivar.",
            "/roles: CRUD de roles, matriz de permisos, vínculo a roles de BD PostgreSQL.",
            "/auditoria: intentos de login, sesiones activas, bitácora JSONB, forzar cierre de sesión.",
        ]),
    ]
    for titulo, items in modulos:
        add_heading(doc, titulo, 2)
        add_bullets(doc, items)

    # ── 7. Rutas ──
    add_heading(doc, "7. Catálogo de rutas y endpoints", 1)
    rutas = [
        ("Públicas", "/login, /logout, /registro, /registro-paciente, /static/*"),
        ("Dashboard", "/"),
        ("Registros CH", "/registros, /reload, /reload/status"),
        ("Dimensiones", "/dimensiones, /dimensiones/ubicacion|raza|anio/crear"),
        ("Fact legacy CH", "/fact, /fact/crear, /fact/eliminar/<id>"),
        ("Pacientes", "/pacientes, /pacientes/crear, /pacientes/masivo, /pacientes/eliminar/*"),
        ("Clínicas", "/clinicas, /clinicas/crear, /clinicas/editar/<id>, /clinicas/eliminar/<id>"),
        ("Médicos", "/medicos, /medicos/crear, /medicos/editar/<id>, /medicos/eliminar/<id>"),
        ("Análisis", "/analisis, /analisis/buscar, /analisis/receta"),
        ("Recetas", "/recetas, /recetas/enviar, /recetas/alergia"),
        ("Citas", "/citas, /citas/buscar-pacientes, /citas/crear, /citas/<id>/estado, /citas/<id>/atender"),
        ("Historias", "/historias, /historias/<id_paciente>"),
        ("Portal publish", "/portal/publicar/diagnostico/<id>, /portal/publicar/prescripcion/<id>"),
        ("Hospital", "/catalogos, /laboratorio, /farmacia, /infraestructura/*, /seguros/*, /personal, /indicadores"),
        ("Seguridad", "/usuarios/*, /roles/*, /auditoria/*"),
        ("Suscripciones", "/suscripciones, /suscripciones/contratar/*, /suscripciones/planes/*, /suscripciones/pagar/*, etc."),
        ("Portal paciente", "/mi-salud, /mi-salud/citas, /mi-salud/diagnosticos, /mi-salud/recetas, /mi-salud/notificaciones"),
        ("Informes", "/informes, /informes/<informe_id>"),
    ]
    add_table(doc, ["Grupo", "Rutas principales"], rutas)

    # ── 8. BD ──
    add_heading(doc, "8. Modelo de datos", 1)
    add_heading(doc, "8.1 PostgreSQL (operativo)", 2)
    add_para(doc, "Principales dominios y tablas implementadas:")
    add_table(doc, ["Dominio", "Tablas clave"], [
        ("Core", "clinicas, medicos, pacientes, usuarios, rol, usuario_rol"),
        ("Seguridad", "modulo, permisos, rol_permiso, sesiones_usuario, intentos_login, auditoria_log"),
        ("Suscripciones", "plan_suscripcion, suscripcion, factura_suscripcion, config_cobro"),
        ("Portal", "notificacion_paciente; columnas visible_paciente en diagnosticos/prescripciones"),
        ("Clínico", "historias_clinicas, diagnosticos, signos_vitales, tamizaje_diabetes, citas"),
        ("Farmacia", "medicamentos, prescripciones, recetas, inventario_farmacia, alergias, interacciones_medicamentosas"),
        ("Laboratorio", "ordenes_laboratorio, resultados_laboratorio, muestras_laboratorio"),
        ("Infraestructura", "hospitales, sucursales, consultorios, camas"),
        ("Seguros", "aseguradoras, polizas, facturas, pagos"),
        ("Catálogos", "cat_genero, cat_raza, cat_ubicacion, cat_tipo_diabetes, cat_estado_cita, cat_codigo_cie10, ..."),
    ])
    add_heading(doc, "8.2 ClickHouse (analítico)", 2)
    add_para(doc, "Base de datos: diabetcare")
    add_bullets(doc, [
        "Tabla de hechos diabetes_clinical: id_paciente, dimensiones FK, age, bmi, hba1c_level, blood_glucose_level, hypertension, heart_disease, diabetes, year, nombre.",
        "Dimensiones: dim_genero, dim_ubicacion, dim_fumado, dim_rango_edad, dim_raza, dim_anio, dim_nivel_glucosa, dim_nivel_bmi, dim_nivel_hba1c, dim_clinica, dim_medico, dim_tipo_diabetes.",
        "Motor MergeTree ordenado por id_paciente.",
        "Carga inicial: 100.000 registros desde dataset/diabetes.parquet (clickhouse_setup.py).",
    ])

    # ── 9. ETL ──
    add_heading(doc, "9. Pipeline ETL y orquestación Airflow", 1)
    add_heading(doc, "9.1 Scripts P5_pipeline_etl", 2)
    add_table(doc, ["Script", "Función"], [
        ("clickhouse_setup.py", "Crea esquema CH y carga dataset inicial."),
        ("clickhouse_dimensions.py", "Utilidades de dimensiones."),
        ("clickhouse_load.py", "Utilidades de carga."),
        ("clickhouse_auth_setup.py", "dim_usuario demo (legacy)."),
        ("generar_registros.py", "Genera N registros sintéticos adicionales."),
        ("nombres_pacientes.py", "Nombres sintéticos deterministas por id."),
        ("sync_operativo_ch.py", "Sincroniza clinicas/medicos PG → CH."),
    ])
    add_heading(doc, "9.2 Airflow P6_airflow", 2)
    add_bullets(doc, [
        "DAG diabetcare_etl_bootstrap (manual): transform_dimensions → load_clickhouse → sync_operativo_ch → quality_checks → notify.",
        "DAG diabetcare_etl_daily (cron 02:00): sync_operativo_ch → extract_clinical (opcional) → quality_checks → notify.",
        "Quality checks: tabla no vacía, sin nombres vacíos, rangos clínicos válidos (edad 0–120, BMI 10–80, etc.).",
        "Docker: P6_airflow/docker-compose.yaml — Airflow 2.10.4, UI en puerto 8080 (admin/admin).",
        "ClickHouse Docker: docker-compose.clickhouse.yaml.",
    ])
    add_heading(doc, "9.3 Orden de bootstrap recomendado", 2)
    add_bullets(doc, [
        "python init_operativo.py",
        "python init_hospital.py",
        "python init_seguridad.py",
        "python init_suscripciones.py",
        "python init_portal_paciente.py && python init_seguridad.py",
        "python seed_hospital_ops.py (opcional)",
        "python seed_hospital_full.py (opcional)",
        "docker compose -f docker-compose.clickhouse.yaml up -d",
        "python P5_pipeline_etl/clickhouse_setup.py",
        "python sync_operativo_ch.py",
        "python app.py",
    ])

    # ── 10. Informes ──
    add_heading(doc, f"10. Catálogo de informes tácticos ({len(CATALOGO)} informes)", 1)
    add_para(
        doc,
        "Cada informe corresponde a un objetivo táctico departamental. Tipos: simple (PG), "
        "compuesto (CH), ambos, o enlace a pantalla existente."
    )
    dept_actual = None
    rows_inf = []
    for inf in CATALOGO:
        enlace = inf.get("enlace") or "—"
        nota = inf.get("nota", "")
        tipo = inf["tipo"]
        if nota:
            tipo = f"{tipo} ({nota[:40]}…)" if len(nota) > 40 else f"{tipo}"
        rows_inf.append((
            inf["departamento"],
            inf["id"],
            inf["titulo"][:70] + ("…" if len(inf["titulo"]) > 70 else ""),
            inf["motor"],
            tipo,
            ", ".join(inf.get("roles") or []),
            enlace,
        ))
    add_table(
        doc,
        ["Departamento", "ID", "Título", "Motor", "Tipo", "Roles", "Enlace"],
        rows_inf,
    )

    # ── 11. Portal ──
    add_heading(doc, "11. Portal del paciente", 1)
    add_bullets(doc, [
        "Acceso: rol paciente + id_paciente vinculado en usuarios.",
        "Registro previo obligatorio en /registro-paciente con código PAC.",
        "/mi-salud: resumen, próxima cita, contador de notificaciones.",
        "/mi-salud/citas: listado; puede confirmar (CONF) o cancelar (CANC) citas programadas.",
        "/mi-salud/diagnosticos: solo diagnósticos con visible_paciente=TRUE.",
        "/mi-salud/recetas: solo prescripciones publicadas al portal.",
        "/mi-salud/notificaciones: avisos tipo CITA, DIAGNOSTICO, RECETA, INFO.",
        "Navbar reducida: solo opciones del portal (no menú administrativo).",
    ])

    # ── 12. Scripts ──
    add_heading(doc, "12. Scripts de inicialización", 1)
    add_table(doc, ["Script", "Función"], [
        ("init_operativo.py", "Clínicas, médicos, usuarios demo, roles base."),
        ("init_hospital.py", "60+ tablas hospitalarias, 800 pacientes desde parquet."),
        ("init_seguridad.py", "Módulos, permisos, rol_permiso, roles BD PostgreSQL."),
        ("init_suscripciones.py", "Planes, facturas demo, vínculo usuario↔médico."),
        ("init_portal_paciente.py", "Notificaciones, columnas visible_paciente."),
        ("seed_hospital_ops.py", "Citas, lab, farmacia operativas."),
        ("seed_hospital_full.py", "Geo, personal, seguros, auditoría de muestra."),
        ("prepare_test_env.py", "Bootstrap mínimo para pytest."),
        ("run_plan_pruebas.py", "Ejecuta pytest y genera plan GA-16."),
    ])

    # ── 13. Tests ──
    add_heading(doc, "13. Pruebas automatizadas", 1)
    add_table(doc, ["Archivo", "Cobertura"], [
        ("test_diabetcare_smoke.py", "Login, rutas protegidas, nav admin, tema."),
        ("test_citas.py", "Transiciones de estado PROG→NOAS/ATEN."),
        ("test_informes.py", "Catálogo, informes PG, requisito CH."),
        ("test_etl.py", "Nombres sintéticos, ch_config, quality checks."),
        ("test_airflow_dags.py", "Estructura estática de DAGs."),
        ("test_sync_ch.py", "Sincronización PG→CH."),
        ("test_init_db.py", "Idempotencia init_db (Hypothesis)."),
        ("test_properties.py", "SQL injection, filtros, dashboard sin CH."),
        ("test_load_csv.py", "Round-trip CSV (Hypothesis)."),
    ])
    add_para(doc, "Ejecución: pytest tests/ (requiere PostgreSQL; tests CH se omiten si no hay conexión).")

    # ── 14. UI ──
    add_heading(doc, "14. Interfaz de usuario", 1)
    add_bullets(doc, [
        "Plantilla base: templates/base.html — navbar dinámica según permisos y licencia.",
        "Estilos: static/style.css — variables CSS, tema claro (default) y oscuro.",
        "Toggle tema: static/theme.js — localStorage dc-theme, helper dcChartTheme() para Chart.js.",
        "Iconografía: Lucide (outline) vía CDN + static/icons.js.",
        "Tipografía: Inter (Google Fonts). Paleta neutra clínica con verde institucional en acentos.",
        "Mensajes flash: success, error, info en todas las vistas.",
        "Pantallas login/registro: diseño dos paneles (branding + formulario).",
    ])

    # ── 15. Credenciales ──
    add_heading(doc, "15. Credenciales de demostración", 1)
    add_table(doc, ["Usuario", "Contraseña (variable en .env)", "Roles / Notas"], [
        ("admin", "DEMO_ADMIN_PASSWORD (.env)", "Administrador — acceso total"),
        ("medico", "DEMO_MEDICO_PASSWORD (.env)", "Médico — Dr. Carlos Pérez"),
        ("analista", "DEMO_ANALISTA_PASSWORD (.env)", "Analista de datos"),
        ("jefe", "DEMO_JEFE_PASSWORD (.env)", "Médico + Analista"),
        ("clinica", "DEMO_CLINICA_PASSWORD (.env)", "Admin de clínica (sede id=1)"),
        ("paciente", "DEMO_PACIENTE_PASSWORD (.env)", "Portal paciente (requiere registro previo con código PAC)"),
    ])

    # ── 16. Env ──
    add_heading(doc, "16. Variables de entorno", 1)
    add_table(doc, ["Variable", "Default", "Uso"], [
        ("DB_HOST, DB_PORT, DB_USER, DB_PASSWORD", "localhost:5432, postgres / DB_PASSWORD (obligatoria, .env)", "PostgreSQL operativo"),
        ("CLICKHOUSE_HOST, CLICKHOUSE_PORT", "localhost:8123", "ClickHouse analítico"),
        ("CLICKHOUSE_USER, CLICKHOUSE_PASSWORD", "default / CLICKHOUSE_PASSWORD (obligatoria, .env)", "Auth ClickHouse"),
        ("SECRET_KEY", "— (obligatoria, .env)", "Sesiones Flask"),
        ("DATASET_URL", "GitHub CSV diabetes", "Recarga /registros"),
        ("DIABETCARE_ROOT", "/opt/diabetcare", "Rutas en contenedores Airflow"),
    ])

    add_para(doc, "")
    add_centered(doc, "— Fin del documento —", size=SIZE_SUB)

    return doc


def main():
    doc = build_document()
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(OUTPUT))
    print(f"Documento generado: {OUTPUT}")


if __name__ == "__main__":
    main()
