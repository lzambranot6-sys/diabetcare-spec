"""Médicos independientes y afiliaciones a instituciones (Fase 3, opción B).

Modelo (migración pg_004_espacios):
  - clinicas.tipo = 'institucion' | 'consultorio_independiente'. El consultorio
    es el espacio PRIVADO de un médico (id_medico_titular): internamente es una
    fila de clinicas, así todo el aislamiento por id_clinica (17 tablas PG y
    ClickHouse) lo cubre sin cambiar consultas; ante el usuario se presenta
    como "consultorio", nunca como clínica u hospital.
  - clinica_medico: afiliaciones con estado. Solo las 'aprobada' dan acceso.

Ámbito activo: el usuario trabaja en UN espacio a la vez (user.id_clinica).
Se elige entre sus espacios permitidos (consultorio propio + instituciones
con afiliación aprobada); la elección se guarda en la sesión y se REVALIDA en
cada petición (si se revoca una afiliación, deja de tener acceso en la
siguiente petición).

Compatibilidad: si pg_004 no está aplicada, modelo_activo() es False y todo
funciona como antes (un médico = su medicos.id_clinica).
"""

from __future__ import annotations

from dataclasses import dataclass

CLAVE_SESION = "ambito_clinica"
TIPO_INSTITUCION = "institucion"
TIPO_CONSULTORIO = "consultorio_independiente"
ESTADOS = ("pendiente", "aprobada", "rechazada", "revocada")


@dataclass(frozen=True)
class Espacio:
    id_clinica: int
    nombre: str
    tipo: str

    @property
    def es_consultorio(self) -> bool:
        return self.tipo == TIPO_CONSULTORIO

    @property
    def etiqueta(self) -> str:
        return "Mi consultorio" if self.es_consultorio else self.nombre


def modelo_activo(cur) -> bool:
    """¿Está aplicada pg_004? (consulta de catálogo, nunca falla)."""
    cur.execute(
        "SELECT to_regclass('public.clinica_medico') IS NOT NULL AND EXISTS ("
        " SELECT 1 FROM information_schema.columns"
        " WHERE table_schema = 'public' AND table_name = 'clinicas' AND column_name = 'tipo')"
    )
    return bool(cur.fetchone()[0])


def espacios_permitidos(cur, roles, id_medico: int, id_clinica_usuario: int) -> list[Espacio]:
    """Espacios en los que el usuario puede trabajar (modelo activo)."""
    roles = set(roles or ())
    if "medico" in roles and id_medico:
        cur.execute(
            """
            SELECT c.id_clinica, c.nombre, c.tipo
            FROM clinicas c
            WHERE c.activa IS NOT FALSE AND (
                (c.tipo = 'consultorio_independiente' AND c.id_medico_titular = %(m)s)
                OR (c.tipo = 'institucion' AND EXISTS (
                    SELECT 1 FROM clinica_medico cm
                    WHERE cm.id_clinica = c.id_clinica AND cm.id_medico = %(m)s
                      AND cm.estado = 'aprobada')))
            ORDER BY (c.tipo = 'consultorio_independiente') DESC, c.nombre
            """,
            {"m": int(id_medico)},
        )
        return [Espacio(int(r[0]), r[1], r[2]) for r in cur.fetchall()]
    if "admin_clinica" in roles and id_clinica_usuario:
        # El admin de una institución administra solo esa institución.
        cur.execute(
            "SELECT id_clinica, nombre, tipo FROM clinicas "
            "WHERE id_clinica = %s AND tipo = 'institucion' AND activa IS NOT FALSE",
            (int(id_clinica_usuario),),
        )
        return [Espacio(int(r[0]), r[1], r[2]) for r in cur.fetchall()]
    return []


def resolver_activo(permitidos: list[Espacio], preferido, por_defecto) -> Espacio | None:
    """Ámbito activo: el elegido en sesión si sigue permitido; si no, el de
    siempre del usuario si está permitido; si no, el primero; si no hay, None."""
    ids = {e.id_clinica: e for e in permitidos}
    for candidato in (preferido, por_defecto):
        try:
            if candidato is not None and int(candidato) in ids:
                return ids[int(candidato)]
        except (TypeError, ValueError):
            pass
    return permitidos[0] if permitidos else None


def preferido_en_sesion():
    try:
        from flask import has_request_context, session

        return session.get(CLAVE_SESION) if has_request_context() else None
    except Exception:
        return None


