"""Carpetas del proyecto en la ruta de importación (reorganización Fase 3).

Los módulos conservan sus nombres (`import auth`, `from config import ...`),
así que mover un archivo de carpeta no obliga a cambiar los imports. Este
archivo vive en la raíz y lo importan los puntos de entrada: app.py,
pytest (pytest.ini → pythonpath), scripts/ y el contenedor de Airflow
(PYTHONPATH en orquestacion/airflow/docker-compose*.yaml).
"""

from __future__ import annotations

import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent

CARPETAS = (
    "web",                    # aplicación Flask: rutas, permisos, informes, formularios
    "nucleo",                 # configuración, credenciales, seguridad, IDs atómicos
    "datos/etl",              # extracción, transformación y carga hacia ClickHouse
    "datos/bd",               # inicialización y semillas de PostgreSQL
    "orquestacion/airflow",   # tareas de los DAG (etl_tasks.py)
)

for _c in reversed(CARPETAS):
    _ruta = str(RAIZ / _c)
    if _ruta not in sys.path:
        sys.path.insert(1 if sys.path and sys.path[0] in ("", str(RAIZ)) else 0, _ruta)
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))
