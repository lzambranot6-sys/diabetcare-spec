"""Migraciones versionadas de PostgreSQL (Fase 2, tarea 8).

Archivos: migraciones/pg_NNN_*.sql (orden por nombre). Control de versión en
la tabla schema_migraciones (version, sha256, aplicada_en, aplicada_por).

Comandos:
    estado   --db BASE                 qué migraciones están aplicadas (solo lectura)
    simular  --db BASE [--hasta pg_002] aplica las pendientes en UNA transacción,
                                        verifica y hace ROLLBACK (no deja cambios)
    aplicar  --db BASE --migracion pg_001_fks [--base-real-autorizada]

Defensas:
  - Sobre la base REAL (DB_NAME del .env) `simular` y `aplicar` se niegan salvo
    --base-real-autorizada (debe existir autorización expresa del propietario).
  - Cada migración corre en una transacción. Antes y después se cuentan las
    filas de todas las tablas: si cambia alguna tabla preexistente (salvo las
    permitidas para esa migración), se hace ROLLBACK. Así ninguna migración
    puede borrar ni modificar registros sin que se note.
  - Una migración ya aplicada con otro contenido (sha256 distinto) bloquea.
  - Credenciales desde .env; nunca se imprimen.
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIR = ROOT / "migraciones"
MARCAS_ENSAYO = ("pruebas", "ensayo")
# Tablas cuyas filas puede cambiar cada migración (el resto debe quedar igual).
PERMITIDO_CAMBIAR = {"pg_003_catalogo_medicamentos": {"medicamentos"}}

DDL_CONTROL = """
CREATE TABLE IF NOT EXISTS schema_migraciones (
    version      VARCHAR(120) PRIMARY KEY,
    sha256       CHAR(64) NOT NULL,
    aplicada_en  TIMESTAMP NOT NULL DEFAULT NOW(),
    aplicada_por VARCHAR(120)
)
"""


def migraciones() -> list[tuple[str, Path, str]]:
    out = []
    for p in sorted(DIR.glob("pg_*.sql")):
        out.append((p.stem, p, hashlib.sha256(p.read_bytes()).hexdigest()))
    return out


def conectar(db: str):
    import psycopg2
    from dotenv import dotenv_values

    v = dotenv_values(ROOT / ".env")
    return psycopg2.connect(
        host=v.get("DB_HOST") or "localhost", port=v.get("DB_PORT") or "5432",
        user=v.get("DB_USER") or "postgres", password=v.get("DB_PASSWORD") or "",
        dbname=db,
    )


def base_real() -> str:
    from dotenv import dotenv_values

    return dotenv_values(ROOT / ".env").get("DB_NAME") or "diabetcare-spec"


def es_ensayo(db: str) -> bool:
    return db != base_real() and any(m in db for m in MARCAS_ENSAYO)


def aplicadas(cur) -> dict[str, str]:
    cur.execute("SELECT to_regclass('public.schema_migraciones') IS NOT NULL")
    if not cur.fetchone()[0]:
        return {}
    cur.execute("SELECT version, sha256 FROM schema_migraciones")
    return dict(cur.fetchall())


def conteos(cur) -> dict[str, int]:
    from psycopg2 import sql

    cur.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1")
    res = {}
    for (t,) in cur.fetchall():
        cur.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(t)))
        res[t] = cur.fetchone()[0]
    return res


def fks(cur) -> dict[str, bool]:
    cur.execute("SELECT conname, convalidated FROM pg_constraint WHERE contype = 'f'")
    return dict(cur.fetchall())


def ejecutar_una(cur, version: str, ruta: Path) -> list[str]:
    """Ejecuta la migración y verifica que no cambió ninguna fila preexistente.
    Devuelve el resumen; lanza RuntimeError si la verificación falla."""
    antes, fk_antes = conteos(cur), fks(cur)
    cur.execute(ruta.read_text(encoding="utf-8"))
    despues, fk_despues = conteos(cur), fks(cur)
    permitido = PERMITIDO_CAMBIAR.get(version, set()) | {"schema_migraciones"}
    cambiadas = {t: (antes[t], despues.get(t)) for t in antes
                 if t not in permitido and antes[t] != despues.get(t)}
    if cambiadas:
        raise RuntimeError(f"{version} modificó filas existentes: {cambiadas}")
    nuevas_tablas = sorted(set(despues) - set(antes))
    nuevas_fk = sorted(set(fk_despues) - set(fk_antes))
    no_validas = [n for n in nuevas_fk if not fk_despues[n]]
    resumen = [f"{version}: tablas nuevas {nuevas_tablas or '—'}; "
               f"FK nuevas {len(nuevas_fk)} (validadas {len(nuevas_fk) - len(no_validas)}, "
               f"NOT VALID {len(no_validas)})"]
    if no_validas:
        resumen.append(f"   NOT VALID (conservan huérfanos): {', '.join(no_validas)}")
    for t in sorted(permitido & set(despues)):
        if t != "schema_migraciones" and antes.get(t) != despues.get(t):
            resumen.append(f"   {t}: {antes.get(t, 0)} -> {despues[t]} filas")
    return resumen


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for nombre in ("estado", "simular", "aplicar"):
        p = sub.add_parser(nombre)
        p.add_argument("--db", required=True)
        p.add_argument("--base-real-autorizada", action="store_true")
        if nombre == "simular":
            p.add_argument("--hasta", default=None)
        if nombre == "aplicar":
            p.add_argument("--migracion", required=True)
    a = ap.parse_args(argv)

    if a.cmd != "estado" and not es_ensayo(a.db) and not a.base_real_autorizada:
        print(f"La base '{a.db}' no es de ensayo. `{a.cmd}` requiere autorización expresa "
              "del propietario y --base-real-autorizada.")
        return 2

    conn = conectar(a.db)
    try:
        cur = conn.cursor()
        hechas = aplicadas(cur)
        todas = migraciones()
        for v, _, sha in todas:
            if v in hechas and hechas[v] != sha:
                print(f"BLOQUEADO: {v} se aplicó con otro contenido (sha256 distinto).")
                return 3
        pendientes = [(v, p, s) for v, p, s in todas if v not in hechas]

        if a.cmd == "estado":
            for v, _, sha in todas:
                print(f"{'APLICADA ' if v in hechas else 'pendiente'}  {v}  {sha[:12]}")
            conn.rollback()
            return 0

        if a.cmd == "simular":
            if a.hasta:
                pendientes = [m for m in pendientes if m[0] <= a.hasta or m[0].startswith(a.hasta)]
            print(f"SIMULACIÓN en '{a.db}' (todo se revierte al final)")
            try:
                for v, p, _ in pendientes:
                    for linea in ejecutar_una(cur, v, p):
                        print("  " + linea)
                print("  Verificación correcta: ninguna fila preexistente cambió.")
            finally:
                conn.rollback()
            return 0

        objetivo = [m for m in pendientes if m[0] == a.migracion]
        if not objetivo:
            print(f"{a.migracion}: no existe o ya está aplicada.")
            return 1
        anteriores = [m for m in pendientes if m[0] < a.migracion]
        if anteriores:
            print(f"Antes hay que aplicar: {[m[0] for m in anteriores]}")
            return 1
        v, p, sha = objetivo[0]
        try:
            resumen = ejecutar_una(cur, v, p)
            cur.execute(DDL_CONTROL)
            cur.execute(
                "INSERT INTO schema_migraciones (version, sha256, aplicada_por) VALUES (%s, %s, %s)",
                (v, sha, getpass.getuser()[:120]),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        for linea in resumen:
            print(linea)
        print(f"{v} aplicada en '{a.db}'.")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
