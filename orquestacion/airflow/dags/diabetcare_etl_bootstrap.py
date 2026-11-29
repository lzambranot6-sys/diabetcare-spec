"""
DAG manual de bootstrap — extrae de PocketBase, reconstruye dimensiones,
carga el parquet en ClickHouse y sincroniza maestros PG.

Ejecutar una sola vez al levantar el entorno analítico (destructivo en tablas CH).
Protegido dos veces: verificar_entorno (ensayo seguro o autorización expresa
para datos reales) y DIABETCARE_PERMITIR_RECONSTRUCCION_CH=1 para el DROP.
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
    task_extract_pocketbase,
    task_load_clickhouse,
    task_notify,
    task_quality_checks,
    task_sync_operativo_ch,
    task_transform_dimensions,
    task_verificar_entorno,
)


def _notify_success(**context):
    task_notify(**context)


default_args = {
    "owner": "diabetcare",
    "depends_on_past": False,
    "retries": 1,
    "retry_delay": timedelta(minutes=10),
}


with DAG(
    dag_id="diabetcare_etl_bootstrap",
    description="Setup inicial ClickHouse (dimensiones + parquet + maestros PG)",
    schedule=None,
    start_date=datetime(2026, 1, 1),
    catchup=False,
    max_active_runs=1,
    tags=["diabetcare", "etl", "bootstrap"],
    default_args=default_args,
) as dag:

    verificar = PythonOperator(
        task_id="verificar_entorno",
        python_callable=task_verificar_entorno,
        retries=0,
    )
    extract_pocketbase = PythonOperator(
        task_id="extract_pocketbase",
        python_callable=task_extract_pocketbase,
    )

    transform_dimensions = PythonOperator(
        task_id="transform_dimensions",
        python_callable=task_transform_dimensions,
    )

    load_clickhouse = PythonOperator(
        task_id="load_clickhouse",
        python_callable=task_load_clickhouse,
    )

    sync_operativo = PythonOperator(
        task_id="sync_operativo_ch",
        python_callable=task_sync_operativo_ch,
    )

    quality_checks = PythonOperator(
        task_id="quality_checks",
        python_callable=task_quality_checks,
    )

    notify = PythonOperator(
        task_id="notify",
        python_callable=_notify_success,
    )

    verificar >> extract_pocketbase >> transform_dimensions >> load_clickhouse >> sync_operativo >> quality_checks >> notify
