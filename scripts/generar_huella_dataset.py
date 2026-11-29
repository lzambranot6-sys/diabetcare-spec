"""Genera dataset/huella_dataset_original.json a partir de dataset/diabetes.parquet.

La huella es una muestra determinista de filas del dataset público original
(id_paciente = posición 1..N, tal como lo carga P5_pipeline_etl/clickhouse_setup.py)
con sus mediciones. borrado_masivo.py la usa para verificar que las filas
1..N de ClickHouse siguen siendo el dataset original antes de permitir
cualquier borrado masivo. Solo contiene datos del dataset público.

Requiere pandas + pyarrow:
    python scripts/generar_huella_dataset.py
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
PARQUET = ROOT / "dataset" / "diabetes.parquet"
SALIDA = ROOT / "dataset" / "huella_dataset_original.json"
COLUMNAS = ("age", "bmi", "hba1c_level", "blood_glucose_level",
            "hypertension", "heart_disease", "diabetes", "year")


def ids_muestra(n: int) -> list[int]:
    ids = set(range(1, min(n, 10) + 1)) | set(range(max(1, n - 9), n + 1))
    ids |= set(range(997, n + 1, 997))
    return sorted(ids)


def main() -> int:
    df = pd.read_parquet(PARQUET)
    n = len(df)
    filas = {}
    for i in ids_muestra(n):
        r = df.iloc[i - 1]
        filas[str(i)] = [float(r[c]) if c in ("age", "bmi", "hba1c_level") else int(r[c])
                         for c in COLUMNAS]
    sha = hashlib.sha256(PARQUET.read_bytes()).hexdigest()
    SALIDA.write_text(json.dumps({
        "origen": "dataset/diabetes.parquet",
        "sha256_parquet": sha,
        "filas": n,
        "columnas": list(COLUMNAS),
        "muestra": filas,
    }, indent=0), encoding="utf-8")
    print(f"{len(filas)} filas de muestra de {n} -> {SALIDA}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
