"""Integración PG → ClickHouse (sync_operativo_ch)."""

import os

import pytest

from init_operativo import sincronizar_clickhouse

PUERTO_CH_ENSAYO = "18123"  # scripts/clickhouse_ensayo.py


# Fase 3: sincronizar_clickhouse() hace DROP + CREATE de dim_clinica/dim_medico
# en el ClickHouse configurado. Antes, un `pytest` normal (con .env) lo
# ejecutaba contra el ClickHouse REAL. Ahora solo corre contra el de ensayo.
@pytest.mark.skipif(
    os.getenv("CLICKHOUSE_PORT") != PUERTO_CH_ENSAYO
    or os.getenv("DIABETCARE_PRUEBAS_ENSAYO") != "1",
    reason="Recrea dimensiones en ClickHouse: solo contra el ClickHouse de ENSAYO",
)
def test_sync_operativo_ch(operativo_ready):
    ok = sincronizar_clickhouse()
    assert ok is True

    from ch_config import get_ch_client

    ch = get_ch_client()
    n_pg_clin = ch.query("SELECT COUNT(*) FROM diabetcare.dim_clinica").result_rows[0][0]
    n_pg_med = ch.query("SELECT COUNT(*) FROM diabetcare.dim_medico").result_rows[0][0]
    assert n_pg_clin >= 5
    assert n_pg_med >= 6
