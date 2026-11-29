"""Fase 3 · formulario de pacientes: rango de edad, etiquetas y valores nuevos (sin BD)."""

import pytest

import pacientes_form as pf

# Mismos rangos que dim_rango_edad (id, descripción, mín, máx).
RANGOS = [(1, "Niño/Adolescente", 0, 17), (2, "Adulto Joven", 18, 35),
          (3, "Adulto", 36, 59), (4, "Adulto Mayor", 60, 120)]


def etl(edad):
    """Regla del ETL (datos/etl/clickhouse_setup.py y generar_registros.py)."""
    return 1 if edad <= 17 else 2 if edad <= 35 else 3 if edad <= 59 else 4


@pytest.mark.parametrize("edad, esperado", [
    (0, 1), (0.08, 1), (17, 1), (17.0, 1), (17.01, 2), (17.5, 2), (18, 2),
    (35, 2), (35.5, 3), (36, 3), (59, 3), (59.1, 4), (60, 4), (120, 4), (125, 4),
])
def test_rango_en_limites_y_decimales(edad, esperado):
    assert pf.rango_para_edad(edad, RANGOS) == esperado == etl(edad)


def test_rango_coincide_con_el_etl_en_todo_el_intervalo():
    edades = [round(x * 0.01, 2) for x in range(0, 13001)]
    assert all(pf.rango_para_edad(e, RANGOS) == etl(e) for e in edades)


def test_rango_incompatible_se_rechaza():
    assert pf.validar_rango(17.5, None, RANGOS) == 2
    assert pf.validar_rango(17.5, "2", RANGOS) == 2
    with pytest.raises(pf.EdadRangoIncompatible, match="Adulto Joven"):
        pf.validar_rango(17.5, 1, RANGOS)
    with pytest.raises(pf.EdadRangoIncompatible):
        pf.validar_rango(70, 3, RANGOS)


def test_etiquetas_en_espanol_conservan_valor_original():
    filas = [(1, "Male"), (2, "Female"), (9, "Nonbinary")]
    assert pf.opciones(filas, "genero") == [(1, "Hombre", "Male"), (2, "Mujer", "Female"),
                                             (9, "Nonbinary", "Nonbinary")]
    fum = dict((o[2], o[1]) for o in pf.opciones([(1, "No Info"), (3, "ever"), (4, "former")], "fumado"))
    assert fum == {"No Info": "Sin información", "ever": "Ha fumado alguna vez",
                   "former": "Exfumador/a (ya no fuma)"}


def test_duplicados_sin_mayusculas_ni_tildes():
    assert pf.clave("  Puerto   Rico ") == pf.clave("puerto rico")
    assert pf.clave("Asunción") == pf.clave("ASUNCION")


@pytest.mark.parametrize("tipo, bruto", [("raza", "x"), ("raza", "<script>"), ("ubicacion", ""),
                                         ("anio", "20x5"), ("anio", "1800"), ("anio", "2999")])
def test_valores_nuevos_invalidos(tipo, bruto):
    with pytest.raises(pf.ValorInvalido):
        pf.normalizar(tipo, bruto)


def test_valores_nuevos_validos():
    assert pf.normalizar("ubicacion", "  Santa   Elena ") == "Santa Elena"
    assert pf.normalizar("anio", " 2026 ") == 2026
