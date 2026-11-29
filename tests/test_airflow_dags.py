"""Validación de DAGs Airflow sin instalar apache-airflow (Python 3.13)."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DAG_DIR = ROOT / "orquestacion" / "airflow" / "dags"


def _read(name: str) -> str:
    return (DAG_DIR / name).read_text(encoding="utf-8")


def test_dag_bootstrap_importable():
    src = _read("diabetcare_etl_bootstrap.py")
    assert 'dag_id="diabetcare_etl_bootstrap"' in src
    assert "schedule=None" in src
    for task in (
        "extract_pocketbase",
        "transform_dimensions",
        "load_clickhouse",
        "sync_operativo_ch",
        "quality_checks",
        "notify",
    ):
        assert f'task_id="{task}"' in src
    assert "extract_pocketbase >> transform_dimensions >> load_clickhouse" in src


def test_dag_daily_importable():
    src = _read("diabetcare_etl_daily.py")
    assert 'dag_id="diabetcare_etl_daily"' in src
    # Programación diaria en el entorno real; en ensayo, solo ejecuciones manuales.
    assert 'schedule=None if ENSAYO else "0 2 * * *"' in src
    pasos = ("verificar_entorno", "extraer_operativo", "transformar_operativo", "cargar_dimensiones",
             "generar_sinteticos", "controles_calidad", "resumen")
    for task in pasos:
        assert f'task_id="{task}"' in src
    assert ("verificar >> extraer >> transformar >> cargar >> generar_sinteticos >> calidad >> resumen"
            in src)


def test_etl_tasks_callables_exist():
    """Cada python_callable referenciado por los DAGs existe en etl_tasks."""
    import ast
    import re

    tasks_src = (ROOT / "orquestacion" / "airflow" / "etl_tasks.py").read_text(encoding="utf-8")
    defined = {n.name for n in ast.parse(tasks_src).body if isinstance(n, ast.FunctionDef)}
    for dag in ("diabetcare_etl_bootstrap.py", "diabetcare_etl_daily.py"):
        src = _read(dag)
        imported = set(re.findall(r"^\s+(task_\w+),", src, re.M))
        assert imported, dag
        assert imported <= defined, imported - defined
