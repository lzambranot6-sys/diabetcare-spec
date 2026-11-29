"""Verifica FILA A FILA que los registros 1..N de ClickHouse son el dataset público.

Paso 1 (Python con pandas+pyarrow, p. ej. el global con -I):
    python -I scripts/verificar_procedencia.py exportar --salida RUTA.csv
    -> exporta del parquet las mediciones de cada fila (id = posición 1..N).
Paso 2 (.venv, contra ClickHouse de ENSAYO; solo lectura):
    python scripts/verificar_procedencia.py comparar --csv RUTA.csv [--guardar]
    -> compara cada id del rango con el parquet. Con --guardar (y sin IDs
       duplicados) escribe dataset/procedencia_verificada.json con los IDs
       distintos como "excluidos" y la huella agregada de las filas idénticas
       (la app la recalcula en uso; si cambia, deja de darla por verificada).

No escribe en ninguna base de datos.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import _rutas  # noqa: E402,F401  (carpetas del proyecto)
sys.path.insert(0, str(ROOT / "scripts"))

COLS = ("age", "bmi", "hba1c_level", "blood_glucose_level",
        "hypertension", "heart_disease", "diabetes", "year")


def exportar(salida: Path) -> int:
    import pandas as pd

    df = pd.read_parquet(ROOT / "dataset" / "diabetes.parquet")
    with open(salida, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(("id",) + COLS)
        for i, r in enumerate(df[list(COLS)].itertuples(index=False), start=1):
            w.writerow((i,) + tuple(r))
    print(f"{len(df):,} filas exportadas -> {salida}")
    return 0


def _igual(a, b) -> bool:
    return math.isclose(float(a), float(b), rel_tol=0, abs_tol=1e-6)


def comparar(ruta_csv: Path, guardar: bool) -> int:
    import clickhouse_ensayo as che
    from procedencia import ARCHIVO, huella_rango_sql

    parquet = {}
    with open(ruta_csv, encoding="utf-8") as f:
        for fila in csv.DictReader(f):
            parquet[int(fila["id"])] = [fila[c] for c in COLS]
    n = len(parquet)
    ch = che._ensayo()
    filas = ch.query(
        f"SELECT id_paciente, {', '.join(COLS)} FROM diabetcare.diabetes_clinical "
        f"WHERE id_paciente <= {n}").result_rows
    vistos, distintas, duplicadas = set(), [], 0
    for r in filas:
        i = int(r[0])
        if i in vistos:
            duplicadas += 1
        vistos.add(i)
        if not all(_igual(a, b) for a, b in zip(r[1:], parquet[i])):
            distintas.append(i)
    ausentes = n - len(vistos)
    coincidentes = len(vistos) - len(set(distintas))
    print(f"Rango 1..{n:,}: presentes {len(vistos):,} · idénticas {coincidentes:,} · "
          f"distintas {len(set(distintas)):,} · ausentes {ausentes:,} · duplicadas {duplicadas:,}")
    if distintas:
        print("IDs del rango cuyo contenido NO es el del parquet:", sorted(set(distintas)))
    if guardar:
        if duplicadas:
            print("NO se guarda: hay IDs duplicados; la procedencia no es demostrable.")
            return 1
        # Las filas distintas son registros generados que cayeron dentro del
        # rango: se excluyen explícitamente de la referencia (cuentan como
        # adicionales) y la huella cubre solo las filas idénticas.
        excluidos = sorted(set(distintas))
        cnt, suma = ch.query(huella_rango_sql(n, excluidos=excluidos)).result_rows[0]
        if int(cnt) != coincidentes:
            print("NO se guarda: la huella no cubre exactamente las filas idénticas.")
            return 1
        ARCHIVO.write_text(json.dumps({
            "fecha": date.today().isoformat(),
            "rango": [1, n], "presentes": len(vistos), "coincidentes": coincidentes,
            "ausentes": ausentes, "excluidos": excluidos,
            "metodo": "comparación fila a fila de las 8 mediciones contra dataset/diabetes.parquet",
            "huella": {"count": int(cnt), "sum": str(suma)},
        }, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"Guardado {ARCHIVO}")
    return 0


def main(argv):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("exportar")
    e.add_argument("--salida", type=Path, required=True)
    c = sub.add_parser("comparar")
    c.add_argument("--csv", type=Path, required=True)
    c.add_argument("--guardar", action="store_true")
    a = ap.parse_args(argv)
    return exportar(a.salida) if a.cmd == "exportar" else comparar(a.csv, a.guardar)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
