"""Validación de datos de entrada (Fase 2, tarea 6).

Distingue dos niveles, para no descartar observaciones clínicas válidas:

- VALIDEZ TÉCNICA (se rechaza): tipo incorrecto, campo obligatorio vacío,
  binario distinto de 0/1, ID fuera del tipo de la columna o valores
  físicamente imposibles (edad negativa, IMC 0, glucosa 0...).
- RANGO CLÍNICO ATÍPICO (se acepta y se avisa): valores extremos pero
  posibles; p. ej. glucosa de 1 200 mg/dL en un estado hiperosmolar o HbA1c
  de 18 %. No se rechazan por un límite arbitrario: se informa para que
  quien registra confirme que no es un error de digitación.
"""

from __future__ import annotations

import re

from dataclasses import dataclass
from datetime import date

UINT8_MAX = 255  # id_clinica / id_medico en ClickHouse (migración ch_001 pendiente)


class ErrorValidacion(ValueError):
    """Dato técnicamente inválido; el mensaje es apto para el usuario."""


@dataclass(frozen=True)
class Medida:
    etiqueta: str
    tecnico_min: float   # por debajo: imposible -> se rechaza
    tecnico_max: float   # por encima: imposible -> se rechaza
    tipico_min: float    # fuera de [tipico_min, tipico_max]: aviso
    tipico_max: float
    unidad: str = ""


MEDIDAS = {
    "age": Medida("Edad", 0, 130, 1, 100, "años"),
    "bmi": Medida("IMC", 5, 150, 13, 60, "kg/m²"),
    "hba1c_level": Medida("HbA1c", 2, 25, 3.5, 14, "%"),
    "blood_glucose_level": Medida("Glucosa", 5, 3000, 40, 600, "mg/dL"),
}


def _texto(form, campo) -> str:
    return (form.get(campo) or "").strip().replace(",", ".")


def entero(form, campo: str, etiqueta: str, *, minimo=None, maximo=None, defecto=None) -> int:
    txt = _texto(form, campo)
    if txt == "":
        if defecto is None:
            raise ErrorValidacion(f"{etiqueta} es obligatorio.")
        return int(defecto)
    try:
        valor = float(txt)
    except ValueError:
        raise ErrorValidacion(f"{etiqueta} debe ser un número entero.") from None
    if valor != int(valor):
        raise ErrorValidacion(f"{etiqueta} debe ser un número entero.")
    valor = int(valor)
    if minimo is not None and valor < minimo or maximo is not None and valor > maximo:
        raise ErrorValidacion(f"{etiqueta} debe estar entre {minimo} y {maximo}.")
    return valor


def binario(form, campo: str, etiqueta: str, defecto=None) -> int:
    return entero(form, campo, etiqueta, minimo=0, maximo=1, defecto=defecto)


def id_dimension(form, campo: str, etiqueta: str, *, maximo=UINT8_MAX, defecto=None) -> int:
    return entero(form, campo, etiqueta, minimo=1, maximo=maximo, defecto=defecto)


def medida(form, campo: str, avisos: list[str], defecto=None) -> float:
    """Valor clínico: rechaza lo imposible y anota en `avisos` lo atípico."""
    m = MEDIDAS[campo]
    txt = _texto(form, campo)
    if txt == "":
        if defecto is None:
            raise ErrorValidacion(f"{m.etiqueta} es obligatorio.")
        txt = str(defecto)
    try:
        valor = float(txt)
    except ValueError:
        raise ErrorValidacion(f"{m.etiqueta} debe ser un número.") from None
    if valor != valor or valor in (float("inf"), float("-inf")):
        raise ErrorValidacion(f"{m.etiqueta} no es un número válido.")
    if not m.tecnico_min <= valor <= m.tecnico_max:
        raise ErrorValidacion(
            f"{m.etiqueta} = {valor:g} {m.unidad} no es un valor posible "
            f"(admitido {m.tecnico_min:g}–{m.tecnico_max:g}).")
    if not m.tipico_min <= valor <= m.tipico_max:
        avisos.append(
            f"{m.etiqueta} = {valor:g} {m.unidad} está fuera del rango habitual "
            f"({m.tipico_min:g}–{m.tipico_max:g}); se registró, revisa que sea correcto.")
    return valor


def anio(form, campo: str = "year", defecto=None) -> int:
    return entero(form, campo, "Año", minimo=1900, maximo=date.today().year + 1, defecto=defecto)


def ambito_alta(usuario, id_clinica_form: int, id_medico_form: int) -> tuple[int, int]:
    """Clínica y médico del registro según la SESIÓN, no según el formulario.

    - admin: lo que indique el formulario.
    - médico: siempre su clínica y, si tiene médico vinculado, él mismo.
    - admin de clínica: su clínica.
    """
    if getattr(usuario, "is_admin", False):
        return id_clinica_form, id_medico_form
    clinica = getattr(usuario, "id_clinica", 0) or 0
    if not clinica:
        raise ErrorValidacion("Tu cuenta no tiene una clínica asignada.")
    medico = id_medico_form
    if getattr(usuario, "is_medico", False) and getattr(usuario, "id_medico", 0):
        medico = usuario.id_medico
    if clinica > UINT8_MAX or medico > UINT8_MAX:
        raise ErrorValidacion("Identificador de clínica o médico fuera de rango (máx. 255).")
    return clinica, medico


_ENTERO = re.compile(r"^\d{1,3}$")


def edad_entera(form, campo: str, avisos: list[str]) -> int:
    """Edad en años cumplidos: solo números enteros (0–130). Se rechazan
    decimales («17.5», «17,0») también en solicitudes directas. Los registros
    históricos con decimales no pasan por aquí y se conservan tal cual."""
    txt = (form.get(campo) or "").strip()
    if txt == "":
        raise ErrorValidacion("Edad es obligatoria.")
    if not _ENTERO.match(txt):
        raise ErrorValidacion("La edad debe ser un número entero de años cumplidos (por ejemplo 0, 17 o 52), "
                              "sin decimales.")
    return int(medida({campo: txt}, campo, avisos))
