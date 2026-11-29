"""Ejecuta pytest contra una base PostgreSQL de ENSAYO (nunca la real).

- Toma host/puerto/usuario/contraseña del `.env` (sin imprimirlos) pero
  fuerza DB_NAME a la base de ensayo indicada, que debe contener "pruebas"
  o "ensayo" y ser distinta de la base real.
- ClickHouse apunta a 127.0.0.1:1 (cerrado); SMTP y PocketBase vacíos.
- Activa DIABETCARE_PRUEBAS_ENSAYO=1: solo las pruebas marcadas con
  `requiere_ensayo` se ejecutan en este modo.

Crea antes la base con scripts/crear_base_ensayo.py.

Uso:
    python scripts/pruebas_ensayo.py --db diabetcare_fase2_pruebas tests/test_x.py
"""

from __future__ import annotations

import argparse
import os
import secrets
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MARCAS = ("pruebas", "ensayo")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="diabetcare_fase2_pruebas")
    args, resto = ap.parse_known_args(argv)

    from dotenv import dotenv_values

    vals = dotenv_values(ROOT / ".env")
    real = vals.get("DB_NAME") or "diabetcare-spec"
    if args.db == real or not any(m in args.db for m in MARCAS):
        print(f"Base no permitida para ensayo: {args.db}")
        return 2

    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("DB_", "CLICKHOUSE_", "SMTP_", "POCKETBASE_", "DEMO_"))}
    env.update({
        "DIABETCARE_NO_DOTENV": "1",
        "DIABETCARE_PRUEBAS_ENSAYO": "1",
        "DB_HOST": vals.get("DB_HOST") or "localhost",
        "DB_PORT": vals.get("DB_PORT") or "5432",
        "DB_USER": vals.get("DB_USER") or "postgres",
        "DB_PASSWORD": vals.get("DB_PASSWORD") or "",
        "DB_NAME": args.db,
        "CLICKHOUSE_HOST": "127.0.0.1", "CLICKHOUSE_PORT": "1",
        "CLICKHOUSE_USER": "sin_acceso", "CLICKHOUSE_PASSWORD": "ficticia",
        "SECRET_KEY": secrets.token_urlsafe(48),
        "FLASK_DEBUG": "0", "SMTP_HOST": "",
        "POCKETBASE_EMAIL": "", "POCKETBASE_PASSWORD": "",
    })
    print(f"Pruebas de ENSAYO sobre la base {args.db} (ClickHouse cerrado)")
    cmd = [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", *(resto or ["tests/"])]
    return subprocess.call(cmd, cwd=ROOT, env=env)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
