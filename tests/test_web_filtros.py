"""Fase 3 · Filtro Jinja `fecha` extraído a web_filtros.py (mismo comportamiento)."""

from datetime import date, datetime

import pytest

from web_filtros import fmt_fecha


@pytest.mark.parametrize("valor,esperado", [
    (None, "—"), ("", "—"),
    ("2026-11-12 10:30:00", "12 nov 2026, 10:30"),
    ("no-fecha", "no-fecha"),
    (datetime(2026, 1, 5), "5 ene 2026"),
    (date(2026, 7, 18), "18 jul 2026"),
    (5, 5),
])
def test_fmt_fecha(valor, esperado):
    assert fmt_fecha(valor) == esperado


def test_sin_hora():
    assert fmt_fecha(datetime(2026, 11, 12, 10, 30), con_hora=False) == "12 nov 2026"
