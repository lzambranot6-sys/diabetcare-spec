"""Menú lateral agrupado por propósito y por rol (Fase 3 · mejora visual).

Parte de `user.modulos` (módulos con permiso *_LEER, ya filtrados por rol y
licencia en auth.py) y añade solo pantallas que el servidor ya permite a ese
rol, para que ningún enlace lleve a un rechazo. No concede accesos: cada
ruta conserva su propia comprobación.
"""

from __future__ import annotations

# código -> (etiqueta, ruta, icono Lucide, grupo)
ITEMS = {
    "dashboard": ("Inicio", "/", "layout-dashboard", "inicio"),
    "pacientes": ("Pacientes", "/pacientes", "users", "pacientes"),
    "citas": ("Citas y agenda", "/citas", "calendar-days", "pacientes"),
    "historias": ("Historias clínicas", "/historias", "folder-heart", "pacientes"),
    "recetas": ("Recetas", "/recetas", "pill", "clinica"),
    "derivaciones": ("Derivaciones", "/derivaciones", "send", "clinica"),
    "laboratorio": ("Laboratorio", "/laboratorio", "flask-conical", "clinica"),
    "informes": ("Informes", "/informes", "file-text", "analisis"),
    "analisis": ("Análisis por paciente", "/analisis", "activity", "analisis"),
    "registros": ("Registros analíticos", "/registros", "database", "analisis"),
    "indicadores": ("Indicadores", "/indicadores", "gauge", "analisis"),
    "dimensiones": ("Dimensiones", "/dimensiones", "boxes", "analisis"),
    "clinicas": ("Instituciones", "/clinicas", "building-2", "gestion"),
    "medicos": ("Médicos", "/medicos", "stethoscope", "gestion"),
    "afiliaciones": ("Afiliaciones", "/afiliaciones", "link", "gestion"),
    "infraestructura": ("Infraestructura", "/infraestructura", "hospital", "gestion"),
    "personal": ("Personal", "/personal", "id-card", "gestion"),
    "seguros": ("Seguros y facturas", "/seguros", "shield-check", "gestion"),
    "suscripciones": ("Suscripción", "/suscripciones", "credit-card", "gestion"),
    "usuarios": ("Usuarios", "/usuarios", "user-cog", "admin"),
    "roles": ("Roles y permisos", "/roles", "key-round", "admin"),
    "auditoria": ("Auditoría", "/auditoria", "scroll-text", "admin"),
    "catalogos": ("Catálogos", "/catalogos", "list", "analisis"),
}

GRUPOS = [
    ("inicio", None),
    ("pacientes", "Pacientes y agenda"),
    ("clinica", "Atención clínica"),
    ("analisis", "Análisis e informes"),
    ("gestion", "Gestión"),
    ("admin", "Administración"),
]

PORTAL = [
    ("Inicio", "/mi-salud", "house"),
    ("Mis citas", "/mi-salud/citas", "calendar-days"),
    ("Diagnósticos", "/mi-salud/diagnosticos", "clipboard-list"),
    ("Derivaciones", "/mi-salud/derivaciones", "send"),
    ("Recetas", "/mi-salud/recetas", "pill"),
    ("Notificaciones", "/mi-salud/notificaciones", "bell"),
]

# Pantallas sin fila en `modulo` que el servidor ya permite a cada rol.
EXTRAS_POR_ROL = {
    "admin": {"informes", "indicadores", "auditoria", "usuarios", "roles", "catalogos",
              "dimensiones", "personal", "seguros", "afiliaciones"},
    "analista": {"indicadores", "catalogos", "dimensiones"},
    "medico": {"historias", "afiliaciones", "recetas"},
    "admin_clinica": {"afiliaciones", "personal"},
}


def es_solo_paciente(user) -> bool:
    roles = set(getattr(user, "roles", ()) or ())
    return "paciente" in roles and not (roles & {"admin", "admin_clinica", "medico", "analista"})


def _activo(ruta: str, path: str) -> bool:
    if ruta in ("/", "/mi-salud"):
        return path == ruta
    return path == ruta or path.startswith(ruta + "/")


def construir(user, path: str) -> dict:
    """{"inicio": ruta, "grupos": [{"titulo", "items": [{nombre, ruta, icono, activo}]}],
    "bloqueados": [...]}"""
    if es_solo_paciente(user):
        items = [{"nombre": n, "ruta": r, "icono": i, "activo": _activo(r, path)}
                 for n, r, i in PORTAL]
        return {"inicio": "/mi-salud", "grupos": [{"titulo": "Mi salud", "items": items}],
                "bloqueados": []}
    roles = set(getattr(user, "roles", ()) or ())
    codigos = {m.get("codigo") for m in (getattr(user, "modulos", None) or [])}
    for rol, extra in EXTRAS_POR_ROL.items():
        if rol in roles:
            codigos |= extra
    if getattr(user, "has_perm", None) and user.has_perm("suscripciones", "LEER"):
        codigos.add("suscripciones")
    codigos.discard("portal_paciente")
    grupos = []
    for clave, titulo in GRUPOS:
        items = [
            {"nombre": n, "ruta": r, "icono": i, "activo": _activo(r, path)}
            for cod, (n, r, i, g) in ITEMS.items() if g == clave and cod in codigos
        ]
        if items:
            grupos.append({"titulo": titulo, "items": items})
    bloqueados = [
        {"nombre": ITEMS.get(m.get("codigo"), (m.get("nombre"),))[0], "ruta": "/suscripciones"}
        for m in (getattr(user, "modulos_bloqueados", None) or [])
    ]
    return {"inicio": "/", "grupos": grupos, "bloqueados": bloqueados}


def etiqueta_roles(user) -> str:
    nombres = {"admin": "Administración global", "admin_clinica": "Administración de clínica",
               "medico": "Médico", "analista": "Analista", "paciente": "Paciente"}
    roles = set(getattr(user, "roles", ()) or ())
    orden = ["admin", "admin_clinica", "medico", "analista", "paciente"]
    return " · ".join(nombres[r] for r in orden if r in roles) or "Sin rol"