# ---------------------------------------------------------------- escrituras
def marcar_consultorio(cur, id_clinica: int, id_medico: int) -> None:
    """Convierte la fila recién creada por /registro en el consultorio del
    médico y registra su vínculo (aprobado de origen 'registro')."""
    cur.execute(
        "UPDATE clinicas SET tipo = 'consultorio_independiente', id_medico_titular = %s "
        "WHERE id_clinica = %s",
        (int(id_medico), int(id_clinica)),
    )
    cur.execute(
        "INSERT INTO clinica_medico (id_clinica, id_medico, estado, origen, resuelto_en) "
        "VALUES (%s, %s, 'aprobada', 'registro', NOW()) ON CONFLICT DO NOTHING",
        (int(id_clinica), int(id_medico)),
    )


class AfiliacionNoPermitida(Exception):
    pass


VARIABLE_EXCLUIDAS = "AFILIACION_EXCLUIR_CLINICAS"


def clinicas_excluidas() -> set[int]:
    """Instituciones que NO admiten solicitudes de afiliación por ahora
    (p. ej. la 6 mientras se verifica si es un consultorio). Se configura con
    AFILIACION_EXCLUIR_CLINICAS="6,7"; no modifica datos y se revierte
    quitando la variable."""
    import os

    valor = os.getenv(VARIABLE_EXCLUIDAS, "")
    return {int(x) for x in valor.replace(";", ",").split(",") if x.strip().isdigit()}


def instituciones_disponibles(cur, id_medico: int) -> list[tuple[int, str, str]]:
    """Instituciones activas a las que el médico aún no está afiliado ni ha
    pedido afiliarse (id, nombre, ciudad). Nunca lista consultorios."""
    cur.execute(
        """
        SELECT c.id_clinica, c.nombre, COALESCE(c.ciudad, '')
        FROM clinicas c
        WHERE c.tipo = 'institucion' AND c.activa IS NOT FALSE
          AND NOT (c.id_clinica = ANY(%s))
          AND NOT (c.nombre ILIKE 'Consultorio de %%' OR lower(btrim(c.ciudad)) = 'online')
          AND NOT EXISTS (SELECT 1 FROM clinica_medico cm
                          WHERE cm.id_clinica = c.id_clinica AND cm.id_medico = %s
                            AND cm.estado IN ('pendiente', 'aprobada'))
        ORDER BY c.nombre
        """,
        (sorted(clinicas_excluidas()), int(id_medico)),
    )
    return [(int(r[0]), r[1], r[2]) for r in cur.fetchall()]


def solicitar(cur, id_medico: int, id_clinica: int, id_usuario: int) -> None:
    if int(id_clinica) in clinicas_excluidas():
        raise AfiliacionNoPermitida("Esa institución no admite solicitudes de afiliación por ahora.")
    cur.execute("SELECT tipo, activa FROM clinicas WHERE id_clinica = %s", (int(id_clinica),))
    fila = cur.fetchone()
    if not fila or fila[0] != TIPO_INSTITUCION or fila[1] is False:
        raise AfiliacionNoPermitida("Solo se puede solicitar afiliación a una institución activa.")
    cur.execute(
        """
        INSERT INTO clinica_medico (id_clinica, id_medico, estado, origen, solicitado_por, solicitado_en)
        VALUES (%s, %s, 'pendiente', 'solicitud', %s, NOW())
        ON CONFLICT (id_clinica, id_medico) DO UPDATE
          SET estado = 'pendiente', origen = 'solicitud', solicitado_por = EXCLUDED.solicitado_por,
              solicitado_en = NOW(), resuelto_por = NULL, resuelto_en = NULL
          WHERE clinica_medico.estado IN ('rechazada', 'revocada')
        """,
        (int(id_clinica), int(id_medico), int(id_usuario)),
    )
    if cur.rowcount == 0:
        raise AfiliacionNoPermitida("Ya tienes una solicitud pendiente o una afiliación activa ahí.")


def puede_resolver(user, id_clinica: int) -> bool:
    """Aprueba/rechaza/revoca: el admin global, o el admin de ESA institución
    (con ella como ámbito activo)."""
    if getattr(user, "is_admin", False):
        return True
    return (getattr(user, "is_admin_clinica", False)
            and int(getattr(user, "id_clinica", 0) or 0) == int(id_clinica))


TRANSICIONES = {
    "aprobar": ({"pendiente"}, "aprobada"),
    "rechazar": ({"pendiente"}, "rechazada"),
    "revocar": ({"aprobada"}, "revocada"),
}


