# Airflow en DiabetCare

## Qué orquesta

**`diabetcare_etl_daily`**: maestros PostgreSQL → ClickHouse, con controles de calidad.

| Paso | Qué hace | ¿Se puede repetir? |
|---|---|---|
| `verificar_entorno` | Consulta a qué servicios está conectado. **En ensayo** exige base de ensayo, solo lectura y la marca de ensayo en ClickHouse. **En el real** exige `DIABETCARE_AIRFLOW_REAL_AUTORIZADO=1`. Si algo falla, detiene el DAG. | Sí (solo lee) |
| `extraer_operativo` | Clínicas y médicos desde PostgreSQL. | Sí (solo lee) |
| `transformar_operativo` | Normaliza y valida; descarta e informa filas inválidas. | Sí |
| `cargar_dimensiones` | Carga incremental en `dim_clinica` y `dim_medico`: inserta lo nuevo y actualiza lo cambiado. **Nunca** borra ni recrea tablas. | Sí (la 2.ª ejecución no cambia nada) |
| `generar_sinteticos` | Solo si `registros_sinteticos > 0` (por defecto 0). | **No**: añade filas; sin reintentos |
| `controles_calidad` | Bloquean: tabla vacía, valores imposibles, dimensiones vacías, falta de paridad entre PostgreSQL y ClickHouse, ids duplicados. Solo avisan: incoherencias históricas conocidas (año e `id_anio`, rango de edad). | Sí (solo lee) |
| `resumen` | Resultado de la ejecución. | Sí |

**`diabetcare_etl_bootstrap`** (manual, destructivo): PocketBase → dimensiones → recarga de `diabetes_clinical`. Además de `verificar_entorno`, el borrado exige `DIABETCARE_PERMITIR_RECONSTRUCCION_CH=1`. **No se ha ejecutado en ensayo**: sustituiría los datos de la demo.

## Qué sigue fuera de Airflow

- Carga inicial de PostgreSQL: `datos/bd/init_*`, `seed_*`, `load_csv`.
- Migraciones: `scripts/migrar.py`.
- Sincronización en vivo desde la app web, al crear o editar una clínica o un médico (`web/operativo_sync.py`).
- Generación masiva desde la app.
- Alta de pacientes (escribe directamente en ClickHouse).

## Entorno de ensayo

```
python scripts/airflow_ensayo.py arrancar      # comprueba destinos y arranca; UI http://127.0.0.1:8081
python scripts/airflow_ensayo.py ejecutar --esperar                  # ejecución completa
python scripts/airflow_ensayo.py ejecutar --simular-fallo --esperar  # para ver un reintento
python scripts/airflow_ensayo.py estado
python scripts/airflow_ensayo.py detener       # para contenedores, conserva volúmenes
```

Usuario de la UI: `admin`, con la contraseña `AIRFLOW_ADMIN_PASSWORD` del `.env`.

El entorno de ensayo tiene contenedores, volumen y puerto propios. No lee el `.env` del proyecto. Se conecta solo a la base de ensayo indicada (en solo lectura) y al ClickHouse de ensayo.

## Entorno real (`orquestacion/airflow/docker-compose.yaml`)

- Sin reinicio automático.
- Los DAG nuevos se crean pausados.
- El DAG diario sigue pausado.
- Aunque alguien lo despausara, `verificar_entorno` lo detiene sin la autorización expresa.
