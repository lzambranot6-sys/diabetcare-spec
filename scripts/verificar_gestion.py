"""Verificación de extremo a extremo de la ronda de coherencia (Fase 3).

Uso: python scripts/verificar_gestion.py --base http://127.0.0.1:5001 --db BASE_DE_ENSAYO

Requiere la app de ENSAYO corriendo contra --db (nunca la base real: se niega).
ESCRIBE en esa base de ensayo (crea departamentos, horarios, facturas de prueba,
cambia estados de citas de prueba). Credenciales demo desde .env, nunca se imprimen.

Cubre: sesiones (cierre normal y forzado, sesión actual), personal e
infraestructura (alta, edición, duplicados, relaciones, conflictos de horario,
concurrencia, ámbito del admin de clínica), instituciones y médicos
(consultorio independiente no reasignable), facturas (plantilla, carga XML con
revisión, reintentos, archivos inválidos, estados), citas (transiciones y
permisos) y solicitudes directas sin permiso.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import threading
from pathlib import Path

import requests
from dotenv import dotenv_values

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))
sys.path.insert(0, str(RAIZ))
import _rutas  # noqa: E402,F401  (carpetas del proyecto)
from migrar import base_real, conectar, es_ensayo  # noqa: E402

ENV = dotenv_values(RAIZ / ".env")
RES = []


def ok(nombre, cond, detalle=""):
    RES.append((bool(cond), nombre, detalle))
    print(("OK   " if cond else "FALLA") + f" {nombre}" + (f"  [{detalle}]" if detalle and not cond else ""))


class Cliente:
    def __init__(self, base, usuario):
        self.base, self.u, self.s = base, usuario, requests.Session()
        html = self.s.get(base + "/login").text
        tok = re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)
        r = self.s.post(base + "/login", data={"username": usuario, "csrf_token": tok,
                                                "password": ENV[f"DEMO_{usuario.upper()}_PASSWORD"]},
                        allow_redirects=False)
        assert r.status_code == 302, f"login {usuario}"

    def csrf(self, ruta="/"):
        # Un token válido de la sesión, para que el rechazo sea por PERMISO y no por CSRF.
        for r in (ruta, "/login", "/"):
            m = re.search(r'name="csrf_token" value="([^"]+)"', self.s.get(self.base + r).text)
            if m:
                return m.group(1)
        m = re.search(r'name="csrf-token" content="([^"]+)"', self.s.get(self.base + "/").text)
        assert m, "sin token CSRF"
        return m.group(1)

    def get(self, ruta, **kw):
        return self.s.get(self.base + ruta, **kw)

    def post(self, ruta, datos=None, files=None, seguir=True, ruta_csrf="/"):
        datos = dict(datos or {})
        datos["csrf_token"] = self.csrf(ruta_csrf)
        r = self.s.post(self.base + ruta, data=datos, files=files, allow_redirects=False)
        if seguir and r.status_code in (301, 302, 303):
            destino = r.headers["Location"]
            r2 = self.s.get(destino if destino.startswith("http") else self.base + destino)
            r2.primer_status = r.status_code
            r2.destino = destino
            return r2
        return r


def flashes(html):
    return re.findall(r'class="flash flash-(\w+)"[^>]*>.*?<span>([^<]*)', html, re.S)


def tiene(html, texto):
    return texto in html


def q(cur, sql, p=()):
    cur.execute(sql, p)
    return cur.fetchall()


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
    B = a.base

    admin, clinica, medico, analista, paciente = (Cliente(B, u) for u in
                                                  ("admin", "clinica", "medico", "analista", "paciente"))

    # ───────────── 1. Sesiones
    r = admin.get("/auditoria?tab=sesiones")
    ok("sesiones: se marca la sesión actual", "Tu sesión actual" in r.text)
    ok("sesiones: contador de vencidas visible", "Vencidas sin cerrar" in r.text)
    victima = Cliente(B, "analista")
    cur.execute("SELECT id_sesion FROM sesiones_usuario s JOIN usuarios u USING (id_usuario) "
                "WHERE u.username='analista' AND s.activa ORDER BY s.inicio DESC LIMIT 1")
    id_ses = cur.fetchone()[0]
    r = admin.post(f"/auditoria/sesiones/{id_ses}/forzar", ruta_csrf="/auditoria?tab=sesiones")
    ok("cierre forzado: confirmado", any("cerrada" in m for _, m in flashes(r.text)), flashes(r.text))
    ok("cierre forzado: queda en auditoría",
       q(cur, "SELECT count(*) FROM auditoria_log WHERE accion='FORZAR_LOGOUT' AND id_registro=%s",
         (str(id_ses),))[0][0] == 1)
    r = victima.get("/indicadores", allow_redirects=False)
    ok("cierre forzado: la sesión cerrada ya no da acceso", r.status_code == 302 and "login" in r.headers.get("Location", ""))
    r = admin.post(f"/auditoria/sesiones/{id_ses}/forzar", ruta_csrf="/auditoria?tab=sesiones")
    ok("cierre forzado repetido: no cambia nada", any("ya no estaba vigente" in m for _, m in flashes(r.text)))
    r = admin.get("/auditoria?tab=sesiones&estado_sesion=cerrada")
    ok("sesiones: la forzada aparece como «Cerrada por un administrador»", "Cerrada por un administrador" in r.text)
    cur.execute("SELECT s.id_sesion FROM sesiones_usuario s JOIN usuarios u USING (id_usuario) "
                "WHERE u.username='admin' AND s.activa ORDER BY s.inicio DESC LIMIT 1")
    propia = cur.fetchone()[0]
    r = admin.post(f"/auditoria/sesiones/{propia}/forzar", ruta_csrf="/auditoria?tab=sesiones")
    ok("cierre forzado de la propia sesión: se impide", any("tu sesión actual" in m for _, m in flashes(r.text)))
    r = clinica.post(f"/auditoria/sesiones/{propia}/forzar")
    ok("cierre forzado por no admin: denegado",
       q(cur, "SELECT activa FROM sesiones_usuario WHERE id_sesion=%s", (propia,))[0][0] is True)
    temp = Cliente(B, "analista")
    cur.execute("SELECT id_sesion FROM sesiones_usuario s JOIN usuarios u USING (id_usuario) "
                "WHERE u.username='analista' AND s.activa ORDER BY s.inicio DESC LIMIT 1")
    id_temp = cur.fetchone()[0]
    temp.get("/logout")
    fila = q(cur, "SELECT activa, fin IS NOT NULL FROM sesiones_usuario WHERE id_sesion=%s", (id_temp,))[0]
    ok("cierre normal (Salir): la sesión queda cerrada con fecha", fila == (False, True), fila)
    analista = Cliente(B, "analista")

    # ───────────── 2. Personal
    import random
    sufijo = str(random.randint(1000, 9999))
    cod = f"PRB-{sufijo}"
    antes = q(cur, "SELECT count(*) FROM departamentos")[0][0]
    r = admin.post("/personal/departamento/crear", {"codigo": cod.lower(), "nombre": f"Prueba Nutrición {sufijo}", "id_clinica": 1},
                   ruta_csrf="/personal")
    ok("departamento: alta", q(cur, "SELECT count(*) FROM departamentos WHERE codigo=%s", (cod,))[0][0] == 1,
       flashes(r.text))
    r = admin.post("/personal/departamento/crear", {"codigo": cod, "nombre": "Otro", "id_clinica": 2}, ruta_csrf="/personal")
    ok("departamento: código duplicado rechazado", any("código" in m for _, m in flashes(r.text)), flashes(r.text))
    r = admin.post("/personal/departamento/crear", {"codigo": cod + "B", "nombre": f"  prueba   NUTRICIÓN {sufijo} ", "id_clinica": 1},
                   ruta_csrf="/personal")
    ok("departamento: nombre repetido (mayúsculas/espacios) rechazado",
       any("ya tiene un departamento" in m for _, m in flashes(r.text)), flashes(r.text))
    ok("departamento: el formulario rechazado se reabre con lo escrito", 'id="form-previo"' in r.text)
    r = admin.post("/personal/departamento/crear", {"codigo": cod + "C", "nombre": "X", "id_clinica": 6}, ruta_csrf="/personal")
    ok("departamento: no se asigna a un consultorio / por clasificar", any("institución activa" in m for _, m in flashes(r.text)))
    # concurrencia: dos altas simultáneas idénticas
    cod2 = cod + "Z"
    resultados = []

    def alta():
        c = Cliente(B, "admin")
        resultados.append(c.post("/personal/departamento/crear",
                                 {"codigo": cod2, "nombre": f"Concurrente {sufijo}", "id_clinica": 3}, ruta_csrf="/personal"))
    hilos = [threading.Thread(target=alta) for _ in range(3)]
    [h.start() for h in hilos]
    [h.join() for h in hilos]
    ok("concurrencia: 3 altas simultáneas idénticas crean 1 registro",
       q(cur, "SELECT count(*) FROM departamentos WHERE codigo=%s", (cod2,))[0][0] == 1)
    # edición con versión
    id_dep, = q(cur, "SELECT id_departamento FROM departamentos WHERE codigo=%s", (cod,))[0]
    import gestion_reglas
    fila_dep = q(cur, "SELECT codigo, nombre, id_clinica FROM departamentos WHERE id_departamento=%s", (id_dep,))[0]
    reg = {"version": gestion_reglas.huella(dict(zip(("codigo", "nombre", "id_clinica"), fila_dep)))}
    ok("departamento: la página publica esa misma versión para editar", reg["version"] in admin.get("/personal").text)
    r = admin.post(f"/personal/departamento/{id_dep}/editar",
                   {"codigo": cod, "nombre": f"Prueba Nutrición Clínica {sufijo}", "id_clinica": 1, "version": reg["version"]},
                   ruta_csrf="/personal")
    ok("departamento: edición", q(cur, "SELECT nombre FROM departamentos WHERE id_departamento=%s", (id_dep,))[0][0]
       == f"Prueba Nutrición Clínica {sufijo}", flashes(r.text))
    r = admin.post(f"/personal/departamento/{id_dep}/editar",
                   {"codigo": cod, "nombre": "Pisado", "id_clinica": 1, "version": reg["version"]}, ruta_csrf="/personal")
    ok("concurrencia: edición con datos desactualizados no pisa el cambio",
       q(cur, "SELECT nombre FROM departamentos WHERE id_departamento=%s", (id_dep,))[0][0] == f"Prueba Nutrición Clínica {sufijo}"
       and any("Otra persona" in m for _, m in flashes(r.text)))
    ok("auditoría: edición con datos anteriores y nuevos",
       q(cur, "SELECT count(*) FROM auditoria_log WHERE tabla_afectada='departamentos' AND accion='EDITAR' "
              "AND id_registro=%s AND datos_anteriores IS NOT NULL AND datos_nuevos IS NOT NULL", (str(id_dep),))[0][0] >= 1)
    r = admin.post("/personal/enfermera/crear", {"nombres": "Ana", "apellidos": f"Prueba {sufijo}", "id_clinica": 1,
                                                 "id_departamento": 9, "activo": "1"}, ruta_csrf="/personal")
    ok("enfermería: departamento de otra institución rechazado", any("otra institución" in m for _, m in flashes(r.text)))
    r = admin.post("/personal/enfermera/crear", {"nombres": "Ana", "apellidos": f"Prueba {sufijo}", "id_clinica": 1,
                                                 "id_departamento": 4, "licencia": "LIC-ENF-1-1", "activo": "1"},
                   ruta_csrf="/personal")
    ok("enfermería: licencia repetida rechazada", any("licencia" in m for _, m in flashes(r.text)))
    r = admin.post("/personal/empleado/crear", {"nombres": "Luis", "apellidos": f"Prueba {sufijo}", "id_cargo": 1,
                                                "id_clinica": 1, "fecha_ingreso": "2999-01-01", "activo": "1"},
                   ruta_csrf="/personal")
    ok("empleados: fecha de ingreso futura rechazada", any("futura" in m for _, m in flashes(r.text)))
    r = admin.post("/personal/empleado/crear", {"nombres": "Luis", "apellidos": f"Prueba {sufijo}", "id_cargo": 1,
                                                "id_clinica": 1, "fecha_ingreso": "2024-03-01", "activo": "1"},
                   ruta_csrf="/personal")
    ok("empleados: alta", q(cur, "SELECT count(*) FROM empleados WHERE apellidos=%s", (f"Prueba {sufijo}",))[0][0] == 1)

    # Horarios (se asegura la base: enfermera 1, lunes, mañana, clínica 1)
    if not q(cur, "SELECT 1 FROM horarios_personal WHERE id_enfermera=1 AND dia_semana=1 AND id_turno=1"):
        cur.execute("INSERT INTO horarios_personal (id_enfermera, id_clinica, dia_semana, id_turno) VALUES (1,1,1,1)")
    v = admin.post("/personal/horario/verificar", {"persona": "e:1", "id_clinica": 1, "dia_semana": 1, "id_turno": 1},
                   seguir=False, ruta_csrf="/personal").json()
    ok("horario: verificación previa detecta el duplicado", not v["ok"] and "duplicado" in " ".join(v["problemas"]), v)
    n_h = q(cur, "SELECT count(*) FROM horarios_personal")[0][0]
    admin.post("/personal/horario/crear", {"persona": "e:1", "id_clinica": 1, "dia_semana": 1, "id_turno": 1},
               ruta_csrf="/personal")
    ok("horario: el servidor también rechaza el duplicado (solicitud directa)",
       q(cur, "SELECT count(*) FROM horarios_personal")[0][0] == n_h)
    v = admin.post("/personal/horario/verificar", {"persona": "m:1", "id_clinica": 2, "dia_semana": 6, "id_turno": 2},
                   seguir=False, ruta_csrf="/personal").json()
    ok("horario: médico sin afiliación en esa institución rechazado", not v["ok"] and "afiliación" in " ".join(v["problemas"]), v)
    v = admin.post("/personal/horario/verificar", {"persona": "e:4", "id_clinica": 1, "dia_semana": 6, "id_turno": 2},
                   seguir=False, ruta_csrf="/personal").json()
    ok("horario: enfermera de otra institución rechazada", not v["ok"], v)
    q(cur, "SELECT 1")
    cur.execute("DELETE FROM horarios_personal WHERE id_enfermera = 3 AND dia_semana = 4 AND id_turno = 1")
    r = admin.post("/personal/horario/crear", {"persona": "e:3", "id_clinica": 1, "dia_semana": 4, "id_turno": 1},
                   ruta_csrf="/personal")
    ok("horario: turno de mañana tras una noche (termina 07:00) se permite",
       q(cur, "SELECT count(*) FROM horarios_personal WHERE id_enfermera=3 AND dia_semana=4 AND id_turno=1")[0][0] == 1,
       flashes(r.text))
    # concurrencia por persona
    cur.execute("DELETE FROM horarios_personal WHERE id_enfermera = 2 AND dia_semana = 6")
    res_h = []

    def alta_h():
        c = Cliente(B, "admin")
        res_h.append(c.post("/personal/horario/crear", {"persona": "e:2", "id_clinica": 1, "dia_semana": 6, "id_turno": 2},
                            ruta_csrf="/personal"))
    hilos = [threading.Thread(target=alta_h) for _ in range(3)]
    [h.start() for h in hilos]
    [h.join() for h in hilos]
    ok("concurrencia: 3 asignaciones simultáneas del mismo turno crean 1",
       q(cur, "SELECT count(*) FROM horarios_personal WHERE id_enfermera=2 AND dia_semana=6")[0][0] == 1)

    # Admin de clínica (clínica 1)
    r = clinica.post("/personal/enfermera/crear", {"nombres": "Eva", "apellidos": f"Ambito {sufijo}", "id_clinica": 2,
                                                   "activo": "1"}, ruta_csrf="/personal")
    fila = q(cur, "SELECT id_clinica FROM enfermeras WHERE apellidos=%s", (f"Ambito {sufijo}",))
    ok("admin de clínica: el id_clinica del formulario se ignora (queda en la suya)", fila == [(1,)], fila)
    html = clinica.get("/personal").text
    ok("admin de clínica: no ve personal de otras clínicas", "LIC-ENF-2-1" not in html and "LIC-ENF-1-1" in html)
    r = clinica.post("/personal/enfermera/4/editar", {"nombres": "Hack", "apellidos": "X", "id_clinica": 1, "activo": "1",
                                                      "version": "x"}, ruta_csrf="/personal")
    ok("admin de clínica: no edita personal de otra clínica (ID directo)",
       q(cur, "SELECT nombres FROM enfermeras WHERE id_enfermera=4")[0][0] != "Hack")
    r = clinica.post("/personal/horario/10/quitar", ruta_csrf="/personal")
    ok("admin de clínica: no retira horarios de otra clínica",
       q(cur, "SELECT count(*) FROM horarios_personal WHERE id_horario=10")[0][0] == 1)
    n = q(cur, "SELECT count(*) FROM hospitales")[0][0]
    clinica.post("/infraestructura/hospital/crear", {"codigo": "HACK", "nombre": "Hack"})
    ok("admin de clínica: no gestiona infraestructura", q(cur, "SELECT count(*) FROM hospitales")[0][0] == n)
    medico.post("/personal/departamento/crear", {"codigo": "HACKM", "nombre": "Hack", "id_clinica": 1})
    ok("médico: no crea departamentos (solicitud directa)",
       q(cur, "SELECT count(*) FROM departamentos WHERE codigo='HACKM'")[0][0] == 0)
    r = analista.post("/personal/horario/11/quitar", seguir=False)
    ok("analista: no retira horarios", r.status_code == 302 and
       q(cur, "SELECT count(*) FROM horarios_personal WHERE id_horario=11")[0][0] == 1)

    # ───────────── 3. Infraestructura
    hc = f"HOSP-PRB{sufijo}"
    admin.post("/infraestructura/hospital/crear", {"codigo": hc, "nombre": f"Hospital Prueba {sufijo}"},
               ruta_csrf="/infraestructura")
    ok("hospital: alta (URL antigua conservada)", q(cur, "SELECT count(*) FROM hospitales WHERE codigo=%s", (hc,))[0][0] == 1)
    r = admin.post("/infraestructura/hospital/crear", {"codigo": hc.lower(), "nombre": "Otro"}, ruta_csrf="/infraestructura")
    ok("hospital: código duplicado rechazado", any("código" in m for _, m in flashes(r.text)))
    r = admin.post("/infraestructura/cama/crear", {"id_sucursal": 1, "codigo": "C-PRB", "tipo": "general",
                                                   "estado": "rota"}, ruta_csrf="/infraestructura")
    ok("cama: estado no válido rechazado", any("válido" in m for _, m in flashes(r.text)))
    r = admin.post("/infraestructura/consultorio/crear", {"id_sucursal": 1, "codigo": "C-PRB", "nombre": "Sala prueba",
                                                          "piso": 999}, ruta_csrf="/infraestructura")
    ok("consultorio: piso fuera de rango rechazado", any("entre" in m for _, m in flashes(r.text)))

    # ───────────── 4. Instituciones y médicos
    html = admin.get("/medicos").text
    sel = re.search(r'<select id="med-clinica".*?</select>', html, re.S).group(0)
    ok("médicos: el consultorio pendiente de clasificar no es seleccionable", "Leonidas" not in sel)
    ok("médicos: la Dra. Demo figura con su consultorio independiente", "Consultorio independiente" in html)
    admin.post("/medicos/editar/16", {"nombre": "Dra. Demo Independiente", "codigo_especialidad": "GENERAL",
                                      "especialidad": "Medicina General", "id_clinica": 1})
    ok("médicos: no se reasigna el consultorio de un independiente (solicitud directa)",
       q(cur, "SELECT id_clinica FROM medicos WHERE id_medico=16")[0][0] == 15)
    r = admin.post("/clinicas/crear", {"nombre": f"Clínica Prueba {sufijo}", "ciudad": "Online"}, ruta_csrf="/clinicas")
    ok("instituciones: «Online» no se acepta como ciudad", any("Online" in m for _, m in flashes(r.text)))
    r = admin.post("/clinicas/crear", {"nombre": "diabetcare norte", "ciudad": "Quito"}, ruta_csrf="/clinicas")
    ok("instituciones: nombre repetido rechazado", any("Ya existe" in m for _, m in flashes(r.text)))
    html = admin.get("/clinicas").text
    ok("instituciones: sección «Pendientes de clasificar» con la clínica 6", "Pendientes de clasificar" in html and "Leonidas" in html)
    ok("instituciones: no se muestra «Online» como ciudad", ">Online<" not in html)
    html = medico.get("/afiliaciones").text
    ok("afiliaciones: el consultorio por clasificar no se ofrece a otros médicos", "Leonidas" not in html)

    # ───────────── 5. Facturas
    r = admin.get("/seguros/facturas/plantilla-xml")
    ok("plantilla: se descarga y no se presenta como comprobante autorizado",
       r.status_code == 200 and "NO es un comprobante" in r.text)
    pac = q(cur, "SELECT codigo_paciente FROM pacientes WHERE id_clinica=1 ORDER BY id_paciente LIMIT 1")[0][0]

    def fact(sec, fecha="15/03/2026", ident="0911111111", razon="ROSA PRUEBA", codigo="", total="20.00",
             lineas="20.00", clinica="1"):
        return f"""<factura><infoTributaria><estab>900</estab><ptoEmi>{sufijo[:3]}</ptoEmi><secuencial>{sec}</secuencial></infoTributaria>
