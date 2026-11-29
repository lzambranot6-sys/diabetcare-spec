"""ClickHouse de ENSAYO aislado (contenedor y volumen propios), copia de la real.

Pasos:
  plan    (por defecto) SOLO LECTURA: tamaño de la base real, imagen local,
          puerto libre y espacio en disco. No crea nada.
  crear   docker run de un contenedor NUEVO (diabetcare-ch-ensayo) con volumen
          propio (diabetcare_ch_ensayo), expuesto solo en 127.0.0.1:18123, con
          una contraseña aleatoria guardada fuera del repo.
  copiar  lee la base real con SELECT en modo readonly y escribe en el ensayo:
          estructura (SHOW CREATE) y datos por bloques. La contraseña real nunca
          se envía al servidor de ensayo (no queda en su query_log).

`crear` y `copiar` exigen --confirmar. Nunca escriben en la instancia real:
el cliente real se abre con readonly=1.

Uso:
    python scripts/clickhouse_ensayo.py plan
    python scripts/clickhouse_ensayo.py crear --confirmar
    python scripts/clickhouse_ensayo.py copiar --confirmar
"""

from __future__ import annotations

import argparse
import secrets
import shutil
import socket
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTENEDOR = "diabetcare-ch-ensayo"
VOLUMEN = "diabetcare_ch_ensayo"
PUERTO = 18123
IMAGEN = "clickhouse/clickhouse-server:latest"  # misma versión que la real; ya descargada
CLAVE_ENSAYO = Path.home() / ".diabetcare_ch_ensayo"  # fuera del repo
BASE = "diabetcare"
BLOQUE = 250_000
CONFIG_SIN_LOGS = ROOT / "scripts" / "clickhouse_ensayo_config" / "zz-ensayo-sin-logs.xml"


SOLO_LECTURA = {"readonly": 1, "log_queries": 0}


class LectorReal:
    """Acceso a la instancia REAL solo para leer.

    Comprobado el 19-nov: los ajustes de sesión del cliente (get_client(settings=...))
    NO impiden escrituras en esta versión; el servidor solo hace cumplir
    readonly cuando va en CADA llamada. Este envoltorio:
      - no expone command/insert/raw_insert;
      - añade readonly=1 (el servidor rechaza cualquier escritura o DDL) y
        log_queries=0 (no deja la consulta en system.query_log) a cada llamada.
    """

    def __init__(self, cliente):
        self._c = cliente

    def query(self, sql: str):
        return self._c.query(sql, settings=SOLO_LECTURA)

    def raw_query(self, sql: str, fmt: str = "Native"):
        return self._c.raw_query(sql, fmt=fmt, settings=SOLO_LECTURA)


def _real() -> LectorReal:
    import clickhouse_connect
    from dotenv import dotenv_values

    v = dotenv_values(ROOT / ".env")
    return LectorReal(clickhouse_connect.get_client(
        host=v.get("CLICKHOUSE_HOST") or "localhost", port=int(v.get("CLICKHOUSE_PORT") or 8123),
        username=v.get("CLICKHOUSE_USER") or "default", password=v.get("CLICKHOUSE_PASSWORD") or "",
    ))


def _ensayo():
    import clickhouse_connect

    return clickhouse_connect.get_client(host="127.0.0.1", port=PUERTO, username="default",
                                         password=CLAVE_ENSAYO.read_text().strip())


def _puerto_libre(p: int) -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", p)) != 0


def plan() -> int:
    real = _real()
    filas = real.query(
        "SELECT table, sum(rows), sum(bytes_on_disk) FROM system.parts "
        f"WHERE active AND database = '{BASE}' GROUP BY table ORDER BY 3 DESC").result_rows
    total = sum(int(r[2]) for r in filas)
    print(f"Base real '{BASE}': {len(filas)} tablas, {sum(int(r[1]) for r in filas):,} filas, "
          f"{total / 1e6:.0f} MB en disco")
    img = subprocess.run(["docker", "image", "inspect", IMAGEN, "--format", "{{.Size}}"],
                         capture_output=True, text=True)
    print(f"Imagen {IMAGEN}: {'ya descargada' if img.returncode == 0 else 'NO descargada (habría que descargarla)'}")
    existe = subprocess.run(["docker", "ps", "-a", "--filter", f"name=^{CONTENEDOR}$", "--format", "{{.Names}}"],
                            capture_output=True, text=True).stdout.strip()
    print(f"Contenedor de ensayo: {'ya existe' if existe else 'no existe'}; puerto {PUERTO}: "
          f"{'libre' if _puerto_libre(PUERTO) else 'OCUPADO'}")
    libre = shutil.disk_usage("C:\\").free
    # datos + partes fusionadas que se liberan tras reiniciar + registros internos mínimos
    estimado = total * 1.1 + 60e6
    print(f"Espacio estimado del ensayo: ~{estimado / 1e6:.0f} MB · libre en C: {libre / 1e9:.2f} GB")
    return 0


