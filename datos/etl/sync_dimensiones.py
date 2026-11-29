"""Sincronización INCREMENTAL de maestros PostgreSQL → ClickHouse (Fase 3).

Sustituye, en la orquestación ordinaria, a init_operativo.sincronizar_clickhouse(),
que hacía DROP TABLE + CREATE de dim_clinica y dim_medico en cada ejecución
(origen del incidente en el ClickHouse real). Aquí:

  - las tablas solo se crean si no existen (CREATE TABLE IF NOT EXISTS);
  - filas nuevas → INSERT; filas que cambiaron → ALTER ... UPDATE de esa fila;
  - filas que ya no están en PostgreSQL NO se borran: se informan;
  - repetir la sincronización no cambia nada (idempotente): la segunda
    ejecución devuelve 0 inserciones y 0 actualizaciones.

Todo el trabajo se divide en extraer → transformar → cargar para que cada
paso sea visible como tarea en Airflow.
"""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)

ESQUEMAS = {
    "dim_clinica": """
        CREATE TABLE IF NOT EXISTS diabetcare.dim_clinica (
            id_clinica UInt32, nombre String, ciudad String
        ) ENGINE = MergeTree ORDER BY id_clinica""",
    "dim_medico": """
        CREATE TABLE IF NOT EXISTS diabetcare.dim_medico (
            id_medico UInt32, nombre String, especialidad String, id_clinica UInt32
        ) ENGINE = MergeTree ORDER BY id_medico""",
}
COLUMNAS = {
    "dim_clinica": ("id_clinica", "nombre", "ciudad"),
    "dim_medico": ("id_medico", "nombre", "especialidad", "id_clinica"),
}
UINT32_MAX = 4_294_967_295


# ─────────────────────────────────────────────────────────── extraer
def extraer(conn_pg) -> dict:
    """Lee los maestros de PostgreSQL (solo lectura)."""
    with conn_pg.cursor() as cur:
        cur.execute("SELECT id_clinica, nombre, ciudad FROM clinicas ORDER BY id_clinica")
        clinicas = [list(r) for r in cur.fetchall()]
        cur.execute("SELECT id_medico, nombre, especialidad, id_clinica FROM medicos ORDER BY id_medico")
        medicos = [list(r) for r in cur.fetchall()]
    return {"dim_clinica": clinicas, "dim_medico": medicos}


# ─────────────────────────────────────────────────────────── transformar
def transformar(datos: dict) -> tuple[dict, list[str]]:
    """Normaliza (espacios, nulos) y valida. Devuelve (filas, problemas).
    Una fila inválida se descarta y se informa; no detiene el proceso."""
    limpio, problemas = {}, []
    for tabla, filas in datos.items():
        cols = COLUMNAS[tabla]
        vistos, salida = set(), []
        for f in filas:
            fila = dict(zip(cols, f))
            id_ = fila[cols[0]]
            if id_ is None or not (0 < int(id_) <= UINT32_MAX):
                problemas.append(f"{tabla}: id fuera de rango ({id_}); fila descartada")
                continue
            if id_ in vistos:
                problemas.append(f"{tabla}: id {id_} repetido; se conserva la primera")
                continue
            vistos.add(id_)
            for c in cols[1:]:
                v = fila[c]
                fila[c] = int(v or 0) if c == "id_clinica" else " ".join(str(v or "").split())
            if tabla == "dim_medico" and not fila["id_clinica"]:
                problemas.append(f"dim_medico: médico {id_} sin clínica")
            salida.append([fila[c] for c in cols])
        limpio[tabla] = salida
    return limpio, problemas


# ─────────────────────────────────────────────────────────── cargar
def _sql_valor(v) -> str:
    if isinstance(v, int):
        return str(v)
    return "'" + str(v).replace("\\", "\\\\").replace("'", "\\'") + "'"


def cargar(ch, filas: dict) -> dict:
    """Inserta lo nuevo y actualiza lo que cambió. Nunca borra ni recrea."""
    ch.command("CREATE DATABASE IF NOT EXISTS diabetcare")
    resumen = {}
    for tabla, nuevas in filas.items():
        ch.command(ESQUEMAS[tabla])
        cols = COLUMNAS[tabla]
        actuales = {r[0]: list(r) for r in ch.query(
            f"SELECT {', '.join(cols)} FROM diabetcare.{tabla}").result_rows}
        insertar, actualizar = [], []
        for f in nuevas:
            previo = actuales.get(f[0])
            if previo is None:
                insertar.append(f)
            elif [str(x) for x in previo] != [str(x) for x in f]:
                actualizar.append(f)
        if insertar:
            ch.insert(f"diabetcare.{tabla}", insertar, column_names=list(cols))
        for f in actualizar:
            asignaciones = ", ".join(f"{c} = {_sql_valor(v)}" for c, v in zip(cols[1:], f[1:]))
            ch.command(f"ALTER TABLE diabetcare.{tabla} UPDATE {asignaciones} WHERE {cols[0]} = {int(f[0])}",
                       settings={"mutations_sync": 2})
        solo_en_ch = sorted(set(actuales) - {f[0] for f in nuevas})
        resumen[tabla] = {"insertadas": len(insertar), "actualizadas": len(actualizar),
                          "sin_cambios": len(nuevas) - len(insertar) - len(actualizar),
                          "solo_en_clickhouse": solo_en_ch}
        log.info("%s: %s", tabla, resumen[tabla])
    return resumen


def paridad(conn_pg, ch) -> dict:
    """Diferencias PG ↔ CH tras la carga (control de calidad)."""
    datos, _ = transformar(extraer(conn_pg))
    out = {}
    for tabla, filas in datos.items():
        cols = COLUMNAS[tabla]
        en_ch = {r[0]: [str(x) for x in r] for r in ch.query(
            f"SELECT {', '.join(cols)} FROM diabetcare.{tabla}").result_rows}
        faltan = [f[0] for f in filas if f[0] not in en_ch]
        distintas = [f[0] for f in filas if f[0] in en_ch and en_ch[f[0]] != [str(x) for x in f]]
        duplicadas = ch.query(f"SELECT {cols[0]} FROM diabetcare.{tabla} GROUP BY {cols[0]} "
                              f"HAVING count() > 1").result_rows
        out[tabla] = {"faltan_en_ch": faltan, "distintas": distintas,
                      "ids_duplicados_en_ch": [r[0] for r in duplicadas]}
    return out
