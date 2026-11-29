"""Procedencia de los registros analíticos (dataset de referencia vs. adicionales).

Problema: el dashboard y el perfil metabólico trataban como "dataset de
referencia" los registros con id_paciente <= N (N = filas del parquet
público). Un rango de IDs NO demuestra procedencia: la huella de
borrado_masivo solo compara 120 filas de muestra.

Este módulo separa dos niveles:
  - "rango": registros con id_paciente en 1..N. Es lo único que se sabe sin
    verificación. Se presenta como "rango de IDs del dataset público
    (procedencia no verificada)".
  - "verificada": scripts/verificar_procedencia.py comparó FILA A FILA el
    rango con el parquet público y guardó una huella agregada del rango
    (count + sum(cityHash64(mediciones))). En tiempo de uso se recalcula esa
    huella; solo si coincide exactamente (mismas filas, mismos valores) se
    presenta como "verificada fila a fila".

Los IDs del rango cuyo contenido NO coincide con el parquet (registros
generados que cayeron dentro del rango) quedan en "excluidos": no cuentan
como referencia sino como registros adicionales. `condicion_referencia`
es el único criterio SQL de "registro de referencia" en toda la app.
"""

from __future__ import annotations

import json
from pathlib import Path

ARCHIVO = Path(__file__).resolve().parents[1] / "dataset" / "procedencia_verificada.json"
MEDICIONES = ("age", "bmi", "hba1c_level", "blood_glucose_level",
              "hypertension", "heart_disease", "diabetes", "year")


def filas_dataset_publico() -> int:
    from borrado_masivo import cargar_huella

    return int(cargar_huella()["filas"])


def _condicion(n: int, excluidos=(), alias: str = "") -> str:
    p = f"{alias}." if alias else ""
    cond = f"{p}id_paciente <= {int(n)}"
    if excluidos:
        cond += f" AND {p}id_paciente NOT IN ({', '.join(str(int(i)) for i in excluidos)})"
    return f"({cond})"


def condicion_referencia(est: dict, alias: str = "") -> str:
    """Condición SQL de "registro de referencia" según el estado verificado.

    Verificada: rango 1..N sin los IDs excluidos. Sin verificar: solo el rango."""
    n = est.get("n") or 0
    excluidos = (est.get("excluidos") or ()) if est.get("verificada") else ()
    return _condicion(n, excluidos, alias)


def huella_rango_sql(n: int, alias: str = "", excluidos=()) -> str:
    p = f"{alias}." if alias else ""
    cols = ", ".join(p + c for c in MEDICIONES)
    return (f"SELECT count(), sum(cityHash64({p}id_paciente, {cols})) "
            f"FROM diabetcare.diabetes_clinical {alias} WHERE {_condicion(n, excluidos, alias)}")


def estado(ch) -> dict:
    """{'n': N, 'verificada': bool, 'detalle': str, 'fecha': str|None}.

    Nunca lanza: ante cualquier problema, 'verificada' es False."""
    try:
        n = filas_dataset_publico()
    except Exception:
        return {"n": None, "verificada": False, "fecha": None,
                "detalle": "No se puede identificar el dataset de referencia."}
    try:
        registro = json.loads(ARCHIVO.read_text(encoding="utf-8"))
    except Exception:
        return {"n": n, "verificada": False, "fecha": None,
                "detalle": "Procedencia no verificada fila a fila en esta base."}
    excluidos = [int(i) for i in registro.get("excluidos", [])]
    try:
        cnt, suma = ch.query(huella_rango_sql(n, excluidos=excluidos)).result_rows[0]
        coincide = (int(cnt) == int(registro["huella"]["count"])
                    and str(suma) == str(registro["huella"]["sum"]))
    except Exception:
        coincide = False
    if not coincide:
        return {"n": n, "verificada": False, "fecha": registro.get("fecha"), "excluidos": [],
                "detalle": ("Los registros del rango cambiaron desde la última verificación "
                            "o pertenecen a otra base: procedencia no verificada.")}
    detalle = (f"Verificada fila a fila contra el parquet público el {registro.get('fecha')}: "
               f"{registro.get('coincidentes'):,} filas idénticas")
    if excluidos:
        detalle += (f"; IDs del rango con registros generados (cuentan como adicionales): "
                    f"{len(excluidos):,}")
    if registro.get("ausentes"):
        detalle += f"; filas del parquet que no están en esta base: {registro['ausentes']:,}"
    return {"n": n, "verificada": True, "fecha": registro.get("fecha"), "excluidos": excluidos,
            "detalle": (detalle + ".").replace(",", ".")}


def etiqueta(est: dict) -> str:
    if est.get("verificada"):
        return "Dataset de referencia (procedencia verificada)"
    return "Rango de IDs del dataset público (procedencia no verificada)"
