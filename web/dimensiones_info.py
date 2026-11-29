"""Qué es cada dimensión analítica y de dónde vienen sus valores (Fase 3).

Las dimensiones viven en ClickHouse (base `diabetcare`) y clasifican los
registros de tamizaje de `diabetes_clinical`. Sus valores se muestran SIEMPRE
tal como están guardados (muchos en inglés, como vienen del conjunto de datos
de origen). Las "aclaraciones" son una lectura de apoyo que se muestra al lado,
nunca en lugar del valor: traducir «ever» como «exfumador» cambiaría el dato.
"""

from __future__ import annotations

ORIGEN_DATASET = ("Conjunto de datos de tamizaje de diabetes usado por el proyecto "
                  "(dataset/diabetes.parquet), en inglés. El proceso de carga (ETL) toma los "
                  "valores distintos de esa columna.")
ORIGEN_ETL = ("Rangos fijados en el proceso de carga (P5_pipeline_etl/clickhouse_setup.py) con "
              "criterios clínicos habituales. Cambiarlos reclasificaría los registros ya cargados.")

# clave: (tabla, columna id, columnas mostradas, título, qué representa, origen,
#         columna en diabetes_clinical, se pueden agregar valores, aclaraciones)
DIMENSIONES = [
    {"clave": "genero", "tabla": "dim_genero", "id": "id_genero", "titulo": "Sexo",
     "columnas": [("genero", "Valor guardado")],
     "que": "Sexo registrado en cada tamizaje.",
     "origen": ORIGEN_DATASET, "fk": "id_genero", "grupo": "persona",
     "aclaraciones": {"Male": "Hombre", "Female": "Mujer"}},
    {"clave": "rango_edad", "tabla": "dim_rango_edad", "id": "id_rango", "titulo": "Rango de edad",
     "columnas": [("descripcion", "Grupo"), ("edad_min", "Desde (años)"), ("edad_max", "Hasta (años)")],
     "que": "Grupo de edad al que pertenece cada registro según su edad.",
     "origen": "Rangos definidos en el proceso de carga (ETL) de DiabetCare.", "fk": "id_rango_edad",
     "grupo": "persona"},
    {"clave": "raza", "tabla": "dim_raza", "id": "id_raza", "titulo": "Origen étnico",
     "columnas": [("raza", "Valor guardado")],
     "que": "Categoría étnica tal como la define el conjunto de datos (clasificación de EE. UU.).",
     "origen": ORIGEN_DATASET, "fk": "id_raza", "grupo": "persona", "agregar": "raza",
     "aclaraciones": {"African American": "Afroamericano", "Asian": "Asiático", "Caucasian": "Caucásico",
                      "Hispanic": "Hispano", "Other": "Otro"}},
    {"clave": "fumado", "tabla": "dim_fumado", "id": "id_fumado", "titulo": "Historial de tabaquismo",
     "columnas": [("historial", "Valor guardado")],
     "que": "Respuesta sobre consumo de tabaco. Las categorías se solapan y el conjunto de datos no las define con precisión.",
     "origen": ORIGEN_DATASET, "fk": "id_fumado", "grupo": "persona",
     "aclaraciones": {"No Info": "Sin información", "current": "Fuma actualmente",
                      "ever": "Ha fumado alguna vez (no indica si sigue fumando)",
                      "former": "Fumó antes y ya no fuma", "never": "Nunca ha fumado",
                      "not current": "No fuma actualmente (no indica si fumó antes)"}},
    {"clave": "ubicacion", "tabla": "dim_ubicacion", "id": "id_ubicacion", "titulo": "Ubicación",
     "columnas": [("ubicacion", "Valor guardado")],
     "que": "Lugar de procedencia del registro. En el conjunto de datos son estados y territorios de EE. UU., no provincias de Ecuador.",
     "origen": ORIGEN_DATASET, "fk": "id_ubicacion", "grupo": "contexto", "agregar": "ubicacion"},
    {"clave": "anio", "tabla": "dim_anio", "id": "id_anio", "titulo": "Año",
     "columnas": [("anio", "Año")],
     "que": "Año del tamizaje. Faltan años intermedios porque el conjunto de datos no los incluye.",
     "origen": ORIGEN_DATASET, "fk": "id_anio", "grupo": "contexto", "agregar": "anio"},
    {"clave": "nivel_glucosa", "tabla": "dim_nivel_glucosa", "id": "id_nivel", "titulo": "Nivel de glucosa",
     "columnas": [("descripcion", "Nivel"), ("valor_min", "Desde (mg/dL)"), ("valor_max", "Hasta (mg/dL)")],
     "que": "Clasificación de la glucosa en sangre del registro.",
     "origen": ORIGEN_ETL, "fk": "id_nivel_glucosa", "grupo": "clinica"},
    {"clave": "nivel_hba1c", "tabla": "dim_nivel_hba1c", "id": "id_nivel", "titulo": "Nivel de HbA1c",
     "columnas": [("descripcion", "Nivel"), ("valor_min", "Desde (%)"), ("valor_max", "Hasta (%)")],
     "que": "Clasificación de la hemoglobina glicosilada (promedio de glucosa de los últimos meses).",
     "origen": ORIGEN_ETL, "fk": "id_nivel_hba1c", "grupo": "clinica"},
    {"clave": "nivel_bmi", "tabla": "dim_nivel_bmi", "id": "id_nivel", "titulo": "Índice de masa corporal",
     "columnas": [("descripcion", "Nivel"), ("valor_min", "Desde"), ("valor_max", "Hasta")],
     "que": "Clasificación del IMC (peso / talla²).",
     "origen": ORIGEN_ETL, "fk": "id_nivel_bmi", "grupo": "clinica"},
    {"clave": "tipo_diabetes", "tabla": "dim_tipo_diabetes", "id": "id_tipo", "titulo": "Tipo de diabetes",
     "columnas": [("tipo", "Tipo"), ("descripcion", "Descripción guardada")],
     "que": "Clasificación asignada a cada registro durante la carga.",
     "origen": "Definida en el proceso de carga (ETL). El conjunto de datos solo indica diabetes sí/no; el tipo lo deriva DiabetCare.",
     "fk": "id_tipo_diabetes", "grupo": "clinica"},
]

GRUPOS = [("persona", "Características de la persona"), ("contexto", "Lugar y tiempo"),
          ("clinica", "Clasificaciones clínicas")]


def cargar(ch) -> list[dict]:
    """Valores de cada dimensión + cuántos registros los usan (ClickHouse)."""
    out = []
    for d in DIMENSIONES:
        cols = [d["id"]] + [c for c, _ in d["columnas"]]
        filas = ch.query(f"SELECT {', '.join(cols)} FROM diabetcare.{d['tabla']} ORDER BY {d['id']}").result_rows
        try:
            uso = dict(ch.query(f"SELECT {d['fk']}, count() FROM diabetcare.diabetes_clinical "
                                f"GROUP BY {d['fk']}").result_rows)
        except Exception:
            uso = {}
        valores = []
        for f in filas:
            principal = f[1]
            valores.append({"id": f[0], "celdas": list(f[1:]),
                            "aclaracion": d.get("aclaraciones", {}).get(principal, ""),
                            "uso": uso.get(f[0], 0)})
        out.append({**d, "valores": valores, "total_uso": sum(uso.values()),
                    "sin_uso": sum(1 for v in valores if not v["uso"])})
    return out
