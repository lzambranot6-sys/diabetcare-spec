"""Estado real de las sesiones de usuario (Fase 3 · auditoría).

Una fila de `sesiones_usuario` puede estar:
  - vigente : activa y aún no alcanzó `expira_en`.
  - vencida : nadie la cerró, pero pasó `expira_en` (8 h). Ya NO da acceso
              (`_session_is_active` exige `expira_en > NOW()`); antes se
              contaba como "activa" y por eso la pantalla mostraba de más.
  - cerrada : `activa = FALSE`. Si hay un evento FORZAR_LOGOUT para esa
              sesión fue un cierre forzado por un administrador; si no, el
              usuario salió (o se cerró al revocar su acceso).

Toda la clasificación se hace en SQL con el reloj de la base (`NOW()`), el
mismo que escribe `inicio` y `expira_en`; así no influye la zona horaria del
proceso Python ni la del navegador. Las filas nunca se modifican al leerlas:
ver el estado no cierra ni borra sesiones.
"""

from __future__ import annotations

ESTADOS = ("vigente", "vencida", "cerrada")
ETIQUETAS = {
    "vigente": "Vigente",
    "vencida": "Vencida sin cerrar",
    "cerrada": "Cerrada por el usuario",
    "forzada": "Cerrada por un administrador",
}
DURACION_HORAS = 8  # coincide con PERMANENT_SESSION_LIFETIME y _iniciar_sesion

# Expiración efectiva: filas antiguas sin expira_en vencen a las 8 h de inicio.
_EXPIRA = f"COALESCE(s.expira_en, s.inicio + INTERVAL '{DURACION_HORAS} hours')"

SQL_ESTADO = f"""
    CASE
      WHEN s.activa IS NOT TRUE THEN
        CASE WHEN EXISTS (
            SELECT 1 FROM auditoria_log a
            WHERE a.accion = 'FORZAR_LOGOUT' AND a.tabla_afectada = 'sesiones_usuario'
              AND a.id_registro = s.id_sesion::text)
        THEN 'forzada' ELSE 'cerrada' END
      WHEN {_EXPIRA} > NOW() THEN 'vigente'
      ELSE 'vencida'
    END
"""

# Condición SQL de cada filtro (sobre el alias s).
FILTROS = {
    "vigente": f"s.activa IS TRUE AND {_EXPIRA} > NOW()",
    "vencida": f"s.activa IS TRUE AND {_EXPIRA} <= NOW()",
    "cerrada": "s.activa IS NOT TRUE",
    "todas": "TRUE",
}


def dispositivo(user_agent: str | None) -> str:
    """Resumen legible del navegador y sistema (sin guardar nada nuevo)."""
    ua = (user_agent or "").lower()
    if not ua:
        return "Desconocido"
    if "python-requests" in ua or "curl" in ua or "httpx" in ua:
        return "Script o herramienta automática"
    nav = ("Edge" if "edg/" in ua else "Chrome" if "chrome" in ua
           else "Firefox" if "firefox" in ua else "Safari" if "safari" in ua else "Navegador")
    so = ("Android" if "android" in ua else "iPhone/iPad" if "iphone" in ua or "ipad" in ua
          else "Windows" if "windows" in ua else "macOS" if "mac os" in ua
          else "Linux" if "linux" in ua else "")
    headless = " (automatizado)" if "headless" in ua else ""
    return f"{nav}{' · ' + so if so else ''}{headless}"


def resumen(cur) -> dict:
    """Contadores por estado (una sola consulta, mismo reloj)."""
    cur.execute(
        f"""
        SELECT
          COUNT(*) FILTER (WHERE {FILTROS['vigente']}),
          COUNT(DISTINCT s.id_usuario) FILTER (WHERE {FILTROS['vigente']}),
          COUNT(*) FILTER (WHERE {FILTROS['vencida']}),
          COUNT(*) FILTER (WHERE {FILTROS['cerrada']}),
          COUNT(*)
        FROM sesiones_usuario s
        """
    )
    v, u, venc, cerr, total = cur.fetchone()
    return {"vigentes": v, "usuarios_vigentes": u, "vencidas": venc,
            "cerradas": cerr, "total": total}


def listar(cur, filtro: str, token_hash_actual: str | None, limite: int = 200,
           busqueda: str = "") -> list[dict]:
    cond = FILTROS.get(filtro, FILTROS["vigente"])
    params: list = [token_hash_actual or ""]
    extra = ""
    if busqueda:
        extra = " AND (u.username ILIKE %s OR u.nombre ILIKE %s OR s.ip_address ILIKE %s)"
        like = f"%{busqueda}%"
        params += [like, like, like]
    params.append(int(limite))
    cur.execute(
        f"""
        SELECT s.id_sesion, u.username, u.nombre, s.ip_address, s.user_agent,
               s.inicio, {_EXPIRA} AS expira, s.fin, {SQL_ESTADO} AS estado,
               (s.token_hash = %s) AS es_actual
        FROM sesiones_usuario s
        JOIN usuarios u ON u.id_usuario = s.id_usuario
        WHERE {cond}{extra}
        ORDER BY s.inicio DESC
        LIMIT %s
        """,
        params,
    )
    filas = []
    for r in cur.fetchall():
        filas.append({
            "id": r[0], "username": r[1], "nombre": r[2], "ip": r[3],
            "dispositivo": dispositivo(r[4]), "inicio": r[5], "expira": r[6],
            "fin": r[7], "estado": r[8], "etiqueta": ETIQUETAS.get(r[8], r[8]),
            "actual": bool(r[9]),
        })
    return filas


def por_usuario(cur) -> list[dict]:
    """Sesiones de cada usuario por estado (para entender duplicados)."""
    cur.execute(
        f"""
        SELECT u.username, u.nombre,
               COUNT(*) FILTER (WHERE {FILTROS['vigente']}) AS vigentes,
               COUNT(*) FILTER (WHERE {FILTROS['vencida']}) AS vencidas,
               COUNT(*) FILTER (WHERE {FILTROS['cerrada']}) AS cerradas,
               MAX(s.inicio) AS ultimo_inicio
        FROM sesiones_usuario s
        JOIN usuarios u ON u.id_usuario = s.id_usuario
        GROUP BY u.username, u.nombre
        ORDER BY vigentes DESC, vencidas DESC, ultimo_inicio DESC
        """
    )
    return [
        {"username": r[0], "nombre": r[1], "vigentes": r[2], "vencidas": r[3],
         "cerradas": r[4], "ultimo_inicio": r[5]}
        for r in cur.fetchall()
    ]


def zona_horaria(cur) -> str:
    """Zona y desfase que usa la base para estas horas (p. ej. 'America/Cancun, UTC-05')."""
    cur.execute("SELECT current_setting('TimeZone'), to_char(NOW(), 'OF')")
    tz, off = cur.fetchone()
    return f"{tz}, UTC{off}"


def forzar_cierre(cur, id_sesion: int) -> tuple[str, int] | None:
    """Cierra una sesión VIGENTE de forma atómica. Devuelve (username, id_usuario)
    o None si ya no estaba vigente (cerrada, vencida o inexistente)."""
    cur.execute(
        f"""
        UPDATE sesiones_usuario s SET activa = FALSE, fin = NOW()
        FROM usuarios u
        WHERE s.id_sesion = %s AND u.id_usuario = s.id_usuario
          AND {FILTROS['vigente']}
        RETURNING u.username, u.id_usuario
        """,
        (int(id_sesion),),
    )
    r = cur.fetchone()
    return (r[0], r[1]) if r else None
