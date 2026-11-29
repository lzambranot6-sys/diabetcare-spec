"""Fase 2 · Tarea 8: los scripts destructivos no corren sobre una base no desechable."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

import guardia_bd

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("db", ["diabetcare_fase2_pruebas", "x_ensayo", "diabetcare-spec_pytest"])
def test_bases_desechables_permitidas(monkeypatch, db):
    monkeypatch.delenv(guardia_bd.VARIABLE, raising=False)
    guardia_bd.exigir_base_desechable({"dbname": db}, "prueba")


def test_base_real_bloqueada(monkeypatch):
    monkeypatch.delenv(guardia_bd.VARIABLE, raising=False)
    with pytest.raises(SystemExit, match="BLOQUEADO"):
        guardia_bd.exigir_base_desechable({"dbname": "diabetcare-spec"}, "prueba")


@pytest.mark.parametrize("valor", ["1", "true", "otra-base"])
def test_autorizacion_debe_nombrar_la_base(monkeypatch, valor):
    monkeypatch.setenv(guardia_bd.VARIABLE, valor)
    with pytest.raises(SystemExit):
        guardia_bd.exigir_base_desechable({"dbname": "diabetcare-spec"}, "prueba")


def test_autorizacion_explicita(monkeypatch):
    monkeypatch.setenv(guardia_bd.VARIABLE, "diabetcare-spec")
    guardia_bd.exigir_base_desechable({"dbname": "diabetcare-spec"}, "prueba")


@pytest.mark.skipif(os.getenv("DIABETCARE_PRUEBAS_AISLADAS") != "1",
                    reason="Ejecutar con: python scripts/pruebas_aisladas.py")
@pytest.mark.parametrize("script", ["init_operativo.py", "init_hospital.py", "prune_pg.py", "load_csv.py"])
def test_scripts_se_detienen_antes_de_conectar(script):
    env = {k: v for k, v in os.environ.items() if k != guardia_bd.VARIABLE}
    env.update(DB_NAME="diabetcare-spec", DB_PORT="1", PYTHONIOENCODING="utf-8")
    for k in ("DEMO_ADMIN_PASSWORD", "DEMO_MEDICO_PASSWORD", "DEMO_ANALISTA_PASSWORD",
              "DEMO_JEFE_PASSWORD", "DEMO_CLINICA_PASSWORD", "DEMO_PACIENTE_PASSWORD"):
        env[k] = "ficticia"
    r = subprocess.run([sys.executable, str(ROOT / "datos" / "bd" / script)], cwd=ROOT, env=env,
                       capture_output=True, text=True, timeout=120, encoding="utf-8")
    salida = r.stdout + r.stderr
    assert r.returncode != 0
    assert "BLOQUEADO" in salida, salida[-500:]
    assert "conectar" not in salida.lower() and "connection" not in salida.lower()
