"""Verificación del formulario de pacientes, alta de dimensiones, afiliaciones y pago (Fase 3).

Uso: python scripts/verificar_pacientes.py --base http://127.0.0.1:5001 --db BASE_DE_ENSAYO

Solo ensayo (se niega con la base real). ESCRIBE en la base de ensayo y en el
ClickHouse de ensayo: pacientes de prueba y valores nuevos de dimensión con el
sufijo «QA <n>», visibles para cualquier app que use ese ClickHouse de ensayo.
"""

from __future__ import annotations

import argparse
import random
import re
import sys
import threading
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))
sys.path.insert(0, str(RAIZ))
import _rutas  # noqa: E402,F401  (carpetas del proyecto)
from migrar import base_real, conectar, es_ensayo  # noqa: E402
from verificar_gestion import RES, Cliente, flashes, ok, q  # noqa: E402


def ch_ensayo():
    import clickhouse_connect

    import clickhouse_ensayo as che
    return clickhouse_connect.get_client(host="127.0.0.1", port=che.PUERTO, username="default",
                                         password=che.CLAVE_ENSAYO.read_text().strip())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:5001")
    ap.add_argument("--db", required=True)
    a = ap.parse_args()
    if a.db == base_real() or not es_ensayo(a.db):
        print("Me niego: solo bases de ensayo.")
        return 2
    db = conectar(a.db)
    db.autocommit = True
    cur = db.cursor()
    ch = ch_ensayo()
    chq = lambda s: ch.query(s).result_rows  # noqa: E731
    B = a.base
    suf = str(random.randint(1000, 9999))
    medico, admin, clinica, analista, paciente = (Cliente(B, u) for u in
                                                  ("medico", "admin", "clinica", "analista", "paciente"))

    # ───────── 1. Formulario
    html = medico.get("/pacientes").text
    ok("formulario: «Registrar paciente» y no «Dar de alta»", "Registrar paciente" in html and "Dar de alta" not in html)
    ok("formulario: «Hombre»/«Mujer» con el valor original guardado",
       re.search(r'<option value="1" title="Valor guardado: Male">Hombre</option>', html) is not None
       and 'title="Valor guardado: Female">Mujer<' in html)
    ok("formulario: tabaquismo en español sin ocultar valores",
       "Ha fumado alguna vez" in html and "Sin información" in html and
       len(re.findall(r'id="p-fumado".*?</select>', html, re.S)[0].split("<option")) - 2 == 6)
    form = re.search(r'id="form-paciente".*?</form>', html, re.S).group(0)
    ok("formulario: sin mediciones precargadas (edad, IMC, HbA1c, glucosa)",
       not re.search(r'name="(age|bmi|hba1c_level|blood_glucose_level)"[^>]*value=', form))
    ok("formulario: hipertensión/cardiopatía/diabetes sin respuesta preseleccionada",
       all(re.search(rf'name="{c}" required><option value="">', form) for c in ("hypertension", "heart_disease", "diabetes")))
    ok("formulario: pide confirmar que las mediciones son reales", 'name="confirmo_mediciones"' in form)
    ok("formulario: botones para agregar raza y ubicación", 'data-agregar-dim="raza"' in form and 'data-agregar-dim="ubicacion"' in form)

    def anios():
        return {r[1]: r[0] for r in chq("SELECT id_anio, anio FROM diabetcare.dim_anio")}

    def alta(nombre, edad, rango=None, year=2024, extra=None, quitar=()):
        datos = {"nombres": nombre, "apellidos": f"QA {suf}", "id_genero": 2, "age": edad, "id_raza": 4,
                 "id_ubicacion": 1, "id_fumado": 5, "year": year, "bmi": 24.1, "hba1c_level": 5.4,
                 "blood_glucose_level": 92, "hypertension": 0, "heart_disease": 0, "diabetes": 0,
                 "confirmo_mediciones": "1", "id_clinica": 1, "id_medico": 1}
        if rango is not None:
            datos["id_rango_edad"] = rango
        datos.update(extra or {})
        for k in quitar:
            datos.pop(k, None)
        r = medico.post("/pacientes/crear", datos, ruta_csrf="/pacientes")
        fila = chq(f"SELECT id_paciente, age, id_rango_edad, id_anio, year FROM diabetcare.diabetes_clinical "
                   f"WHERE nombre = '{nombre} QA {suf}'")
        return r, fila

    # ───────── 2. Rango de edad (incluye decimales y límites)
    # Edad en años enteros (las edades decimales nuevas se rechazan; ver verificar_sesiones.py).
    for edad, esperado, nombre in ((17, 1, "Limite17"), (18, 2, "Limite18"), (35, 2, "Limite35"),
                                   (36, 3, "Limite36"), (60, 4, "Limite60"), (0, 1, "Bebe0")):
        r, fila = alta(nombre, edad, rango=esperado)
        ok(f"alta: edad {edad} → rango {esperado}", fila and float(fila[0][1]) == edad and fila[0][2] == esperado,
           (fila, flashes(r.text)))
    r, fila = alta("SinRango", 60)
    ok("alta: sin rango en la solicitud, el servidor lo calcula (60 → 4)", fila and fila[0][2] == 4, fila)
    r, fila = alta("Incompatible", 18, rango=1)
    ok("alta: edad 18 con rango «Niño/Adolescente» se rechaza (solicitud directa)",
       not fila and any("corresponde al rango" in m for _, m in flashes(r.text)), flashes(r.text))
    r, fila = alta("Incompat2", 70, rango=3)
    ok("alta: edad 70 con rango «Adulto» se rechaza", not fila)
    r, fila = alta("SinIMC", 40, quitar=("bmi",))
    ok("alta: sin IMC no se inventa un valor (se rechaza)", not fila and any("IMC" in m for _, m in flashes(r.text)))
    r, fila = alta("SinConfirmar", 40, quitar=("confirmo_mediciones",))
    ok("alta: sin confirmar las mediciones no se guarda", not fila and any("Confirma" in m for _, m in flashes(r.text)))
    r, fila = alta("SinSexo", 40, quitar=("id_genero",))
    ok("alta: sin sexo no se asume «Male»", not fila)
    r, fila = alta("Edad200", 200)
    ok("alta: edad imposible rechazada", not fila)

    # ───────── 3. Año del registro
    año = 2026  # no estaba en dim_anio de ensayo (2015–2025, sin 2017 ni 2023)
    r, fila = alta("AnioNuevo", 44, year=año)
    mapa = anios()
    ok(f"año: {año} queda en la dimensión y el registro lo usa (id_anio ↔ year coinciden)",
       fila and año in mapa and fila[0][3] == mapa[año] and fila[0][4] == año, (fila, flashes(r.text)))
    r, fila2 = alta("AnioNuevo2", 45, year=año)
    ok("año: un segundo registro del mismo año no duplica la dimensión",
       chq(f"SELECT count() FROM diabetcare.dim_anio WHERE anio = {año}")[0][0] == 1 and fila2 and fila2[0][3] == mapa[año])
    r, _ = alta("AnioFuturo", 40, year=2999)
    ok("año: un año imposible se rechaza", any("Año" in m or "año" in m for _, m in flashes(r.text)))
    ok("año: coherencia de todos los registros nuevos de esta prueba",
       chq(f"SELECT count() FROM diabetcare.diabetes_clinical dc JOIN diabetcare.dim_anio a ON dc.id_anio = a.id_anio "
           f"WHERE dc.nombre LIKE '% QA {suf}' AND a.anio != dc.year")[0][0] == 0)

    # ───────── 4. Agregar raza / ubicación sin salir del formulario (JSON)
    def crear_dim(cli, tipo, valor):
        tok = cli.csrf("/pacientes")
        r = cli.s.post(B + f"/dimensiones/{tipo}/crear", json={"valor": valor},
                       headers={"Accept": "application/json", "X-CSRFToken": tok}, allow_redirects=False)
        try:
            return r.status_code, r.json()
        except ValueError:
            return r.status_code, None
    raza = f"Origen QA {suf}"
    st, js = crear_dim(medico, "raza", raza)
    ok("dimensiones: el médico agrega un origen étnico desde el formulario", st == 200 and js["ok"] and js["creado"], js)
    id_raza = js and js.get("id")
    st, js2 = crear_dim(medico, "raza", f"  origen   qa {suf} ")
    ok("dimensiones: el mismo valor con otras mayúsculas/espacios no se duplica",
       st == 200 and js2["ok"] and not js2["creado"] and js2["id"] == id_raza, js2)
    ok("dimensiones: un solo registro en ClickHouse",
       chq(f"SELECT count() FROM diabetcare.dim_raza WHERE lowerUTF8(raza) = lowerUTF8('{raza}')")[0][0] == 1)
    st, js3 = crear_dim(medico, "ubicacion", "x")
    ok("dimensiones: valor inválido se rechaza con explicación", st == 400 and js3 and not js3["ok"], (st, js3))
    for cli in (analista, clinica, paciente):
        st, js4 = crear_dim(cli, "ubicacion", f"Hack QA {suf}")
        ok(f"dimensiones: {cli.u} no puede agregar valores", st in (302, 403) and
           chq(f"SELECT count() FROM diabetcare.dim_ubicacion WHERE ubicacion = 'Hack QA {suf}'")[0][0] == 0, st)
    ubic = f"Lugar QA {suf}"
    hilos, res = [], []
    for _ in range(4):
        hilos.append(threading.Thread(target=lambda: res.append(crear_dim(Cliente(B, "medico"), "ubicacion", ubic))))
    [h.start() for h in hilos]
    [h.join() for h in hilos]
    creados = sum(1 for _, j in res if j and j.get("creado"))
    ok("concurrencia: 4 altas simultáneas del mismo lugar crean 1 valor",
       creados == 1 and chq(f"SELECT count() FROM diabetcare.dim_ubicacion WHERE ubicacion = '{ubic}'")[0][0] == 1,
       (creados, [j for _, j in res]))
    id_ubic = chq(f"SELECT id_ubicacion FROM diabetcare.dim_ubicacion WHERE ubicacion = '{ubic}'")[0][0]
    r, fila = alta("ConDimNueva", 30, extra={"id_raza": id_raza, "id_ubicacion": id_ubic})
    ok("dimensiones: un paciente se registra con los valores recién creados",
       fila and chq(f"SELECT id_raza, id_ubicacion FROM diabetcare.diabetes_clinical WHERE id_paciente = {fila[0][0]}")[0]
       == (id_raza, id_ubic))
    ok("auditoría: alta de valores de dimensión registrada",
       q(cur, "SELECT count(*) FROM auditoria_log WHERE tabla_afectada IN ('dim_raza','dim_ubicacion') "
              "AND datos_nuevos::text LIKE %s", (f"%QA {suf}%",))[0][0] == 2)
    html = medico.get("/pacientes").text
    ok("formulario: el valor nuevo aparece en la lista", f"Origen QA {suf}" in html)

    # ───────── 5. Editar la edad
    ch_id = chq(f"SELECT id_paciente FROM diabetcare.diabetes_clinical WHERE nombre = 'Limite17 QA {suf}'")[0][0]
    datos = {"nombres": "Limite17", "apellidos": f"QA {suf}", "email": "", "age": "36"}
    medico.post(f"/pacientes/{ch_id}/editar", datos, ruta_csrf="/pacientes")
    fila = chq(f"SELECT age, id_rango_edad FROM diabetcare.diabetes_clinical WHERE id_paciente = {ch_id}")[0]
    ok("edición: edad 17 → 36 recalcula el rango a «Adulto» (3)", (float(fila[0]), fila[1]) == (36.0, 3), fila)
    ok("edición: la corrección queda en auditoría con el valor anterior",
       q(cur, "SELECT count(*) FROM auditoria_log WHERE tabla_afectada='diabetes_clinical' AND id_registro=%s "
              "AND datos_anteriores::text LIKE %s", (str(ch_id), '%17%'))[0][0] == 1)
    medico.post(f"/pacientes/{ch_id}/editar", {**datos, "age": "35"}, ruta_csrf="/pacientes")
    fila = chq(f"SELECT age, id_rango_edad FROM diabetcare.diabetes_clinical WHERE id_paciente = {ch_id}")[0]
    ok("edición: 35 (límite) → rango 2", (float(fila[0]), fila[1]) == (35.0, 2), fila)
    r = medico.post(f"/pacientes/{ch_id}/editar", {**datos, "age": "300"}, ruta_csrf="/pacientes")
    fila = chq(f"SELECT age FROM diabetcare.diabetes_clinical WHERE id_paciente = {ch_id}")[0]
    ok("edición: edad imposible no se guarda", float(fila[0]) == 35.0 and any("edad no se cambió" in m for _, m in flashes(r.text)))
    admin.post(f"/pacientes/{ch_id}/editar", {**datos, "age": "80"}, ruta_csrf="/pacientes")
    fila = chq(f"SELECT age FROM diabetcare.diabetes_clinical WHERE id_paciente = {ch_id}")[0]
    ok("edición: el admin global no corrige datos clínicos (edad)", float(fila[0]) == 35.0)

    # ───────── 6. Afiliaciones y pago
    html = medico.get("/afiliaciones").text
    ok("afiliaciones: explica afiliarse, aprobación, consultorio separado y cambio de espacio",
       all(t in html for t in ("Qué es afiliarse", "Primero se aprueba", "Tu consultorio sigue aparte", "Cómo cambiar de espacio")))
    html = admin.get("/suscripciones").text
    ok("pago: opciones sin fondo negro fijo y con estado elegido visible",
       "#141414" not in html and "pago-opcion:has(input:checked)" in html and "✓ Elegida" in html)

    fallos = [r for r in RES if not r[0]]
    print(f"\n{len(RES) - len(fallos)} OK · {len(fallos)} fallos · sufijo de prueba QA {suf}")
    return 1 if fallos else 0


if __name__ == "__main__":
    raise SystemExit(main())
