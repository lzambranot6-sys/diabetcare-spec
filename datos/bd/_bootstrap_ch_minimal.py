"""Bootstrap mínimo ClickHouse para pruebas (sin parquet)."""
if __package__ in (None, ""):  # ejecución directa (python datos/bd/_bootstrap_ch_minimal.py): carpetas del proyecto
    import sys as _sys, pathlib as _pl
    _sys.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))
    import _rutas  # noqa: E402,F401


from ch_config import get_ch_client


def main():
    ch = get_ch_client()
    ch.command("CREATE DATABASE IF NOT EXISTS diabetcare")

    for table in (
        "dim_genero", "dim_ubicacion", "dim_fumado", "dim_anio",
        "dim_rango_edad", "dim_raza", "diabetes_clinical",
    ):
        ch.command(f"DROP TABLE IF EXISTS diabetcare.{table}")

    ch.command(
        "CREATE TABLE diabetcare.dim_genero "
        "(id_genero UInt8, genero String) ENGINE=MergeTree ORDER BY id_genero"
    )
    ch.insert("diabetcare.dim_genero", [[1, "Male"], [2, "Female"]], column_names=["id_genero", "genero"])

    ch.command(
        "CREATE TABLE diabetcare.dim_ubicacion "
        "(id_ubicacion UInt16, ubicacion String) ENGINE=MergeTree ORDER BY id_ubicacion"
    )
    ch.insert(
        "diabetcare.dim_ubicacion",
        [[1, "Guayaquil"], [2, "Quito"]],
        column_names=["id_ubicacion", "ubicacion"],
    )

    ch.command(
        "CREATE TABLE diabetcare.dim_fumado "
        "(id_fumado UInt8, historial String) ENGINE=MergeTree ORDER BY id_fumado"
    )
    ch.insert(
        "diabetcare.dim_fumado",
        [[1, "never"], [2, "former"]],
        column_names=["id_fumado", "historial"],
    )

    ch.command(
        "CREATE TABLE diabetcare.dim_anio "
        "(id_anio UInt16, anio Int32) ENGINE=MergeTree ORDER BY id_anio"
    )
    ch.insert("diabetcare.dim_anio", [[1, 2024], [2, 2025]], column_names=["id_anio", "anio"])

    ch.command(
        "CREATE TABLE diabetcare.dim_rango_edad "
        "(id_rango UInt8, descripcion String, edad_min UInt8, edad_max UInt8) "
        "ENGINE=MergeTree ORDER BY id_rango"
    )
    ch.insert(
        "diabetcare.dim_rango_edad",
        [[1, "Adulto", 18, 59]],
        column_names=["id_rango", "descripcion", "edad_min", "edad_max"],
    )

    ch.command(
        "CREATE TABLE diabetcare.dim_raza "
        "(id_raza UInt8, raza String) ENGINE=MergeTree ORDER BY id_raza"
    )
    ch.insert("diabetcare.dim_raza", [[1, "Other"]], column_names=["id_raza", "raza"])

    ch.command(
        "CREATE TABLE diabetcare.diabetes_clinical ("
        "id_paciente UInt32, id_genero UInt8, id_ubicacion UInt16, id_fumado UInt8, "
        "id_rango_edad UInt8, id_raza UInt8, id_anio UInt16, id_nivel_glucosa UInt8, "
        "id_nivel_bmi UInt8, id_nivel_hba1c UInt8, id_clinica UInt32, id_medico UInt32, "
        "id_tipo_diabetes UInt8, age Float64, bmi Float64, hba1c_level Float64, "
        "blood_glucose_level Int32, hypertension UInt8, heart_disease UInt8, "
        "diabetes UInt8, year Int32, nombre String"
        ") ENGINE=MergeTree ORDER BY id_paciente"
    )

    print("OK dimensiones mínimas + diabetes_clinical vacía")


if __name__ == "__main__":
    main()
