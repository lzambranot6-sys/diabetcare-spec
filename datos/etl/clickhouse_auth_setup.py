"""Crea la tabla dim_usuario y usuarios demo para login con roles."""

import os
import sys

from werkzeug.security import generate_password_hash

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
    import _rutas  # noqa: E402,F401
from ch_config import get_ch_client
from env_config import password_demo, verificar_passwords_demo

# La contraseña (None aquí) se toma de DEMO_<USUARIO>_PASSWORD en .env.
USUARIOS = [
    (1, "admin", None, "admin", "Administrador del Sistema", 0),
    (2, "medico", None, "medico", "Dr. Carlos Pérez", 1),
    (3, "analista", None, "analista", "Analista de Datos", 0),
]


def get_client():
    return get_ch_client()


def crear_usuarios(client=None):
    client = client or get_client()
    print("🔐 Configurando tabla dim_usuario...")
    # Antes de borrar la tabla: falla si falta alguna contraseña demo.
    verificar_passwords_demo(*(u[1] for u in USUARIOS))

    client.command("DROP TABLE IF EXISTS diabetcare.dim_usuario")
    client.command("""
        CREATE TABLE diabetcare.dim_usuario (
            id_usuario     UInt32,
            username       String,
            password_hash  String,
            rol            String,
            nombre         String,
            id_clinica     UInt32
        ) ENGINE = MergeTree()
        ORDER BY id_usuario
    """)

    rows = [
        [
            uid,
            username,
            generate_password_hash(password_demo(username)),
            rol,
            nombre,
            id_clinica,
        ]
        for uid, username, _sin_password, rol, nombre, id_clinica in USUARIOS
    ]

    client.insert(
        "diabetcare.dim_usuario",
        rows,
        column_names=[
            "id_usuario",
            "username",
            "password_hash",
            "rol",
            "nombre",
            "id_clinica",
        ],
    )

    print("✅ dim_usuario creada con 3 usuarios demo:")
    print("   admin / (DEMO_ADMIN_PASSWORD)      → administrador")
    print("   medico / (DEMO_MEDICO_PASSWORD)    → médico (Clínica Central, id=1)")
    print("   analista / (DEMO_ANALISTA_PASSWORD) → analista (solo lectura)")


def main():
    crear_usuarios()


if __name__ == "__main__":
    main()
