# Estructura del proyecto

| Carpeta | Contenido |
|---|---|
| `app.py` | Aplicación Flask: todas las rutas que aún no tienen módulo propio. Punto de entrada. |
| `_rutas.py` | Añade las carpetas del proyecto a la ruta de Python. Por eso los módulos se importan por su nombre (`import auth`, `from config import DB_CONFIG`) estén donde estén. |
| `web/` | Módulos de la aplicación: permisos y roles (`roles_acceso`, `auth`, `ambitos`, `espacios`), rutas en módulos (`rutas_*`), informes, formularios, validación, sesiones. |
| `web/templates/` | Plantillas Jinja. Subcarpetas por área: `dashboard/`, `registros/`, `pacientes/`, `dimensiones/` (antes P1–P4). |
| `web/static/` | CSS, JavaScript e iconos. |
| `nucleo/` | Configuración y seguridad compartidas: `config`, `env_config`, `ch_config`, `seguridad`, `guardia_bd`, `ids_atomicos`. |
| `datos/etl/` | Extracción, transformación y carga hacia ClickHouse (antes P5), generador sintético y sincronización incremental de maestros (`sync_dimensiones.py`). |
| `datos/bd/` | Inicialización y semillas de PostgreSQL (`init_*`, `seed_*`, `load_csv`, `prune_pg`, `prepare_test_env`). |
| `dataset/` | Conjunto de datos de origen y sus huellas de procedencia (sin mover: lo usan rutas fijas y verificaciones de integridad). |
| `migraciones/` | Migraciones versionadas de PostgreSQL y propuestas de corrección de datos. |
| `orquestacion/airflow/` | DAG, tareas (`etl_tasks.py`), compose del entorno real y de ensayo (antes P6). |
| `orquestacion/clickhouse/` | Compose del ClickHouse local. |
| `scripts/` | Operación y verificación: arrancar ensayo, migrar, Airflow de ensayo, verificadores funcionales. |
| `tests/` | Pruebas (pytest). |
| `docs/` | Documentación, `openspec/` y generadores de documentos (`docs/generadores/`). |
| `backups/`, `outbox_portal/` | Salidas en tiempo de ejecución (sin mover). |

## Comandos

| Qué | Comando |
|---|---|
| App de ensayo (demo) | `python scripts/iniciar_app_ensayo.py --db diabetcare_fase3_ensayo --ch-ensayo` → http://127.0.0.1:5000 |
| App de pruebas | `... --db diabetcare_fase3_ensayo_permisos --ch-ensayo --puerto 5001` |
| Pruebas aisladas | `python scripts/pruebas_aisladas.py tests/` |
| pytest directo | `python -m pytest` (las carpetas se añaden desde `pytest.ini`) |
| Script de base de datos | `python datos/bd/init_hospital.py` (antes `python init_hospital.py`) |
| Airflow de ensayo | ver `docs/AIRFLOW.md` |
