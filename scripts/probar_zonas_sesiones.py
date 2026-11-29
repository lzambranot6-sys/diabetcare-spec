"""Clasificación de sesiones con distintas zonas horarias de conexión (Fase 3).

Uso: python scripts/probar_zonas_sesiones.py --db BASE_DE_ENSAYO

Solo lectura. Cuenta vigentes/vencidas/cerradas con la conexión en la zona
del servidor y en otras zonas (UTC, Asia/Tokyo). Con columnas TIMESTAMP sin
zona los resultados pueden diferir; con pg_005 (TIMESTAMPTZ) deben coincidir.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
import _rutas  # noqa: E402,F401  (carpetas del proyecto)
sys.path.insert(0, str(RAIZ / "scripts"))
import sesiones  # noqa: E402
from migrar import base_real, conectar, es_ensayo  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    a = ap.parse_args()
    if a.db == base_real() or not es_ensayo(a.db):
        print("Solo en bases de ensayo.")
        return 2
    resultados = {}
    for zona in (None, "UTC", "Asia/Tokyo"):
        conn = conectar(a.db)
        conn.set_session(readonly=True)
        with conn.cursor() as cur:
            if zona:
                cur.execute("SET TIME ZONE %s", (zona,))
            cur.execute("SELECT data_type FROM information_schema.columns "
                        "WHERE table_name = 'sesiones_usuario' AND column_name = 'expira_en'")
            tipo = cur.fetchone()[0]
            r = sesiones.resumen(cur)
            resultados[zona or "servidor"] = (r["vigentes"], r["vencidas"], r["cerradas"])
            print(f"{(zona or 'zona del servidor'):18s} {sesiones.zona_horaria(cur):28s} "
                  f"vigentes={r['vigentes']:3d} vencidas={r['vencidas']:3d} cerradas={r['cerradas']:3d}")
        conn.close()
    iguales = len(set(resultados.values())) == 1
    print(f"Tipo de columna: {tipo}. ¿Misma clasificación en todas las zonas? {'SÍ' if iguales else 'NO'}")
    return 0 if iguales else 1


if __name__ == "__main__":
    raise SystemExit(main())
