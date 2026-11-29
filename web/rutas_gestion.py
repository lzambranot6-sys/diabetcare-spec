"""Personal e Infraestructura: alta y edición con validación (Fase 3).

Entidades: departamentos, enfermeras, empleados, horarios (Personal) y
hospitales, sucursales, consultorios, camas (Infraestructura).

Garantías en el SERVIDOR (no solo en el formulario):
  - Permisos: Infraestructura solo admin global. Personal: admin global (todas
    las instituciones) o admin de clínica (solo la suya; el id_clinica del
    formulario se ignora y se valida el del registro que edita).
  - Duplicados: códigos y nombres repetidos (sin distinguir mayúsculas ni
    espacios) se rechazan con una explicación.
  - Relaciones: el departamento debe ser de la misma institución; un médico
    solo puede tener horario donde trabaja (afiliación aprobada); una
    enfermera solo en su institución; solo instituciones reales, nunca el
    consultorio privado de un médico.
  - Horarios: misma persona, turnos que se cruzan (aunque sea en otra
    institución, y los nocturnos que pasan al día siguiente) → rechazo.
  - Concurrencia: cada alta se serializa por tabla con un bloqueo de
    transacción (pg_advisory_xact_lock) y cada edición compara la huella del
    registro (si otra persona lo cambió mientras se editaba, no se pisa).
    Las restricciones UNIQUE existentes siguen siendo la última defensa.
  - Auditoría: cada alta, edición o retiro de horario queda en auditoria_log
    con los datos anteriores y nuevos.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import psycopg2
from flask import (current_app, flash, jsonify, redirect, render_template, request,
                   session, url_for)
from flask_login import current_user, login_required

import espacios
import gestion_reglas as reglas
import roles_acceso


def _app():
    return current_app.extensions["diabetcare"]


# ───────────────────────────────────────────────────────────── definiciones
@dataclass
class Campo:
    nombre: str
    etiqueta: str
    tipo: str = "texto"          # texto | area | entero | fecha | select | bool
    requerido: bool = False
    max: int = 0
    opciones: str = ""           # clave en _opciones()
    ayuda: str = ""
    mayus: bool = False
    rango: tuple | None = None
    texto_unico: bool = True     # comparar sin mayúsculas al buscar duplicados


@dataclass
class Entidad:
    clave: str
    tabla: str
    pk: str
    seccion: str                 # personal | infraestructura
    singular: str
    campos: list
    unicos: list = field(default_factory=list)   # [(cols, mensaje)]
    ambito: str = ""             # columna de institución para admin de clínica


ENTIDADES = {
    "departamento": Entidad(
        "departamento", "departamentos", "id_departamento", "personal", "departamento",
        [Campo("codigo", "Código", requerido=True, max=30, mayus=True, ayuda="Único en todo el sistema, p. ej. END-1."),
         Campo("nombre", "Nombre", requerido=True, max=100),
         Campo("id_clinica", "Institución", "select", requerido=True, opciones="instituciones")],
        [(["codigo"], "Ya existe un departamento con el código «{codigo}»."),
         (["id_clinica", "nombre"], "Esta institución ya tiene un departamento llamado «{nombre}».")],
        ambito="id_clinica"),
    "enfermera": Entidad(
        "enfermera", "enfermeras", "id_enfermera", "personal", "enfermera o enfermero",
        [Campo("nombres", "Nombres", requerido=True, max=120),
         Campo("apellidos", "Apellidos", requerido=True, max=120),
         Campo("licencia", "Licencia profesional", max=60, mayus=True, ayuda="Opcional. Si se indica, no puede repetirse."),
         Campo("id_clinica", "Institución", "select", requerido=True, opciones="instituciones"),
         Campo("id_departamento", "Departamento", "select", opciones="departamentos", ayuda="Solo departamentos de la institución elegida."),
         Campo("activo", "En servicio", "bool")],
        [(["licencia"], "La licencia «{licencia}» ya está registrada para otra persona."),
         (["id_clinica", "nombres", "apellidos"], "Ya hay alguien llamado «{nombres} {apellidos}» en el personal de enfermería de esta institución.")],
        ambito="id_clinica"),
    "empleado": Entidad(
        "empleado", "empleados", "id_empleado", "personal", "empleado",
        [Campo("nombres", "Nombres", requerido=True, max=120),
         Campo("apellidos", "Apellidos", requerido=True, max=120),
         Campo("id_cargo", "Cargo", "select", requerido=True, opciones="cargos"),
         Campo("id_clinica", "Institución", "select", requerido=True, opciones="instituciones"),
         Campo("id_departamento", "Departamento", "select", opciones="departamentos"),
         Campo("fecha_ingreso", "Fecha de ingreso", "fecha"),
         Campo("activo", "En servicio", "bool")],
        [(["id_clinica", "nombres", "apellidos"], "Ya hay un empleado llamado «{nombres} {apellidos}» en esta institución.")],
        ambito="id_clinica"),
    "hospital": Entidad(
        "hospital", "hospitales", "id_hospital", "infraestructura", "hospital",
        [Campo("codigo", "Código", requerido=True, max=30, mayus=True, ayuda="Único, p. ej. HOSP-GYE."),
         Campo("nombre", "Nombre", requerido=True, max=150),
         Campo("id_provincia", "Provincia", "select", opciones="provincias"),
         Campo("direccion", "Dirección", "area")],
        [(["codigo"], "Ya existe un hospital con el código «{codigo}»."),
         (["nombre"], "Ya existe un hospital llamado «{nombre}».")]),
    "sucursal": Entidad(
        "sucursal", "sucursales", "id_sucursal", "infraestructura", "sucursal",
        [Campo("id_hospital", "Hospital", "select", requerido=True, opciones="hospitales"),
         Campo("id_clinica", "Institución que la opera", "select", opciones="instituciones",
               ayuda="La institución de DiabetCare que atiende en esta sede."),
         Campo("codigo", "Código", requerido=True, max=30, mayus=True),
         Campo("nombre", "Nombre", requerido=True, max=150),
         Campo("direccion", "Dirección", "area")],
        [(["codigo"], "Ya existe una sucursal con el código «{codigo}»."),
         (["id_hospital", "nombre"], "Ese hospital ya tiene una sucursal llamada «{nombre}».")]),
    "consultorio": Entidad(
        "consultorio", "consultorios", "id_consultorio", "infraestructura", "consultorio físico",
        [Campo("id_sucursal", "Sucursal", "select", requerido=True, opciones="sucursales"),
         Campo("codigo", "Código", requerido=True, max=30, mayus=True),
         Campo("nombre", "Nombre", requerido=True, max=80),
         Campo("piso", "Piso", "entero", rango=(-5, 200))],
        [(["id_sucursal", "codigo"], "Esa sucursal ya tiene un consultorio con el código «{codigo}»."),
         (["id_sucursal", "nombre"], "Esa sucursal ya tiene un consultorio llamado «{nombre}».")]),
    "cama": Entidad(
        "cama", "camas", "id_cama", "infraestructura", "cama",
        [Campo("id_sucursal", "Sucursal", "select", requerido=True, opciones="sucursales"),
         Campo("codigo", "Código", requerido=True, max=30, mayus=True),
         Campo("tipo", "Tipo", "select", requerido=True, opciones="tipos_cama"),
         Campo("estado", "Estado", "select", requerido=True, opciones="estados_cama")],
        [(["id_sucursal", "codigo"], "Esa sucursal ya tiene una cama con el código «{codigo}».")]),
}
TIPOS_CAMA = [("general", "General"), ("UCI", "Cuidados intensivos (UCI)"), ("aislamiento", "Aislamiento")]
ESTADOS_CAMA = [("disponible", "Disponible"), ("ocupada", "Ocupada"),
                ("mantenimiento", "En mantenimiento")]


class Rechazo(Exception):
    """Error de validación con mensaje para el usuario."""


# ───────────────────────────────────────────────────────────── permisos
def _es_admin_clinica() -> bool:
    return (not current_user.is_admin) and roles_acceso.es_admin_clinica(current_user)


def puede_seccion(seccion: str) -> bool:
    if not current_user.is_authenticated:
        return False
    if current_user.is_admin:
        return True
    return seccion == "personal" and roles_acceso.es_admin_clinica(current_user)


def _denegar(seccion: str):
    flash("No tienes permiso para gestionar esta sección.", "error")
    return redirect(url_for("index"))


# ───────────────────────────────────────────────────────────── opciones
def _instituciones(cur) -> list[tuple]:
    """Solo instituciones activas y reales (no consultorios ni por clasificar)."""
    excluir = espacios.ids_por_clasificar(cur)
    cur.execute("SELECT id_clinica, nombre FROM clinicas WHERE activa = TRUE"
                + espacios.condicion_instituciones(cur) + " ORDER BY nombre")
    return [(r[0], r[1]) for r in cur.fetchall() if r[0] not in excluir]


def _opciones(cur) -> dict:
    inst = _instituciones(cur)
    if _es_admin_clinica():
        inst = [i for i in inst if i[0] == current_user.id_clinica]
    ids_inst = {i[0] for i in inst}
    cur.execute("SELECT id_departamento, nombre, id_clinica FROM departamentos ORDER BY nombre")
    deps = [(r[0], r[1], r[2]) for r in cur.fetchall() if r[2] in ids_inst]
    cur.execute("SELECT id_cargo, nombre FROM cargos ORDER BY nombre")
    cargos = cur.fetchall()
    cur.execute("SELECT id_provincia, nombre FROM provincias_estados ORDER BY nombre")
    provincias = cur.fetchall()
    cur.execute("SELECT id_hospital, nombre FROM hospitales ORDER BY nombre")
    hospitales = cur.fetchall()
    cur.execute("SELECT s.id_sucursal, s.nombre || ' · ' || h.nombre FROM sucursales s "
                "JOIN hospitales h USING (id_hospital) ORDER BY s.nombre")
    sucursales = cur.fetchall()
    cur.execute("SELECT id_turno, nombre, hora_inicio, hora_fin FROM turnos ORDER BY hora_inicio")
    turnos = [(r[0], f"{r[1]} ({r[2]:%H:%M}–{r[3]:%H:%M}{' del día siguiente' if r[3] <= r[2] else ''})")
              for r in cur.fetchall()]
    return {
        "instituciones": inst, "departamentos": deps, "cargos": cargos,
        "provincias": provincias, "hospitales": hospitales, "sucursales": sucursales,
        "tipos_cama": TIPOS_CAMA, "estados_cama": ESTADOS_CAMA, "turnos": turnos,
        "dias": list(reglas.DIAS.items()), "personas": _personas(cur, ids_inst),
    }


def _personas(cur, ids_inst) -> list[tuple]:
    """('m:3', 'Dr. Luis Torres · Médico', [clínicas donde puede tener horario])."""
    out = []
    cur.execute(
        "SELECT m.id_medico, m.nombre, m.id_clinica FROM medicos m WHERE m.activo = TRUE ORDER BY m.nombre")
    medicos = cur.fetchall()
    afiliaciones: dict[int, set] = {}
    try:
        cur.execute("SELECT id_medico, id_clinica FROM clinica_medico WHERE estado = 'aprobada'")
        for idm, idc in cur.fetchall():
            afiliaciones.setdefault(idm, set()).add(idc)
    except psycopg2.Error:
        cur.connection.rollback()
    for idm, nombre, idc in medicos:
        donde = (afiliaciones.get(idm, set()) | {idc}) & ids_inst
        if donde:
            out.append((f"m:{idm}", f"{nombre} · Médico", sorted(donde)))
    cur.execute("SELECT id_enfermera, nombres || ' ' || apellidos, id_clinica FROM enfermeras "
                "WHERE activo = TRUE ORDER BY apellidos, nombres")
    for ide, nombre, idc in cur.fetchall():
        if idc in ids_inst:
            out.append((f"e:{ide}", f"{nombre} · Enfermería", [idc]))
    return out


# ───────────────────────────────────────────────────────────── lectura del formulario
def _leer(ent: Entidad, form) -> dict:
    valores = {}
    for c in ent.campos:
        bruto = form.get(c.nombre)
        if c.tipo == "bool":
            valores[c.nombre] = bruto in ("1", "on", "true", "si")
            continue
        texto = reglas.normalizar_texto(bruto)
        if c.tipo in ("texto", "area"):
            if c.tipo == "area":
                texto = (bruto or "").strip()
            if c.mayus:
                texto = texto.upper()
            if c.max and len(texto) > c.max:
                raise Rechazo(f"«{c.etiqueta}» admite como máximo {c.max} caracteres.")
            valores[c.nombre] = texto or None
        elif c.tipo in ("entero", "select") and c.opciones not in ("tipos_cama", "estados_cama"):
            if texto == "":
                valores[c.nombre] = None
            else:
                try:
                    valores[c.nombre] = int(texto)
                except ValueError:
                    raise Rechazo(f"«{c.etiqueta}» no es válido.")
                if c.rango and not (c.rango[0] <= valores[c.nombre] <= c.rango[1]):
                    raise Rechazo(f"«{c.etiqueta}» debe estar entre {c.rango[0]} y {c.rango[1]}.")
        elif c.tipo == "select":
            permitidos = dict(TIPOS_CAMA if c.opciones == "tipos_cama" else ESTADOS_CAMA)
            if texto not in permitidos:
                raise Rechazo(f"Elige un valor válido para «{c.etiqueta}».")
            valores[c.nombre] = texto
        elif c.tipo == "fecha":
            if texto == "":
                valores[c.nombre] = None
            else:
                try:
                    valores[c.nombre] = date.fromisoformat(texto)
                except ValueError:
                    raise Rechazo(f"«{c.etiqueta}» no es una fecha válida.")
        if c.requerido and valores.get(c.nombre) in (None, ""):
            raise Rechazo(f"«{c.etiqueta}» es obligatorio.")
    return valores


def _validar_relaciones(cur, ent: Entidad, v: dict) -> None:
    if "id_clinica" in v and v["id_clinica"] is not None:
        validas = {i[0] for i in _instituciones(cur)}
        if v["id_clinica"] not in validas:
            raise Rechazo("Elige una institución activa. El consultorio privado de un médico "
                          "no tiene personal ni sedes propias en este módulo.")
    if v.get("id_departamento"):
        cur.execute("SELECT id_clinica, nombre FROM departamentos WHERE id_departamento = %s",
                    (v["id_departamento"],))
        d = cur.fetchone()
        if not d:
            raise Rechazo("El departamento elegido ya no existe.")
        if d[0] != v.get("id_clinica"):
            raise Rechazo(f"El departamento «{d[1]}» pertenece a otra institución. "
                          "Elige uno de la misma institución.")
    if v.get("fecha_ingreso") and v["fecha_ingreso"] > date.today():
        raise Rechazo("La fecha de ingreso no puede ser futura.")
    for col, tabla, etiqueta in (("id_cargo", "cargos", "cargo"), ("id_hospital", "hospitales", "hospital"),
                                 ("id_sucursal", "sucursales", "sucursal"),
                                 ("id_provincia", "provincias_estados", "provincia")):
        if v.get(col):
            cur.execute(f"SELECT 1 FROM {tabla} WHERE {col} = %s", (v[col],))
            if not cur.fetchone():
                raise Rechazo(f"El {etiqueta} elegido ya no existe.")


def _validar_unicos(cur, ent: Entidad, v: dict, id_actual: int | None) -> None:
    for cols, mensaje in ent.unicos:
        if any(v.get(c) in (None, "") for c in cols):
            continue
        conds, params = [], []
        for c in cols:
            if isinstance(v[c], str):
                conds.append(f"lower(btrim({c})) = lower(%s)")
            else:
                conds.append(f"{c} = %s")
            params.append(v[c])
        sql = f"SELECT 1 FROM {ent.tabla} WHERE " + " AND ".join(conds)
        if id_actual is not None:
            sql += f" AND {ent.pk} <> %s"
            params.append(id_actual)
        cur.execute(sql + " LIMIT 1", params)
        if cur.fetchone():
            raise Rechazo(mensaje.format(**{k: (val if val is not None else "") for k, val in v.items()}))


def _bloquear_tabla(cur, tabla: str) -> None:
    cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"dc_gestion:{tabla}",))


def _fila(cur, ent: Entidad, id_registro: int, para_actualizar=False) -> dict | None:
    cols = [c.nombre for c in ent.campos]
    cur.execute(f"SELECT {', '.join(cols)} FROM {ent.tabla} WHERE {ent.pk} = %s"
                + (" FOR UPDATE" if para_actualizar else ""), (id_registro,))
    r = cur.fetchone()
    return dict(zip(cols, r)) if r else None


def _serializable(v: dict) -> dict:
    return {k: (x.isoformat() if isinstance(x, date) else x) for k, x in v.items()}


def _volver(ent: Entidad):
    return redirect(url_for("personal_list" if ent.seccion == "personal" else "infraestructura_list")
                    + f"#{ent.clave}")


def _recordar_formulario(ent: Entidad, id_registro, form) -> None:
    """Para reabrir el formulario con lo escrito si se rechaza."""
    datos = {c.nombre: form.get(c.nombre, "") for c in ent.campos}
    for extra in ("persona", "dia_semana", "id_turno", "version"):
        if extra in form:
            datos[extra] = form.get(extra)
    session["form_previo"] = {"entidad": ent.clave, "id": id_registro, "valores": datos}


# ───────────────────────────────────────────────────────────── alta / edición genérica
def guardar(clave: str, id_registro: int | None = None):
    ent = ENTIDADES.get(clave)
    if not ent:
        return ("No encontrado", 404)
    if not puede_seccion(ent.seccion):
        return _denegar(ent.seccion)
    a = _app()
    accion = "EDITAR" if id_registro else "CREAR"
    try:
        valores = _leer(ent, request.form)
    except Rechazo as e:
        _recordar_formulario(ent, id_registro, request.form)
        flash(str(e), "error")
        return _volver(ent)
    if ent.ambito and _es_admin_clinica():
        valores[ent.ambito] = current_user.id_clinica  # el formulario no decide el ámbito
    with a.get_db_connection() as conn:
        try:
            with conn.cursor() as cur:
                _bloquear_tabla(cur, ent.tabla)
                anterior = None
                if id_registro:
                    anterior = _fila(cur, ent, id_registro, para_actualizar=True)
                    if not anterior:
                        raise Rechazo(f"Ese {ent.singular} ya no existe.")
                    if ent.ambito and _es_admin_clinica() and anterior.get(ent.ambito) != current_user.id_clinica:
                        raise Rechazo("Ese registro pertenece a otra institución.")
                    if request.form.get("version") != reglas.huella(anterior):
                        raise Rechazo("Otra persona modificó este registro mientras lo editabas. "
                                      "Se muestran los datos actuales: revísalos y vuelve a guardar.")
                _validar_relaciones(cur, ent, valores)
                _validar_unicos(cur, ent, valores, id_registro)
                cols = list(valores)
                if id_registro:
                    if anterior == valores:
                        conn.rollback()
                        flash("No había cambios que guardar.", "info")
                        return _volver(ent)
                    cur.execute(
                        f"UPDATE {ent.tabla} SET " + ", ".join(f"{c} = %s" for c in cols)
                        + f" WHERE {ent.pk} = %s",
                        [valores[c] for c in cols] + [id_registro])
                    nuevo_id = id_registro
                else:
                    cur.execute(
                        f"INSERT INTO {ent.tabla} ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) "
                        f"RETURNING {ent.pk}", [valores[c] for c in cols])
                    nuevo_id = cur.fetchone()[0]
            conn.commit()
        except Rechazo as e:
            conn.rollback()
            if "Otra persona" not in str(e):
                _recordar_formulario(ent, id_registro, request.form)
            flash(str(e), "error")
            return _volver(ent)
        except psycopg2.IntegrityError:
            conn.rollback()
            _recordar_formulario(ent, id_registro, request.form)
            flash(f"No se guardó: ya existe un {ent.singular} con esos datos o una relación no es válida.",
                  "error")
            return _volver(ent)
        a._registrar_auditoria(
            conn, current_user.id_usuario, accion, ent.tabla, nuevo_id,
            f"{'Edición' if id_registro else 'Alta'} de {ent.singular}",
            datos_anteriores=_serializable(anterior) if anterior else None,
            datos_nuevos=_serializable(valores),
        )
    etiqueta = valores.get("nombre") or " ".join(
        x for x in (valores.get("nombres"), valores.get("apellidos")) if x) or valores.get("codigo") or ""
    flash(f"{ent.singular.capitalize()} «{etiqueta}» {'actualizado' if id_registro else 'agregado'}.",
          "success")
    return _volver(ent)


# ───────────────────────────────────────────────────────────── horarios
def _leer_horario(form) -> dict:
    persona = (form.get("persona") or "").strip()
    if not persona or persona[:2] not in ("m:", "e:") or not persona[2:].isdigit():
        raise Rechazo("Elige la persona (médico o enfermería).")
    try:
        v = {"tipo": persona[0], "id_persona": int(persona[2:]),
             "id_clinica": int(form.get("id_clinica") or 0),
             "dia": int(form.get("dia_semana") or 0), "id_turno": int(form.get("id_turno") or 0)}
    except ValueError:
        raise Rechazo("Datos del horario no válidos.")
    if v["dia"] not in reglas.DIAS:
        raise Rechazo("Elige un día de la semana.")
    if not v["id_turno"]:
        raise Rechazo("Elige un turno.")
    if _es_admin_clinica():
        v["id_clinica"] = current_user.id_clinica
    return v


def _analizar_horario(cur, v: dict, id_horario: int | None) -> tuple[list, dict]:
    """Errores de relación + conflictos. Devuelve (problemas, turno)."""
    problemas = []
    if v["id_clinica"] not in {i[0] for i in _instituciones(cur)}:
        problemas.append("Elige una institución activa.")
    cur.execute("SELECT nombre, hora_inicio, hora_fin FROM turnos WHERE id_turno = %s", (v["id_turno"],))
    t = cur.fetchone()
    if not t:
        return problemas + ["El turno elegido no existe."], {}
    turno = {"nombre": t[0], "inicio": t[1], "fin": t[2]}
    if v["tipo"] == "m":
        cur.execute("SELECT nombre, activo FROM medicos WHERE id_medico = %s", (v["id_persona"],))
        p = cur.fetchone()
        if not p or not p[1]:
            problemas.append("Ese médico no existe o no está activo.")
        elif not roles_acceso.medico_trabaja_en(cur, v["id_persona"], v["id_clinica"]):
            problemas.append(f"{p[0]} no trabaja en esa institución (no tiene afiliación aprobada).")
        col = "id_medico"
    else:
        cur.execute("SELECT nombres || ' ' || apellidos, activo, id_clinica FROM enfermeras "
                    "WHERE id_enfermera = %s", (v["id_persona"],))
        p = cur.fetchone()
        if not p or not p[1]:
            problemas.append("Esa persona no existe o no está en servicio.")
        elif p[2] != v["id_clinica"]:
            problemas.append(f"{p[0]} pertenece a otra institución. Cambia su institución en "
                             "«Enfermería» antes de asignarle horario aquí.")
        col = "id_enfermera"
    cur.execute(
        f"""SELECT h.id_horario, h.dia_semana, h.id_turno, t.nombre, t.hora_inicio, t.hora_fin,
                   h.id_clinica, COALESCE(c.nombre, 'otra institución')
            FROM horarios_personal h JOIN turnos t USING (id_turno)
            LEFT JOIN clinicas c ON c.id_clinica = h.id_clinica
            WHERE h.{col} = %s""",
        (v["id_persona"],))
    existentes = [{"id": r[0], "dia": r[1], "id_turno": r[2], "turno": r[3], "inicio": r[4],
                   "fin": r[5], "id_clinica": r[6], "clinica": r[7]} for r in cur.fetchall()]
    propuesto = {"id": id_horario, "dia": v["dia"], "id_turno": v["id_turno"],
                 "inicio": turno["inicio"], "fin": turno["fin"], "id_clinica": v["id_clinica"]}
    problemas += reglas.conflictos_horario(propuesto, existentes)
    return problemas, turno


@login_required
def horario_verificar():
    """Explica los conflictos ANTES de guardar (el guardado vuelve a validar)."""
    if not puede_seccion("personal"):
        return jsonify({"ok": False, "problemas": ["Sin permiso."]}), 403
    try:
        v = _leer_horario(request.form)
    except Rechazo as e:
        return jsonify({"ok": False, "problemas": [str(e)]})
    id_horario = request.form.get("id_horario", type=int)
    with _app().get_db_connection() as conn:
        with conn.cursor() as cur:
            problemas, _ = _analizar_horario(cur, v, id_horario)
        conn.rollback()
    return jsonify({"ok": not problemas, "problemas": problemas})


def _fila_horario(cur, id_horario, bloquear=False):
    cur.execute("SELECT id_medico, id_enfermera, id_clinica, dia_semana, id_turno FROM horarios_personal "
                "WHERE id_horario = %s" + (" FOR UPDATE" if bloquear else ""), (id_horario,))
    r = cur.fetchone()
    if not r:
        return None
    return {"id_medico": r[0], "id_enfermera": r[1], "id_clinica": r[2], "dia_semana": r[3], "id_turno": r[4]}


@login_required
def horario_guardar(id_horario: int | None = None):
    if not puede_seccion("personal"):
        return _denegar("personal")
    ent = Entidad("horario", "horarios_personal", "id_horario", "personal", "horario", [])
    a = _app()
    try:
        v = _leer_horario(request.form)
    except Rechazo as e:
        _recordar_formulario(ent, id_horario, request.form)
        flash(str(e), "error")
        return _volver(ent)
    nuevos = {"id_medico": v["id_persona"] if v["tipo"] == "m" else None,
              "id_enfermera": v["id_persona"] if v["tipo"] == "e" else None,
              "id_clinica": v["id_clinica"], "dia_semana": v["dia"], "id_turno": v["id_turno"]}
    with a.get_db_connection() as conn:
        try:
            with conn.cursor() as cur:
                # Serializa por PERSONA: dos altas simultáneas no pueden crear un cruce.
                cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))",
                            (f"dc_horario:{v['tipo']}:{v['id_persona']}",))
                anterior = None
                if id_horario:
                    anterior = _fila_horario(cur, id_horario, bloquear=True)
                    if not anterior:
                        raise Rechazo("Ese horario ya no existe.")
                    if _es_admin_clinica() and anterior["id_clinica"] != current_user.id_clinica:
                        raise Rechazo("Ese horario pertenece a otra institución.")
                    if request.form.get("version") != reglas.huella(anterior):
                        raise Rechazo("Otra persona modificó este horario mientras lo editabas. "
                                      "Revisa los datos actuales y vuelve a intentarlo.")
                    if anterior == nuevos:
                        conn.rollback()
                        flash("No había cambios que guardar.", "info")
                        return _volver(ent)
                problemas, turno = _analizar_horario(cur, v, id_horario)
                if problemas:
                    raise Rechazo("No se guardó el horario: " + " ".join(problemas))
                if id_horario:
                    cur.execute("UPDATE horarios_personal SET id_medico=%s, id_enfermera=%s, id_clinica=%s, "
                                "dia_semana=%s, id_turno=%s WHERE id_horario=%s",
                                (*nuevos.values(), id_horario))
                    nuevo_id = id_horario
                else:
                    cur.execute("INSERT INTO horarios_personal (id_medico, id_enfermera, id_clinica, "
                                "dia_semana, id_turno) VALUES (%s,%s,%s,%s,%s) RETURNING id_horario",
                                tuple(nuevos.values()))
                    nuevo_id = cur.fetchone()[0]
            conn.commit()
        except Rechazo as e:
            conn.rollback()
            _recordar_formulario(ent, id_horario, request.form)
            flash(str(e), "error")
            return _volver(ent)
        a._registrar_auditoria(conn, current_user.id_usuario, "EDITAR" if id_horario else "CREAR",
                               "horarios_personal", nuevo_id,
                               f"{'Edición' if id_horario else 'Alta'} de horario",
                               datos_anteriores=anterior, datos_nuevos=nuevos)
    flash(f"Horario guardado: {reglas.describir_turno(v['dia'], turno['nombre'], turno['inicio'], turno['fin'])}.",
          "success")
    return _volver(ent)


@login_required
def horario_quitar(id_horario: int):
    if not puede_seccion("personal"):
        return _denegar("personal")
    a = _app()
    ent = Entidad("horario", "horarios_personal", "id_horario", "personal", "horario", [])
    with a.get_db_connection() as conn:
        with conn.cursor() as cur:
            anterior = _fila_horario(cur, id_horario, bloquear=True)
            if not anterior:
                conn.rollback()
                flash("Ese horario ya no existe.", "info")
                return _volver(ent)
            if _es_admin_clinica() and anterior["id_clinica"] != current_user.id_clinica:
                conn.rollback()
                flash("Ese horario pertenece a otra institución.", "error")
                return _volver(ent)
            cur.execute("DELETE FROM horarios_personal WHERE id_horario = %s", (id_horario,))
        conn.commit()
        a._registrar_auditoria(conn, current_user.id_usuario, "ELIMINAR", "horarios_personal", id_horario,
                               "Retiro de horario (los datos quedan en esta bitácora)",
                               datos_anteriores=anterior)
    flash("Horario retirado. Sus datos quedaron en la auditoría.", "success")
    return _volver(ent)


# ───────────────────────────────────────────────────────────── listados
def _registro(ent: Entidad, fila: dict, id_registro: int) -> dict:
    datos = _serializable(fila)
    datos["id"] = id_registro
    datos["version"] = reglas.huella(fila)
    return datos


def _consultar(cur, ent: Entidad, sql: str, params=()) -> list[dict]:
    """sql debe devolver: pk, <campos de la entidad en orden>, <columnas de presentación...>."""
    cur.execute(sql, params)
    n = len(ent.campos)
    out = []
    for r in cur.fetchall():
        fila = dict(zip([c.nombre for c in ent.campos], r[1:1 + n]))
        out.append({"registro": _registro(ent, fila, r[0]), "ver": r[1 + n:], **fila})
    return out


def _form_previo():
    return session.pop("form_previo", None)


@login_required
def personal_list():
    if not puede_seccion("personal"):
        return _denegar("personal")
    a = _app()
    filtro = ""
    params: tuple = ()
    if _es_admin_clinica():
        filtro, params = " WHERE x.id_clinica = %s", (current_user.id_clinica,)
    with a.get_db_connection() as conn:
        with conn.cursor() as cur:
            opciones = _opciones(cur)
            deps = _consultar(cur, ENTIDADES["departamento"], f"""
                SELECT x.id_departamento, x.codigo, x.nombre, x.id_clinica, c.nombre,
                       (SELECT COUNT(*) FROM enfermeras e WHERE e.id_departamento = x.id_departamento AND e.activo)
                     + (SELECT COUNT(*) FROM empleados e WHERE e.id_departamento = x.id_departamento AND e.activo)
                FROM departamentos x LEFT JOIN clinicas c USING (id_clinica){filtro}
                ORDER BY c.nombre, x.codigo""", params)
            enf = _consultar(cur, ENTIDADES["enfermera"], f"""
                SELECT x.id_enfermera, x.nombres, x.apellidos, x.licencia, x.id_clinica, x.id_departamento,
                       x.activo, c.nombre, d.nombre
                FROM enfermeras x LEFT JOIN clinicas c USING (id_clinica)
                LEFT JOIN departamentos d ON d.id_departamento = x.id_departamento{filtro}
                ORDER BY x.activo DESC, x.apellidos, x.nombres""", params)
            emp = _consultar(cur, ENTIDADES["empleado"], f"""
                SELECT x.id_empleado, x.nombres, x.apellidos, x.id_cargo, x.id_clinica, x.id_departamento,
                       x.fecha_ingreso, x.activo, ca.nombre, c.nombre, d.nombre
                FROM empleados x LEFT JOIN cargos ca USING (id_cargo)
                LEFT JOIN clinicas c ON c.id_clinica = x.id_clinica
                LEFT JOIN departamentos d ON d.id_departamento = x.id_departamento{filtro}
                ORDER BY x.activo DESC, x.apellidos, x.nombres""", params)
            cur.execute(f"""
                SELECT x.id_horario, x.id_medico, x.id_enfermera, x.id_clinica, x.dia_semana, x.id_turno,
                       COALESCE(m.nombre, e.nombres || ' ' || e.apellidos),
                       CASE WHEN x.id_medico IS NOT NULL THEN 'Médico' ELSE 'Enfermería' END,
                       t.nombre, t.hora_inicio, t.hora_fin, c.nombre
                FROM horarios_personal x
                LEFT JOIN medicos m ON m.id_medico = x.id_medico
                LEFT JOIN enfermeras e ON e.id_enfermera = x.id_enfermera
                LEFT JOIN turnos t ON t.id_turno = x.id_turno
                LEFT JOIN clinicas c ON c.id_clinica = x.id_clinica{filtro}
                ORDER BY x.dia_semana, t.hora_inicio, 7""", params)
            horarios = []
            for r in cur.fetchall():
                fila = {"id_medico": r[1], "id_enfermera": r[2], "id_clinica": r[3],
                        "dia_semana": r[4], "id_turno": r[5]}
                horarios.append({
                    "id": r[0], "persona": r[6], "tipo": r[7], "dia": r[4],
                    "dia_nombre": reglas.DIAS.get(r[4], r[4]), "turno": r[8],
                    "horas": f"{r[9]:%H:%M}–{r[10]:%H:%M}" if r[9] else "—",
                    "cruza": bool(r[9] and r[10] <= r[9]), "clinica": r[11],
                    "registro": {"id": r[0], "version": reglas.huella(fila),
                                 "persona": f"m:{r[1]}" if r[1] else f"e:{r[2]}",
                                 "id_clinica": r[3], "dia_semana": r[4], "id_turno": r[5]},
                })
        conn.rollback()
    return render_template(
        "personal.html", departamentos=deps, enfermeras=enf, empleados=emp, horarios=horarios,
        opciones=opciones, entidades=ENTIDADES, form_previo=_form_previo(),
        ambito_fijo=_es_admin_clinica(), hoy_iso=date.today().isoformat(),
        stats={"departamentos": len(deps), "enfermeras": sum(1 for x in enf if x["activo"]),
               "empleados": sum(1 for x in emp if x["activo"]), "horarios": len(horarios)},
    )


@login_required
def infraestructura_list():
    if not puede_seccion("infraestructura"):
        return _denegar("infraestructura")
    a = _app()
    with a.get_db_connection() as conn:
        with conn.cursor() as cur:
            opciones = _opciones(cur)
            hosp = _consultar(cur, ENTIDADES["hospital"], """
                SELECT x.id_hospital, x.codigo, x.nombre, x.id_provincia, x.direccion, pe.nombre,
                       (SELECT COUNT(*) FROM sucursales s WHERE s.id_hospital = x.id_hospital)
                FROM hospitales x LEFT JOIN provincias_estados pe USING (id_provincia)
                ORDER BY x.nombre""")
            suc = _consultar(cur, ENTIDADES["sucursal"], """
                SELECT x.id_sucursal, x.id_hospital, x.id_clinica, x.codigo, x.nombre, x.direccion,
                       h.nombre, c.nombre,
                       (SELECT COUNT(*) FROM consultorios co WHERE co.id_sucursal = x.id_sucursal),
                       (SELECT COUNT(*) FROM camas ca WHERE ca.id_sucursal = x.id_sucursal)
                FROM sucursales x JOIN hospitales h USING (id_hospital)
                LEFT JOIN clinicas c ON c.id_clinica = x.id_clinica
                ORDER BY h.nombre, x.nombre""")
            cons = _consultar(cur, ENTIDADES["consultorio"], """
                SELECT x.id_consultorio, x.id_sucursal, x.codigo, x.nombre, x.piso, s.nombre
                FROM consultorios x JOIN sucursales s USING (id_sucursal)
                ORDER BY s.nombre, x.codigo""")
            camas = _consultar(cur, ENTIDADES["cama"], """
                SELECT x.id_cama, x.id_sucursal, x.codigo, x.tipo, x.estado, s.nombre
                FROM camas x JOIN sucursales s USING (id_sucursal)
                ORDER BY s.nombre, x.codigo""")
        conn.rollback()
    disponibles = sum(1 for c in camas if c["estado"] == "disponible")
    return render_template(
        "infraestructura.html", hospitales=hosp, sucursales=suc, consultorios=cons, camas=camas,
        opciones=opciones, entidades=ENTIDADES, form_previo=_form_previo(),
        hoy_iso=date.today().isoformat(), etiquetas_cama={"tipo": dict(TIPOS_CAMA), "estado": dict(ESTADOS_CAMA)},
        stats={"hospitales": len(hosp), "sucursales": len(suc), "consultorios": len(cons),
               "camas": len(camas), "disponibles": disponibles},
    )


# ───────────────────────────────────────────────────────────── registro de rutas
def _vista_guardar(clave):
    @login_required
    def crear():
        return guardar(clave)

    @login_required
    def editar(id_registro):
        return guardar(clave, id_registro)

    return crear, editar


# Rutas antiguas de alta (se conservan las URL y los nombres de endpoint).
ALIAS_ALTA = {
    "hospital": ("/infraestructura/hospital/crear", "infraestructura_hospital_crear"),
    "sucursal": ("/infraestructura/sucursal/crear", "infraestructura_sucursal_crear"),
    "consultorio": ("/infraestructura/consultorio/crear", "infraestructura_consultorio_crear"),
    "cama": ("/infraestructura/cama/crear", "infraestructura_cama_crear"),
}


def registrar(app) -> None:
    app.add_url_rule("/personal", "personal_list", personal_list)
    app.add_url_rule("/infraestructura", "infraestructura_list", infraestructura_list)
    for clave, ent in ENTIDADES.items():
        crear, editar = _vista_guardar(clave)
        base = "/personal" if ent.seccion == "personal" else "/infraestructura"
        if clave in ALIAS_ALTA:
            url, endpoint = ALIAS_ALTA[clave]
        else:
            url, endpoint = f"{base}/{clave}/crear", f"gestion_{clave}_crear"
        app.add_url_rule(url, endpoint, crear, methods=["POST"])
        app.add_url_rule(f"{base}/{clave}/<int:id_registro>/editar", f"gestion_{clave}_editar",
                         editar, methods=["POST"])
    app.add_url_rule("/personal/horario/crear", "gestion_horario_crear", horario_guardar, methods=["POST"])
    app.add_url_rule("/personal/horario/<int:id_horario>/editar", "gestion_horario_editar",
                     horario_guardar, methods=["POST"])
    app.add_url_rule("/personal/horario/<int:id_horario>/quitar", "gestion_horario_quitar",
                     horario_quitar, methods=["POST"])
    app.add_url_rule("/personal/horario/verificar", "gestion_horario_verificar", horario_verificar,
                     methods=["POST"])
