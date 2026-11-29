"""Reglas del formulario de pacientes (Fase 3).

- Etiquetas en español para valores que el sistema guarda en inglés. Solo
  cambia lo que se MUESTRA: el valor enviado sigue siendo el id de la
  dimensión y el texto original se conserva (atributo title y dimensión).
  Un valor sin traducción conocida se muestra tal cual: nunca se oculta.
- Rango de edad: la misma regla del ETL y del generador
  (P5_pipeline_etl: edad <= 17 → 1, <= 35 → 2, <= 59 → 3, resto → 4),
  aplicada con los límites `edad_max` de dim_rango_edad. Con decimales,
  17,5 ya no es ≤ 17 y cae en el rango siguiente, igual que en la carga.
- Alta de valores de raza, ubicación y año desde el formulario: validación,
  duplicados sin distinguir mayúsculas ni tildes, y cerrojo compartido con la
  reserva de IDs (dos altas simultáneas no crean el mismo valor dos veces).
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date

from ids_atomicos import reservar_ids

ETIQUETAS = {
    "genero": {"Male": "Hombre", "Female": "Mujer"},
    "fumado": {"No Info": "Sin información", "current": "Fuma actualmente",
               "ever": "Ha fumado alguna vez", "former": "Exfumador/a (ya no fuma)",
               "never": "Nunca ha fumado", "not current": "No fuma actualmente"},
    "raza": {"African American": "Afroamericano/a", "Asian": "Asiático/a", "Caucasian": "Caucásico/a",
             "Hispanic": "Hispano/a", "Other": "Otro origen"},
}


def opciones(filas, tipo: str) -> list[tuple]:
    """[(id, etiqueta_es, valor_original)] a partir de filas (id, valor, ...)."""
    mapa = ETIQUETAS.get(tipo, {})
    return [(f[0], mapa.get(f[1], f[1]), f[1]) for f in filas]


# ───────────────────────────────────────────────────────── rango de edad
class EdadRangoIncompatible(ValueError):
    pass


# Regla del ETL tal cual (por si la dimensión no está disponible).
RANGOS_ETL = [(1, "Niño/Adolescente", 0, 17), (2, "Adulto Joven", 18, 35),
              (3, "Adulto", 36, 59), (4, "Adulto Mayor", 60, 120)]


def rango_para_edad(edad: float, rangos) -> int:
    """rangos: filas (id, descripcion, edad_min, edad_max)."""
    validos = [r for r in (rangos or ()) if len(r) >= 4]
    ordenados = sorted(validos or RANGOS_ETL, key=lambda r: r[2])
    for r in ordenados:
        if edad <= r[3]:
            return int(r[0])
    return int(ordenados[-1][0])


def validar_rango(edad: float, id_rango_form, rangos) -> int:
    """Devuelve el rango correcto; si el formulario trae otro, lo rechaza."""
    correcto = rango_para_edad(edad, rangos)
    if id_rango_form not in (None, "", 0) and int(id_rango_form) != correcto:
        nombres = {int(r[0]): r[1] for r in (rangos or RANGOS_ETL)}
        raise EdadRangoIncompatible(
            f"La edad {edad:g} corresponde al rango «{nombres.get(correcto)}», no a "
            f"«{nombres.get(int(id_rango_form), id_rango_form)}». No se guardó nada.")
    return correcto


# ───────────────────────────────────────────────────────── valores nuevos de dimensión
TIPOS = {
    "raza": ("diabetcare.dim_raza", "id_raza", "raza", "origen étnico"),
    "ubicacion": ("diabetcare.dim_ubicacion", "id_ubicacion", "ubicacion", "ubicación"),
    "anio": ("diabetcare.dim_anio", "id_anio", "anio", "año"),
}
_TEXTO_OK = re.compile(r"^[A-Za-zÀ-ÿ0-9][A-Za-zÀ-ÿ0-9 .,'()\-]{1,59}$")


class ValorInvalido(ValueError):
    pass


def clave(texto: str) -> str:
    """Comparación sin mayúsculas, tildes ni espacios repetidos."""
    t = unicodedata.normalize("NFKD", " ".join(str(texto).split())).encode("ascii", "ignore").decode()
    return t.casefold()


def normalizar(tipo: str, bruto) -> str | int:
    if tipo == "anio":
        try:
            anio = int(str(bruto).strip())
        except ValueError:
            raise ValorInvalido("El año debe ser un número de cuatro cifras.")
        if not 1900 <= anio <= date.today().year + 1:
            raise ValorInvalido(f"El año debe estar entre 1900 y {date.today().year + 1}.")
        return anio
    texto = " ".join(str(bruto or "").split())
    if not _TEXTO_OK.match(texto):
        raise ValorInvalido("Escribe entre 2 y 60 caracteres (letras, números, espacios, puntos o guiones).")
    return texto


def buscar(ch, tipo: str, valor) -> int | None:
    tabla, col_id, col_val, _ = TIPOS[tipo]
    for fila in ch.query(f"SELECT {col_id}, {col_val} FROM {tabla}").result_rows:
        if (fila[1] == valor) if tipo == "anio" else (clave(fila[1]) == clave(valor)):
            return int(fila[0])
    return None


def crear_o_obtener(conn_pg, ch, tipo: str, bruto) -> tuple[int, str | int, bool]:
    """(id, valor guardado, creado?). Si ya existe (aunque cambie mayúsculas o
    tildes) devuelve el existente sin crear otro."""
    if tipo not in TIPOS:
        raise ValorInvalido("Tipo de valor no admitido.")
    valor = normalizar(tipo, bruto)
    tabla, col_id, col_val, _ = TIPOS[tipo]
    with reservar_ids(conn_pg, ch, tabla, col_id) as ids:
        # Dentro del cerrojo: nadie más puede estar creando en esta tabla.
        existente = buscar(ch, tipo, valor)
        if existente is not None:
            fila = ch.query(f"SELECT {col_val} FROM {tabla} WHERE {col_id} = {existente}").result_rows
            return existente, fila[0][0], False
        nuevo = ids[0]
        ch.insert(tabla, [[nuevo, valor]], column_names=[col_id, col_val])
    return nuevo, valor, True
