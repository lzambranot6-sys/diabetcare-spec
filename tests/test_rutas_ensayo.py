"""Fase 2 · Rutas contra una base de ENSAYO real (sin la tabla medicamentos).

    python scripts/pruebas_ensayo.py --db diabetcare_fase2_pruebas tests/test_rutas_ensayo.py

Regresión de un error encontrado con la regresión A/B: en /historias/<id>
una consulta opcional fallaba (JOIN con medicamentos inexistente), su
`except` ocultaba el error pero dejaba la transacción ABORTADA y la
siguiente consulta daba HTTP 500. Ahora usa SAVEPOINT.
"""

from __future__ import annotations

import os

import pytest

pytestmark = pytest.mark.skipif(
    os.getenv("DIABETCARE_PRUEBAS_ENSAYO") != "1"
    or not any(m in os.getenv("DB_NAME", "") for m in ("pruebas", "ensayo"))
    or os.getenv("DB_NAME", "").endswith("_mig"),
    reason="Ejecutar con scripts/pruebas_ensayo.py sobre una base NO migrada",
)


@pytest.fixture
def cliente_admin(monkeypatch):
    import app as modulo

    monkeypatch.setattr(modulo, "_session_is_active", lambda: True)
    modulo.app.config.update(WTF_CSRF_ENABLED=False, TESTING=False, PROPAGATE_EXCEPTIONS=False)
    c = modulo.app.test_client()
    with c.session_transaction() as s:
        s["_user_id"] = "1"  # admin real de la base de ensayo
        s["_fresh"] = True
    return c


@pytest.mark.parametrize("id_paciente", [1, 2, 150])
def test_historia_no_da_500_sin_tabla_medicamentos(cliente_admin, id_paciente):
    r = cliente_admin.get(f"/historias/{id_paciente}")
    assert r.status_code == 200
    assert f"PAC-{id_paciente:06d}" in r.get_data(as_text=True)
