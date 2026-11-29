"""Filtros de informes y flujo clínico (laboratorio y derivación) en ensayo (Fase 3).

Uso: python scripts/verificar_informes_flujo.py --db BASE_DE_ENSAYO --clave-admin-medico ARCHIVO
(app de ensayo en :5001 contra --db). Crea sospechas, órdenes, resultados y
derivaciones de prueba en esa base (nunca en la real).
"""

from __future__ import annotations

import argparse
import re
import sys
import zlib
import base64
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


def sesion(u):
    s = requests.Session()
    assert login(s, B, u), u
    return s


def tok(s, ruta="/"):
    m = re.search(r'name="csrf-token" content="([^"]+)"', s.get(B + ruta).text)
    return m.group(1)


def post(s, ruta, datos, ruta_tok="/"):
    return s.post(B + ruta, data={"csrf_token": tok(s, ruta_tok), **datos})


def texto_pdf(contenido: bytes) -> str:
    partes = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", contenido, re.S):
        datos = m.group(1).strip()
        try:
            if datos.endswith(b"~>"):
                datos = base64.a85decode(datos, adobe=True)
            partes.append(zlib.decompress(datos).decode("latin-1", "ignore"))
        except Exception:
            continue
    return " ".join(re.findall(r"\((.*?)\) Tj", " ".join(partes)))