def crear() -> int:
    if not _puerto_libre(PUERTO):
        print(f"El puerto {PUERTO} está ocupado.")
        return 1
    if not CLAVE_ENSAYO.exists():
        CLAVE_ENSAYO.write_text(secrets.token_urlsafe(24))
    cmd = ["docker", "run", "-d", "--name", CONTENEDOR,
           "-p", f"127.0.0.1:{PUERTO}:8123",
           "-v", f"{VOLUMEN}:/var/lib/clickhouse",
           # Sin registros internos (crecían sin parar y las partes viejas no se
           # liberaban hasta reiniciar: el volumen pasó de 231 a 331 MB en minutos).
           "-v", f"{CONFIG_SIN_LOGS}:/etc/clickhouse-server/config.d/zz-ensayo-sin-logs.xml:ro",
           "-e", "CLICKHOUSE_USER=default",
           "-e", f"CLICKHOUSE_PASSWORD={CLAVE_ENSAYO.read_text().strip()}",
           "-e", "CLICKHOUSE_DEFAULT_ACCESS_MANAGEMENT=1",
           IMAGEN]
    r = subprocess.run(cmd, capture_output=True, text=True)
    print("Contenedor creado." if r.returncode == 0 else f"Error: {r.stderr.strip()[:300]}")
    return r.returncode


def copiar() -> int:
    real, ens = _real(), _ensayo()
    ens.command(f"CREATE DATABASE IF NOT EXISTS {BASE}")
    tablas = [r[0] for r in real.query(
        f"SELECT name FROM system.tables WHERE database = '{BASE}' AND engine LIKE '%MergeTree' "
        "ORDER BY name").result_rows]
    for t in tablas:
        ddl = real.query(f"SHOW CREATE TABLE {BASE}.{t}").result_rows[0][0]
        if ens.query(f"EXISTS TABLE {BASE}.{t}").result_rows[0][0]:
            print(f"  {t}: ya existe en ensayo, se omite")
            continue
        ens.command(ddl)
        n = real.query(f"SELECT count() FROM {BASE}.{t}").result_rows[0][0]
        # Bloques con orden estable (sin ORDER BY, LIMIT/OFFSET puede repetir u
        # omitir filas entre bloques).
        clave = real.query(f"SELECT sorting_key FROM system.tables WHERE database = '{BASE}' "
                           f"AND name = '{t}'").result_rows[0][0] or "tuple()"
        orden = clave if clave != "tuple()" else "*"
        for desde in range(0, n, BLOQUE):
            datos = real.raw_query(
                f"SELECT * FROM {BASE}.{t} ORDER BY {orden} LIMIT {BLOQUE} OFFSET {desde}",
                fmt="Native")
            ens.raw_insert(f"{BASE}.{t}", insert_block=datos, fmt="Native")
        huella = (f"SELECT count(), sum(cityHash64(*)) FROM {BASE}.{t}")
        h_real, h_ens = real.query(huella).result_rows[0], ens.query(huella).result_rows[0]
        ok = tuple(h_real) == tuple(h_ens)
        print(f"  {t}: {h_ens[0]:,} / {n:,} filas · huella {'IDÉNTICA' if ok else 'DISTINTA'}")
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("paso", nargs="?", default="plan", choices=["plan", "crear", "copiar"])
    ap.add_argument("--confirmar", action="store_true")
    a = ap.parse_args(argv)
    if a.paso != "plan" and not a.confirmar:
        print(f"`{a.paso}` crea o copia datos: añade --confirmar tras la autorización.")
        return 2
    return {"plan": plan, "crear": crear, "copiar": copiar}[a.paso]()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
