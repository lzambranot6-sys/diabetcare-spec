"""Fase 2 · Tarea 8: efecto de las migraciones pg_001..pg_003 (base de ENSAYO ya migrada).

    python scripts/migrar.py aplicar --db diabetcare_fase2_pruebas_mig --migracion ...
    python scripts/pruebas_ensayo.py --db diabetcare_fase2_pruebas_mig tests/test_migraciones_ensayo.py

Todas las comprobaciones que intentan escribir lo hacen dentro de una
transacción que se revierte.
"""

from __future__ import annotations

import os

import pytest

pytestmark = pytest.mark.skipif(
    os.getenv("DIABETCARE_PRUEBAS_ENSAYO") != "1"
    or not os.getenv("DB_NAME", "").endswith("_mig"),
    reason="Requiere una base de ensayo migrada (sufijo _mig) y scripts/pruebas_ensayo.py",
)


@pytest.fixture
def cur():
    import psycopg2
    from config import DB_CONFIG

    conn = psycopg2.connect(**DB_CONFIG)
    try:
        yield conn.cursor()
    finally:
        conn.rollback()
        conn.close()


def test_versiones_registradas(cur):
    cur.execute("SELECT version FROM schema_migraciones ORDER BY 1")
    assert [r[0] for r in cur.fetchall()] == [
        "pg_001_fks", "pg_002_tablas_faltantes", "pg_003_catalogo_medicamentos"]


def test_huerfanos_conservados(cur):
    cur.execute("SELECT count(*) FROM auditoria_log a WHERE a.id_usuario IS NOT NULL AND "
                "NOT EXISTS (SELECT 1 FROM usuarios u WHERE u.id_usuario = a.id_usuario)")
    assert cur.fetchone()[0] == 73
    cur.execute("SELECT convalidated FROM pg_constraint WHERE conname = 'fk_auditoria_log_id_usuario'")
    assert cur.fetchone()[0] is False


def test_nuevo_huerfano_rechazado(cur):
    import psycopg2

    with pytest.raises(psycopg2.errors.ForeignKeyViolation):
        cur.execute("INSERT INTO sesiones_usuario (id_usuario, token_hash) VALUES (999999, 'x')")


def test_borrar_clinica_referenciada_rechazado(cur):
    import psycopg2

    cur.execute("SELECT id_clinica FROM departamentos LIMIT 1")
    id_clinica = cur.fetchone()[0]
    with pytest.raises(psycopg2.errors.ForeignKeyViolation):
        cur.execute("DELETE FROM clinicas WHERE id_clinica = %s", (id_clinica,))


def test_prescripciones_resuelven_medicamento(cur):
    cur.execute("SELECT count(*) FROM prescripciones p "
                "JOIN medicamentos m ON m.id_medicamento = p.id_medicamento")
    assert cur.fetchone()[0] == 184


def test_consultas_de_farmacia_recetas_y_personal(cur):
    for q in ("SELECT count(*) FROM recetas",
              "SELECT count(*) FROM empleados e LEFT JOIN cargos ca ON e.id_cargo = ca.id_cargo",
              "SELECT count(*) FROM inventario_farmacia i "
              "JOIN medicamentos med ON i.id_medicamento = med.id_medicamento"):
        cur.execute(q)
        assert cur.fetchone()[0] >= 0
