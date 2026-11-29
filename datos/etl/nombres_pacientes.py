"""Nombres sintéticos deterministas para diabetes_clinical (ClickHouse)."""
if __package__ in (None, ""):  # ejecución directa (python datos/etl/nombres_pacientes.py): carpetas del proyecto
    import sys as _sys, pathlib as _pl
    _sys.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))
    import _rutas  # noqa: E402,F401


NOMBRES_M = [
    "Carlos", "Luis", "Jorge", "Andrés", "Diego", "Miguel", "José", "Pedro",
    "Fernando", "Ricardo", "Eduardo", "Daniel", "Sebastián", "Mateo", "Gabriel",
]
NOMBRES_F = [
    "María", "Ana", "Patricia", "Laura", "Carmen", "Sofía", "Valentina", "Camila",
    "Andrea", "Elena", "Lucía", "Paula", "Gabriela", "Isabella", "Daniela",
]
APELLIDOS = [
    "García", "Rodríguez", "Martínez", "López", "González", "Pérez", "Sánchez",
    "Ramírez", "Torres", "Flores", "Vargas", "Castro", "Romero", "Herrera",
    "Morales", "Ortiz", "Jiménez", "Ruiz", "Mendoza", "Navarro",
]


def _ch_str_array(items) -> str:
    escaped = [x.replace("\\", "\\\\").replace("'", "\\'") for x in items]
    return "[" + ", ".join(f"'{x}'" for x in escaped) + "]"


def nombre_sintetico(id_paciente: int, id_genero: int = 1) -> str:
    i = max(1, int(id_paciente)) - 1
    pool = NOMBRES_F if int(id_genero) == 2 else NOMBRES_M
    return (
        f"{pool[i % len(pool)]} "
        f"{APELLIDOS[i % len(APELLIDOS)]} "
        f"{APELLIDOS[(i * 3) % len(APELLIDOS)]}"
    )


def ensure_columna_nombre(client) -> None:
    client.command(
        "ALTER TABLE diabetcare.diabetes_clinical "
        "ADD COLUMN IF NOT EXISTS nombre String DEFAULT ''"
    )


def rellenar_nombres_vacios(client) -> int:
    """Rellena nombre vacío con fórmula determinista (una mutación CH)."""
    ensure_columna_nombre(client)
    vacios = client.query(
        "SELECT count() FROM diabetcare.diabetes_clinical WHERE nombre = ''"
    ).result_rows[0][0]
    if not vacios:
        print("No hay registros sin nombre.")
        return 0

    arr_m = _ch_str_array(NOMBRES_M)
    arr_f = _ch_str_array(NOMBRES_F)
    arr_a = _ch_str_array(APELLIDOS)
    n_m = len(NOMBRES_M)
    n_f = len(NOMBRES_F)
    n_a = len(APELLIDOS)

    # Arrays de ClickHouse son 1-based; id_genero 2 = Female
    expr = f"""
    concat(
      if(
        id_genero = 2,
        arrayElement({arr_f}, ((id_paciente - 1) % {n_f}) + 1),
        arrayElement({arr_m}, ((id_paciente - 1) % {n_m}) + 1)
      ),
      ' ',
      arrayElement({arr_a}, ((id_paciente - 1) % {n_a}) + 1),
      ' ',
      arrayElement({arr_a}, (((id_paciente - 1) * 3) % {n_a}) + 1)
    )
    """
    print(f"Rellenando {vacios:,} nombres vacíos en diabetes_clinical…")
    client.command(
        "ALTER TABLE diabetcare.diabetes_clinical "
        f"UPDATE nombre = {expr} "
        "WHERE nombre = '' "
        "SETTINGS mutations_sync = 1"
    )
    print(f"✅ {vacios:,} nombres asignados.")
    return int(vacios)
