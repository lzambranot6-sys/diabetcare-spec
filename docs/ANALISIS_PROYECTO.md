# Análisis del proyecto DiabetCare

> Documento de diagnóstico generado a partir de la revisión del código fuente, scripts de base de datos, pruebas, plantillas, configuración y documentación existente.
> **No se ha modificado ni eliminado ningún archivo**; este documento es solo para revisión.
> Fecha del análisis: 18-nov-2026 · Rama: `master` (último commit `264a68d`).

---

## Índice

1. [Descripción y propósito](#1-descripción-y-propósito-de-la-aplicación)
2. [Tecnologías utilizadas](#2-tecnologías-utilizadas)
3. [Estructura de carpetas y archivos](#3-estructura-actual-de-carpetas-y-archivos-importantes)
4. [Módulos y funcionalidades](#4-descripción-de-cada-módulo-y-sus-funcionalidades)
5. [Funcionamiento del frontend y backend](#5-funcionamiento-del-frontend-y-backend)
6. [Base de datos](#6-estructura-y-relaciones-de-la-base-de-datos)
7. [Errores y problemas encontrados](#7-errores-y-problemas-encontrados)
8. [Mejoras recomendadas](#8-mejoras-recomendadas)
9. [Plan de reorganización y optimización](#9-plan-de-reorganización-y-optimización)

---

## 1. Descripción y propósito de la aplicación

**DiabetCare S.A.** es una aplicación web clínica (SaaS) orientada a la **detección, diagnóstico, seguimiento y análisis de pacientes con diabetes**, pensada para una red de clínicas en Ecuador (Guayaquil, Quito, Cuenca, Ambato, Manta).

El proyecto empezó como una app sencilla (spec en `.kiro/`: cargar un CSV de 100 000 registros en PostgreSQL y mostrarlos con filtros) y ha crecido hasta convertirse en un sistema hospitalario con:

| Área | Qué hace |
|---|---|
| **Analítica** | Dashboard, registros clínicos, análisis por paciente, dimensiones e informes sobre ~100 000 registros (dataset público de diabetes + registros sintéticos) almacenados en **ClickHouse**. |
| **Operación clínica** | Pacientes, citas, historias clínicas, recetas con control de alergias/interacciones, laboratorio, flujo de diagnóstico de diabetes (tamizaje → orden de laboratorio → diagnóstico → derivación a endocrinología). Datos en **PostgreSQL**. |
| **Administración** | Clínicas, médicos, infraestructura (hospitales, sucursales, consultorios, camas), personal, seguros y facturas (importación de XML del SRI Ecuador), catálogos. |
| **Seguridad** | Usuarios con varios roles, permisos finos por módulo (`MODULO_ACCION`), roles reales de PostgreSQL, sesiones con token revocable, auditoría e intentos de login. |
| **Negocio (freemium)** | Planes de suscripción individuales o por clínica, facturas, pagos (transferencia/efectivo simulados). Módulos premium bloqueados sin licencia. |
| **Portal del paciente** ("Mi salud") | El paciente ve sus citas, diagnósticos, recetas, derivaciones y notificaciones; se registra con un código de invitación. |
| **ETL** | Extracción desde PocketBase → parquet → ClickHouse; sincronización PG→CH; DAGs de Apache Airflow. |
| **Documentación académica** | Scripts que generan documentos Word (TA-11, GA-16 plan de pruebas, documentación de la app). |

Roles definidos: `admin`, `admin_clinica`, `medico`, `analista`, `paciente`.

---

## 2. Tecnologías utilizadas

| Capa | Tecnología | Notas |
|---|---|---|
| Lenguaje | Python 3.13 (hay `.pyc` de 3.12 y 3.13) | |
| Framework web | **Flask 3** + **Flask-Login** | Sin blueprints, sin Flask-WTF. |
| Plantillas | Jinja2 (server-side rendering) | `ChoiceLoader` sobre 5 carpetas de templates. |
| BD operativa (OLTP) | **PostgreSQL** vía `psycopg2` (SQL a mano, sin ORM) | BD `diabetcare-spec`. |
| BD analítica (OLAP) | **ClickHouse 24.8** vía `clickhouse-connect` | Base `diabetcare`, modelo estrella. Docker: [docker-compose.clickhouse.yaml](docker-compose.clickhouse.yaml). |
| Fuente de datos | PocketBase (API REST) → `dataset/diabetes.parquet` | |
| Orquestación | **Apache Airflow 2.10.4** (Docker, LocalExecutor) | [P6_airflow/](P6_airflow/). |
| Análisis | pandas, numpy, pyarrow | |
| PDF / Word | reportlab (informes PDF), python-docx (generadores Word) | |
| Frontend | HTML + CSS propio ([static/style.css](static/style.css), 2 473 líneas), JS vanilla, **Chart.js 4.4.1** (CDN jsdelivr), **Lucide icons 0.469** (CDN unpkg) | Tema claro/oscuro ([static/theme.js](static/theme.js)). |
| Correo | `smtplib` (SMTP configurable) con *fallback* a archivos en `outbox_portal/` | |
| Pruebas | pytest 9, hypothesis (property-based) | |
| Metodología / specs | Kiro (`.kiro/`), OpenSpec (`openspec/`, `.cursor/`) | |

**Variables de entorno usadas:** `DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, `CLICKHOUSE_HOST/PORT/USER/PASSWORD`, `SECRET_KEY`, `SMTP_HOST/PORT/USER/PASSWORD/FROM/STARTTLS`, `POCKETBASE_URL/EMAIL/PASSWORD/COLLECTION`, `QC_MAX_FUERA_RANGO_PCT`, `DATASET_URL`. El nombre de la BD PostgreSQL está fijo en el código.

---

## 3. Estructura actual de carpetas y archivos importantes

```
diabetcare-spec/
├── app.py                    ★ 7 934 líneas · 103 rutas · TODA la app web
├── auth.py                   Flask-Login, User, roles, permisos, freemium, tokens de sesión
├── config.py                 DB_CONFIG PostgreSQL
├── ch_config.py              Cliente ClickHouse compartido
├── informes.py               Catálogo + ejecución de informes tácticos (1 908 líneas)
├── diabetes_flujo.py         Lógica del flujo clínico de diabetes (726 líneas)
├── operativo_sync.py         Sync clínicas/médicos PG → ClickHouse
├── sri_factura_xml.py        Parser de facturas XML del SRI
│
├── init_db.py                Esquema ORIGINAL (11 tablas stub) — obsoleto
├── init_operativo.py         ⚠ DROP + CREATE clinicas/medicos/usuarios/rol (destructivo)
├── init_hospital.py          ~75 tablas hospitalarias + semilla desde parquet (1 652 líneas)
├── init_seguridad.py         módulos, permisos, roles BD, amplía auditoría/sesiones
├── init_suscripciones.py     planes, suscripciones, facturas, config de cobro
├── init_portal_paciente.py   vínculo usuario↔paciente, notificaciones
├── init_diabetes_flujo.py    estados de diagnóstico, derivaciones, OGTT
├── seed_hospital_ops.py      semilla lab/farmacia/citas
├── seed_hospital_full.py     semilla geo/personal/seguros/indicadores
├── load_csv.py               Carga CSV → PG (el CSV ya no existe)
├── prune_pg.py               ⚠ Borra todas las tablas no listadas (obsoleto y peligroso)
├── sync_operativo_ch.py      CLI de sync PG→CH
├── prepare_test_env.py       Ejecuta init_* antes de pytest (incluye init_operativo ⚠)
├── run_plan_pruebas.py       pytest + genera Word GA-16
├── generate_*.py             Generadores de documentos Word (académicos)
├── _check_*.py, _tmp_*.py,   Scripts sueltos de depuración (8 archivos)
│   _smoke_informes.py, _bootstrap_ch_minimal.py
├── app.py.bak                Copia antigua de app.py (26 KB)
│
├── templates/                33 plantillas (base, login, portal_*, citas, recetas, …)
├── P1_dashboard/templates/   index.html            ┐
├── P2_registros_clinicos/…   registros.html        │ Solo contienen 1–2 plantillas;
├── P3_gestion_pacientes/…    pacientes.html, fact  │ la lógica está en app.py
├── P4_dimensiones/…          dimensiones.html      ┘
├── P5_pipeline_etl/          Scripts ETL (PocketBase, ClickHouse, sintéticos, nombres)
├── P6_airflow/               DAGs (bootstrap, daily), etl_tasks.py, docker-compose, logs/
├── static/                   style.css, theme.js, icons.js
├── tests/                    13 archivos, ~49 tests
├── dataset/diabetes.parquet  Dataset (580 KB)
├── clickhouse_backup.tar.gz  ⚠ 84 MB, versionado en git
├── backups/                  JSON de corrección de datos
├── outbox_portal/            ⚠ "Correos" de invitación guardados en disco (contienen emails reales)
├── openspec/, .cursor/, .kiro/  Specs y comandos de herramientas IA
├── plan_pruebas_*.{json,xml} Resultados de la última corrida de pruebas
└── .venv/                    Entorno virtual (172 MB)
```

**Estado en git:** solo **47 archivos están versionados**. La mayor parte del sistema actual (informes, flujo diabetes, init_hospital/seguridad/suscripciones/portal, 28 plantillas, P6_airflow, ch_config, etc.) está **sin seguimiento (`??`)**. Además hay `.pyc` y un backup de 84 MB versionados, y **no existe `.gitignore`**.

---

## 4. Descripción de cada módulo y sus funcionalidades

### 4.1 Núcleo web

| Archivo | Responsabilidad |
|---|---|
| [app.py](app.py) | Crea la app Flask, filtros Jinja (`fecha`, `celda`), `before_request` de login/sesión/freemium, helpers de BD, y **todas las rutas** (ver tabla 4.2). También contiene lógica de negocio (recetas, cobros, portal), DDL en caliente y envío de correo. |
| [auth.py](auth.py) | Clase `User` (roles, permisos, módulos de menú, licencia, especialidad), `authenticate`, `load_user_from_db`, decoradores `role_required`/`license_required`, `clinic_filter_clause` (filtro por clínica), `esc_ch` (escape para ClickHouse), tokens de sesión (SHA-256). Define `MENU_POR_ROL`, `MODULOS_PREMIUM`, `RUTAS_PREMIUM`. |
| [informes.py](informes.py) | ~25 informes `r_*` agrupados por departamento (Dirección, Consulta, Admisión, Gestión, Epidemiología, Admin). Ejecuta consultas en PG y/o CH, serializa resultados y genera PDF con reportlab. |
| [diabetes_flujo.py](diabetes_flujo.py) | Evaluación de exámenes (glucosa, HbA1c, OGTT), tamizaje de sospecha, órdenes de laboratorio, registro de resultados, estados de diagnóstico, derivaciones a endocrinología, valoración y seguimiento post-cita. |
| [operativo_sync.py](operativo_sync.py) | Insert/update/delete de `dim_clinica` y `dim_medico` en CH al editar en PG; conteos de pacientes por clínica/médico. |
| [sri_factura_xml.py](sri_factura_xml.py) | Parseo de factura electrónica SRI (incluye XML envuelto en `<autorizacion>`), plantilla XML de ejemplo. |

### 4.2 Módulos funcionales (rutas de `app.py`)

| Módulo | Rutas principales | Roles | BD |
|---|---|---|---|
| Auth | `/login`, `/logout`, `/registro` (alta self-service de médico), `/registro-paciente` | público | PG |
| Dashboard | `/` (KPIs + 3 gráficos) | todos (paciente → portal) | CH |
| Registros clínicos *(premium)* | `/registros`, `/reload`, `/reload/status` | admin, medico, analista | CH (+PG legado) |
| Dimensiones *(premium)* | `/dimensiones`, `/dimensiones/{ubicacion,raza,anio}/crear` | admin, analista | CH |
| Fact | `/fact`, `/fact/crear`, `/fact/eliminar/<id>` | admin, medico | CH |
| Pacientes | `/pacientes`, `/crear`, `/<id>/editar`, `/eliminar/<id>`, `/masivo`, `/eliminar-masivo` | admin, medico | CH + PG |
| Clínicas / Médicos | `/clinicas…`, `/medicos…` (CRUD) | admin | PG + sync CH |
| Análisis *(premium)* | `/analisis`, `/analisis/buscar` (JSON), `/analisis/receta` | admin, medico, analista | CH |
| Recetas | `/recetas`, `/recetas/enviar`, `/recetas/alergia` | admin, medico | PG |
| Historias | `/historias`, `/historias/<id>`, `/portal/publicar/{diagnostico,prescripcion}/<id>` | admin, medico, analista | PG |
| Seguimiento diabetes | `/seguimiento-diabetes/<id>` + `/sospecha`, `/orden-lab`, `/diagnostico`, `/derivar` | admin, medico | PG |
| Derivaciones | `/derivaciones`, `/<id>/estado`, `/<id>/valoracion` | admin, medico | PG |
| Laboratorio | `/laboratorio`, `/laboratorio/orden/<id>`, `/resultados` | admin, medico | PG |
| Farmacia | `/farmacia` | admin, medico | PG |
| Citas | `/citas`, `/buscar-pacientes`, `/crear`, `/<id>/estado`, `/<id>/atender` | admin, medico, admin_clinica | PG |
| Infraestructura | `/infraestructura` + crear hospital/sucursal/consultorio/cama | admin | PG |
| Seguros | `/seguros`, estado de factura, plantilla y carga de XML SRI | admin | PG |
| Personal / Catálogos / Indicadores | `/personal`, `/catalogos`, `/indicadores` | admin / analista | PG |
| Auditoría | `/auditoria`, `/evento/<id>`, `/sesiones/<id>/forzar` | admin | PG |
| Usuarios / Roles | `/usuarios…`, `/roles…` (incl. permisos y **creación de roles reales en PostgreSQL**) | admin | PG |
| Suscripciones | `/suscripciones`, contratar, planes CRUD, config-cobro, emitir, pagar, confirmar, simular-transferencia | según rol | PG |
| Portal paciente | `/mi-salud`, `/citas`, `/diagnosticos`, `/recetas`, `/notificaciones`, `/derivaciones` | paciente | PG |
| Informes *(premium)* | `/informes`, `/informes/<id>`, `/informes/<id>/pdf` | según rol | PG + CH |

### 4.3 Scripts de base de datos y ETL

| Script | Función |
|---|---|
| `init_operativo.py` | **Borra y recrea** `clinicas`, `medicos`, `rol`, `usuarios`, `usuario_rol`; siembra 5 clínicas, 6 médicos y 5 usuarios demo; recrea `dim_clinica`/`dim_medico` en CH. |
| `init_hospital.py` | Crea ~75 tablas (catálogos, núcleo paciente, personal, laboratorio, farmacia, geografía, seguros, auditoría, analítica) y siembra 800 pacientes desde el parquet. Borra las tablas *stub* de `init_db.py`. |
| `init_seguridad.py` | 18 módulos, permisos `{MODULO}_{CREAR|LEER|EDITAR|ELIMINAR}`, matriz rol→permisos, roles BD; amplía `rol`, `sesiones_usuario`, `auditoria_log`. |
| `init_suscripciones.py` / `init_portal_paciente.py` / `init_diabetes_flujo.py` | Migraciones incrementales (con `IF NOT EXISTS` / `col_exists`). |
| `P5_pipeline_etl/pocketbase_extract.py` | PocketBase → `dataset/diabetes.parquet`. |
| `P5_pipeline_etl/clickhouse_setup.py` | Recrea las 12 dimensiones y la tabla de hechos `diabetes_clinical` y carga el parquet (clínica/médico **aleatorios**). |
| `P5_pipeline_etl/generar_registros.py` | Genera N registros sintéticos en CH (invocado desde `/pacientes/masivo` y Airflow). |
| `P5_pipeline_etl/nombres_pacientes.py` | Nombres sintéticos deterministas. |
| `P5_pipeline_etl/clickhouse_load.py`, `clickhouse_dimensions.py`, `clickhouse_auth_setup.py` | **Legado**: esquema plano antiguo, tabla `fact_pacientes` y `dim_usuario` que la app ya no usa. |
| `P6_airflow/` | DAG `diabetcare_etl_bootstrap` (manual, destructivo en CH) y `diabetcare_etl_daily` (02:00: sync PG→CH → sintéticos opcionales → controles de calidad → notificación). |

---

## 5. Funcionamiento del frontend y backend

### 5.1 Backend — ciclo de una petición

```
Request
  │
  ├─ Flask-Login user_loader ──► load_user_from_db()      (1 conexión PG, 5–8 consultas:
  │                                                         usuario, roles, permisos, módulos,
  │                                                         especialidad, licencia ×3)
  ├─ before_request require_login ─► _session_is_active() (otra conexión PG: token activo)
  ├─ before_request _gate_freemium ─► bloquea /registros, /analisis, /informes, /dimensiones
  │                                   si no hay licencia → redirige a /suscripciones
  ├─ @login_required + @role_required(...)
  └─ Vista: abre conexión PG (get_db_connection) y/o cliente CH (nuevo por petición),
            ejecuta SQL a mano, render_template(...) o jsonify(...)
```

- **Dos bases de datos**: PostgreSQL para lo operativo y ClickHouse para lo analítico. El vínculo entre ambas es `pacientes.id_registro_tamizaje` (PG) ↔ `diabetes_clinical.id_paciente` (CH), y `dim_clinica`/`dim_medico` replicadas desde PG.
- **Filtro multi-clínica**: `clinic_filter_clause()` añade `AND dc.id_clinica = N` a consultas CH para médicos/admin_clinica; en PG se usan comprobaciones manuales (`_paciente_acceso_ok`, `_cita_puede_gestionar`, …).
- **Auditoría**: `_registrar_auditoria()` inserta en `auditoria_log` (JSONB con datos anteriores/nuevos); nunca interrumpe el flujo.
- **Sesiones**: al iniciar sesión se guarda un token aleatorio en la cookie y su hash SHA-256 en `sesiones_usuario` (expira a las 8 h); el admin puede forzar el cierre.
- **Tareas en segundo plano**: `threading.Thread` (recarga de dataset) y `subprocess.Popen` (generación masiva de registros).
- **Correo**: invitaciones al portal por SMTP; si no está configurado, se escriben archivos `.txt` en `outbox_portal/`.

### 5.2 Frontend

- **Server-side rendering** con Jinja2. [templates/base.html](templates/base.html) define layout, barra lateral con **menú dinámico** construido desde `current_user.modulos` (filtrado por rol y por licencia: los módulos premium aparecen bloqueados) y mensajes flash.
- **JS vanilla** en cada plantilla: búsqueda AJAX de pacientes (`/analisis/buscar`, `/citas/buscar-pacientes`) con escape de HTML, modales, paginación, *polling* de `/reload/status`.
- **Gráficos** con Chart.js (dashboard, análisis, informes). Los datos se inyectan como JSON en la plantilla.
- **Tema claro/oscuro** con [static/theme.js](static/theme.js) (se aplica antes del render para evitar parpadeo); iconos Lucide vía [static/icons.js](static/icons.js).
- Formularios HTML clásicos con `POST` + redirección (patrón PRG). **No hay token CSRF**.
- Las plantillas están repartidas en 5 carpetas (`templates/` y `P1…P4/templates/`) unidas por `ChoiceLoader`.

---

## 6. Estructura y relaciones de la base de datos

### 6.1 PostgreSQL (`diabetcare-spec`) — ~90 tablas

Orden de creación real: `init_operativo` → `init_hospital` → `init_seguridad` → `init_suscripciones` → `init_portal_paciente` → `init_diabetes_flujo` → seeds. **El orden no está documentado en ningún README** (solo implícito en `prepare_test_env.py`).

```
                       ┌──────────┐      ┌──────────┐
                       │ clinicas │◄─────┤ medicos  │ (codigo_especialidad)
                       └────┬─────┘      └────┬─────┘
                            │                 │
 ┌───────┐  ┌──────────┐    │   ┌──────────┐  │
 │  rol  │◄─┤usuario_rol├──►┌┴───┤ usuarios ├──┘ (id_clinica, id_medico, id_paciente)
 └──┬────┘  └──────────┘    │   └────┬─────┘
    │ rol_permiso ─► permisos ─► modulo           sesiones_usuario, intentos_login,
    │ rol_rol_bd ─► rol_bd ─► rol_bd_esquema_permiso   auditoria_log, bitacora_cambios
    │
 ┌──▼─────────────────────────────────────────────────────────────┐
 │ pacientes (codigo_paciente, id_clinica, id_registro_tamizaje→CH)│
 └──┬─────────────────────────────────────────────────────────────┘
    ├─ historias_clinicas ─ signos_vitales, episodios_clinicos
    ├─ diagnosticos (estado → cat_estado_diagnostico, cat_codigo_cie)
    ├─ tamizaje_diabetes (estado_flujo) ─► ordenes_laboratorio ─► orden_examen_detalle
    │                                         └─► resultados_laboratorio (cat_tipo_examen_lab)
    ├─ derivaciones (médico origen → endocrinólogo destino)
    ├─ citas (cat_estado_cita, medico, clinica, consultorio) ─ citas_seguimiento
    ├─ planes_tratamiento ─ prescripciones ─ medicamentos ─ inventario_farmacia
    │                       recetas, dosis_insulina, interacciones_medicamentosas
    ├─ alergias, antecedentes_familiares, contactos_emergencia, habitos_paciente
    ├─ polizas ─ aseguradoras ─ coberturas, autorizaciones_seguro
    ├─ facturas ─ detalle_factura ─ pagos
    └─ notificacion_paciente (portal)

 plan_suscripcion ─► suscripcion (XOR id_clinica / id_medico) ─► factura_suscripcion
 config_cobro
 paises ─► provincias_estados ─► hospitales ─► sucursales ─► consultorios ─► camas
 departamentos, cargos, empleados, enfermeras, turnos, horarios_personal
 cat_* (≈20 catálogos), dim_tiempo, bridge_tamizaje_ch, indicador_riesgo_*, cola_etl
 Legado de init_db.py: diabetes_clinical (PG), pacientes_registrados, seguimientos, alertas…
```

### 6.2 ClickHouse (`diabetcare`) — modelo estrella

```
                dim_genero   dim_ubicacion   dim_fumado   dim_rango_edad
                      ╲          │              │           ╱
 dim_raza ── diabetes_clinical (HECHOS, ~100k+ filas, ORDER BY id_paciente) ── dim_anio
                      ╱          │              │           ╲
     dim_nivel_glucosa  dim_nivel_bmi  dim_nivel_hba1c  dim_tipo_diabetes
                         dim_clinica (UInt8) · dim_medico (UInt8)  ← replicadas de PG
 Legado: fact_pacientes, dim_usuario (no usadas por la app)
```

Columnas de hechos: `id_paciente UInt32`, 12 claves de dimensión (la mayoría `UInt8`), `age`, `bmi`, `hba1c_level`, `blood_glucose_level`, `hypertension`, `heart_disease`, `diabetes`, `year`, `nombre`.

### 6.3 Relación entre ambas bases

- `pacientes.id_registro_tamizaje` (PG) ⇄ `diabetes_clinical.id_paciente` (CH). Se crea un expediente PG "mínimo" bajo demanda (`_ensure_pg_paciente_from_ch`).
- `clinicas`/`medicos` (PG, fuente de verdad) → `dim_clinica`/`dim_medico` (CH) en cada CRUD y en el DAG diario.
- No hay transacción distribuida: si falla CH tras confirmar PG, solo se escribe un *warning* y las bases quedan desincronizadas.

---

## 7. Errores y problemas encontrados

Clasificación: 🔴 crítico · 🟠 alto · 🟡 medio · ⚪ bajo.

### 7.1 Seguridad

| # | Sev. | Problema | Ubicación |
|---|---|---|---|
| S1 | 🔴 | **Sin protección CSRF** en ningún formulario. Cualquier web externa puede hacer que un admin autenticado borre pacientes, cree usuarios, cambie roles o cree roles reales en PostgreSQL. `conftest.py` desactiva `WTF_CSRF_ENABLED`, pero Flask-WTF ni siquiera está instalado. | todo `app.py` |
| S2 | 🔴 | **Secretos y credenciales por defecto en el código**: `SECRET_KEY` con valor por defecto, contraseñas por defecto de PG y CH, Fernet key de Airflow, contraseñas de los usuarios demo `admin`, `medico`… Con la `SECRET_KEY` por defecto se pueden falsificar cookies de sesión. | [app.py:110](app.py#L110), [config.py](config.py), [ch_config.py](ch_config.py), [init_operativo.py:45-53](init_operativo.py#L45-L53), [P6_airflow/docker-compose.yaml](P6_airflow/docker-compose.yaml) |
| S3 | 🟠 | `app.run(debug=True)`: el depurador de Werkzeug permite ejecutar código si se expone. | [app.py:7934](app.py#L7934) |
| S4 | 🟠 | **Open redirect en login**: `next` se usa sin validar (existe `_safe_next_redirect` pero no se usa aquí). | [app.py:1001](app.py#L1001) |
| S5 | 🟠 | **`/reload` acepta GET** y ejecuta `TRUNCATE`; combinado con S1, basta un `<img src>` para dispararlo. | [app.py:1360](app.py#L1360) |
| S6 | 🟠 | La validación de sesión **falla en abierto**: si la consulta falla o la cookie no trae token, se considera válida. | [app.py:942-960](app.py#L942-L960) |
| S7 | 🟡 | SQL de ClickHouse construido con f-strings + `esc_ch()` casero (≈37 llamadas). Hoy los valores están casteados/escapados, pero es frágil; `clickhouse-connect` soporta parámetros. | `app.py`, `operativo_sync.py`, `auth.py` |
| S8 | 🟡 | Registro self-service sin límite de intentos ni captcha; contraseña mínima de 6 caracteres; cada alta crea una clínica nueva. Login sin bloqueo por intentos fallidos (se registran pero no se usan). | [app.py:1013](app.py#L1013) |
| S9 | 🟡 | Mensajes de error internos devueltos al usuario (`f"No se pudo completar el registro: {e}"`, `"Los registros no pudieron recuperarse: {e}"`). | `app.py` |
| S10 | 🟡 | `X-Forwarded-For` se confía sin proxy configurado → IP de auditoría falsificable. | [app.py:829](app.py#L829) |
| S11 | 🟡 | **Datos personales en el repositorio**: `outbox_portal/` contiene archivos con correos electrónicos reales de personas; `backups/` contiene datos clínicos. | `outbox_portal/`, `backups/` |
| S12 | ⚪ | Médico/admin_clinica **sin `id_clinica`** → `clinic_filter_clause` devuelve `""` y ve todas las clínicas. | [auth.py](auth.py) `clinic_filter_clause` |

### 7.2 Errores funcionales / de datos

| # | Sev. | Problema | Ubicación |
|---|---|---|---|
| E1 | 🔴 | **`prepare_test_env.py` / `run_plan_pruebas.py` ejecutan `init_operativo.py` contra la BD real**, que hace `DROP TABLE usuarios/medicos/clinicas/rol … CASCADE`. Esto borra todos los usuarios reales y, por el `CASCADE`, **elimina las claves foráneas** de `pacientes`, `citas`, `suscripcion`, etc. Los `init_*` posteriores usan `IF NOT EXISTS` y **no recrean esas FK** → pérdida silenciosa de integridad referencial. | [prepare_test_env.py](prepare_test_env.py), [init_operativo.py:58-62](init_operativo.py#L58-L62) |
| E2 | 🔴 | `prune_pg.py` borra toda tabla fuera de una lista que ya no corresponde a la app (eliminaría `permisos`, `modulo`, `suscripcion`, `diagnosticos`, `ordenes_laboratorio`…). | [prune_pg.py](prune_pg.py) |
| E3 | 🟠 | **Ambigüedad de IDs al eliminar paciente**: `WHERE id_registro_tamizaje = X OR id_paciente = X` mezcla el ID de CH con el de PG; puede dar de baja a otro paciente y borrar en CH un registro distinto. | [app.py:1839-1846](app.py#L1839-L1846) |
| E4 | 🟠 | **IDs `UInt8` en ClickHouse** para `id_clinica`/`id_medico` (máx. 255). Cada registro self-service crea una clínica y un médico nuevos: al pasar de 255 la sincronización falla (solo se loguea un *warning*) y los datos analíticos quedan desalineados. | [P5_pipeline_etl/clickhouse_setup.py:209-232](P5_pipeline_etl/clickhouse_setup.py#L209-L232), [init_operativo.py:199-221](init_operativo.py#L199-L221) |
| E5 | 🟠 | **Recarga de dataset rota**: `/reload` y `load_csv.py` leen `dataset/diabetes_dataset.csv` (no existe; solo hay `.parquet`) y escriben en la tabla PG `diabetes_clinical`, que la app ya no lee (usa CH). Explica el test fallido `test_csv_load_round_trip`. | [app.py:786](app.py#L786), [load_csv.py](load_csv.py) |
| E6 | 🟠 | **IDs por `MAX(id)+1`** en CH (`fact_crear`, `generar_registros`): dos inserciones concurrentes generan IDs duplicados (MergeTree no tiene PK única). | [app.py:1556](app.py#L1556), [generar_registros.py](P5_pipeline_etl/generar_registros.py) |
| E7 | 🟠 | **Fallback de consultas inútil en `auth.py`**: tras un error SQL, psycopg2 deja la transacción abortada y la consulta "alternativa" también falla (`InFailedSqlTransaction`). Los `try/except` de compatibilidad nunca funcionan. | [auth.py](auth.py) `load_user_from_db`, `authenticate` |
| E8 | 🟡 | `generar_registros.py` usa `np.random.seed(42)`: **cada ejecución genera exactamente los mismos datos**; además `year` e `id_anio` se sortean por separado (inconsistentes entre sí) y `id_medico` 1–6 está fijo (ignora médicos nuevos y no respeta la clínica del médico). | [P5_pipeline_etl/generar_registros.py](P5_pipeline_etl/generar_registros.py) |
| E9 | 🟡 | `clickhouse_setup.py` asigna clínica y médico **al azar e independientes**: un registro puede tener un médico que no pertenece a esa clínica. | [clickhouse_setup.py:304-305](P5_pipeline_etl/clickhouse_setup.py#L304-L305) |
| E10 | 🟡 | `fact_crear` y otros endpoints convierten `request.form[...]` con `int()/float()` sin validar → **error 500** con datos inválidos; el médico puede indicar cualquier `id_clinica`. | [app.py:1551-1595](app.py#L1551-L1595) |
| E11 | 🟡 | Esquemas CH contradictorios: `clickhouse_load.py` crea `diabetes_clinical` **plana** (sin dimensiones); si se ejecuta antes que `clickhouse_setup.py` la app deja de funcionar. | [P5_pipeline_etl/clickhouse_load.py](P5_pipeline_etl/clickhouse_load.py) |
| E12 | 🟡 | Rutas relativas `"dataset/diabetes.parquet"` en scripts ETL: fallan si se ejecutan desde otra carpeta. | `P5_pipeline_etl/*.py` |
| E13 | 🟡 | Escrituras PG + CH sin compensación: si CH falla después del `commit` en PG, quedan desincronizadas sin reintento (hay tabla `cola_etl` sin usar). | `app.py` CRUD clínicas/médicos/pacientes |
| E14 | 🟡 | Último plan de pruebas: **2 fallos** (`test_admin_nav_modules` por ClickHouse caído; `test_csv_load_round_trip` por E5). DAG diario falló el 14-nov por no alcanzar ClickHouse desde Docker (`host.docker.internal` inaccesible). | `plan_pruebas_resultados.json`, `P6_airflow/logs/` |
| E15 | ⚪ | `/reload/status` no tiene decoradores propios (lo protege solo el `before_request`). | [app.py:1374](app.py#L1374) |

### 7.3 Arquitectura y mantenibilidad

| # | Sev. | Problema |
|---|---|---|
| A1 | 🟠 | **Monolito de 7 934 líneas**: `app.py` mezcla rutas, SQL, reglas de negocio, envío de correo, generación de nombres, cobros y DDL. 103 rutas sin blueprints. |
| A2 | 🟠 | **DDL en tiempo de ejecución**: `_ensure_ch_nombre_paciente` lanza `ALTER TABLE … ADD COLUMN` en **cada** consulta de pacientes; `_ensure_modulo_recetas` crea tablas/semillas al abrir `/recetas`. |
| A3 | 🟠 | **Migraciones no versionadas**: 6 scripts `init_*` con dependencias de orden implícitas, mezcla de idempotentes y destructivos, y dos definiciones distintas de las mismas tablas (`init_db.py` vs `init_hospital.py`; `permisos` en `init_hospital` y `init_seguridad`). |
| A4 | 🟡 | Carpetas `P1…P4` solo contienen plantillas: el nombre sugiere módulos que en realidad no existen. |
| A5 | 🟡 | Acoplamiento circular de responsabilidades: `operativo_sync.py` importa de `auth.py` (`esc_ch`). |
| A6 | 🟡 | Patrones repetidos: ~93 aperturas de conexión PG, ~66 `except Exception` genéricos (muchos silencian errores), lógica de "médico de otra clínica" copiada en muchas vistas. |
| A7 | 🟡 | Documentación desactualizada: la spec de `.kiro/` describe la app original (CSV + PG); no hay README ni guía de instalación. |

### 7.4 Rendimiento

| # | Sev. | Problema |
|---|---|---|
| R1 | 🟠 | **Cada petición** abre 2 conexiones PG y ejecuta 6–9 consultas solo para autenticar (roles, permisos, módulos, licencia, sesión). Sin pool de conexiones. |
| R2 | 🟡 | El dashboard lanza **9 consultas** CH separadas (3 `COUNT` podrían ser una con `countIf`). Se crea un cliente ClickHouse nuevo por petición. |
| R3 | 🟡 | Borrados con `ALTER TABLE … DELETE` (mutaciones pesadas y asíncronas en ClickHouse) para operaciones individuales. |
| R4 | ⚪ | `reload_dataset` usa `df.iterrows()` y `executemany` (lento para 100k filas). |

### 7.5 Repositorio y entorno

| # | Sev. | Problema |
|---|---|---|
| G1 | 🔴 | **La mayor parte del código actual no está en git** (≈70 archivos sin seguimiento). Un fallo de disco o un `git clean` perdería el trabajo. |
| G2 | 🟠 | Sin `.gitignore`: `__pycache__/*.pyc` versionados, `.venv` (172 MB), `.hypothesis`, `.pytest_cache`, logs de Airflow expuestos. **`clickhouse_backup.tar.gz` (84 MB) versionado.** |
| G3 | 🟠 | `requirements.txt` incompleto y sin versiones: faltan `requests`, `pyarrow`, `python-docx`, `pytest`, `hypothesis`. El `.venv` actual **no tiene instalados** `flask-login`, `clickhouse-connect` ni `reportlab` (la app no arrancaría con ese entorno). |
| G4 | 🟡 | Archivos residuales: `app.py.bak`, `_tmp_*.py`, `_check_*.py`, `_smoke_informes.py`, `plan_pruebas_*.json/xml`, logs de Airflow. |
| G5 | ⚪ | Mensajes de commit poco descriptivos (`XD`, `xd`, `Cambios`). |

---

## 8. Mejoras recomendadas

### Seguridad (prioridad máxima)
1. Añadir **Flask-WTF / CSRFProtect** y `{{ csrf_token() }}` en todos los formularios y en las peticiones `fetch` que hagan POST.
2. Exigir `SECRET_KEY`, credenciales de PG/CH y Fernet desde **`.env`** (python-dotenv), sin valores por defecto en producción; abortar el arranque si faltan.
3. `debug` controlado por variable de entorno; configurar `SESSION_COOKIE_SECURE`, `HTTPONLY`, `SAMESITE`.
4. Validar `next` en login con el helper `_safe_next_redirect` ya existente.
5. `/reload` solo POST; validación de sesión que **falle en cerrado**.
6. Usar **parámetros** de `clickhouse-connect` (`parameters={...}`) en vez de f-strings.
7. Limitar intentos de login/registro (p. ej. Flask-Limiter) y endurecer la política de contraseñas.
8. Sacar `outbox_portal/` y `backups/` del repositorio.

### Datos e integridad
9. Proteger la BD real: que `prepare_test_env.py` **solo** pueda apuntar a una BD de pruebas (como ya hace `isolated_db`), y separar en `init_operativo.py` la creación (idempotente) de la semilla destructiva (`--reset` explícito).
10. Restaurar y verificar las claves foráneas eliminadas por el `CASCADE` (consulta a `information_schema.table_constraints`).
11. Usar `UInt32` para `id_clinica`/`id_medico` en ClickHouse.
12. Generar IDs con una secuencia (PG) o `generateSerialID`/UUID en vez de `MAX()+1`.
13. Corregir la eliminación de pacientes para usar **un solo tipo de ID** explícito.
14. Usar la tabla `cola_etl` (o reintentos en el DAG diario) para la sincronización PG→CH fallida.

### Arquitectura y código
15. Dividir `app.py` en **blueprints** por dominio y separar capas: `routes` → `services` (reglas) → `repositories` (SQL).
16. Introducir **migraciones versionadas** (Alembic, o como mínimo scripts SQL numerados `001_…sql` con tabla de control) y quitar el DDL en caliente.
17. Pool de conexiones (`psycopg2.pool` o SQLAlchemy Core) y un único cliente ClickHouse reutilizable.
18. Cachear en la sesión (o con TTL corto) roles/permisos/licencia en lugar de consultarlos en cada petición.
19. Validación de formularios centralizada (WTForms o pydantic) con errores 400 en vez de 500.
20. Manejo de errores: `@app.errorhandler` para 404/500, logging estructurado, y quitar `except Exception: pass` que ocultan fallos.

### Calidad, entorno y documentación
21. `.gitignore`, `requirements.txt` con versiones fijadas (o `pyproject.toml`), separando dependencias de desarrollo.
22. README con instalación, orden de inicialización, variables de entorno y cómo ejecutar ETL/Airflow; `.env.example`.
23. Pruebas: fixture que use una BD/CH de pruebas para todo; añadir tests de autorización (médico de otra clínica, roles) y de CSRF.
24. Consolidar JS/CSS repetido en plantillas en archivos estáticos; servir Chart.js/Lucide localmente o con SRI (`integrity`).

---

## 9. Plan de reorganización y optimización

Propuesto en fases para que **la app siga funcionando tras cada paso** y cada fase se pueda revisar por separado. Ninguna fase se iniciará sin tu aprobación.

### Fase 0 — Resguardo (sin cambios de comportamiento)
- Crear `.gitignore` (`.venv/`, `__pycache__/`, `.pytest_cache/`, `.hypothesis/`, `P6_airflow/logs/`, `*.tar.gz`, `outbox_portal/*.txt`, `backups/`, `.env`).
- Hacer commit de todo el código actual sin seguimiento (en una rama nueva) para no perder trabajo.
- Sacar del índice de git los `.pyc` y `clickhouse_backup.tar.gz` (sin borrarlos del disco).
- Hacer un `pg_dump` de la BD antes de cualquier otra cosa.

### Fase 1 — Seguridad urgente
- CSRF, `SECRET_KEY`/credenciales desde `.env`, `debug` por entorno, `next` seguro, `/reload` solo POST, sesión que falle en cerrado.
- Neutralizar los riesgos destructivos: `prepare_test_env.py` solo contra BD de pruebas; `init_operativo.py` con modo `--reset` explícito; mover `prune_pg.py` a `scripts/legacy/` (o eliminarlo, si lo apruebas).

### Fase 2 — Corrección de errores
- E3 (ID ambiguo al eliminar), E4 (UInt8 → UInt32 con migración CH), E6 (IDs), E7 (fallback de auth), E8/E9 (generador sintético coherente), E10 (validación).
- Decidir sobre `/reload` + `load_csv.py`: eliminarlos o reimplementarlos sobre parquet → ClickHouse.
- Revisar y restaurar las FK perdidas.

### Fase 3 — Reestructuración del código
Estructura objetivo propuesta:

```
diabetcare/
├── app/
│   ├── __init__.py            create_app(), registro de blueprints, extensiones
│   ├── config.py              Config por entorno (.env)
│   ├── extensions.py          login_manager, csrf, pools PG/CH
│   ├── auth/                  routes.py, services.py (User, permisos, licencia)
│   ├── dashboard/  registros/  analisis/  dimensiones/  informes/
│   ├── pacientes/  citas/  historias/  recetas/  laboratorio/  derivaciones/
│   ├── admin/                 clinicas, medicos, usuarios, roles, auditoria, infraestructura
│   ├── suscripciones/
│   ├── portal/                "Mi salud"
│   ├── services/              diabetes_flujo, informes, sri_factura_xml, sync_ch, email
│   ├── repositories/          consultas SQL PG y CH
│   ├── templates/             un subdirectorio por blueprint (reemplaza P1…P4)
│   └── static/
├── db/
│   ├── migrations/            001_operativo.sql … (o Alembic)
│   └── seeds/                 datos demo (separados del esquema)
├── etl/                       antes P5_pipeline_etl (solo scripts vigentes)
├── airflow/                   antes P6_airflow
├── scripts/                   utilidades (sync, generar documentos Word)
├── tests/
├── docs/                      ANALISIS_PROYECTO.md, specs, README técnico
├── .env.example  requirements.txt  README.md  run.py
```

Migración por pasos: primero extraer helpers comunes (conexiones, filtros de clínica, auditoría), luego mover cada grupo de rutas a su blueprint **manteniendo las mismas URLs**, ejecutando los tests después de cada blueprint.

### Fase 4 — Optimización
- Pool de conexiones y cliente CH único; caché de permisos/licencia.
- Dashboard en 1–2 consultas (`countIf`); quitar el `ALTER` por petición.
- Reemplazar borrados individuales en CH por `ReplacingMergeTree`/flag `activo` o borrado ligero (`DELETE FROM`).
- ETL: rutas absolutas, carga incremental real, reintentos de sync con `cola_etl`.

### Fase 5 — Limpieza y documentación
- Mover o eliminar (con tu aprobación) archivos obsoletos: `app.py.bak`, `init_db.py`, `load_csv.py`, `_tmp_*.py`, `_check_*.py`, `clickhouse_load.py`, `clickhouse_dimensions.py`, `clickhouse_auth_setup.py`, `prune_pg.py`, resultados de pruebas generados.
- README, `.env.example`, diagrama de BD actualizado, actualizar specs (`.kiro`/`openspec`).
- Ampliar tests (autorización, CSRF, sincronización PG↔CH) y CI básico.

### Archivos candidatos a eliminar o archivar (solo propuesta)

| Archivo | Motivo |
|---|---|
| `app.py.bak` | Copia antigua; git ya guarda el historial. |
| `_tmp_backfill_nombres.py`, `_tmp_check_nombres.py` | Scripts temporales ya ejecutados. |
| `_check_env.py`, `_check_jefe.py`, `_check_schema.py`, `_check_usuarios.py` | Depuración puntual. |
| `init_db.py`, `load_csv.py` (+ sus tests) | Esquema/flujo original reemplazado por `init_hospital` + ClickHouse. |
| `prune_pg.py` | Lista desactualizada; peligroso. |
| `P5_pipeline_etl/clickhouse_load.py`, `clickhouse_dimensions.py`, `clickhouse_auth_setup.py` | Esquemas/tablas que la app no usa. |
| `clickhouse_backup.tar.gz` | Copia binaria de 84 MB; mejor fuera del repo. |
| `plan_pruebas_junit.xml`, `plan_pruebas_resultados.json`, `P6_airflow/logs/*` | Artefactos generados. |

---

**Siguiente paso sugerido:** revisar este análisis y decidir qué fases aprobar. Recomiendo empezar por la **Fase 0** (respaldo en git + `pg_dump`) y la **Fase 1** (CSRF y riesgos destructivos), que tienen el mayor impacto con el menor riesgo.