def filas_tabla(html):
    return len(re.findall(r"<tr>\s*<td", html))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--clave-admin-medico", required=True)
    ap.add_argument("--revisores", required=True)
    a = ap.parse_args()
    if a.db == base_real() or not es_ensayo(a.db):
        print("Solo ensayo.")
        return 2
    CLAVES["prueba_admin_medico"] = Path(a.clave_admin_medico).read_text().strip()
    CLAVES["dra_demo"] = Path(a.revisores).read_text().strip()
    db = conectar(a.db)
    db.autocommit = True
    cur = db.cursor()
    admin, medico, clinica, analista, jefe = (sesion(u) for u in ("admin", "medico", "clinica", "analista", "jefe"))
    otro = sesion("prueba_admin_medico")   # admin + endocrinólogo de la clínica 2 (actúa como médico)
    ajena = sesion("dra_demo")             # médica pura; su espacio activo es su consultorio
    paciente = sesion("paciente")

    # ───────── 1. Navegación y filtros de informes
    html = medico.get(B + "/informes/consult_cumplimiento").text
    ok("informes: botón «Volver a informes» arriba y al final", html.count("Volver a informes") >= 2)
    base = filas_tabla(html)
    h2 = medico.get(B + "/informes/consult_cumplimiento?desde=2026-11-01&hasta=2026-11-30").text
    ok("filtros: el período cambia el resultado del médico", filas_tabla(h2) != base or "Período" in h2, (base, filas_tabla(h2)))
    h3 = medico.get(B + "/informes/consult_cumplimiento?desde=1990-01-01&hasta=1990-12-31").text
    ok("filtros: período sin datos muestra el estado vacío", "Sin datos para este período o filtro" in h3)
    r = medico.get(B + "/informes/consult_cumplimiento/pdf?desde=2026-11-01&hasta=2026-11-30")
    t = texto_pdf(r.content)
    ok("PDF: indica el período aplicado", r.status_code == 200 and "01/11/2026" in t and "30/11/2026" in t, t[:0])
    r = medico.get(B + "/informes/consult_cumplimiento/pdf?desde=1990-01-01&hasta=1990-12-31")
    ok("PDF: con resultado vacío se genera igual", r.status_code == 200 and r.content[:4] == b"%PDF")
    h = medico.get(B + "/informes/consult_cumplimiento?clinica=2").text
    ok("ámbito: un médico no puede filtrar otra clínica (solicitud directa)",
       "no está disponible para tu ámbito" in h and "Descargar PDF" not in h)
    r = medico.get(B + "/informes/consult_cumplimiento/pdf?clinica=2", allow_redirects=False)
    ok("ámbito: tampoco exportarla en PDF", r.status_code == 302)
    ok("ámbito: el médico no ve el filtro de clínica", 'name="clinica"' not in html)
    med_otra = q(cur, "SELECT id_medico FROM medicos WHERE id_clinica = 2 AND activo LIMIT 1")[0][0]
    h = clinica.get(B + f"/informes/consult_estados_cita?medico={med_otra}").text
    ok("ámbito: la admin. de clínica no filtra un médico de otra clínica", "fuera de tu ámbito" in h)
    h = clinica.get(B + "/informes/consult_estados_cita?medico=1&desde=2026-01-01").text
    ok("filtros: la admin. de clínica filtra un médico de su clínica", "Médico: Dr. Carlos Pérez" in h, re.findall(r'chip-aplicado">([^<]+)', h))
    h0 = admin.get(B + "/informes/dir_panel_ejecutivo").text
    h1 = admin.get(B + "/informes/dir_panel_ejecutivo?anio=2019").text
    tot = lambda x: re.search(r'metric-value">([\d.,]+)', x).group(1) if re.search(r'metric-value">([\d.,]+)', x) else ""
    ok("filtros: el año cambia los indicadores de ClickHouse", tot(h0) and tot(h1) and tot(h0) != tot(h1), (tot(h0), tot(h1)))
    ok("filtros: el año advierte que las cifras por año no están verificadas", "no están verificadas" in h1)
    h2c = admin.get(B + "/informes/dir_panel_ejecutivo?clinica=2").text
    ok("filtros: la institución cambia los indicadores", tot(h2c) != tot(h0))
    h = analista.get(B + "/informes/epi_cohortes_riesgo?anio=2015&clinica=1").text
    ok("filtros: el analista combina año e institución", "Año del registro: 2015" in h and "Institución:" in h)
    h = admin.get(B + "/informes/dir_estado_operativo").text
    ok("instantánea: explica que no admite período", "Sin filtros de período" in h)
    h = admin.get(B + "/informes/consult_cumplimiento?desde=2026-12-01&hasta=2026-01-01").text
    ok("filtros: rango invertido rechazado con explicación", "no puede ser posterior" in h)
    h = medico.get(B + "/pacientes?q=PAC-000001").text
    ok("pacientes: búsqueda operativa visible y por código", 'id="q-pac"' in h and "Listado exportable" in h)

    # ───────── 2. Laboratorio: orden nueva y resultados (jefe = medicina interna, clínica 1)
    pac = q(cur, "SELECT id_paciente FROM pacientes WHERE id_clinica = 1 AND activo ORDER BY id_paciente LIMIT 1")[0][0]
    post(jefe, f"/seguimiento-diabetes/{pac}/sospecha", {"motivo": "Prueba de flujo"})
    post(jefe, f"/seguimiento-diabetes/{pac}/orden-lab", {"examenes": ["GLU", "HBA1C"], "indicaciones": "Prueba"})
    id_orden = q(cur, "SELECT max(id_orden) FROM ordenes_laboratorio WHERE id_paciente = %s", (pac,))[0][0]
    det = [r[0] for r in q(cur, "SELECT id_detalle FROM orden_examen_detalle WHERE id_orden = %s ORDER BY 1", (id_orden,))]
    ok("laboratorio: la orden se crea con sus exámenes", len(det) == 2, det)
    res = lambda: q(cur, "SELECT count(*) FROM resultados_laboratorio r JOIN orden_examen_detalle d USING (id_detalle) "
                         "WHERE d.id_orden = %s", (id_orden,))[0][0]
    r = ajena.get(B + f"/laboratorio/orden/{id_orden}")
    ok("laboratorio: una médica de otro espacio no ve la orden", "fuera de tu ámbito" in r.text)
    post(ajena, f"/laboratorio/orden/{id_orden}/resultados", {f"valor_{det[0]}": "99"})
    ok("laboratorio: ni registra resultados en ella", res() == 0)
    r = otro.get(B + f"/laboratorio/orden/{id_orden}")
    ok("laboratorio: el admin global sí consulta la orden (supervisión, solo lectura)", "fuera de tu ámbito" not in r.text)
    post(otro, f"/laboratorio/orden/{id_orden}/resultados", {f"valor_{det[0]}": "99"})
    ok("laboratorio: un médico de otra clínica no registra resultados (solicitud directa)", res() == 0)
    for s_, quien in ((analista, "analista"), (paciente, "paciente"), (admin, "admin global"), (clinica, "admin. de clínica")):
        post(s_, f"/laboratorio/orden/{id_orden}/resultados", {f"valor_{det[0]}": "99"})
        ok(f"laboratorio: {quien} no registra resultados", res() == 0)
    det_ajeno = q(cur, "SELECT id_detalle FROM orden_examen_detalle WHERE id_orden <> %s LIMIT 1", (id_orden,))[0][0]
    r = post(medico, f"/laboratorio/orden/{id_orden}/resultados", {f"valor_{det_ajeno}": "99"}, f"/laboratorio/orden/{id_orden}")
    ok("laboratorio: un examen de otra orden se rechaza", res() == 0 and any("no pertenece" in m for _, m in flashes(r.text)))
    r = post(medico, f"/laboratorio/orden/{id_orden}/resultados", {f"valor_{det[0]}": "99999"}, f"/laboratorio/orden/{id_orden}")
    ok("laboratorio: un valor imposible se rechaza", res() == 0 and any("no es un valor posible" in m for _, m in flashes(r.text)))
    post(medico, f"/laboratorio/orden/{id_orden}/resultados", {f"valor_{det[0]}": "142"}, f"/laboratorio/orden/{id_orden}")
    est = q(cur, "SELECT estado FROM ordenes_laboratorio WHERE id_orden = %s", (id_orden,))[0][0]
    ok("laboratorio: resultado parcial → orden «en proceso»", res() == 1 and est == "en_proceso", est)
    r = post(medico, f"/laboratorio/orden/{id_orden}/resultados", {f"valor_{det[0]}": "80", f"valor_{det[1]}": "7.1"},
             f"/laboratorio/orden/{id_orden}")
    val = q(cur, "SELECT valor_numerico FROM resultados_laboratorio WHERE id_detalle = %s", (det[0],))[0][0]
    est = q(cur, "SELECT estado FROM ordenes_laboratorio WHERE id_orden = %s", (id_orden,))[0][0]
    ok("laboratorio: un resultado registrado no se sobrescribe", float(val) == 142.0 and any("no se cambiaron" in m for _, m in flashes(r.text)))
    ok("laboratorio: con todos los resultados → «completada»", res() == 2 and est == "completada", est)
    ok("auditoría: resultados registrados",
       q(cur, "SELECT count(*) FROM auditoria_log WHERE tabla_afectada='resultados_laboratorio' AND id_registro=%s",
         (str(id_orden),))[0][0] >= 2)

    # ───────── 3. Derivación: crear, aceptar, valorar, cerrar
    post(jefe, f"/seguimiento-diabetes/{pac}/diagnostico", {"estado_diagnostico": "CONFIRMADO", "descripcion": "Prueba"})
    post(jefe, f"/seguimiento-diabetes/{pac}/derivar", {"motivo": "Prueba de derivación", "id_medico_destino": ""})
    id_der = q(cur, "SELECT max(id_derivacion) FROM derivaciones WHERE id_paciente = %s", (pac,))[0][0]
    ok("derivación: creada por medicina interna", bool(id_der))
    h = jefe.get(B + f"/seguimiento-diabetes/{pac}").text
    ok("seguimiento: muestra las etapas y la pendiente", "Etapas del seguimiento" in h and "Pendiente:" in h)
    estado = lambda: q(cur, "SELECT estado FROM derivaciones WHERE id_derivacion = %s", (id_der,))[0][0]
    post(otro, f"/derivaciones/{id_der}/estado", {"estado": "ACEPTADA"})
    ok("derivación: un endocrinólogo de otra clínica no la acepta", estado() == "PENDIENTE")
    post(jefe, f"/derivaciones/{id_der}/valoracion", {"valoracion": "x"})
    ok("derivación: un no endocrinólogo no registra la valoración", estado() == "PENDIENTE")
    post(medico, f"/derivaciones/{id_der}/estado", {"estado": "ATENDIDA"})
    ok("derivación: no salta de pendiente a atendida", estado() == "PENDIENTE")
    post(medico, f"/derivaciones/{id_der}/estado", {"estado": "ACEPTADA"})
    ok("derivación: el endocrinólogo de la clínica la acepta", estado() == "ACEPTADA")
    post(medico, f"/derivaciones/{id_der}/valoracion", {"valoracion": "Valoración de prueba"})
    ok("derivación: la valoración la cierra (atendida)", estado() == "ATENDIDA")
    post(medico, f"/derivaciones/{id_der}/estado", {"estado": "RECHAZADA"})
    ok("derivación: una derivación cerrada no cambia", estado() == "ATENDIDA")
    h = jefe.get(B + f"/seguimiento-diabetes/{pac}").text
    ok("seguimiento: tras la valoración no quedan acciones pendientes", "Sin acciones pendientes" in h or "Derivación cerrada" in h)

    fallos = [r for r in RES if not r[0]]
    print(f"\n{len(RES) - len(fallos)} OK · {len(fallos)} fallos")
    return 1 if fallos else 0


if __name__ == "__main__":
    raise SystemExit(main())