def resolver(cur, user, id_clinica: int, id_medico: int, accion: str) -> str:
    if accion not in TRANSICIONES:
        raise AfiliacionNoPermitida("Acción no válida.")
    if not puede_resolver(user, id_clinica):
        raise AfiliacionNoPermitida("No puedes gestionar afiliaciones de esa institución.")
    desde, hacia = TRANSICIONES[accion]
    cur.execute(
        "SELECT cm.estado, c.tipo FROM clinica_medico cm JOIN clinicas c USING (id_clinica) "
        "WHERE cm.id_clinica = %s AND cm.id_medico = %s",
        (int(id_clinica), int(id_medico)),
    )
    fila = cur.fetchone()
    if not fila or fila[0] not in desde:
        raise AfiliacionNoPermitida("La afiliación no está en un estado que permita esa acción.")
    if fila[1] != TIPO_INSTITUCION:
        raise AfiliacionNoPermitida("El consultorio de un médico no admite afiliaciones.")
    cur.execute(
        "UPDATE clinica_medico SET estado = %s, resuelto_por = %s, resuelto_en = NOW() "
        "WHERE id_clinica = %s AND id_medico = %s",
        (hacia, int(user.id_usuario), int(id_clinica), int(id_medico)),
    )
    return hacia


def afiliaciones_de_medico(cur, id_medico: int) -> list[tuple]:
    cur.execute(
        """
        SELECT c.id_clinica, c.nombre, cm.estado, cm.origen, cm.solicitado_en, cm.resuelto_en
        FROM clinica_medico cm JOIN clinicas c USING (id_clinica)
        WHERE cm.id_medico = %s AND c.tipo = 'institucion'
        ORDER BY cm.solicitado_en DESC
        """,
        (int(id_medico),),
    )
    return cur.fetchall()


def afiliaciones_para_resolver(cur, user) -> list[tuple]:
    """Solicitudes y afiliaciones visibles para quien las gestiona."""
    sql = """
        SELECT cm.id_clinica, c.nombre, cm.id_medico, m.nombre, m.especialidad,
               cm.estado, cm.solicitado_en
        FROM clinica_medico cm
        JOIN clinicas c USING (id_clinica)
        JOIN medicos m ON m.id_medico = cm.id_medico
        WHERE c.tipo = 'institucion' AND cm.estado IN ('pendiente', 'aprobada')
    """
    params: list = []
    if not getattr(user, "is_admin", False):
        sql += " AND cm.id_clinica = %s"
        params.append(int(getattr(user, "id_clinica", 0) or 0))
    sql += " ORDER BY (cm.estado = 'pendiente') DESC, c.nombre, m.nombre"
    cur.execute(sql, params)
    return cur.fetchall()


def condicion_instituciones(cur) -> str:
    """Fragmento SQL para listar solo instituciones (los consultorios no se
    muestran como clínicas). Vacío si pg_004 no está aplicada."""
    return " AND tipo = 'institucion'" if modelo_activo(cur) else ""


def ids_por_clasificar(cur) -> set[int]:
    """Instituciones que por sus datos parecen el consultorio privado de un
    médico (nombre «Consultorio de …» o ciudad «Online», el valor que ponía el
    registro antiguo) pero siguen marcadas como 'institucion' porque nadie las
    ha reclasificado. No se modifican: solo se dejan fuera de las listas donde
    otros médicos o el personal podrían elegirlas, hasta que el propietario
    decida (ver migraciones/propuestas/)."""
    if not modelo_activo(cur):
        return set()
    cur.execute(
        "SELECT id_clinica FROM clinicas WHERE tipo = 'institucion' "
        "AND (nombre ILIKE 'Consultorio de %' OR lower(btrim(ciudad)) = 'online')"
    )
    return {int(r[0]) for r in cur.fetchall()}


def ubicacion_legible(ciudad: str | None) -> str:
    """Cómo mostrar `clinicas.ciudad` sin presentar «Online» como una ciudad.
    No cambia el dato guardado."""
    c = (ciudad or "").strip()
    if not c:
        return "Sin ciudad registrada"
    if c.lower() == "online":
        return "Sin sede física registrada (atención en línea)"
    return c


CATEGORIAS = {
    "institucion": "Institución",
    "por_clasificar": "Pendiente de clasificar",
    "consultorio": "Consultorio independiente",
}


def clasificar(cur) -> dict[int, str]:
    """Categoría de cada clínica para presentarla: institución real,
    consultorio independiente o «pendiente de clasificar» (parece un
    consultorio pero sigue marcada como institución)."""
    if not modelo_activo(cur):
        cur.execute("SELECT id_clinica FROM clinicas")
        return {int(r[0]): "institucion" for r in cur.fetchall()}
    por_clasificar = ids_por_clasificar(cur)
    cur.execute("SELECT id_clinica, tipo FROM clinicas")
    out = {}
    for idc, tipo in cur.fetchall():
        if tipo == TIPO_CONSULTORIO:
            out[int(idc)] = "consultorio"
        elif int(idc) in por_clasificar:
            out[int(idc)] = "por_clasificar"
        else:
            out[int(idc)] = "institucion"
    return out
