"""Conexión ClickHouse compartida (Flask, ETL, Airflow).

Credenciales desde variables de entorno / `.env` (ver .env.example).
CLICKHOUSE_PASSWORD es obligatoria: no hay contraseña por defecto en el código.
"""

import clickhouse_connect

from env_config import opcional, requerir


def get_ch_client():
    return clickhouse_connect.get_client(
        host=opcional("CLICKHOUSE_HOST", "localhost"),
        port=int(opcional("CLICKHOUSE_PORT", "8123")),
        username=opcional("CLICKHOUSE_USER", "default"),
        password=requerir("CLICKHOUSE_PASSWORD"),
    )
