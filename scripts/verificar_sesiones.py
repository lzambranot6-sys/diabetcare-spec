"""Verificación: sesiones simultáneas, alta JSON de valores, consultorio y edad entera (Fase 3).

Uso: python scripts/verificar_sesiones.py --db BASE_DE_ENSAYO_5001 --revisores ARCHIVO_CLAVE_REVISORES

Requiere las dos apps de ensayo: :5000 (demo) y :5001 (copia --db). Escribe solo
en la copia de :5001 y en el ClickHouse de ensayo (valores «QA <n>»). Para
simular la expiración cambia `expira_en` de las sesiones que crea la propia
prueba (nunca otras). Credenciales desde .env / archivo; nunca se imprimen.
"""

from __future__ import annotations

import argparse
import random
import re
import sys
from pathlib import Path

import requests
from dotenv import dotenv_values

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))
sys.path.insert(0, str(RAIZ))
import _rutas  # noqa: E402,F401  (carpetas del proyecto)
from migrar import base_real, conectar, es_ensayo  # noqa: E402
from verificar_gestion import RES, flashes, ok, q  # noqa: E402
from verificar_pacientes import ch_ensayo  # noqa: E402

ENV = dotenv_values(RAIZ / ".env")
A, B = "http://127.0.0.1:5000", "http://127.0.0.1:5001"
CLAVES: dict[str, str] = {}


def clave(u):
    return CLAVES.get(u) or ENV[f"DEMO_{u.upper()}_PASSWORD"]


def login(s, base, u):
    html = s.get(base + "/login").text
    m = (re.search(r'name="csrf_token" value="([^"]+)"', html)
         or re.search(r'name="csrf-token" content="([^"]+)"', html))
    tok = m.group(1)
    return s.post(base + "/login", data={"username": u, "password": clave(u), "csrf_token": tok},
                  allow_redirects=False).status_code == 302


def quien(s, base):
    r = s.get(base + "/", allow_redirects=False)
    if r.status_code != 200:
        return None
    m = re.search(r'class="cuenta-texto">\s*<strong>([^<]+)', r.text)
    return m.group(1).strip() if m else "?"


def meta_csrf(s, base, ruta="/pacientes"):
    m = re.search(r'name="csrf-token" content="([^"]+)"', s.get(base + ruta).text)
    return m.group(1) if m else ""


def post_json(s, base, ruta, datos, token):
    r = s.post(base + ruta, json=datos, allow_redirects=False,
               headers={"Accept": "application/json", "X-Requested-With": "fetch", "X-CSRFToken": token})
    es_json = "application/json" in (r.headers.get("Content-Type") or "")
    return r.status_code, (r.json() if es_json else None), es_json