<infoFactura><fechaEmision>{fecha}</fechaEmision><razonSocialComprador>{razon}</razonSocialComprador>
<identificacionComprador>{ident}</identificacionComprador><totalSinImpuestos>{lineas}</totalSinImpuestos>
<totalDescuento>0</totalDescuento><importeTotal>{total}</importeTotal></infoFactura>
<detalles><detalle><descripcion>Consulta</descripcion><cantidad>1</cantidad><precioUnitario>{lineas}</precioUnitario>
<precioTotalSinImpuesto>{lineas}</precioTotalSinImpuesto></detalle></detalles>
<infoAdicional><campoAdicional nombre="codigoPaciente">{codigo}</campoAdicional>
<campoAdicional nombre="idClinica">{clinica}</campoAdicional></infoAdicional></factura>"""
    ident_nuevo = "09" + sufijo + "7777"
    xml = ("<lote>" + fact("000000001", codigo=pac, ident="") + fact("000000002", ident=ident_nuevo)
           + fact("000000003", ident="9999999999999", razon="CONSUMIDOR FINAL") + fact("000000001", codigo=pac, ident="")
           + fact("000000004", fecha="31/02/2026", codigo=pac, ident="") + fact("000000005", codigo=pac, ident="", lineas="18.00", total="18.00").replace("<precioTotalSinImpuesto>18.00", "<precioTotalSinImpuesto>15.00")
           + fact("000000006", ident=ident_nuevo) + "</lote>").encode()
    n_f, n_p = q(cur, "SELECT (SELECT count(*) FROM facturas), (SELECT count(*) FROM pacientes)")[0]
    r = admin.post("/seguros/facturas/carga-xml", files={"archivo": ("lote.xml", xml, "application/xml")}, ruta_csrf="/seguros")
    ok("carga XML: primero muestra la revisión", "Revisa antes de importar" in r.text, r.status_code)
    ok("carga XML: la revisión no escribe nada",
       q(cur, "SELECT (SELECT count(*) FROM facturas), (SELECT count(*) FROM pacientes)")[0] == (n_f, n_p))
    ok("carga XML: avisa del paciente mínimo a crear", "paciente(s) con solo nombre" in r.text)
    ok("carga XML: consumidor final rechazado", "consumidor final" in r.text)
    ok("carga XML: repetida en el archivo", "repetida en el archivo" in r.text)
    ok("carga XML: fecha ilegible rechazada (no se convierte en «hoy»)", "Fecha de emisión ilegible" in r.text)
    ok("carga XML: líneas que no cuadran con el subtotal", "Las líneas suman" in r.text)
    token = re.search(r"/seguros/facturas/carga-xml/([\w-]+)/confirmar", r.text).group(1)
    r = admin.post(f"/seguros/facturas/carga-xml/{token}/confirmar", ruta_csrf="/seguros")
    n_f2, n_p2 = q(cur, "SELECT (SELECT count(*) FROM facturas), (SELECT count(*) FROM pacientes)")[0]
    ok("carga XML: importa 3 facturas válidas", n_f2 - n_f == 3, (n_f2 - n_f, flashes(r.text)))
    ok("carga XML: crea 1 solo paciente mínimo aunque aparezca en 2 facturas", n_p2 - n_p == 1, n_p2 - n_p)
    ok("carga XML: muestra importadas, omitidas y errores", "Resultado de la última carga" in r.text)
    r = admin.post(f"/seguros/facturas/carga-xml/{token}/confirmar", ruta_csrf="/seguros")
    ok("carga XML: confirmar dos veces no duplica", q(cur, "SELECT count(*) FROM facturas")[0][0] == n_f2)
    r = admin.post("/seguros/facturas/carga-xml", files={"archivo": ("lote.xml", xml, "application/xml")}, ruta_csrf="/seguros")
    ok("carga XML: recarga del mismo archivo → todo «ya está registrada»", "Se importarán" in r.text and
       "Confirmar importación" not in r.text)
    for nombre, contenido, esperado in [
        ("x.txt", b"hola", "extensión .xml"), ("x.xml", b"<factura>", "no es un XML válido"),
        ("x.xml", b'<?xml version="1.0"?><!DOCTYPE a [<!ENTITY b "c">]><factura/>', "DOCTYPE"),
        ("x.xml", b"<a>" + b" " * (2 * 1024 * 1024 + 10) + b"</a>", "límite"),
        ("x.xml", b"<otra/>", "No hay ninguna"),
    ]:
        r = admin.post("/seguros/facturas/carga-xml", files={"archivo": (nombre, contenido, "application/xml")},
                       ruta_csrf="/seguros")
        ok(f"carga XML: archivo inválido ({esperado})", any(esperado in m for _, m in flashes(r.text)), flashes(r.text))
    for c in (analista, clinica, medico):
        r = c.post("/seguros/facturas/carga-xml", files={"archivo": ("lote.xml", xml, "application/xml")}, seguir=False)
        ok(f"carga XML: {c.u} no puede cargar", r.status_code == 302 and "carga-xml" not in r.headers.get("Location", ""),
           (r.status_code, r.headers.get("Location")))
    idf, est = q(cur, "SELECT id_factura, estado FROM facturas WHERE estado='pendiente' ORDER BY id_factura LIMIT 1")[0]
    admin.post(f"/seguros/factura/{idf}/estado", {"estado": "pagada"}, ruta_csrf="/seguros")
    ok("factura: pendiente → pagada con pago y auditoría",
       q(cur, "SELECT estado FROM facturas WHERE id_factura=%s", (idf,))[0][0] == "pagada" and
       q(cur, "SELECT count(*) FROM auditoria_log WHERE tabla_afectada='facturas' AND id_registro=%s", (str(idf),))[0][0] >= 1)
    r = admin.post(f"/seguros/factura/{idf}/estado", {"estado": "pagada"}, ruta_csrf="/seguros")
    ok("factura: repetir el mismo estado no cambia nada", any("ya estaba" in m for _, m in flashes(r.text)))
    clinica.post(f"/seguros/factura/{idf}/estado", {"estado": "pendiente"})
    ok("factura: admin de clínica no cambia estados", q(cur, "SELECT estado FROM facturas WHERE id_factura=%s", (idf,))[0][0] == "pagada")

    # ───────────── 6. Citas
    def cita(cond):
        r = q(cur, f"""SELECT ci.id_cita FROM citas ci JOIN cat_estado_cita e USING (id_estado_cita)
                      WHERE {cond} ORDER BY ci.id_cita LIMIT 1""")
        return r[0][0] if r else None

    def estado(idc):
        return q(cur, "SELECT e.codigo FROM citas ci JOIN cat_estado_cita e USING (id_estado_cita) WHERE id_cita=%s",
                 (idc,))[0][0]
    c1 = cita("e.codigo='PROG' AND ci.id_clinica=1 AND ci.fecha_hora::date > CURRENT_DATE")
    if c1:
        clinica.post(f"/citas/{c1}/estado", {"estado": "CONF"}, ruta_csrf="/citas")
        ok("citas: admin de clínica confirma (Programada → Confirmada)", estado(c1) == "CONF")
        r = clinica.post(f"/citas/{c1}/estado", {"estado": "CONF"}, ruta_csrf="/citas")
        ok("citas: confirmar dos veces se rechaza", estado(c1) == "CONF")
        clinica.post(f"/citas/{c1}/estado", {"estado": "ATEN"}, ruta_csrf="/citas")
        ok("citas: admin de clínica no marca «Atendida»", estado(c1) == "CONF")
        clinica.post(f"/citas/{c1}/estado", {"estado": "NOAS"}, ruta_csrf="/citas")
        ok("citas: no se registra inasistencia antes de la fecha", estado(c1) == "CONF")
    c2 = cita("e.codigo IN ('PROG','CONF') AND ci.id_medico=1 AND ci.fecha_hora::date > CURRENT_DATE")
    if c2:
        medico.post(f"/citas/{c2}/estado", {"estado": "ATEN"}, ruta_csrf="/citas")
        ok("citas: el médico no marca «Atendida» una cita futura", estado(c2) in ("PROG", "CONF"))
        medico.post(f"/citas/{c2}/atender", ruta_csrf="/citas")
        ok("citas: tampoco por la ruta antigua /atender", estado(c2) in ("PROG", "CONF"))
    c3 = cita("e.codigo IN ('PROG','CONF') AND ci.id_medico=1 AND ci.fecha_hora::date <= CURRENT_DATE")
    if c3:
        medico.post(f"/citas/{c3}/estado", {"estado": "ATEN"}, ruta_csrf="/citas")
        ok("citas: el médico marca «Atendida» una cita suya ya llegada", estado(c3) == "ATEN")
        medico.post(f"/citas/{c3}/estado", {"estado": "CANC"}, ruta_csrf="/citas")
        ok("citas: una cita atendida no se puede cancelar después", estado(c3) == "ATEN")
    c4 = cita("e.codigo IN ('PROG','CONF') AND ci.id_paciente=1")
    if c4:
        e0 = estado(c4)
        for nuevo in ("CONF", "CANC", "ATEN"):
            paciente.post(f"/citas/{c4}/estado", {"estado": nuevo})
        ok("citas: el paciente no cambia el estado (solicitud directa)", estado(c4) == e0)
        admin.post(f"/citas/{c4}/estado", {"estado": "CANC"})
        ok("citas: el admin global no cambia citas", estado(c4) == e0)
    # Reprogramar
    c5 = cita("e.codigo IN ('PROG','CONF') AND ci.id_clinica=1 AND ci.fecha_hora::date > CURRENT_DATE")
    if c5:
        def fecha(idc):
            return q(cur, "SELECT fecha_hora FROM citas WHERE id_cita=%s", (idc,))[0][0]
        f0 = fecha(c5)
        nueva = f"2030-0{int(sufijo[0]) % 9 + 1}-1{int(sufijo[1]) % 9}T09:{int(sufijo[2]) % 6}0"
        r = clinica.post(f"/citas/{c5}/reprogramar", {"fecha_hora": nueva, "motivo": "Reprogramada por prueba"},
                         ruta_csrf="/citas")
        ok("citas: admin de clínica reprograma una cita de su clínica",
           fecha(c5).strftime("%Y-%m-%dT%H:%M") == nueva and estado(c5) == "PROG", flashes(r.text))
        ok("citas: la reprogramación queda en auditoría con la fecha anterior",
           q(cur, "SELECT count(*) FROM auditoria_log WHERE accion='REPROGRAMAR_CITA' AND id_registro=%s "
                  "AND datos_anteriores IS NOT NULL", (str(c5),))[0][0] >= 1)
        id_med = q(cur, "SELECT id_medico FROM citas WHERE id_cita=%s", (c5,))[0][0]
        otra = q(cur, """SELECT ci.id_cita FROM citas ci JOIN cat_estado_cita e USING (id_estado_cita)
                         WHERE ci.id_medico=%s AND ci.id_cita<>%s AND e.codigo IN ('PROG','CONF')
                         AND ci.fecha_hora::date > CURRENT_DATE AND ci.id_clinica=1 LIMIT 1""", (id_med, c5))
        if otra:
            f_otra = fecha(otra[0][0])
            r = clinica.post(f"/citas/{otra[0][0]}/reprogramar",
                             {"fecha_hora": nueva[:-2] + "15", "motivo": "choque"}, ruta_csrf="/citas")
            ok("citas: no se reprograma encima de otra cita del mismo médico (30 min)",
               fecha(otra[0][0]) == f_otra and any("ya tiene una cita" in m for _, m in flashes(r.text)), flashes(r.text))
        r = clinica.post(f"/citas/{c5}/reprogramar", {"fecha_hora": "2020-01-01T09:00"}, ruta_csrf="/citas")
        ok("citas: no se reprograma al pasado", fecha(c5).strftime("%Y-%m-%dT%H:%M") == nueva)
        for c in (paciente, analista, admin):
            c.post(f"/citas/{c5}/reprogramar", {"fecha_hora": "2031-01-01T09:00"})
        ok("citas: paciente, analista y admin global no reprograman (solicitud directa)",
           fecha(c5).strftime("%Y-%m-%dT%H:%M") == nueva)
    r = admin.get("/citas")
    ok("citas: la leyenda explica Confirmada y Atendida", "Sigue pendiente" in r.text and "La consulta ocurrió" in r.text)

    # ───────────── 7. Dimensiones / indicadores / catálogos
    # Regla vigente: agregan valores el admin global y el médico (desde el alta
    # de pacientes, ver verificar_pacientes.py); el analista y el admin de clínica no.
    valor_prohibido = f"Prohibido QA {sufijo}"
    analista.post("/dimensiones/raza/crear", {"raza": valor_prohibido})
    clinica.post("/dimensiones/raza/crear", {"raza": valor_prohibido})
    ok("dimensiones: analista y admin de clínica no agregan valores (solicitud directa)",
       valor_prohibido not in admin.get("/dimensiones").text)
    html = analista.get("/dimensiones").text
    ok("dimensiones: muestra el valor original y la aclaración", "No Info" in html and "Sin información" in html)
    html = analista.get("/indicadores").text
    ok("indicadores: avisa que son datos de demostración", "Datos de demostración" in html)
    ok("indicadores: marca la ubicación como no verificada", "Procedencia no verificada" in html)
    ok("indicadores: sin etiquetas técnicas (bridge, dim_tiempo)", "bridge" not in html.lower() and "dim_tiempo" not in html)
    html = analista.get("/catalogos").text
    ok("catálogos: distingue ampliables y de especial cuidado", "Ampliable" in html and "Especial cuidado" in html)
    for c, ruta in ((medico, "/catalogos"), (medico, "/indicadores"), (paciente, "/dimensiones"), (clinica, "/infraestructura")):
        r = c.get(ruta, allow_redirects=False)
        ok(f"acceso: {c.u} no abre {ruta}", r.status_code == 302)

    fallos = [r for r in RES if not r[0]]
    print(f"\n{len(RES) - len(fallos)} OK · {len(fallos)} fallos")
    return 1 if fallos else 0


if __name__ == "__main__":
    raise SystemExit(main())
