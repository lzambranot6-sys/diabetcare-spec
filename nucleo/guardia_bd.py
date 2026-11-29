"""Guardián para scripts destructivos sobre PostgreSQL (Fase 2, tarea 8).

init_operativo.py, init_hospital.py, prune_pg.py y load_csv.py ejecutan
DROP TABLE ... CASCADE / TRUNCATE / DELETE masivos. El 2026-11-12 uno de
ellos borró clinicas y medicos de la base real. Desde la Fase 2 su main()
solo corre si:

  - la base es desechable (nombre con "pruebas", "ensayo" o "_pytest"), o
  - DIABETCARE_PERMITIR_DESTRUCTIVO contiene EXACTAMENTE el nombre de la
    base (no basta un "1": hay que escribir a qué base se le autoriza).
"""

from __future__ import annotations

import os

MARCAS_DESECHABLES = ("pruebas", "ensayo", "_pytest")
VARIABLE = "DIABETCARE_PERMITIR_DESTRUCTIVO"


class OperacionBloqueada(SystemExit):
    pass


def exigir_base_desechable(db_config: dict, accion: str) -> None:
    db = str(db_config.get("dbname", ""))
    if any(m in db for m in MARCAS_DESECHABLES):
        return
    if os.getenv(VARIABLE, "") == db and db:
        print(f"AVISO: {accion} autorizado explícitamente sobre '{db}' ({VARIABLE}).")
        return
    raise OperacionBloqueada(
        f"BLOQUEADO: {accion} es destructivo y la base '{db}' no es de pruebas. "
        f"Haz un respaldo y, solo si de verdad quieres ejecutarlo sobre ella, "
        f"define {VARIABLE}={db} para esta ejecución."
    )
