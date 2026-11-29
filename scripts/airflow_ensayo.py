"""Airflow de ENSAYO: arrancar, observar y ejecutar el DAG diario sin tocar datos reales.

Uso:
    python scripts/airflow_ensayo.py arrancar [--db diabetcare_fase3_ensayo]
    python scripts/airflow_ensayo.py ejecutar [--simular-fallo] [--sinteticos N]
    python scripts/airflow_ensayo.py estado
    python scripts/airflow_ensayo.py detener          (para contenedores; conserva volúmenes)

Antes de arrancar comprueba, consultando los servicios (no solo los nombres):
  - espacio libre suficiente;
  - que la base PostgreSQL elegida es de ensayo, no la real, existe y se abre
    en SOLO LECTURA;
  - que el ClickHouse de destino es el contenedor de ensayo (puerto 18123) y
    deja en él la marca ensayo_meta.marca = 'ensayo', que el DAG exige;
  - que el Airflow del entorno real (p6_airflow) no está ejecutándose.
Las credenciales salen de .env y del archivo de clave de ensayo y se pasan a
docker compose por variables de proceso: no se escriben ni se imprimen.
UI: http://127.0.0.1:8081 (usuario admin, contraseña AIRFLOW_ADMIN_PASSWORD de .env).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "scripts"))
import _rutas  # noqa: E402,F401
import clickhouse_ensayo as che  # noqa: E402
from migrar import base_real, es_ensayo  # noqa: E402

COMPOSE = RAIZ / "orquestacion" / "airflow" / "docker-compose.ensayo.yaml"
PROYECTO = "diabetcare_airflow_ensayo"
DAG = "diabetcare_etl_daily"
MIN_LIBRE_GB = 2.0


def _env_compose(db: str) -> dict:
    from dotenv import dotenv_values

    v = dotenv_values(RAIZ / ".env")
    faltan = [k for k in ("AIRFLOW_DB_PASSWORD", "AIRFLOW_FERNET_KEY", "AIRFLOW_ADMIN_PASSWORD", "DB_PASSWORD")
              if not v.get(k)]
    if faltan:
        sys.exit(f"Faltan en .env: {', '.join(faltan)}")
    env = dict(os.environ)
    env.update({
        "AIRFLOW_DB_PASSWORD": v["AIRFLOW_DB_PASSWORD"], "AIRFLOW_FERNET_KEY": v["AIRFLOW_FERNET_KEY"],
        "AIRFLOW_ADMIN_PASSWORD": v["AIRFLOW_ADMIN_PASSWORD"], "DB_PASSWORD": v["DB_PASSWORD"],
        "DB_USER": v.get("DB_USER") or "postgres", "AIRFLOW_ENSAYO_DB": db, "DB_NAME_REAL": base_real(),
        "CLICKHOUSE_ENSAYO_PUERTO": str(che.PUERTO),
        "CLICKHOUSE_ENSAYO_PASSWORD": che.CLAVE_ENSAYO.read_text().strip(),
    })
    return env


def _compose(env, *args, capturar=False):
    cmd = ["docker", "compose", "-p", PROYECTO, "-f", str(COMPOSE), *args]
    if capturar:
        return subprocess.run(cmd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return subprocess.call(cmd, env=env)


def _airflow(*args) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", "exec", f"{PROYECTO}-airflow-scheduler-1", "airflow", *args],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")


def comprobar(db: str) -> None:
    libre = shutil.disk_usage(RAIZ).free / 1e9
    print(f"Espacio libre: {libre:.1f} GB")
    if libre < MIN_LIBRE_GB:
        sys.exit(f"Menos de {MIN_LIBRE_GB} GB libres: no se arranca nada.")
    if db == base_real() or not es_ensayo(db):
        sys.exit(f"«{db}» no es una base de ensayo (la real es otra y está protegida).")
    import psycopg2
    from dotenv import dotenv_values

    v = dotenv_values(RAIZ / ".env")
    with psycopg2.connect(host=v.get("DB_HOST") or "localhost", port=v.get("DB_PORT") or 5432,
                          user=v.get("DB_USER") or "postgres", password=v["DB_PASSWORD"], dbname=db,
                          options="-c default_transaction_read_only=on") as c, c.cursor() as cur:
        cur.execute("SELECT current_database(), current_setting('transaction_read_only'), "
                    "(SELECT count(*) FROM clinicas), (SELECT count(*) FROM medicos)")
        nombre, ro, n_cli, n_med = cur.fetchone()
        c.rollback()
    print(f"PostgreSQL: base «{nombre}» en solo lectura={ro} ({n_cli} clínicas, {n_med} médicos)")
    puerto = subprocess.run(["docker", "port", che.CONTENEDOR, "8123"], capture_output=True, text=True).stdout
    if f":{che.PUERTO}" not in puerto:
        sys.exit(f"El puerto {che.PUERTO} no es del contenedor {che.CONTENEDOR} (¿está apagado?).")
    import clickhouse_connect

    ch = clickhouse_connect.get_client(host="127.0.0.1", port=che.PUERTO, username="default",
                                       password=che.CLAVE_ENSAYO.read_text().strip())
    ch.command("CREATE DATABASE IF NOT EXISTS ensayo_meta")
    ch.command("CREATE TABLE IF NOT EXISTS ensayo_meta.marca (entorno String, creada DateTime DEFAULT now()) "
               "ENGINE = TinyLog")
    if not ch.query("SELECT count() FROM ensayo_meta.marca").result_rows[0][0]:
        ch.insert("ensayo_meta.marca", [["ensayo"]], column_names=["entorno"])
    print(f"ClickHouse de ensayo: contenedor {che.CONTENEDOR}, puerto {che.PUERTO}, marca de ensayo presente")
    reales = subprocess.run(["docker", "ps", "--filter", "name=p6_airflow-airflow", "--format", "{{.Names}}"],
                            capture_output=True, text=True).stdout.split()
    if reales:
        sys.exit(f"El Airflow del entorno REAL está en marcha ({', '.join(reales)}). Detenlo antes.")
    print("Airflow del entorno real: detenido")


def arrancar(a) -> int:
    comprobar(a.db)
    (COMPOSE.parent / "logs_ensayo").mkdir(exist_ok=True)
    env = _env_compose(a.db)
    if _compose(env, "up", "-d"):
        return 1
    print("Esperando a que el planificador cargue los DAG…")
    for _ in range(90):
        r = _airflow("dags", "list", "-o", "json")
        if r.returncode == 0 and DAG in r.stdout:
            print("DAG cargados. UI: http://127.0.0.1:8081")
            return 0
        time.sleep(5)
    print("Los DAG no aparecieron a tiempo; revisa: python scripts/airflow_ensayo.py estado")
    return 1


def ejecutar(a) -> int:
    conf = {"registros_sinteticos": int(a.sinteticos), "simular_fallo": bool(a.simular_fallo)}
    _airflow("dags", "unpause", DAG)  # sin programación en ensayo: solo corre lo que se lance
    r = _airflow("dags", "trigger", DAG, "-c", json.dumps(conf), "-o", "json")
    # La salida mezcla líneas de registro de Airflow con el JSON del resultado.
    linea = next((l for l in reversed(r.stdout.splitlines()) if l.lstrip().startswith("[")), "")
    if r.returncode or not linea:
        print(r.stdout[-1500:], r.stderr[-1500:])
        return 1
    run_id = json.loads(linea)[0]["dag_run_id"]
    print(f"Ejecución {run_id} lanzada. Sigue el progreso en http://127.0.0.1:8081/dags/{DAG}/grid")
    if not a.esperar:
        return 0
    for _ in range(180):
        time.sleep(5)
        st = [l for l in _airflow("dags", "state", DAG, run_id).stdout.strip().splitlines() if "INFO" not in l]
        estado = st[-1] if st else "?"
        if estado in ("success", "failed"):
            print(_airflow("tasks", "states-for-dag-run", DAG, run_id).stdout)
            print(f"Resultado: {estado}")
            return 0 if estado == "success" else 1
    print("Sigue en curso; consúltalo en la UI.")
    return 0


def estado(a) -> int:
    subprocess.call(["docker", "ps", "-a", "--filter", f"name={PROYECTO}", "--format", "{{.Names}}  {{.Status}}"])
    r = _airflow("dags", "list")
    print(r.stdout or r.stderr)
    r = _airflow("dags", "list-runs", "-d", DAG)
    print(r.stdout or r.stderr)
    return 0


def detener(a) -> int:
    return _compose(_env_compose(a.db), "stop")


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for nombre in ("arrancar", "ejecutar", "estado", "detener"):
        s = sub.add_parser(nombre)
        s.add_argument("--db", default="diabetcare_fase3_ensayo")
        if nombre == "ejecutar":
            s.add_argument("--simular-fallo", action="store_true")
            s.add_argument("--sinteticos", default=0)
            s.add_argument("--esperar", action="store_true")
    a = ap.parse_args()
    return {"arrancar": arrancar, "ejecutar": ejecutar, "estado": estado, "detener": detener}[a.cmd](a)


if __name__ == "__main__":
    raise SystemExit(main())
