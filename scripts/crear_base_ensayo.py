"""Crea una base PostgreSQL de ENSAYO a partir de la real (Fase 2, decisión F).

Pasos:
  1. pg_dump (formato custom) de la base real -> carpeta protegida de respaldos.
     Es una operación de SOLO LECTURA sobre la base real.
  2. Verifica el volcado (pg_restore --list) y calcula su SHA-256.
  3. Crea la base de ensayo (CREATE DATABASE) y restaura el volcado en ella.
  4. Compara el número de filas de cada tabla entre real y ensayo (solo lectura).

Defensas:
  - El nombre de destino debe contener "pruebas" o "ensayo" y ser distinto de
    la base real. Si la base de destino YA existe, el script se detiene (nunca
    borra ni sobrescribe nada).
  - No imprime credenciales: la contraseña se pasa a las herramientas por la
    variable PGPASSWORD del proceso hijo.

Uso:
    python scripts/crear_base_ensayo.py [--destino diabetcare_fase2_pruebas]
                                        [--respaldos C:\\ruta\\carpeta]
"""

from __future__ import annotations

import argparse
import hashlib
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import _rutas  # noqa: E402,F401  (carpetas del proyecto)

from env_config import opcional, requerir  # noqa: E402

PG_BIN = Path(os.getenv("PG_BIN", r"C:\Program Files\PostgreSQL\18\bin"))
RESPALDOS_DEFECTO = Path.home() / "DiabetCare_respaldos" / f"{datetime.now():%Y-%m-%d}_fase2"
MARCAS_ENSAYO = ("pruebas", "ensayo")


def _herramienta(nombre: str) -> str:
    exe = PG_BIN / f"{nombre}.exe"
    return str(exe) if exe.exists() else nombre


def _origen() -> dict:
    return {
        "host": opcional("DB_HOST", "localhost"),
        "port": opcional("DB_PORT", "5432"),
        "user": opcional("DB_USER", "postgres"),
        "dbname": opcional("DB_NAME", "diabetcare-spec"),
        "password": requerir("DB_PASSWORD"),
    }


def _env_pg(cfg: dict) -> dict:
    env = dict(os.environ)
    env["PGPASSWORD"] = cfg["password"]
    return env


def _conn_args(cfg: dict) -> list[str]:
    return ["-h", cfg["host"], "-p", str(cfg["port"]), "-U", cfg["user"]]


def validar_destino(destino: str, origen: str) -> None:
    if destino == origen:
        raise SystemExit("El destino no puede ser la base real.")
    if not any(m in destino.lower() for m in MARCAS_ENSAYO):
        raise SystemExit(f"El nombre de destino debe contener {MARCAS_ENSAYO}.")


def _sha256(ruta: Path) -> str:
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        for bloque in iter(lambda: f.read(1 << 20), b""):
            h.update(bloque)
    return h.hexdigest()


def _conteos(cfg: dict, dbname: str) -> dict[str, int]:
    import psycopg2
    from psycopg2 import sql

    c = dict(cfg, dbname=dbname)
    conn = psycopg2.connect(**c)
    try:
        conn.set_session(readonly=True)
        with conn.cursor() as cur:
            cur.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema='public' AND table_type='BASE TABLE' ORDER BY 1"
            )
            tablas = [r[0] for r in cur.fetchall()]
            res = {}
            for t in tablas:
                cur.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(t)))
                res[t] = cur.fetchone()[0]
            return res
    finally:
        conn.close()


def _existe_base(cfg: dict, dbname: str) -> bool:
    import psycopg2

    conn = psycopg2.connect(**dict(cfg, dbname="postgres"))
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (dbname,))
            return cur.fetchone() is not None
    finally:
        conn.close()


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--destino", default="diabetcare_fase2_pruebas")
    ap.add_argument("--respaldos", type=Path, default=RESPALDOS_DEFECTO)
    ap.add_argument("--desde-volcado", type=Path, default=None,
                    help="Restaurar este volcado en vez de generar uno nuevo")
    args = ap.parse_args(argv)

    cfg = _origen()
    validar_destino(args.destino, cfg["dbname"])
    if _existe_base(cfg, args.destino):
        print(f"La base {args.destino} ya existe: no se toca. Nada que hacer.")
        return 1

    env = _env_pg(cfg)
    if args.desde_volcado:
        volcado = args.desde_volcado
        if not volcado.is_file():
            raise SystemExit(f"No existe el volcado {volcado}.")
        print(f"1) Se reutiliza el volcado existente {volcado} (sha256 {_sha256(volcado)[:16]}…)")
    else:
        args.respaldos.mkdir(parents=True, exist_ok=True)
        volcado = args.respaldos / f"{cfg['dbname']}_{datetime.now():%Y-%m-%d_%H%M}.dump"
        if volcado.exists():
            raise SystemExit(f"Ya existe {volcado}; no se sobrescribe.")
        print(f"1) pg_dump (solo lectura) de la base real -> {volcado}")
        subprocess.run(
            [_herramienta("pg_dump"), *_conn_args(cfg), "-Fc", "-f", str(volcado), cfg["dbname"]],
            env=env, check=True,
        )
        lista = subprocess.run(
            [_herramienta("pg_restore"), "--list", str(volcado)],
            capture_output=True, text=True, check=True,
        ).stdout
        n_datos = sum(1 for l in lista.splitlines() if " TABLE DATA " in l)
        n_fk = sum(1 for l in lista.splitlines() if " FK CONSTRAINT " in l)
        digest = _sha256(volcado)
        with open(args.respaldos / "SHA256SUMS.txt", "a", encoding="utf-8") as f:
            f.write(f"{digest}  {volcado.name}\n")
        print(f"   {volcado.stat().st_size:,} bytes · {n_datos} tablas con datos · {n_fk} FK · sha256 {digest[:16]}…")

    print(f"2) CREATE DATABASE {args.destino} y restauración")
    subprocess.run(
        [_herramienta("createdb"), *_conn_args(cfg), "-T", "template0", args.destino],
        env=env, check=True,
    )
    r = subprocess.run(
        [_herramienta("pg_restore"), *_conn_args(cfg), "--no-owner", "-d", args.destino, str(volcado)],
        env=env, capture_output=True, text=True,
    )
    if r.returncode != 0:
        avisos = [l for l in r.stderr.splitlines() if l.strip()]
        print(f"   pg_restore terminó con avisos ({len(avisos)} líneas); primeras:")
        for l in avisos[:10]:
            print("   ", l[:200])

    print("3) Comparación de filas por tabla (solo lectura)")
    real = _conteos(cfg, cfg["dbname"])
    ensayo = _conteos(cfg, args.destino)
    difs = {t: (real.get(t), ensayo.get(t)) for t in set(real) | set(ensayo) if real.get(t) != ensayo.get(t)}
    print(f"   tablas: real={len(real)} ensayo={len(ensayo)} · filas real={sum(real.values()):,} ensayo={sum(ensayo.values()):,}")
    if difs:
        print(f"   DIFERENCIAS en {len(difs)} tablas:")
        for t, (a, b) in sorted(difs.items()):
            print(f"     {t}: real={a} ensayo={b}")
        return 2
    print("   Ensayo idéntico a la real en tablas y filas.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
