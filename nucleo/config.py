"""Conexión PostgreSQL (capa operativa).

Credenciales desde variables de entorno / `.env` (ver .env.example).
DB_PASSWORD es obligatoria: no hay contraseña por defecto en el código.
"""

from env_config import opcional, requerir

DB_CONFIG = {
    "host": opcional("DB_HOST", "localhost"),
    "port": int(opcional("DB_PORT", "5432")),
    "dbname": opcional("DB_NAME", "diabetcare-spec"),
    "user": opcional("DB_USER", "postgres"),
    "password": requerir("DB_PASSWORD"),
}
# Opciones de sesión solo para las conexiones de DiabetCare (p. ej. el Airflow
# de ensayo fija "-c default_transaction_read_only=on"). A diferencia de
# PGOPTIONS, no afecta a otras conexiones del mismo proceso o contenedor.
if opcional("DB_OPTIONS"):
    DB_CONFIG["options"] = opcional("DB_OPTIONS")
