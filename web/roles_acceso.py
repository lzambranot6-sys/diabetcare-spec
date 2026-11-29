"""Qué puede HACER cada rol (Fase 3 · roles y acciones reales).

`ambitos.py` decide qué datos se VEN; este módulo decide qué ACCIONES se
pueden ejecutar. Las reglas se aplican en el servidor (decoradores y
comprobaciones), no solo ocultando botones.

Roles:
- admin (administrador global): usuarios, roles, permisos, instituciones,
  configuración y supervisión. Puede CONSULTAR para supervisar, pero no
  realiza actos clínicos (recetar, diagnosticar, derivar, atender citas,
  registrar resultados, crear o editar pacientes con datos clínicos, agendar
  o cerrar citas).
- admin_clinica: administra SU institución: agenda (crear citas, cancelar y
  marcar inasistencia), afiliaciones, suscripción e informes de su clínica.
  No atiende citas ni realiza actos clínicos.
- medico: atención clínica de los pacientes de su ámbito y su propia agenda.
- analista: solo lectura de datos e informes de su ámbito.
- paciente: solo consulta su portal; no cambia citas.

Varios roles: se suman las capacidades. Un acto clínico exige el rol médico
y se ejecuta en "modo clínico": durante esa petición el usuario NO se trata
como administrador global (ver auth.User.is_admin), así que alguien con
admin + médico actúa solo dentro de su ámbito de médico.
"""

from __future__ import annotations

from functools import wraps

from flask import flash, g, has_app_context, redirect, request, url_for
from flask_login import current_user

MENSAJE_NO_CLINICO = (
    "Esta acción es clínica y la realiza el médico tratante. Tu rol permite "
    "consultarla, pero no ejecutarla."
)
MENSAJE_SIN_AMBITO = (
    "Tu cuenta de médico no tiene un espacio de trabajo activo; no puede "
    "realizar acciones clínicas todavía."
)

# Estados de cita que puede fijar cada rol.
#   Programada (PROG) → Confirmada (CONF): el paciente confirmó que vendrá.
#   PROG/CONF → Atendida (ATEN): la consulta ocurrió (solo el médico de la cita).
#   PROG/CONF → No asistió (NOAS) o Cancelada (CANC).
# Atendida, No asistió y Cancelada son finales. El paciente solo consulta.
ESTADOS_CITA_MEDICO = frozenset({"CONF", "ATEN", "NOAS", "CANC"})
ESTADOS_CITA_ADMIN_CLINICA = frozenset({"CONF", "NOAS", "CANC"})
TRANSICIONES_CITA = {"CONF": {"PROG"}, "ATEN": {"PROG", "CONF"},
                     "NOAS": {"PROG", "CONF"}, "CANC": {"PROG", "CONF"}}
# Solo se registra asistencia (o inasistencia) cuando la cita ya llegó.
REQUIEREN_FECHA_LLEGADA = frozenset({"ATEN", "NOAS"})


def modo_clinico_activo() -> bool:
    return bool(has_app_context() and g.get("modo_clinico"))


def puede_actuar_como_medico(user) -> bool:
    """Rol médico, médico vinculado y un espacio de trabajo activo."""
    roles = set(getattr(user, "roles", ()) or ())
    return ("medico" in roles and bool(getattr(user, "id_medico", 0))
            and bool(getattr(user, "id_clinica", 0)))


def es_admin_global(user) -> bool:
    return "admin" in set(getattr(user, "roles", ()) or ())


def es_admin_clinica(user) -> bool:
    roles = set(getattr(user, "roles", ()) or ())
    return "admin_clinica" in roles and bool(getattr(user, "id_clinica", 0))


def puede_gestionar_agenda(user) -> bool:
    """Crear citas o cambiar su estado (médico o administrador de clínica)."""
    return puede_actuar_como_medico(user) or es_admin_clinica(user)


def _volver():
    destino = request.referrer or ""
    if destino.startswith(request.host_url):
        return redirect(destino)
    return redirect(url_for("index"))


def clinico_required(f):
    """Acto clínico: solo médico con ámbito, y en modo clínico."""

    @wraps(f)
    def wrapped(*args, **kwargs):
        if not current_user.is_authenticated:
            return redirect(url_for("login", next=request.url))
        if "medico" not in current_user.roles:
            flash(MENSAJE_NO_CLINICO, "error")
            return _volver()
        if not puede_actuar_como_medico(current_user):
            flash(MENSAJE_SIN_AMBITO, "error")
            return _volver()
        g.modo_clinico = True
        try:
            return f(*args, **kwargs)
        finally:
            g.modo_clinico = False

    return wrapped


def agenda_required(f):
    """Gestión de agenda: médico (su agenda) o admin de clínica (su clínica)."""

    @wraps(f)
    def wrapped(*args, **kwargs):
        if not current_user.is_authenticated:
            return redirect(url_for("login", next=request.url))
        if not puede_gestionar_agenda(current_user):
            flash("Solo el médico o la administración de la clínica pueden gestionar citas.",
                  "error")
            return _volver()
        # El médico gestiona su agenda en modo clínico (sin privilegios de admin).
        g.modo_clinico = puede_actuar_como_medico(current_user)
        try:
            return f(*args, **kwargs)
        finally:
            g.modo_clinico = False

    return wrapped


def medico_trabaja_en(cur, id_medico: int, id_clinica: int) -> bool:
    """¿El médico trabaja en esa clínica (afiliación aprobada o asignación)?"""
    cur.execute(
        "SELECT 1 FROM medicos WHERE id_medico = %s AND id_clinica = %s "
        "AND activo IS NOT FALSE",
        (int(id_medico), int(id_clinica)),
    )
    if cur.fetchone():
        return True
    cur.execute("SELECT to_regclass('clinica_medico') IS NOT NULL")
    if not cur.fetchone()[0]:
        return False
    cur.execute(
        "SELECT 1 FROM clinica_medico WHERE id_medico = %s AND id_clinica = %s "
        "AND estado = 'aprobada'",
        (int(id_medico), int(id_clinica)),
    )
    return cur.fetchone() is not None


def capacidades(user) -> dict:
    """Banderas para plantillas: qué botones mostrar (el servidor vuelve a
    comprobar cada acción)."""
    clin = puede_actuar_como_medico(user)
    return {
        "clinico": clin,
        "agenda": clin or es_admin_clinica(user),
        "cerrar_cita_atendida": clin,
        "admin_global": es_admin_global(user),
        "admin_clinica": es_admin_clinica(user),
        "solo_lectura": not (clin or es_admin_clinica(user) or es_admin_global(user)),
    }


PERSONAL = frozenset({"admin", "admin_clinica", "medico", "analista"})


def personal_required(f):
    """Secciones del personal (no del portal del paciente)."""

    @wraps(f)
    def wrapped(*args, **kwargs):
        if not current_user.is_authenticated:
            return redirect(url_for("login", next=request.url))
        if not (set(current_user.roles) & PERSONAL):
            flash("Esta sección es para el personal de la clínica.", "error")
            return redirect(url_for("index"))
        return f(*args, **kwargs)

    return wrapped
