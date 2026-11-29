"""Asignación atómica de IDs para tablas de ClickHouse (Fase 2, tarea 3).

Problema: ClickHouse no tiene secuencias y el código calculaba
`SELECT max(id) + 1` y luego insertaba. Dos escritores simultáneos (dos
altas web, o un alta web y el generador ETL) obtenían el MISMO id; en el
alta de pacientes eso además sobrescribía el expediente PostgreSQL del otro
paciente (ON CONFLICT (codigo_paciente) DO UPDATE con codigo = PAC-<id>).

Solución sin migraciones: un advisory lock TRANSACCIONAL de PostgreSQL
(pg_advisory_xact_lock) hace de árbitro común. Todos los escritores de una
misma tabla/columna toman el mismo cerrojo, leen max(id) e insertan DENTRO
del bloque; el cerrojo se libera al terminar la transacción (commit,
rollback o cierre de la conexión), también si hay un error.

Uso:
    with reservar_ids(conn_pg, ch, "diabetcare.diabetes_clinical", "id_paciente") as ids:
        ch.insert(..., [[ids[0], ...]])
"""

from __future__ import annotations

import hashlib
import re
from contextlib import contextmanager

_IDENT = re.compile(r"^[a-z_][a-z0-9_]*(\.[a-z_][a-z0-9_]*)?$")


def clave_cerrojo(tabla: str, columna: str) -> int:
    """Entero de 63 bits estable entre procesos (hash() de Python no lo es)."""
    h = hashlib.sha256(f"diabetcare:{tabla}.{columna}".encode()).digest()
    return int.from_bytes(h[:8], "big") & 0x7FFF_FFFF_FFFF_FFFF


@contextmanager
def reservar_ids(conn_pg, ch, tabla: str, columna: str, cantidad: int = 1):
    """Reserva `cantidad` IDs consecutivos; las inserciones deben hacerse
    dentro del bloque. Devuelve un range."""
    if not (_IDENT.match(tabla) and _IDENT.match(columna)):
        raise ValueError("Nombre de tabla/columna no válido")
    if int(cantidad) < 1:
        raise ValueError("cantidad debe ser >= 1")
    with conn_pg.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(%s)", (clave_cerrojo(tabla, columna),))
    try:
        maximo = ch.query(f"SELECT max({columna}) FROM {tabla}").result_rows[0][0] or 0
        inicio = int(maximo) + 1
        yield range(inicio, inicio + int(cantidad))
    finally:
        # Libera el cerrojo (fin de la transacción). Rollback: en esta conexión
        # no se escribe nada más que el propio cerrojo.
        conn_pg.rollback()
