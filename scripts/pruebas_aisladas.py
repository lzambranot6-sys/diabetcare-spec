"""Ejecuta pytest SIN posibilidad de tocar las bases de datos reales.

- No lee `.env` (DIABETCARE_NO_DOTENV=1).
- PostgreSQL y ClickHouse apuntan a 127.0.0.1:1 (puerto cerrado): cualquier
  intento de conexión falla de inmediato, así que ninguna prueba puede leer
  ni modificar datos reales (las que necesitan BD se saltan o fallan).
- Credenciales ficticias, solo para que la configuración cargue.

Uso:
    python scripts/pruebas_aisladas.py                      # tests de seguridad
    python scripts/pruebas_aisladas.py tests/                # toda la suite (aislada)
    python scripts/pruebas_aisladas.py tests/test_x.py -k y  # argumentos de pytest
"""

import os
import secrets
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

ENV_AISLADO = {
    "DIABETCARE_NO_DOTENV": "1",
    "DIABETCARE_PRUEBAS_AISLADAS": "1",
    "DB_HOST": "127.0.0.1",
    "DB_PORT": "1",
    "DB_NAME": "diabetcare_no_existe",
    "DB_USER": "sin_acceso",
    "DB_PASSWORD": "ficticia",
    "CLICKHOUSE_HOST": "127.0.0.1",
    "CLICKHOUSE_PORT": "1",
    "CLICKHOUSE_USER": "sin_acceso",
    "CLICKHOUSE_PASSWORD": "ficticia",
    "SECRET_KEY": secrets.token_urlsafe(48),
    "FLASK_DEBUG": "0",
    "SMTP_HOST": "",
    "POCKETBASE_EMAIL": "",
    "POCKETBASE_PASSWORD": "",
}

# Variables que podrían apuntar a servicios reales: se eliminan del entorno.
_QUITAR_PREFIJOS = ("DB_", "CLICKHOUSE_", "SMTP_", "POCKETBASE_", "TEST_", "DEMO_")


def entorno_aislado() -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith(_QUITAR_PREFIJOS)}
    env.update(ENV_AISLADO)
    return env


def main(argv: list[str]) -> int:
    args = argv or ["tests/test_seguridad.py"]
    cmd = [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", *args]
    print("Pruebas aisladas (BD inalcanzables 127.0.0.1:1, sin .env)")
    return subprocess.call(cmd, cwd=ROOT, env=entorno_aislado())


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
