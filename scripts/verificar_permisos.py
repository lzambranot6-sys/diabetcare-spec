"""Verifica en el SERVIDOR qué puede hacer cada rol (Fase 3 · roles).

Sobre una base de ENSAYO (escribe en ella: úsese una copia desechable):
  1. Matriz de pantallas: qué rutas abre (200) o rechaza cada usuario.
  2. Intentos directos no autorizados (POST a mano, IDs de otra clínica,
     paciente cambiando su cita…): comprueba en la base que NADA cambió.
  3. Acciones autorizadas: comprueba que SÍ se aplican (los botones sirven).

Contraseñas: usuarios demo desde .env (DEMO_<USUARIO>_PASSWORD) y, para la
cuenta de prueba admin+médico, desde --clave-admin-medico. No se imprimen.

Uso:
    python scripts/verificar_permisos.py --db diabetcare_fase3_ensayo_permisos \
        --clave-admin-medico RUTA [--salida RUTA.json]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import _rutas  # noqa: E402,F401  (carpetas del proyecto)
sys.path.insert(0, str(ROOT / "scripts"))

USUARIOS = ["admin", "clinica", "medico", "analista", "jefe", "paciente", "prueba_admin_medico"]

# Ruta -> usuarios que DEBEN poder abrirla (200). El resto debe ser rechazado.
PANTALLAS = {
    "/pacientes": {"admin", "clinica", "medico", "jefe", "prueba_admin_medico"},
    "/citas": {"admin", "clinica", "medico", "jefe", "prueba_admin_medico"},
    "/historias": {"admin", "medico", "analista", "jefe", "prueba_admin_medico"},
    "/recetas": {"admin", "medico", "jefe", "prueba_admin_medico"},
    "/usuarios": {"admin", "prueba_admin_medico"},
    "/roles": {"admin", "prueba_admin_medico"},
    "/clinicas": {"admin", "prueba_admin_medico"},
    "/medicos": {"admin", "prueba_admin_medico"},
    "/auditoria": {"admin", "prueba_admin_medico"},
    "/mi-salud": {"paciente"},
    "/mi-salud/citas": {"paciente"},
    "/informes": {"admin", "clinica", "medico", "analista", "jefe", "prueba_admin_medico"},
}


def _texto_pdf(data: bytes) -> str:
    """Texto aproximado de un PDF de reportlab (flujos Flate) sin dependencias."""
    import base64
    import re
    import zlib

    partes = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", data, re.S):
        crudo = m.group(1).strip()
        candidatos = [crudo]
        if crudo.endswith(b"~>"):  # reportlab: ASCII85 + Flate
            try:
                cuerpo = crudo[:-2]
                if cuerpo.startswith(b"<~"):
                    cuerpo = cuerpo[2:]
                candidatos.insert(0, base64.a85decode(b"".join(cuerpo.split())))
            except ValueError:
                pass
        for c in candidatos:
            try:
                partes.append(zlib.decompress(c).decode("latin-1"))
                break
            except zlib.error:
                continue
    return " ".join(re.findall(r"\((.*?)\) Tj", " ".join(partes)))


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--clave-admin-medico", required=True)
    ap.add_argument("--salida", default=None)
    a = ap.parse_args(argv)
    if not any(m in a.db for m in ("pruebas", "ensayo")):
        print("Solo bases de ensayo.")
        return 2
    from dotenv import dotenv_values

    from verificar_informes import entorno

    claves = {u: (dotenv_values(ROOT / ".env").get(f"DEMO_{u.upper()}_PASSWORD") or "")
              for u in USUARIOS[:-1]}
    claves["prueba_admin_medico"] = Path(a.clave_admin_medico).read_text().strip()
    entorno(a.db)
    import psycopg2

    import app as modulo
    from config import DB_CONFIG

    modulo.app.config.update(WTF_CSRF_ENABLED=False, PROPAGATE_EXCEPTIONS=False)
    bd = psycopg2.connect(**DB_CONFIG)
    bd.autocommit = True

    def uno(sql, *args):
        with bd.cursor() as cur:
            cur.execute(sql, args)
            fila = cur.fetchone()
            return fila[0] if fila else None

    estado_cita = lambda i: uno(  # noqa: E731
        "SELECT e.codigo FROM citas c JOIN cat_estado_cita e USING (id_estado_cita) "
        "WHERE c.id_cita = %s", i)
    n_citas = lambda: uno("SELECT count(*) FROM citas")  # noqa: E731

    clientes, resultados, fallos = {}, [], []

    def anotar(caso, ok, detalle=""):
        resultados.append({"caso": caso, "ok": bool(ok), "detalle": detalle})
        print(("OK  " if ok else "!!  ") + caso + (f" — {detalle}" if detalle else ""))
        if not ok:
            fallos.append(caso)

    for u in USUARIOS:
        c = modulo.app.test_client()
        r = c.post("/login", data={"username": u, "password": claves[u]})
        anotar(f"login {u}", r.status_code == 302, f"HTTP {r.status_code}")
        clientes[u] = c

    # 1. Matriz de pantallas
    matriz = {}
    for ruta, permitidos in PANTALLAS.items():
        for u, c in clientes.items():
            st = c.get(ruta).status_code
            matriz.setdefault(ruta, {})[u] = st
            esperado = u in permitidos
            anotar(f"pantalla {ruta} · {u}", (st == 200) == esperado,
                   f"HTTP {st}, esperado {'200' if esperado else 'rechazo'}")

    # Citas pendientes elegidas en cada ejecución (la batería es repetible).
    PEND = ("SELECT c.id_cita FROM citas c JOIN cat_estado_cita e USING (id_estado_cita) "
            "WHERE e.codigo IN ('PROG', 'CONF') AND {} ORDER BY c.id_cita LIMIT 1")
    # Ya llegada: una cita futura no se puede marcar como atendida (regla de citas).
    cita_med = uno(PEND.format("c.id_medico = 1 AND c.id_clinica = 1 AND c.fecha_hora::date <= CURRENT_DATE"))
    cita_cli1 = (uno(PEND.format("c.id_medico NOT IN (1, 2) AND c.id_clinica = 1"))
                 or uno(PEND.format("c.id_medico <> 1 AND c.id_clinica = 1")))
    cita_otra = uno(PEND.format("c.id_clinica <> 1 AND c.id_medico NOT IN (1, 3)"))
    print(f"citas usadas: médico 1 → {cita_med}, clínica 1 (otro médico) → {cita_cli1}, "
          f"otra clínica → {cita_otra}")

    # 2. Intentos NO autorizados (la base no debe cambiar)
    def no_cambia(caso, u, ruta, datos, medir):
        antes = medir()
        clientes[u].post(ruta, data=datos)
        despues = medir()
        anotar(caso, antes == despues, f"{antes} → {despues}")

    no_cambia("paciente cancela su cita desde el portal", "paciente",
              "/mi-salud/citas/223/accion", {"accion": "cancelar"}, lambda: estado_cita(223))
    no_cambia("paciente cancela su cita con POST directo a /citas", "paciente",
              "/citas/223/estado", {"estado": "CANC"}, lambda: estado_cita(223))
    no_cambia("paciente confirma/reprograma creando cita", "paciente", "/citas/crear",
              {"id_paciente": 1, "id_medico": 3, "id_clinica": 2, "fecha_hora": "2027-02-01T10:00"},
              n_citas)
    no_cambia("admin global marca atendida una cita", "admin", f"/citas/{cita_med}/estado",
              {"estado": "ATEN"}, lambda: estado_cita(cita_med))
    no_cambia("admin global cancela una cita", "admin", f"/citas/{cita_med}/estado",
              {"estado": "CANC"}, lambda: estado_cita(cita_med))
    no_cambia("admin global agenda una cita", "admin", "/citas/crear",
              {"id_paciente": 5, "id_medico": 1, "id_clinica": 1, "fecha_hora": "2027-02-01T10:00"},
              n_citas)
    no_cambia("admin global emite una receta", "admin", "/recetas/enviar",
              {"id_paciente": 5, "id_medicamento": 1, "dosis": "1", "frecuencia": "1"},
              lambda: uno("SELECT count(*) FROM prescripciones"))
    no_cambia("admin global marca sospecha de diabetes", "admin",
              "/seguimiento-diabetes/5/sospecha", {"motivo": "prueba"},
              lambda: uno("SELECT count(*) FROM tamizaje_diabetes"))
    no_cambia("admin global publica un diagnóstico al paciente", "admin",
              "/portal/publicar/diagnostico/2", {},
              lambda: uno("SELECT visible_paciente FROM diagnosticos WHERE id_diagnostico = 2"))
    no_cambia("admin global registra resultados de laboratorio", "admin",
              "/laboratorio/orden/1/resultados", {"glucosa": "120"},
              lambda: uno("SELECT count(*) FROM resultados_laboratorio"))
    no_cambia("admin global crea paciente con datos clínicos", "admin", "/pacientes/crear",
              {"nombres": "X", "apellidos": "Y"}, lambda: uno("SELECT count(*) FROM pacientes"))
    no_cambia("admin de clínica marca atendida una cita de su clínica", "clinica",
              f"/citas/{cita_cli1}/estado", {"estado": "ATEN"}, lambda: estado_cita(cita_cli1))
    no_cambia("admin de clínica cancela una cita de OTRA clínica", "clinica",
              f"/citas/{cita_otra}/estado", {"estado": "CANC"}, lambda: estado_cita(cita_otra))
    no_cambia("admin de clínica agenda paciente de OTRA clínica", "clinica", "/citas/crear",
              {"id_paciente": 1, "id_medico": 1, "id_clinica": 2, "fecha_hora": "2027-02-01T10:00"},
              n_citas)
    no_cambia("admin de clínica agenda con médico de OTRA clínica", "clinica", "/citas/crear",
              {"id_paciente": 5, "id_medico": 3, "id_clinica": 1, "fecha_hora": "2027-02-01T10:00"},
              n_citas)
    no_cambia("admin de clínica emite una receta", "clinica", "/recetas/enviar",
              {"id_paciente": 5}, lambda: uno("SELECT count(*) FROM prescripciones"))
    no_cambia("médico marca atendida la cita de OTRO médico", "medico", f"/citas/{cita_cli1}/estado",
              {"estado": "ATEN"}, lambda: estado_cita(cita_cli1))
    no_cambia("médico agenda paciente de OTRA clínica", "medico", "/citas/crear",
              {"id_paciente": 1, "id_medico": 1, "id_clinica": 2, "fecha_hora": "2027-02-01T10:00"},
              n_citas)
    no_cambia("médico receta a paciente de OTRA clínica", "medico", "/recetas/enviar",
              {"id_paciente": 1, "id_medicamento": 1, "dosis": "1", "frecuencia": "1"},
              lambda: uno("SELECT count(*) FROM prescripciones"))
    no_cambia("analista agenda una cita", "analista", "/citas/crear",
              {"id_paciente": 5, "id_medico": 1, "id_clinica": 1, "fecha_hora": "2027-02-01T10:00"},
              n_citas)
    no_cambia("analista marca sospecha de diabetes", "analista",
              "/seguimiento-diabetes/5/sospecha", {"motivo": "prueba"},
              lambda: uno("SELECT count(*) FROM tamizaje_diabetes"))
    no_cambia("admin+médico atiende cita de OTRO médico (actúa como médico)",
              "prueba_admin_medico", f"/citas/{cita_otra}/estado", {"estado": "ATEN"},
              lambda: estado_cita(cita_otra))
    no_cambia("admin+médico agenda paciente fuera de su ámbito médico",
              "prueba_admin_medico", "/citas/crear",
              {"id_paciente": 5, "id_medico": 3, "id_clinica": 1, "fecha_hora": "2027-02-01T10:00"},
              n_citas)

    # Alcance de lectura: la agenda del admin de clínica es solo su clínica.
    html = clientes["clinica"].get("/citas").get_data(as_text=True)
    ajenas = uno("SELECT count(*) FROM citas WHERE id_clinica <> 1")
    propias = uno("SELECT count(*) FROM citas WHERE id_clinica = 1")
    anotar("admin de clínica ve solo las citas de su clínica",
           f">{propias}<" in html.replace(" ", "") and ajenas > 0,
           f"propias {propias}, ajenas {ajenas}")
    # Exportación: el PDF de un informe de dirección no se entrega a un médico.
    r = clientes["medico"].get("/informes/dir_panel_ejecutivo/pdf")
    anotar("médico no descarga el PDF de un informe de dirección",
           r.status_code != 200 or r.mimetype != "application/pdf", f"HTTP {r.status_code}")
    r = clientes["clinica"].get("/informes/dir_panel_ejecutivo/pdf")
    anotar("admin de clínica no descarga el PDF de un informe de dirección",
           r.status_code != 200 or r.mimetype != "application/pdf", f"HTTP {r.status_code}")

    # Informes por paciente: no deben revelar pacientes de otra clínica.
    ajeno_ch = uno("SELECT id_registro_tamizaje FROM pacientes WHERE id_clinica = 2 "
                   "AND id_registro_tamizaje IS NOT NULL ORDER BY id_paciente LIMIT 1")
    ajeno_cod = uno("SELECT codigo_paciente FROM pacientes WHERE id_clinica = 2 ORDER BY id_paciente LIMIT 1")
    html = clientes["medico"].get(f"/informes/report_paciente_cohorte?q={ajeno_ch}").get_data(as_text=True)
    anotar("médico no ve mediciones de un paciente de OTRA clínica (paciente vs grupo)",
           "no encontrado en tu ámbito" in html, f"registro {ajeno_ch}")
    html = clientes["medico"].get(f"/informes/adm_cruce_identidad?q={ajeno_cod}").get_data(as_text=True)
    import re as _re

    codigo_exacto = _re.compile(_re.escape(ajeno_cod) + r"(?!\d)")
    # Solo en las celdas de resultados (el filtro aplicado repite el texto buscado).
    celdas = " ".join(_re.findall(r"<td[^>]*>(.*?)</td>", html, _re.S))
    anotar("médico no encuentra el expediente de un paciente de OTRA clínica (cruce)",
           not codigo_exacto.search(celdas), ajeno_cod)
    r = clientes["medico"].get(f"/informes/adm_cruce_identidad/pdf?q={ajeno_cod}")
    texto_pdf = _texto_pdf(r.data)
    anotar("…ni en su exportación PDF", "Expediente" in texto_pdf
           # tras la ficha (su última fila es "Cómo leerlo"), que repite el filtro aplicado
           and not codigo_exacto.search(texto_pdf.split("leerlo", 1)[-1]),
           f"HTTP {r.status_code}, {len(texto_pdf)} caracteres leídos")

    # 3. Acciones autorizadas (deben aplicarse)
    def cambia(caso, u, ruta, datos, medir, esperado=None):
        antes = medir()
        clientes[u].post(ruta, data=datos)
        despues = medir()
        ok = despues != antes and (esperado is None or despues == esperado)
        anotar(caso, ok, f"{antes} → {despues}")

    # Hora única por pasada: agendar rechaza dos citas del mismo médico a menos de 30 min.
    import random
    for _ in range(50):
        HORA_PRUEBA = f"{random.randint(6, 20):02d}:{random.choice(('00', '15', '30', '45'))}"
        # Libre si ninguna cita de esos días está a menos de 30 min de esa hora.
        if not uno("SELECT count(*) FROM citas WHERE fecha_hora::date BETWEEN '2027-02-01' AND '2027-02-04' "
                   "AND abs(extract(epoch FROM (fecha_hora::time - %s::time))) < 1800", HORA_PRUEBA):
            break

    if cita_med:
        cambia("médico marca atendida SU cita", "medico", f"/citas/{cita_med}/estado",
               {"estado": "ATEN"}, lambda: estado_cita(cita_med), "ATEN")
    else:
        print("--  OMITIDO médico marca atendida SU cita: esta copia no tiene citas ya llegadas "
              "pendientes del médico 1")
    cambia("admin de clínica cancela una cita de su clínica", "clinica", f"/citas/{cita_cli1}/estado",
           {"estado": "CANC"}, lambda: estado_cita(cita_cli1), "CANC")
    cambia("admin de clínica agenda paciente y médico de su clínica", "clinica", "/citas/crear",
           {"id_paciente": 5, "id_medico": 1, "id_clinica": 1, "fecha_hora": f"2027-02-01T{HORA_PRUEBA}"},
           n_citas)
    cambia("médico agenda a un paciente de su clínica", "medico", "/citas/crear",
           {"id_paciente": 5, "id_medico": 1, "id_clinica": 1, "fecha_hora": f"2027-02-02T{HORA_PRUEBA}"},
           n_citas)
    cambia("analista+médico (jefe) agenda en su agenda", "jefe", "/citas/crear",
           {"id_paciente": 5, "id_medico": 2, "id_clinica": 1, "fecha_hora": f"2027-02-03T{HORA_PRUEBA}"},
           n_citas)
    cambia("admin+médico agenda en su ámbito médico", "prueba_admin_medico", "/citas/crear",
           {"id_paciente": 1, "id_medico": 3, "id_clinica": 2, "fecha_hora": f"2027-02-04T{HORA_PRUEBA}"},
           n_citas)
    nueva = uno("SELECT max(id_cita) FROM citas WHERE id_medico = 3")
    # Ronda de coherencia: una cita futura no se puede marcar como atendida.
    no_cambia("admin+médico NO atiende una cita futura (aún no llegó)", "prueba_admin_medico",
              f"/citas/{nueva}/estado", {"estado": "ATEN"}, lambda: estado_cita(nueva))
    llegada = uno("SELECT max(ci.id_cita) FROM citas ci JOIN cat_estado_cita e USING (id_estado_cita) "
                  "WHERE ci.id_medico = 3 AND e.codigo IN ('PROG', 'CONF') "
                  "AND ci.fecha_hora::date <= CURRENT_DATE")
    if llegada:
        cambia("admin+médico atiende SU cita ya llegada", "prueba_admin_medico", f"/citas/{llegada}/estado",
               {"estado": "ATEN"}, lambda: estado_cita(llegada), "ATEN")

    print(f"\n{len(resultados) - len(fallos)} correctos · {len(fallos)} fallos")
    if a.salida:
        Path(a.salida).write_text(json.dumps({"resultados": resultados, "matriz": matriz},
                                             ensure_ascii=False, indent=1), encoding="utf-8")
    return 1 if fallos else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
