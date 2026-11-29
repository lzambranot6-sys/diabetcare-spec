"""Reglas de ámbito (qué datos clínicos puede ver cada usuario). Fase 3.

Un solo lugar para la regla que antes estaba repetida, con variantes, en
muchas rutas de app.py (y ausente en algunas: /recetas no la aplicaba).

- admin: todo.
- analista (staff de la plataforma): lectura de todo.
- médico / admin de clínica: solo pacientes de su ámbito activo
  (user.id_clinica). Sin ámbito: nada.
- Pacientes sin clínica asignada: solo admin/analista (antes los veía
  cualquier médico por el patrón `if pac_clin and pac_clin != ...`).
- Cualquier otro rol: nada.

El ámbito activo (user.id_clinica) lo fija auth al cargar el usuario; con el
modelo de consultorios independientes (pg_004) puede ser una institución
afiliada o el consultorio propio (ver espacios.py).
"""

from __future__ import annotations


def es_global(user) -> bool:
    return bool(getattr(user, "is_admin", False)) or bool(
        getattr(user, "has_role", lambda *_: False)("analista")
        and not (getattr(user, "roles", set()) & {"medico", "admin_clinica"})
    )


def clinica_visible(user, id_clinica) -> bool:
    """¿Puede `user` ver datos de la clínica/espacio `id_clinica`?"""
    if getattr(user, "is_admin", False):
        return True
    roles = set(getattr(user, "roles", set()) or ())
    if roles & {"medico", "admin_clinica"}:
        propio = getattr(user, "id_clinica", 0) or 0
        return bool(propio) and id_clinica is not None and int(id_clinica) == int(propio)
    if "analista" in roles:
        return True
    return False


def paciente_visible(user, id_clinica_paciente) -> bool:
    """Igual que clinica_visible, pero un paciente sin clínica solo lo ve el
    personal global (admin / analista)."""
    if id_clinica_paciente is None:
        return getattr(user, "is_admin", False) or "analista" in set(getattr(user, "roles", ()) or ())
    return clinica_visible(user, id_clinica_paciente)


def paciente_en_ambito(cur, user, id_paciente, solo_activos: bool = True) -> bool:
    """Comprueba en PostgreSQL que el paciente existe y está en el ámbito."""
    sql = "SELECT id_clinica FROM pacientes WHERE id_paciente = %s"
    if solo_activos:
        sql += " AND activo = TRUE"
    cur.execute(sql, (int(id_paciente),))
    fila = cur.fetchone()
    return bool(fila) and paciente_visible(user, fila[0])