def ultima_sesion(cur, usuario):
    return q(cur, "SELECT s.id_sesion FROM sesiones_usuario s JOIN usuarios u USING (id_usuario) "
                  "WHERE u.username=%s AND s.activa ORDER BY s.inicio DESC LIMIT 1", (usuario,))[0][0]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--revisores", required=True)
    a = ap.parse_args()
    if a.db == base_real() or not es_ensayo(a.db):
        print("Me niego: solo bases de ensayo.")
        return 2
    CLAVES["dra_demo"] = Path(a.revisores).read_text().strip()
    db = conectar(a.db)
    db.autocommit = True
    cur = db.cursor()
    ch = ch_ensayo()
    chq = lambda s: ch.query(s).result_rows  # noqa: E731
    suf = str(random.randint(1000, 9999))

    # ───────── 1. Dos instancias en el mismo navegador (un único tarro de cookies)
    nav = requests.Session()
    login(nav, A, "medico")
    login(nav, B, "admin")
    nombres = sorted({c.name for c in nav.cookies})
    ok("cookies: cada instancia usa su propia cookie", nombres == ["dc_ensayo_5000", "dc_ensayo_5001"], nombres)
    ok("instancias: el médico sigue en :5000 tras entrar como admin en :5001",
       quien(nav, A) == "Dr. Carlos Pérez" and quien(nav, B) == "Administrador del Sistema",
       (quien(nav, A), quien(nav, B)))
    nav.get(B + "/logout")
    ok("instancias: salir en :5001 no cierra la sesión de :5000",
       quien(nav, B) is None and quien(nav, A) == "Dr. Carlos Pérez")

    # ───────── 2. Mismo usuario en dos navegadores
    n1, n2 = requests.Session(), requests.Session()
    login(n1, B, "medico")
    s1 = ultima_sesion(cur, "medico")
    login(n2, B, "medico")
    s2 = ultima_sesion(cur, "medico")
    ok("simultáneas: el médico mantiene dos navegadores abiertos", quien(n1, B) and quien(n2, B) and s1 != s2)
    n1.get(B + "/logout")
    estados = q(cur, "SELECT id_sesion, activa FROM sesiones_usuario WHERE id_sesion IN (%s, %s) ORDER BY 1", (s1, s2))
    ok("simultáneas: «Salir» en un navegador solo cierra esa sesión",
       quien(n1, B) is None and quien(n2, B) == "Dr. Carlos Pérez" and dict(estados) == {s1: False, s2: True}, estados)
    a1, a2 = requests.Session(), requests.Session()
    login(a1, B, "admin")
    login(a2, B, "admin")
    a1.get(B + "/logout")
    ok("simultáneas: lo mismo para el administrador", quien(a1, B) is None and quien(a2, B) == "Administrador del Sistema")

    # Mismo perfil y misma instancia: con sesión abierta, /login no cambia de
    # cuenta (hay que «Salir» primero). La sesión del médico no se pierde.
    p = requests.Session()
    login(p, B, "medico")
    login(p, B, "admin")
    ok("mismo perfil y misma app: un segundo inicio de sesión no sustituye al médico",
       quien(p, B) == "Dr. Carlos Pérez", quien(p, B))
    p.get(B + "/logout")
    login(p, B, "admin")
    ok("mismo perfil: tras «Salir», el administrador inicia sesión normalmente",
       quien(p, B) == "Administrador del Sistema")

    # ───────── 3. Expiración (sesiones creadas por esta prueba)
    for usuario in ("admin", "medico"):
        e = requests.Session()
        login(e, B, usuario)
        sid = ultima_sesion(cur, usuario)
        token = meta_csrf(e, B, "/citas")
        cur.execute("UPDATE sesiones_usuario SET expira_en = NOW() - INTERVAL '1 minute' WHERE id_sesion = %s", (sid,))
        r = e.get(B + "/citas", allow_redirects=False)
        ok(f"expiración ({usuario}): la página redirige al inicio de sesión",
           r.status_code == 302 and "/login" in r.headers.get("Location", ""))
        e2 = requests.Session()
        login(e2, B, usuario)
        sid2 = ultima_sesion(cur, usuario)
        cur.execute("UPDATE sesiones_usuario SET expira_en = NOW() - INTERVAL '1 minute' WHERE id_sesion = %s", (sid2,))
        st, js, es_json = post_json(e2, B, "/dimensiones/raza/crear", {"valor": f"Exp QA {suf}"}, token)
        ok(f"expiración ({usuario}): una petición del formulario recibe JSON 401 o 400, nunca HTML 200",
           es_json and st in (400, 401), (st, js))
    clasif = q(cur, "SELECT count(*) FROM sesiones_usuario WHERE expira_en < NOW() AND activa "
                    "AND inicio > NOW() - INTERVAL '10 minutes'")[0][0]
    ok("expiración: las sesiones vencidas no se borran (quedan como «vencidas»)", clasif >= 4)

    # ───────── 4. Alta de valores desde el formulario (JSON)
    m = requests.Session()
    login(m, B, "medico")
    tok = meta_csrf(m, B)
    st, js, es_json = post_json(m, B, "/dimensiones/raza/crear", {"valor": f"Mestizo QA {suf}"}, tok)
    ok("JSON: el médico crea «Mestizo QA» y recibe el id", st == 200 and js["ok"] and js["creado"], (st, js))
    st, js2, _ = post_json(m, B, "/dimensiones/raza/crear", {"valor": f"mestizo qa {suf}"}, tok)
    ok("JSON: duplicado devuelve el existente", st == 200 and not js2["creado"] and js2["id"] == js["id"])
    st, js3, _ = post_json(m, B, "/dimensiones/ubicacion/crear", {"valor": f"Guayaquil QA {suf}"}, tok)
    ok("JSON: el médico crea «Guayaquil QA»", st == 200 and js3["creado"])
    # Forzar el cierre de la sesión del médico (como haría un administrador)
    sid = ultima_sesion(cur, "medico")
    cur.execute("UPDATE sesiones_usuario SET activa = FALSE, fin = NOW() WHERE id_sesion = %s", (sid,))
    st, js4, es_json = post_json(m, B, "/dimensiones/ubicacion/crear", {"valor": f"Otra QA {suf}"}, tok)
    ok("JSON: sesión cerrada → 401 con explicación (antes: HTML 200 «respuesta inesperada»)",
       st == 401 and es_json and js4["codigo"] == "sesion", (st, js4))
    # Token CSRF caducado tras volver a iniciar sesión → 400 JSON; el token nuevo funciona
    login(m, B, "medico")
    st, js5, es_json = post_json(m, B, "/dimensiones/ubicacion/crear", {"valor": f"Otra QA {suf}"}, tok)
    ok("JSON: token de seguridad caducado → 400 JSON «csrf»", st == 400 and es_json and js5["codigo"] == "csrf", (st, js5))
    nuevo = m.get(B + "/cuenta/token-csrf", headers={"Accept": "application/json"}).json()["csrf"]
    st, js6, _ = post_json(m, B, "/dimensiones/ubicacion/crear", {"valor": f"Otra QA {suf}"}, nuevo)
    ok("JSON: con el token renovado se completa sin recargar", st == 200 and js6["ok"], (st, js6))
    an = requests.Session()
    login(an, B, "analista")
    st, js7, es_json = post_json(an, B, "/dimensiones/raza/crear", {"valor": f"Prohibido QA {suf}"}, meta_csrf(an, B, "/indicadores"))
    ok("JSON: sin permiso → 403 JSON", st == 403 and es_json and js7["codigo"] == "permiso", (st, js7))
    anon = requests.Session()
    st, js8, es_json = post_json(anon, B, "/dimensiones/raza/crear", {"valor": "x"}, "")
    ok("JSON: sin sesión → 400/401 JSON, nunca HTML", es_json and st in (400, 401), (st, js8))
    ok("JSON: ninguna creación no autorizada llegó a ClickHouse",
       chq(f"SELECT count() FROM diabetcare.dim_raza WHERE raza = 'Prohibido QA {suf}'")[0][0] == 0)

    # ───────── 5. Consultorio del médico
    dra = requests.Session()
    login(dra, B, "dra_demo")
    espacio = q(cur, "SELECT id_clinica FROM usuarios WHERE username='dra_demo'")[0][0]
    html = dra.get(B + "/pacientes").text
    form = re.search(r'id="form-paciente".*?</form>', html, re.S)
    form = form.group(0) if form else ""
    ok("consultorio: el formulario muestra «Consultorio del médico»", "Consultorio del médico" in form)
    ok("consultorio: no ofrece elegir clínica ni médico", 'name="id_clinica"' not in form and 'name="id_medico"' not in form)
    mh = requests.Session()
    login(mh, B, "medico")
    form2 = re.search(r'id="form-paciente".*?</form>', mh.get(B + "/pacientes").text, re.S).group(0)
    ok("afiliado: el formulario muestra su institución y «afiliación aprobada»",
       "Clínica Central DiabetCare" in form2 and "afiliación aprobada" in form2 and "Consultorio del médico" not in form2)

    def alta(s, nombre, edad, extra=None):
        tok = re.search(r'name="csrf_token" value="([^"]+)"', s.get(B + "/pacientes").text).group(1)
        d = {"csrf_token": tok, "nombres": nombre, "apellidos": f"QA {suf}", "id_genero": 1, "age": edad,
             "id_raza": 4, "id_ubicacion": 1, "id_fumado": 5, "year": 2026, "bmi": 24, "hba1c_level": 5.4,
             "blood_glucose_level": 92, "hypertension": 0, "heart_disease": 0, "diabetes": 0, "confirmo_mediciones": "1"}
        d.update(extra or {})
        r = s.post(B + "/pacientes/crear", data=d)
        fila = chq(f"SELECT id_paciente, age, id_rango_edad, id_clinica, id_medico FROM diabetcare.diabetes_clinical "
                   f"WHERE nombre = '{nombre} QA {suf}'")
        return r, fila
    r, fila = alta(dra, "Consultorio", "40", {"id_clinica": 1, "id_medico": 1})
    ok("consultorio: un id_clinica/id_medico manipulado se ignora (queda en su consultorio)",
       fila and fila[0][3] == espacio and fila[0][4] == 16, fila)
    ch_id = fila[0][0] if fila else 0
    adm = requests.Session()
    login(adm, B, "admin")
    tok = re.search(r'name="csrf_token" value="([^"]+)"', adm.get(B + "/pacientes").text).group(1)
    adm.post(B + f"/pacientes/{ch_id}/editar", data={"csrf_token": tok, "nombres": "Consultorio",
                                                    "apellidos": f"QA {suf}", "id_clinica": 1})
    ok("consultorio: el admin no puede reasignar un paciente del consultorio (solicitud directa)",
       q(cur, "SELECT id_clinica FROM pacientes WHERE id_registro_tamizaje=%s", (ch_id,))[0][0] == espacio)

    # ───────── 6. Edad en años enteros
    for edad, rango in (("0", 1), ("17", 1), ("18", 2), ("35", 2), ("36", 3), ("59", 3), ("60", 4)):
        r, fila = alta(mh, f"Entero{edad}", edad)
        ok(f"edad entera {edad} → rango {rango}", fila and float(fila[0][1]) == float(edad) and fila[0][2] == rango,
           (fila, flashes(r.text)))
    for mala in ("17.5", "17,0", "1e1", "-1", "131"):
        r, fila = alta(mh, f"Mala{mala.replace('.', 'p').replace(',', 'c').replace('-', 'm')}", mala)
        ok(f"edad «{mala}» rechazada (solicitud directa)", not fila, flashes(r.text))
    tok = re.search(r'name="csrf_token" value="([^"]+)"', mh.get(B + "/fact").text)
    r = mh.post(B + "/fact/crear", data={"csrf_token": tok.group(1) if tok else "", "id_genero": 1, "id_ubicacion": 1,
                                        "id_fumado": 5, "age": "44.5", "bmi": 24, "hba1c_level": 5, "blood_glucose_level": 90,
                                        "hypertension": 0, "heart_disease": 0, "diabetes": 0, "year": 2024})
    ok("registros analíticos: edad decimal rechazada", any("entero" in m for _, m in flashes(r.text)), flashes(r.text))
    # Histórico con decimales: editar sin tocar la edad la conserva
    hist = chq("SELECT dc.id_paciente, dc.age, dc.nombre FROM diabetcare.diabetes_clinical dc "
               "WHERE dc.nombre LIKE 'Decimal3501 QA %' AND dc.id_clinica = 1 LIMIT 1")
    if hist:
        hid, edad0, nombre = hist[0]
        nom, ape = nombre.split(" ", 1)
        tok = re.search(r'name="csrf_token" value="([^"]+)"', mh.get(B + "/pacientes").text).group(1)
        mh.post(B + f"/pacientes/{hid}/editar", data={"csrf_token": tok, "nombres": nom, "apellidos": ape, "age": ""})
        ok("histórico: editar sin escribir edad conserva 35,01 sin redondear",
           float(chq(f"SELECT age FROM diabetcare.diabetes_clinical WHERE id_paciente={hid}")[0][0]) == float(edad0))
        r = mh.post(B + f"/pacientes/{hid}/editar", data={"csrf_token": tok, "nombres": nom, "apellidos": ape, "age": "36.5"})
        ok("edición: una edad decimal nueva se rechaza",
           float(chq(f"SELECT age FROM diabetcare.diabetes_clinical WHERE id_paciente={hid}")[0][0]) == float(edad0)
           and any("entero" in m for _, m in flashes(r.text)), flashes(r.text))
        html = mh.get(B + "/pacientes").text
        ok("histórico: la tabla marca la edad con decimales sin redondearla", 'class="edad-historica"' in html and "35,01" in html)
    else:
        print("--  OMITIDO histórico: no hay un registro con decimales enlazado en esta copia")

    fallos = [r for r in RES if not r[0]]
    print(f"\n{len(RES) - len(fallos)} OK · {len(fallos)} fallos · sufijo QA {suf}")
    return 1 if fallos else 0


if __name__ == "__main__":
    raise SystemExit(main())
