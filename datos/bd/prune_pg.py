"""Elimina tablas PostgreSQL no usadas por DiabetCare (UI podada actual).

Conserva solo capa operativa: auth, clínicas, médicos, citas, pacientes,
catálogos mínimos de pacientes e infraestructura hospitalaria.

Uso: python prune_pg.py
"""
if __package__ in (None, ""):  # ejecución directa (python datos/bd/prune_pg.py): carpetas del proyecto
    import sys as _sys, pathlib as _pl
    _sys.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))
    import _rutas  # noqa: E402,F401


import psycopg2
from config import DB_CONFIG

KEEP = {
    "auditoria_log",
    "camas",
    "cat_estado_cita",
    "cat_estado_civil",
    "cat_genero",
    "cat_raza",
    "cat_tipo_sangre",
    "cat_ubicacion",
    "citas",
    "clinicas",
    "consultorios",
    "hospitales",
    "intentos_login",
    "medicos",
    "pacientes",
    "paises",
    "provincias_estados",
    "rol",
    "sesiones_usuario",
    "sucursales",
    "usuario_rol",
    "usuarios",
}


def main():
    from guardia_bd import exigir_base_desechable
    exigir_base_desechable(DB_CONFIG, "prune_pg.py (DROP de tablas no listadas)")
    conn = psycopg2.connect(**DB_CONFIG)
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename"
    )
    all_tables = [r[0] for r in cur.fetchall()]
    to_drop = [t for t in all_tables if t not in KEEP]

    print(f"Tablas actuales: {len(all_tables)}")
    print(f"Se conservan ({len(KEEP)}): {', '.join(sorted(KEEP))}")
    print(f"Se eliminan ({len(to_drop)}):")
    for t in to_drop:
        print(f"  - {t}")

    for t in to_drop:
        cur.execute(f'DROP TABLE IF EXISTS "{t}" CASCADE')
        print(f"DROP {t}")

    cur.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename"
    )
    remaining = [r[0] for r in cur.fetchall()]
    print(f"\nQuedaron {len(remaining)} tablas:")
    for t in remaining:
        print(f"  {t}")

    cur.close()
    conn.close()


if __name__ == "__main__":
    main()
