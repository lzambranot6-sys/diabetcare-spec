"""Fase 2 · Tarea 5: generador de datos sintéticos coherente y acotado."""

from __future__ import annotations

import os
import sys
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "datos" / "etl"))

import generar_registros as gen  # noqa: E402  (importar no conecta a ClickHouse)

DIMS = {
    "generos": [1, 2],
    "ubicaciones": [1, 2, 3],
    "fumados": [1, 2],
    "anios": [(1, 2015), (2, 2016), (3, 2019), (7, 2022)],
    "medicos": [(1, 1), (2, 1), (3, 2), (6, 5)],
}


def test_year_e_id_anio_coherentes():
    c = gen.muestrear(2000, DIMS, np.random.default_rng(1))
    pares = set(zip(c["id_anio"].tolist(), c["year"].tolist()))
    assert pares <= set(DIMS["anios"])


def test_medico_pertenece_a_su_clinica():
    c = gen.muestrear(2000, DIMS, np.random.default_rng(1))
    pares = set(zip(c["id_medico"].tolist(), c["id_clinica"].tolist()))
    assert pares <= set(DIMS["medicos"])


def test_semilla_reproducible_y_por_defecto_aleatoria():
    a = gen.muestrear(50, DIMS, np.random.default_rng(7))
    b = gen.muestrear(50, DIMS, np.random.default_rng(7))
    assert all((a[k] == b[k]).all() for k in a)
    c = gen.muestrear(50, DIMS, np.random.default_rng(None))
    d = gen.muestrear(50, DIMS, np.random.default_rng(None))
    assert not (c["age"] == d["age"]).all()


def test_rangos_y_derivados():
    c = gen.muestrear(5000, DIMS, np.random.default_rng(3))
    assert c["age"].min() >= 1 and c["age"].max() <= 90
    assert set(c["diabetes"].tolist()) <= {0, 1}
    diab = (c["hba1c_level"] >= 6.5) | (c["blood_glucose_level"] >= 126)
    assert (c["diabetes"] == diab.astype(int)).all()


def test_sin_medicos_no_genera():
    with pytest.raises(RuntimeError, match="dim_medico"):
        gen.muestrear(10, dict(DIMS, medicos=[]), np.random.default_rng(0))


@pytest.mark.parametrize("n", [0, -1, gen.LIMITE_POR_EJECUCION + 1])
def test_limite_de_cantidad(n):
    with pytest.raises(ValueError):
        gen.validar_cantidad(n)


# ------------------------------------------------------------ ruta web
@pytest.mark.skipif(os.getenv("DIABETCARE_PRUEBAS_AISLADAS") != "1",
                    reason="Ejecutar con: python scripts/pruebas_aisladas.py")
@pytest.mark.parametrize("valor,lanza", [("100", True), ("0", False), ("abc", False),
                                         ("", False), ("1000001", False)])
def test_ruta_masivo_valida_cantidad(monkeypatch, valor, lanza):
    import subprocess

    import app as modulo
    from auth import User

    lanzados = []

    @contextmanager
    def _conn():
        yield None
    usuario = User(1, "admin", ["admin"], "Admin")
    monkeypatch.setattr(modulo, "load_user_from_db", lambda conn, uid: usuario)
    monkeypatch.setattr(modulo, "_session_is_active", lambda: True)
    monkeypatch.setattr(modulo, "get_db_connection", _conn)
    monkeypatch.setattr(modulo, "_registrar_auditoria", lambda *a, **k: None)
    monkeypatch.setattr(subprocess, "Popen", lambda args, **k: lanzados.append(args))
    modulo.app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
    c = modulo.app.test_client()
    with c.session_transaction() as s:
        s["_user_id"] = "1"
        s["_fresh"] = True
    r = c.post("/pacientes/masivo", data={"cantidad": valor})
    assert r.status_code == 302
    assert bool(lanzados) is lanza
    if lanza:
        assert lanzados[0][-1] == "100"
