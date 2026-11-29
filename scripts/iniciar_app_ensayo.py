"""Arranca la app contra una base de ENSAYO, para verla y usarla sin tocar la real.

Por qué: usar la app escribe en la base aunque solo se naveguen páginas
(login -> sesiones/auditoría; GET /recetas, /analisis y
/seguimiento-diabetes/desde-ch/<id> crean expedientes o permisos). Este
lanzador:

  - toma host/usuario/contraseña del servidor PostgreSQL desde `.env` (sin
    imprimirlos) y fuerza DB_NAME a la base de ensayo indicada;
  - instala el guardián de scripts/regresion_ab.py: cualquier conexión
    PostgreSQL a otra base, ClickHouse, SMTP o HTTP saliente se bloquea;
  - sirve en 127.0.0.1 (solo este equipo).

Uso:
    python scripts/iniciar_app_ensayo.py [--db diabetcare_fase3_ensayo] [--puerto 5000]
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import _rutas  # noqa: E402,F401  (carpetas del proyecto)
sys.path.insert(0, str(ROOT / "scripts"))


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="diabetcare_fase3_ensayo")
    ap.add_argument("--puerto", type=int, default=5000)
    ap.add_argument("--ch-ensayo", action="store_true",
                    help="Usar el ClickHouse de ENSAYO (scripts/clickhouse_ensayo.py) en 127.0.0.1:18123")
    a = ap.parse_args(argv)

    from dotenv import dotenv_values

    v = dotenv_values(ROOT / ".env")
    real = v.get("DB_NAME") or "diabetcare-spec"
    if a.db == real or not any(m in a.db for m in ("pruebas", "ensayo")):
        print(f"Base no permitida: {a.db} (debe ser de ensayo)")
        return 2

    # Variables de servicios reales fuera; solo las del servidor PG local.
    for k in list(os.environ):
        if k.startswith(("DB_", "CLICKHOUSE_", "SMTP_", "POCKETBASE_")):
            del os.environ[k]
    os.environ.update({
        "DIABETCARE_NO_DOTENV": "1",
        "DB_HOST": v.get("DB_HOST") or "localhost",
        "DB_PORT": v.get("DB_PORT") or "5432",
        "DB_USER": v.get("DB_USER") or "postgres",
        "DB_PASSWORD": v.get("DB_PASSWORD") or "",
        "DB_NAME": a.db,
        "CLICKHOUSE_HOST": "127.0.0.1", "CLICKHOUSE_PORT": "1",
        "CLICKHOUSE_USER": "sin_acceso", "CLICKHOUSE_PASSWORD": "ficticia",
        "SECRET_KEY": v.get("SECRET_KEY") or os.urandom(32).hex(),
        "FLASK_DEBUG": "0", "SMTP_HOST": "",
        "SHOW_DEMO_HINT": "0",
        # Clínica 6: sin solicitudes de afiliación mientras se verifica su identidad.
        "AFILIACION_EXCLUIR_CLINICAS": os.getenv("AFILIACION_EXCLUIR_CLINICAS", "6"),
    })

    import regresion_ab

    ch_permitido = None
    if a.ch_ensayo:
        import clickhouse_ensayo as che

        os.environ.update({"CLICKHOUSE_HOST": "127.0.0.1", "CLICKHOUSE_PORT": str(che.PUERTO),
                           "CLICKHOUSE_USER": "default",
                           "CLICKHOUSE_PASSWORD": che.CLAVE_ENSAYO.read_text().strip()})
        ch_permitido = ("127.0.0.1", che.PUERTO)
    regresion_ab.instalar_guardian(a.db, ch_permitido)
    os.chdir(ROOT)
    import app as modulo

    # Plantillas y estáticos se recargan al editarlos (solo ensayo; el código
    # Python sigue necesitando reiniciar).
    modulo.app.config["TEMPLATES_AUTO_RELOAD"] = True
    modulo.app.jinja_env.auto_reload = True
    modulo.app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0
    # Cookies propias de ESTA instancia: los navegadores no separan cookies por
    # puerto, así que :5000 y :5001 compartían «session» y una sesión pisaba a
    # la otra (iniciar sesión en una cerraba la de la otra). La firma y las
    # comprobaciones de sesión no cambian.
    modulo.app.config["SESSION_COOKIE_NAME"] = f"dc_ensayo_{a.puerto}"
    modulo.app.config["REMEMBER_COOKIE_NAME"] = f"dc_ensayo_{a.puerto}_recordar"
    print(f"DiabetCare (ENSAYO: {a.db}) en http://127.0.0.1:{a.puerto}/  — Ctrl+C para detener", flush=True)
    modulo.app.run(host="127.0.0.1", port=a.puerto, debug=False, threaded=True, use_reloader=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
