"""Prueba una propuesta de corrección de datos SIN dejar cambios (Fase 3).

Uso: python scripts/probar_propuesta.py --db BASE_DE_ENSAYO archivo.sql

Ejecuta el SQL en UNA transacción, muestra cuántas filas cambió cada
sentencia y el estado resultante de las tablas afectadas, y hace ROLLBACK.
Se niega a correr sobre la base real (DB_NAME del .env) o sobre una base
cuyo nombre no indique ensayo/pruebas.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from migrar import base_real, conectar, es_ensayo  # noqa: E402


def sentencias(sql: str) -> list[str]:
    limpio = "\n".join(l for l in sql.splitlines() if not l.strip().startswith("--"))
    return [s.strip() for s in limpio.split(";") if s.strip()]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("archivo")
    ap.add_argument("--consulta", action="append", default=[],
                    help="SELECT para mostrar el estado antes y después (repetible)")
    a = ap.parse_args()
    if a.db == base_real() or not es_ensayo(a.db):
        print(f"Me niego: {a.db} no es una base de ensayo.")
        return 2
    conn = conectar(a.db)
    try:
        with conn.cursor() as cur:
            for q in a.consulta:
                cur.execute(q)
                print("ANTES  ", q, "->", cur.fetchall())
            for s in sentencias(Path(a.archivo).read_text(encoding="utf-8")):
                cur.execute(s)
                print(f"{cur.rowcount:>4} fila(s) · {s.splitlines()[0][:70]}")
            for q in a.consulta:
                cur.execute(q)
                print("DESPUÉS", q, "->", cur.fetchall())
    finally:
        conn.rollback()
        conn.close()
    print("ROLLBACK hecho: la base quedó como estaba.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
