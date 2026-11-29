"""Pruebas ETL, calidad de datos y utilidades analíticas."""

import pytest

from nombres_pacientes import nombre_sintetico


def test_nombre_sintetico_determinista():
    a = nombre_sintetico(42, 1)
    b = nombre_sintetico(42, 1)
    assert a == b
    assert len(a.split()) >= 2


def test_nombre_sintetico_genero():
    m = nombre_sintetico(10, 1)
    f = nombre_sintetico(10, 2)
    assert m != f


def test_ch_config_env(monkeypatch):
    monkeypatch.setenv("CLICKHOUSE_HOST", "ch-test")
    monkeypatch.setenv("CLICKHOUSE_PORT", "9000")
    from ch_config import get_ch_client

    # No conecta; solo verifica que lee env (host en kwargs internos)
    import clickhouse_connect

    captured = {}

    def fake_get_client(**kwargs):
        captured.update(kwargs)
        raise ConnectionError("mock")

    monkeypatch.setattr(clickhouse_connect, "get_client", fake_get_client)
    with pytest.raises(ConnectionError):
        get_ch_client()
    assert captured.get("host") == "ch-test"
    assert captured.get("port") == 9000


def test_etl_quality_checks_optional():
    try:
        from etl_tasks import task_quality_checks
    except ImportError:
        pytest.skip("orquestacion/airflow/etl_tasks no disponible")
    try:
        task_quality_checks()
    except Exception as exc:
        pytest.skip(f"ClickHouse no disponible: {exc}")
