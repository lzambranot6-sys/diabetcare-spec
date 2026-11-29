"""
sync_operativo_ch.py — Sincroniza clínicas/médicos de PostgreSQL → ClickHouse.

Útil cuando ClickHouse estaba apagado al correr init_operativo.py,
o después de cambios operativos.

Uso: python sync_operativo_ch.py
"""
if __package__ in (None, ""):  # ejecución directa (python datos/etl/sync_operativo_ch.py): carpetas del proyecto
    import sys as _sys, pathlib as _pl
    _sys.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))
    import _rutas  # noqa: E402,F401


from init_operativo import sincronizar_clickhouse

if __name__ == "__main__":
    ok = sincronizar_clickhouse()
    if not ok:
        raise SystemExit(1)
