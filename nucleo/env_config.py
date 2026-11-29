"""Configuración desde variables de entorno (archivo .env local).

El repositorio es PÚBLICO: ningún secreto debe tener valor por defecto en el
código. Los secretos se definen en `.env` (ignorado por git); la lista
completa de variables está en `.env.example`.

- `requerir(nombre)`: variable obligatoria. Si no existe, lanza ConfigError
  con un mensaje claro (la app NO arranca con contraseñas inventadas).
- `opcional(nombre, defecto)`: variables no sensibles (host, puerto, flags).

Las variables ya definidas en el entorno del sistema tienen prioridad sobre
`.env` (override=False). Con DIABETCARE_NO_DOTENV=1 no se lee `.env`
(se usa en pruebas aisladas para no tocar las bases reales).
"""

import os
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # python-dotenv no instalado: solo variables del sistema
    load_dotenv = None

ROOT = Path(__file__).resolve().parents[1]  # raíz del proyecto (donde está .env)
ENV_FILE = ROOT / ".env"

_cargado = False


class ConfigError(RuntimeError):
    """Falta una variable de entorno obligatoria."""


def cargar_env() -> None:
    """Carga `.env` una sola vez (idempotente)."""
    global _cargado
    if _cargado:
        return
    _cargado = True
    if load_dotenv is None or os.getenv("DIABETCARE_NO_DOTENV") == "1":
        return
    if ENV_FILE.exists():
        load_dotenv(ENV_FILE, override=False)


def requerir(nombre: str) -> str:
    """Devuelve la variable obligatoria `nombre` o lanza ConfigError.

    Un valor vacío definido explícitamente se acepta (p. ej. una contraseña
    vacía en un PostgreSQL con autenticación 'trust').
    """
    cargar_env()
    if nombre not in os.environ:
        raise ConfigError(
            f"Falta la variable de entorno obligatoria {nombre}. "
            f"Defínela en {ENV_FILE.name} (ver .env.example)."
        )
    return os.environ[nombre]


def opcional(nombre: str, defecto: str | None = None) -> str | None:
    """Variable no sensible con valor por defecto."""
    cargar_env()
    return os.getenv(nombre, defecto)


def variable_password_demo(usuario: str) -> str:
    """Nombre de la variable con la contraseña del usuario demo `usuario`."""
    return f"DEMO_{usuario.upper()}_PASSWORD"


def password_demo(usuario: str) -> str:
    """Contraseña del usuario demo (scripts de semilla init_*.py)."""
    valor = requerir(variable_password_demo(usuario))
    if not valor:
        raise ConfigError(f"{variable_password_demo(usuario)} está vacía en .env.")
    return valor


def verificar_passwords_demo(*usuarios: str) -> None:
    """Falla ANTES de tocar la BD si falta alguna contraseña demo."""
    faltan = []
    for u in usuarios:
        try:
            password_demo(u)
        except ConfigError:
            faltan.append(variable_password_demo(u))
    if faltan:
        raise ConfigError(
            "Faltan contraseñas demo en .env (ver .env.example): " + ", ".join(faltan)
        )


def flag(nombre: str, defecto: bool = False) -> bool:
    """Interpreta 1/true/yes/si/on como verdadero."""
    valor = opcional(nombre)
    if valor is None or valor.strip() == "":
        return defecto
    return valor.strip().lower() in {"1", "true", "yes", "si", "sí", "on"}
