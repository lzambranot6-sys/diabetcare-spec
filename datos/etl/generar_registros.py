import clickhouse_connect
import pandas as pd
import numpy as np
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
    import _rutas  # noqa: E402,F401
from ch_config import get_ch_client
from nombres_pacientes import ensure_columna_nombre, nombre_sintetico, rellenar_nombres_vacios
from ids_atomicos import reservar_ids


def _conexion_pg():
    """Conexión PostgreSQL solo para el cerrojo de IDs. Sin ella no se genera
    nada: sin árbitro común podría repetir IDs de altas simultáneas."""
    import psycopg2
    from config import DB_CONFIG

    return psycopg2.connect(**DB_CONFIG)


LIMITE_POR_EJECUCION = 1_000_000

_client = None


def _ch():
    """Cliente ClickHouse perezoso: importar el módulo no conecta."""
    global _client
    if _client is None:
        _client = get_ch_client()
    return _client


def validar_cantidad(cantidad) -> int:
    n = int(cantidad)
    if not 1 <= n <= LIMITE_POR_EJECUCION:
        raise ValueError(f"cantidad debe estar entre 1 y {LIMITE_POR_EJECUCION:,}")
    return n


def muestrear(cantidad: int, dims: dict, rng: np.random.Generator) -> dict:
    """Columnas sintéticas coherentes (sin IDs ni nombres).

    dims: generos, ubicaciones, fumados -> [id]; anios -> [(id_anio, anio)];
          medicos -> [(id_medico, id_clinica)].
    - year e id_anio salen del MISMO par de dim_anio (antes se sorteaban
      por separado y quedaban incoherentes).
    - id_medico e id_clinica salen del mismo médico de dim_medico (antes el
      médico podía no pertenecer a la clínica).
    """
    if not dims["medicos"]:
        raise RuntimeError("dim_medico está vacía: no hay médicos/clínicas para asignar.")
    if not dims["anios"]:
        raise RuntimeError("dim_anio está vacía.")
    ages = np.round(rng.uniform(1, 90, cantidad), 1)
    bmis = np.round(rng.uniform(15, 60, cantidad), 2)
    hba1c = np.round(rng.uniform(3.5, 12.0, cantidad), 1)
    glucosa = rng.integers(60, 300, cantidad)
    diabetes = np.where((hba1c >= 6.5) | (glucosa >= 126), 1, 0)
    anios = np.array(dims["anios"])
    i_anio = rng.integers(0, len(anios), cantidad)
    medicos = np.array(dims["medicos"])
    i_med = rng.integers(0, len(medicos), cantidad)
    return {
        "id_genero": rng.choice(dims["generos"], cantidad),
        "id_ubicacion": rng.choice(dims["ubicaciones"], cantidad),
        "id_fumado": rng.choice(dims["fumados"], cantidad),
        "id_rango_edad": np.where(ages <= 17, 1, np.where(ages <= 35, 2, np.where(ages <= 59, 3, 4))),
        "id_raza": rng.integers(1, 6, cantidad),
        "id_anio": anios[i_anio, 0],
        "id_nivel_glucosa": np.where(glucosa < 100, 1, np.where(glucosa < 126, 2, np.where(glucosa < 200, 3, 4))),
        "id_nivel_bmi": np.where(bmis < 18.5, 1, np.where(bmis < 25, 2, np.where(bmis < 30, 3, 4))),
        "id_nivel_hba1c": np.where(hba1c < 5.7, 1, np.where(hba1c < 6.5, 2, 3)),
        "id_clinica": medicos[i_med, 1],
        "id_medico": medicos[i_med, 0],
        "id_tipo_diabetes": np.where(diabetes == 0, np.where((hba1c >= 5.7) | (glucosa >= 100), 2, 1), 3),
        "age": ages,
        "bmi": bmis,
        "hba1c_level": hba1c,
        "blood_glucose_level": glucosa.astype(int),
        "hypertension": rng.integers(0, 2, cantidad).astype(int),
        "heart_disease": rng.integers(0, 2, cantidad).astype(int),
        "diabetes": diabetes.astype(int),
        "year": anios[i_anio, 1].astype(int),
    }


def generar_registros(cantidad: int, semilla: int | None = None,
                      rellenar_nombres: bool = False):
    """Añade `cantidad` registros sintéticos. No modifica filas existentes
    (salvo rellenar_nombres=True, que completa nombres vacíos)."""
    cantidad = validar_cantidad(cantidad)
    client = _ch()
    print(f"🔄 Generando {cantidad:,} registros sintéticos (semilla={semilla})...")
    ensure_columna_nombre(client)
    if rellenar_nombres:
        rellenar_nombres_vacios(client)

    dims = {
        "generos": [r[0] for r in client.query("SELECT id_genero FROM diabetcare.dim_genero").result_rows],
        "ubicaciones": [r[0] for r in client.query("SELECT id_ubicacion FROM diabetcare.dim_ubicacion").result_rows],
        "fumados": [r[0] for r in client.query("SELECT id_fumado FROM diabetcare.dim_fumado").result_rows],
        "anios": [tuple(r) for r in client.query("SELECT id_anio, anio FROM diabetcare.dim_anio").result_rows],
        "medicos": [tuple(r) for r in client.query(
            "SELECT id_medico, id_clinica FROM diabetcare.dim_medico WHERE id_clinica > 0").result_rows],
    }
    columnas = muestrear(cantidad, dims, np.random.default_rng(semilla))
    id_genero_arr = columnas["id_genero"]
    df = pd.DataFrame(columnas)

    # IDs atómicos (Fase 2): mismo cerrojo PostgreSQL que las altas web, para
    # que un alta simultánea no reciba un id ya usado por este lote.
    conn_pg = _conexion_pg()
    try:
        with reservar_ids(conn_pg, client, "diabetcare.diabetes_clinical",
                          "id_paciente", cantidad) as ids:
            id_paciente_arr = np.arange(ids.start, ids.stop)
            df.insert(0, "id_paciente", id_paciente_arr)
            df["nombre"] = [
                nombre_sintetico(int(pid), int(gid))
                for pid, gid in zip(id_paciente_arr, id_genero_arr)
            ]
            # Insertar en lotes (dentro del cerrojo)
            batch = 10000
            for i in range(0, len(df), batch):
                client.insert_df("diabetcare.diabetes_clinical", df.iloc[i:i+batch])
                print(f"  → {min(i+batch, cantidad):,} / {cantidad:,} insertados...")
    finally:
        conn_pg.close()

    total = client.query("SELECT COUNT(*) FROM diabetcare.diabetes_clinical").result_rows[0][0]
    print(f"✅ Listo. Total en diabetes_clinical: {total:,} registros.")

if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="Genera registros sintéticos en ClickHouse")
    ap.add_argument("cantidad", type=int, nargs="?", default=200000)
    ap.add_argument("--semilla", type=int, default=None,
                    help="Semilla para reproducir un lote (por defecto aleatoria)")
    ap.add_argument("--rellenar-nombres", action="store_true",
                    help="Además completa nombres vacíos de filas existentes")
    a = ap.parse_args()
    generar_registros(a.cantidad, a.semilla, a.rellenar_nombres)
