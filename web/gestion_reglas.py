"""Reglas puras de Personal e Infraestructura (sin base de datos).

- Solapamiento de turnos en la semana, incluidos los que cruzan la medianoche
  (Noche 19:00–07:00 del lunes termina el martes a las 07:00) y el paso de
  domingo a lunes.
- Huella de versión de un registro para detectar que otra persona lo cambió
  mientras se editaba (concurrencia optimista, sin columnas nuevas).
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, time
from decimal import Decimal

DIAS = {1: "Lunes", 2: "Martes", 3: "Miércoles", 4: "Jueves", 5: "Viernes",
        6: "Sábado", 7: "Domingo"}
MIN_DIA = 24 * 60
MIN_SEMANA = 7 * MIN_DIA


def _min(h) -> int:
    if isinstance(h, str):
        hh, mm = h.split(":")[:2]
        return int(hh) * 60 + int(mm)
    return h.hour * 60 + h.minute


def intervalo_semana(dia: int, inicio, fin) -> tuple[int, int]:
    """Minutos desde el lunes 00:00. Si fin <= inicio el turno termina al día siguiente."""
    a = (int(dia) - 1) * MIN_DIA + _min(inicio)
    dur = (_min(fin) - _min(inicio)) % MIN_DIA or MIN_DIA
    return a, a + dur


def se_solapan(dia1, ini1, fin1, dia2, ini2, fin2) -> bool:
    a1, b1 = intervalo_semana(dia1, ini1, fin1)
    a2, b2 = intervalo_semana(dia2, ini2, fin2)
    # La semana es circular: el domingo por la noche toca al lunes.
    for desplazamiento in (-MIN_SEMANA, 0, MIN_SEMANA):
        if a1 < b2 + desplazamiento and a2 + desplazamiento < b1:
            return True
    return False


def describir_turno(dia, nombre_turno, inicio, fin) -> str:
    cruza = _min(fin) <= _min(inicio)
    return (f"{DIAS.get(int(dia), dia)} · {nombre_turno} "
            f"({_min(inicio)//60:02d}:{_min(inicio)%60:02d}–{_min(fin)//60:02d}:{_min(fin)%60:02d}"
            f"{' del día siguiente' if cruza else ''})")


def conflictos_horario(propuesto: dict, existentes: list[dict]) -> list[str]:
    """propuesto/existentes: {id, dia, id_turno, turno, inicio, fin, clinica, id_clinica}.
    Devuelve explicaciones legibles (vacío si no hay conflicto)."""
    out = []
    for e in existentes:
        if propuesto.get("id") and e.get("id") == propuesto["id"]:
            continue
        mismo = (int(e["dia"]) == int(propuesto["dia"]) and int(e["id_turno"]) == int(propuesto["id_turno"]))
        if mismo and int(e["id_clinica"]) == int(propuesto["id_clinica"]):
            out.append(f"Ya tiene asignado {describir_turno(e['dia'], e['turno'], e['inicio'], e['fin'])} "
                       f"en {e['clinica']}: sería un horario duplicado.")
        elif se_solapan(propuesto["dia"], propuesto["inicio"], propuesto["fin"],
                        e["dia"], e["inicio"], e["fin"]):
            out.append(f"Se cruza con {describir_turno(e['dia'], e['turno'], e['inicio'], e['fin'])} "
                       f"en {e['clinica']}: una persona no puede estar en dos turnos a la vez.")
    return out


def _normal(v):
    if isinstance(v, (datetime, date, time)):
        return v.isoformat()
    if isinstance(v, Decimal):
        return str(v)
    return v


def huella(valores: dict) -> str:
    """Huella estable de los valores de un registro (para el formulario de edición)."""
    txt = json.dumps({k: _normal(v) for k, v in sorted(valores.items())},
                     ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(txt.encode("utf-8")).hexdigest()[:20]


def normalizar_texto(v: str | None) -> str:
    return " ".join((v or "").split())
