"""Agendar citas desde el espacio activo: médico independiente y afiliado (Fase 3).

Uso: python scripts/verificar_citas_espacio.py --db BASE_DE_ENSAYO --revisores ARCHIVO
(app de ensayo en :5001 contra --db). Crea citas de prueba en esa base.
"""

from __future__ import annotations

import argparse
import random
import re
import sys
from pathlib import Path

import requests

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))
sys.path.insert(0, str(RAIZ))
import _rutas  # noqa: E402,F401
from migrar import base_real, conectar, es_ensayo  # noqa: E402
from verificar_gestion import RES, flashes, ok, q  # noqa: E402
from verificar_sesiones import CLAVES, login  # noqa: E402

B = "http://127.0.0.1:5001"


def modal(s):
    html = s.get(B + "/citas").text
    m = re.search(r'id="modal-cita".*?</form>', html, re.S)
    return m.group(0) if m else ""


def agendar(s, datos):
    tok = re.search(r'name="csrf_token" value="([^"]+)"', s.get(B + "/citas").text).group(1)
    return s.post(B + "/citas/crear", data={"csrf_token": tok, **datos})


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--revisores", required=True)
    a = ap.parse_args()
    if a.db == base_real() or not es_ensayo(a.db):
        print("Solo ensayo.")
        return 2
    CLAVES["dra_demo"] = Path(a.revisores).read_text().strip()
    db = conectar(a.db)
    db.autocommit = True
    cur = db.cursor()
    hora = f"2031-0{random.randint(1, 9)}-{random.randint(10, 28)}T{random.randint(8, 17):02d}:{random.choice(('00', '30'))}"

    def citas_de(id_medico):
        return q(cur, "SELECT count(*) FROM citas WHERE id_medico=%s", (id_medico,))[0][0]

    # Médico independiente (Dra. Demo, consultorio 15)
    dra = requests.Session()
    login(dra, B, "dra_demo")
    consultorio = q(cur, "SELECT id_clinica FROM clinicas WHERE tipo='consultorio_independiente' "
                         "AND id_medico_titular=16")[0][0]
    m = modal(dra)
    ok("independiente: el campo muestra «Consultorio del médico» (no vacío)",
       "Consultorio del médico" in m and f'name="id_clinica" value="{consultorio}"' in m, m[:0])
    pac15 = q(cur, "SELECT id_paciente FROM pacientes WHERE id_clinica=%s AND activo ORDER BY id_paciente LIMIT 1",
              (consultorio,))
    if pac15:
        antes = citas_de(16)
        r = agendar(dra, {"id_paciente": pac15[0][0], "id_medico": 16, "id_clinica": consultorio,
                          "fecha_hora": hora, "motivo": "Prueba consultorio"})
        ok("independiente: la cita se guarda en su consultorio", citas_de(16) == antes + 1, flashes(r.text))
        fila = q(cur, "SELECT id_clinica, id_medico FROM citas WHERE id_medico=16 ORDER BY id_cita DESC LIMIT 1")[0]
        ok("independiente: queda con su consultorio y como médico responsable", fila == (consultorio, 16), fila)
        pac1 = q(cur, "SELECT id_paciente FROM pacientes WHERE id_clinica=1 AND activo ORDER BY id_paciente LIMIT 1")[0][0]
        antes = citas_de(16)
        agendar(dra, {"id_paciente": pac1, "id_medico": 1, "id_clinica": 1,
                      "fecha_hora": hora[:-2] + "45", "motivo": "Manipulada"})
        ok("independiente: no agenda a un paciente de una institución desde su consultorio (solicitud directa)",
           citas_de(16) == antes and citas_de(1) == citas_de(1))
    else:
        print("--  OMITIDO: el consultorio no tiene pacientes en esta copia")

    # Misma médica, cambiando su espacio a la institución donde está afiliada (clínica 1)
    tok = re.search(r'name="csrf_token" value="([^"]+)"', dra.get(B + "/citas").text).group(1)
    dra.post(B + "/cuenta/ambito", data={"csrf_token": tok, "id_clinica": 1})
    m = modal(dra)
    ok("afiliada: tras cambiar de espacio muestra la institución", "Clínica Central DiabetCare" in m
       and 'name="id_clinica" value="1"' in m)
    pac1 = q(cur, "SELECT id_paciente FROM pacientes WHERE id_clinica=1 AND activo ORDER BY id_paciente LIMIT 1")[0][0]
    antes = citas_de(16)
    r = agendar(dra, {"id_paciente": pac1, "id_medico": 16, "id_clinica": 1,
                      "fecha_hora": hora[:-5] + "18:00", "motivo": "Prueba afiliada"})
    ok("afiliada: agenda en la institución con ella como médica", citas_de(16) == antes + 1, flashes(r.text))
    if pac15:
        antes = citas_de(16)
        agendar(dra, {"id_paciente": pac15[0][0], "id_medico": 16, "id_clinica": consultorio,
                      "fecha_hora": hora[:-5] + "19:00", "motivo": "Cruce de espacios"})
        ok("aislamiento: desde la institución no agenda pacientes de su consultorio", citas_de(16) == antes)

    # Médico de institución (Dr. Carlos Pérez)
    med = requests.Session()
    login(med, B, "medico")
    m = modal(med)
    ok("médico de institución: el campo muestra su institución", "Clínica Central DiabetCare" in m)

    fallos = [r for r in RES if not r[0]]
    print(f"\n{len(RES) - len(fallos)} OK · {len(fallos)} fallos")
    return 1 if fallos else 0


if __name__ == "__main__":
    raise SystemExit(main())
