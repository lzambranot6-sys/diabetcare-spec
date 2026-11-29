"""
Extracción (E del ETL): PocketBase → dataset/diabetes.parquet.

Credenciales por variables de entorno (nunca en el código):
  POCKETBASE_URL       (default http://127.0.0.1:8090)
  POCKETBASE_EMAIL
  POCKETBASE_PASSWORD
  POCKETBASE_COLLECTION (default pacientes)
"""
if __package__ in (None, ""):  # ejecución directa (python datos/etl/pocketbase_extract.py): carpetas del proyecto
    import sys as _sys, pathlib as _pl
    _sys.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))
    import _rutas  # noqa: E402,F401


import os
import sys

import pandas as pd
import requests

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DEFAULT_PARQUET = os.path.join(ROOT, "dataset", "diabetes.parquet")
TIMEOUT = 30


def _cfg():
    return {
        "url": os.getenv("POCKETBASE_URL", "http://127.0.0.1:8090").rstrip("/"),
        "email": os.getenv("POCKETBASE_EMAIL", ""),
        "password": os.getenv("POCKETBASE_PASSWORD", ""),
        "collection": os.getenv("POCKETBASE_COLLECTION", "pacientes"),
    }


def pocketbase_configurado() -> bool:
    cfg = _cfg()
    return bool(cfg["email"] and cfg["password"])


def get_admin_token():
    cfg = _cfg()
    if not (cfg["email"] and cfg["password"]):
        raise RuntimeError("Define POCKETBASE_EMAIL y POCKETBASE_PASSWORD")
    url = f"{cfg['url']}/api/collections/_superusers/auth-with-password"
    response = requests.post(
        url,
        json={"identity": cfg["email"], "password": cfg["password"]},
        timeout=TIMEOUT,
    )
    data = response.json()
    token = data.get("token")
    if not token:
        raise RuntimeError(f"Error autenticando en PocketBase: {data.get('message', data)}")
    print("🔑 Autenticado como admin.")
    return token


def extraer_desde_pocketbase(token):
    cfg = _cfg()
    print("📦 Extrayendo datos desde PocketBase...")

    registros = []
    page = 1
    per_page = 500
    headers = {"Authorization": token}

    while True:
        url = f"{cfg['url']}/api/collections/{cfg['collection']}/records"
        params = {"page": page, "perPage": per_page}
        response = requests.get(url, params=params, headers=headers, timeout=TIMEOUT)
        response.raise_for_status()
        data = response.json()

        items = data.get("items", [])
        if not items:
            break

        registros.extend(items)
        print(f"  → Página {page} — {len(registros)} registros extraídos...")

        if len(registros) >= data.get("totalItems", 0):
            break

        page += 1

    df = pd.DataFrame(registros)

    cols_internas = ["id", "created", "updated", "collectionId", "collectionName"]
    df = df.drop(columns=[c for c in cols_internas if c in df.columns])

    print(f"✅ {len(df)} registros extraídos.")
    return df


def guardar_parquet(df, path=DEFAULT_PARQUET):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    df.to_parquet(tmp, index=False)
    os.replace(tmp, path)  # escritura atómica: no deja un parquet a medias
    print(f"✅ Archivo parquet guardado en {path}")


def extraer_a_parquet(path=DEFAULT_PARQUET) -> int:
    token = get_admin_token()
    df = extraer_desde_pocketbase(token)
    if df.empty:
        raise RuntimeError("PocketBase devolvió 0 registros; no se sobrescribe el parquet")
    guardar_parquet(df, path)
    return len(df)


if __name__ == "__main__":
    try:
        extraer_a_parquet()
    except Exception as e:
        print(f"❌ {e}")
        sys.exit(1)
