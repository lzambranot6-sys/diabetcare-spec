"""Filtros Jinja de la app (Fase 3: extraídos de app.py, sin cambios)."""

from __future__ import annotations

from datetime import date, datetime

_MESES_CORTOS = ["ene", "feb", "mar", "abr", "may", "jun",
                 "jul", "ago", "sep", "oct", "nov", "dic"]


def fmt_fecha(value, con_hora=True):
    """12 nov 2026, 10:30 — en vez de 2026-11-12 10:30:00.123456+00:00."""
    if value in (None, ""):
        return "—"
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return value
    if isinstance(value, datetime):
        txt = f"{value.day} {_MESES_CORTOS[value.month - 1]} {value.year}"
        if con_hora and (value.hour or value.minute):
            txt += f", {value:%H:%M}"
        return txt
    if isinstance(value, date):
        return f"{value.day} {_MESES_CORTOS[value.month - 1]} {value.year}"
    return value


def registrar(app, fmt_celda) -> None:
    app.add_template_filter(fmt_celda, "celda")
    app.add_template_filter(fmt_fecha, "fecha")
