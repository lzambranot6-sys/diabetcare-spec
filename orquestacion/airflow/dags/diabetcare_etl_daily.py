"""
DAG diario DiabetCare — maestros PostgreSQL → ClickHouse con controles de calidad.

Orden (cada paso es una tarea visible en la UI de Airflow):

  verificar_entorno      a qué servicios se conecta de verdad; en ensayo exige
                         PostgreSQL de ensayo en solo lectura y ClickHouse con
                         marca de ensayo; contra datos reales exige autorización
  extraer_operativo      clínicas y médicos desde PostgreSQL (solo lectura)
  transformar_operativo  normaliza y valida las filas
  cargar_dimensiones     carga INCREMENTAL en ClickHouse (sin DROP ni vaciados)
  generar_sinteticos     opcional (registros_sinteticos > 0); NO idempotente
  controles_calidad      conteos, rangos, paridad PG↔CH, avisos históricos
  resumen                resultado de la ejecución

Parámetros (Trigger DAG w/ config):
  - registros_sinteticos: int, por defecto 0 (no genera nada)
  - simular_fallo: bool, solo en ensayo; el primer intento de
    transformar_operativo falla para observar el reintento
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.python import PythonOperator

PROJECT_ROOT = os.getenv("DIABETCARE_ROOT", "/opt/diabetcare")
for _ruta in (PROJECT_ROOT, os.path.join(PROJECT_ROOT, "orquestacion", "airflow")):
    if _ruta not in sys.path:
        sys.path.insert(0, _ruta)
import _rutas  # noqa: E402,F401
from etl_tasks import (  # noqa: E402
    task_cargar_dimensiones,
    task_controles_calidad,
    task_extract_clinical_from_conf,
    task_extraer_operativo,
    task_resumen,
    task_transformar_operativo,
    task_verificar_entorno,
)

ENSAYO = (os.getenv("DIABETCARE_ENTORNO") or "").strip().lower() == "ensayo"
ALERT_EMAIL = os.getenv("AIRFLOW_ALERT_EMAIL", "").strip()
default_args = {
    "owner": "diabetcare",
    "depends_on_past": False,
    "email": [ALERT_EMAIL] if ALERT_EMAIL else [],
    "email_on_failure": bool(ALERT_EMAIL),
    "email_on_retry": False,
    "retries": 2,
    # En ensayo el reintento se ve en segundos; en producción, 5 minutos.
    "retry_delay": timedelta(seconds=20) if ENSAYO else timedelta(minutes=5),
}

with DAG(
    dag_id="diabetcare_etl_daily",
    description="Maestros PG → ClickHouse (incremental) y controles de calidad",
    # En ensayo solo se lanza a mano; en el entorno real sigue pausado y
    # además exige autorización expresa (ver task_verificar_entorno).
    schedule=None if ENSAYO else "0 2 * * *",
    start_date=datetime(2026, 1, 1),
    catchup=False,
    max_active_runs=1,
    tags=["diabetcare", "etl", "clickhouse"] + (["ensayo"] if ENSAYO else []),
    default_args=default_args,
    params={"registros_sinteticos": 0, "simular_fallo": False},
) as dag:
    verificar = PythonOperator(task_id="verificar_entorno", python_callable=task_verificar_entorno,
                               retries=0)
    extraer = PythonOperator(task_id="extraer_operativo", python_callable=task_extraer_operativo)
    transformar = PythonOperator(task_id="transformar_operativo", python_callable=task_transformar_operativo)
    cargar = PythonOperator(task_id="cargar_dimensiones", python_callable=task_cargar_dimensiones)
    # Sin reintentos: inserta en ClickHouse y un reintento duplicaría filas.
    generar_sinteticos = PythonOperator(task_id="generar_sinteticos",
                                        python_callable=task_extract_clinical_from_conf, retries=0)
    calidad = PythonOperator(task_id="controles_calidad", python_callable=task_controles_calidad)
    resumen = PythonOperator(task_id="resumen", python_callable=task_resumen)

    verificar >> extraer >> transformar >> cargar >> generar_sinteticos >> calidad >> resumen
