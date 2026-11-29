"""Utilidades de seguridad web (Fase 1).

Funciones puras o casi puras, fáciles de probar sin base de datos.
"""

from urllib.parse import urlsplit, urlunsplit

from flask import request


def destino_interno_seguro(destino, host_actual=None):
    """Devuelve una ruta interna segura para redirigir, o None.

    Acepta:
      - rutas relativas a la raíz: "/pacientes?page=2"
      - URLs absolutas http(s) del MISMO host (Flask-Login genera
        next=request.url, que es absoluta); se convierten en ruta relativa.
    Rechaza (devuelve None):
      - otros hosts: "https://evil.com", "//evil.com"
      - trucos de navegador: "/\\evil.com", "\\\\evil.com", espacios o
        caracteres de control al inicio, saltos de línea
      - esquemas peligrosos: "javascript:", "data:"
      - rutas relativas sin "/" inicial: "evil.com"
    """
    if not destino or not isinstance(destino, str):
        return None
    if destino != destino.strip():
        return None
    if "\\" in destino or any(ord(c) < 32 or ord(c) == 127 for c in destino):
        return None

    partes = urlsplit(destino)
    if partes.scheme or partes.netloc:
        if host_actual is None:
            try:
                host_actual = request.host
            except RuntimeError:  # fuera de un contexto de petición
                return None
        if partes.scheme not in ("http", "https"):
            return None
        if partes.netloc.lower() != (host_actual or "").lower():
            return None
        ruta = urlunsplit(("", "", partes.path or "/", partes.query, partes.fragment))
        return ruta if ruta.startswith("/") and not ruta.startswith("//") else None

    if not destino.startswith("/") or destino.startswith("//"):
        return None
    return destino


def peticion_json() -> bool:
    """¿La petición la hizo el código de la página (fetch) y espera JSON?
    Esas peticiones nunca deben recibir una redirección: fetch la seguiría y
    obtendría una página HTML con código 200 («respuesta inesperada»)."""
    from flask import request

    return bool(request.is_json or request.accept_mimetypes.best == "application/json"
                or request.headers.get("X-Requested-With") == "fetch")


def error_json(codigo: str, mensaje: str, estado: int):
    from flask import jsonify

    return jsonify({"ok": False, "codigo": codigo, "mensaje": mensaje}), estado
