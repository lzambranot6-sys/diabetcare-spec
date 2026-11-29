"""Prepara PostgreSQL para la suite de pruebas (orden correcto de migraciones)."""
if __package__ in (None, ""):  # ejecución directa (python datos/bd/prepare_test_env.py): carpetas del proyecto
    import sys as _sys, pathlib as _pl
    _sys.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))
    import _rutas  # noqa: E402,F401


import subprocess
import sys
from pathlib import Path

SCRIPTS = (
    "init_operativo.py",
    "init_seguridad.py",
    "init_suscripciones.py",
    "init_portal_paciente.py",
)


ROOT = Path(__file__).resolve().parents[2]


def main():
    for script in SCRIPTS:
        print(f"\n=== {script} ===")
        rc = subprocess.call([sys.executable, str(ROOT / script)], cwd=ROOT)
        if rc != 0:
            raise SystemExit(rc)
    print("\nOK entorno operativo listo para pytest.")


if __name__ == "__main__":
    main()
