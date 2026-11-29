"""Fase 2 · Protección del borrado masivo (borrado_masivo.py y su ruta).

Pruebas AISLADAS: ClickHouse y PostgreSQL se sustituyen por dobles en
memoria que interpretan solo las consultas que usa el módulo. Ninguna prueba
ejecuta un borrado real.
"""

from __future__ import annotations

import json
import os
import re
from contextlib import contextmanager
from pathlib import Path

import pytest

import borrado_masivo as bm

ROOT = Path(__file__).resolve().parent.parent
COLS = ["age", "bmi", "hba1c_level", "blood_glucose_level",
        "hypertension", "heart_disease", "diabetes", "year"]


def _valores(i: int) -> list:
    return [float(i % 80 + 1), 20.0 + i % 7, 5.0 + (i % 5) / 10, 100 + i % 50,
            i % 2, 0, i % 2, 2019]


def _huella(n=10, muestra=(1, 2, 5, 9, 10)) -> dict:
    return {"filas": n, "columnas": COLS, "muestra": {str(i): _valores(i) for i in muestra}}


class FakeResult:
    def __init__(self, rows):
        self.result_rows = rows


class FakeCH:
    """Tabla diabetes_clinical en memoria: {id: valores}."""

    def __init__(self, ids):
        self.filas = {i: _valores(i) for i in ids}
        self.comandos: list[str] = []

    def _filtra(self, cond: str):
        m = re.search(r"id_paciente BETWEEN (\d+) AND (\d+)", cond)
        a, b = int(m.group(1)), int(m.group(2))
        excl = set()
        n = re.search(r"NOT IN \(([\d,]+)\)", cond)
        if n:
            excl = {int(x) for x in n.group(1).split(",")}
        return [i for i in self.filas if a <= i <= b and i not in excl]

    def query(self, sql: str):
        if "max(id_paciente)" in sql:
            return FakeResult([[max(self.filas) if self.filas else None]])
        if sql.startswith("SELECT count()"):
            return FakeResult([[len(self._filtra(sql.split("WHERE", 1)[1]))]])
        m = re.search(r"WHERE id_paciente IN \(([\d,]+)\)", sql)
        if m:
            ids = [int(x) for x in m.group(1).split(",")]
            return FakeResult([[i, *self.filas[i]] for i in ids if i in self.filas])
        raise AssertionError(f"consulta no prevista: {sql}")

    def command(self, sql: str, settings=None):
        self.comandos.append(sql)
        assert settings == {"mutations_sync": 2}
        assert sql.startswith(f"ALTER TABLE {bm.TABLA} DELETE WHERE id_paciente BETWEEN")
        for i in self._filtra(sql.split("WHERE", 1)[1]):
            del self.filas[i]


class FakePG:
    def __init__(self, enlazados=(), puente=(), rota=False):
        self.enlazados, self.puente, self.rota = list(enlazados), list(puente), rota

    def cursor(self):
        pg = self

        class _Cur:
            def __enter__(self): return self
            def __exit__(self, *a): return False

            def execute(self, sql, params=None):
                if pg.rota:
                    raise ConnectionError("PG caído")
                self.sql, self.params = sql, params

            def fetchone(self):
                return (True,)

            def fetchall(self):
                a, b = self.params
                fuente = pg.enlazados if "FROM pacientes" in self.sql else pg.puente
                return [(i,) for i in fuente if a <= i <= b]
        return _Cur()

    def commit(self): pass
    def rollback(self): pass


# ----------------------------------------------------------------- lógica
class TestPlan:
    def test_nunca_toca_el_dataset_original(self):
        ch = FakeCH(range(1, 31))
        plan = bm.planificar(ch, FakePG(), 100_000, _huella())
        assert (plan.desde, plan.hasta) == (11, 30)
        assert plan.recortado_por_original
        assert plan.candidatos == 20
        assert not ch.comandos  # planificar no borra

    def test_ultimos_n_generados(self):
        plan = bm.planificar(FakeCH(range(1, 31)), FakePG(), 5, _huella())
        assert (plan.desde, plan.hasta, plan.candidatos) == (26, 30, 5)
        assert not plan.recortado_por_original

    def test_excluye_enlazados_de_postgresql(self):
        ch = FakeCH(range(1, 31))
        pg = FakePG(enlazados=[3, 15], puente=[25])
        plan = bm.planificar(ch, pg, 1000, _huella())
        assert plan.protegidos == [15, 25]  # el 3 es del original, ya fuera del rango
        assert plan.candidatos == 18

    def test_ejecutar_borra_solo_candidatos(self):
        ch = FakeCH(range(1, 31))
        pg = FakePG(enlazados=[15], puente=[25])
        plan = bm.planificar(ch, pg, 1000, _huella())
        bm.ejecutar(ch, pg, 1000, plan.confirmacion_esperada, plan.firma(), _huella())
        assert sorted(ch.filas) == [*range(1, 11), 15, 25]
        assert len(ch.comandos) == 1

    def test_huella_distinta_bloquea(self):
        ch = FakeCH(range(1, 31))
        ch.filas[5] = [99.0] * 8  # el "original" ya no coincide
        with pytest.raises(bm.BorradoBloqueado, match="no coinciden"):
            bm.planificar(ch, FakePG(), 10, _huella())

    def test_pocas_filas_de_muestra_bloquea(self):
        ch = FakeCH([1, *range(11, 31)])  # faltan casi todas las de muestra
        with pytest.raises(bm.BorradoBloqueado, match="procedencia no verificable"):
            bm.planificar(ch, FakePG(), 10, _huella())

    def test_algunas_bajas_individuales_se_toleran(self):
        ch = FakeCH([i for i in range(1, 31) if i != 9])
        assert bm.planificar(ch, FakePG(), 10, _huella()).candidatos == 10

    def test_sin_huella_bloquea(self, tmp_path):
        with pytest.raises(bm.BorradoBloqueado, match="huella no disponible"):
            bm.cargar_huella(tmp_path / "no_existe.json")

    def test_postgresql_caido_bloquea(self):
        with pytest.raises(bm.BorradoBloqueado, match="PostgreSQL"):
            bm.planificar(FakeCH(range(1, 31)), FakePG(rota=True), 10, _huella())

    def test_solo_dataset_original_bloquea(self):
        with pytest.raises(bm.BorradoBloqueado, match="Solo existe el dataset original"):
            bm.planificar(FakeCH(range(1, 11)), FakePG(), 10, _huella())

    @pytest.mark.parametrize("valor", ["", "abc", "0", "-5", str(bm.LIMITE_POR_OPERACION + 1)])
    def test_cantidad_invalida(self, valor):
        with pytest.raises(bm.BorradoBloqueado):
            bm.validar_cantidad(valor)

    def test_confirmacion_incorrecta_no_borra(self):
        ch = FakeCH(range(1, 31))
        plan = bm.planificar(ch, FakePG(), 1000, _huella())
        with pytest.raises(bm.BorradoBloqueado, match="Confirmación incorrecta"):
            bm.ejecutar(ch, FakePG(), 1000, "ELIMINAR 1", plan.firma(), _huella())
        assert not ch.comandos and len(ch.filas) == 30

    def test_plan_cambiado_no_borra(self):
        ch = FakeCH(range(1, 31))
        plan = bm.planificar(ch, FakePG(), 1000, _huella())
        ch.filas[31] = _valores(31)  # alguien generó más registros entretanto
        with pytest.raises(bm.BorradoBloqueado, match="cambiaron"):
            bm.ejecutar(ch, FakePG(), 1000, plan.confirmacion_esperada, plan.firma(), _huella())
        assert not ch.comandos


class TestHuellaReal:
    def test_archivo_de_huella_valido(self):
        h = bm.cargar_huella()
        assert h["filas"] == 100_000 and len(h["muestra"]) >= 100
        assert h["columnas"] == COLS

    def test_huella_coincide_con_parquet(self):
        pd = pytest.importorskip("pandas")
        pytest.importorskip("pyarrow")
        df = pd.read_parquet(ROOT / "dataset" / "diabetes.parquet")
        h = bm.cargar_huella()
        assert len(df) == h["filas"]
        for k, valores in h["muestra"].items():
            fila = df.iloc[int(k) - 1]
            assert [float(fila[c]) for c in COLS] == pytest.approx([float(v) for v in valores])


# ------------------------------------------------------------------- ruta
pytestmark_ruta = pytest.mark.skipif(
    os.getenv("DIABETCARE_PRUEBAS_AISLADAS") != "1",
    reason="Ejecutar con: python scripts/pruebas_aisladas.py",
)


@contextmanager
def _sin_bd():
    yield FakePG()


@pytestmark_ruta
class TestRuta:
    @pytest.fixture
    def cliente(self, monkeypatch):
        import app as modulo
        from auth import User

        usuario = User(7, "admin", ["admin"], "Admin")
        auditoria = []
        ch = FakeCH(range(1, 100_031))
        monkeypatch.setattr(modulo, "load_user_from_db", lambda conn, uid: usuario)
        monkeypatch.setattr(modulo, "_session_is_active", lambda: True)
        monkeypatch.setattr(modulo, "get_db_connection", _sin_bd)
        monkeypatch.setattr(modulo, "get_ch_client", lambda: ch)
        monkeypatch.setattr(modulo, "_registrar_auditoria",
                            lambda *a, **k: auditoria.append((a, k)))
        # huella coherente con los datos falsos (ids 1..100000 "originales")
        monkeypatch.setattr(bm, "cargar_huella",
                            lambda ruta=None: _huella(100_000, (1, 2, 50_000, 99_999, 100_000)))
        modulo.app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
        c = modulo.app.test_client()
        with c.session_transaction() as s:
            s["_user_id"] = "7"
            s["_fresh"] = True
        return c, ch, auditoria

    def test_primer_post_solo_muestra_resumen(self, cliente):
        c, ch, _ = cliente
        r = c.post("/pacientes/eliminar-masivo", data={"cantidad": "100000"})
        assert r.status_code == 200
        html = r.get_data(as_text=True)
        assert "ELIMINAR 30" in html and "100.001" in html  # formato es-EC
        assert not ch.comandos and len(ch.filas) == 100_030

    def test_confirmado_borra_solo_generados_y_audita(self, cliente):
        c, ch, auditoria = cliente
        plan = bm.planificar(ch, FakePG(), 100_000, bm.cargar_huella())
        r = c.post("/pacientes/eliminar-masivo", data={
            "cantidad": "100000", "confirmacion": "ELIMINAR 30", "firma": plan.firma()})
        assert r.status_code == 302
        assert len(ch.filas) == 100_000 and max(ch.filas) == 100_000
        assert auditoria and auditoria[-1][0][2] == "BORRADO_MASIVO"
        assert "resultado" not in auditoria[-1][1]

    def test_confirmacion_erronea_audita_fallido(self, cliente):
        c, ch, auditoria = cliente
        r = c.post("/pacientes/eliminar-masivo", data={
            "cantidad": "100000", "confirmacion": "si", "firma": "x"})
        assert r.status_code == 302 and len(ch.filas) == 100_030
        assert auditoria[-1][1].get("resultado") == "FALLIDO"

    def test_clickhouse_caido_no_falla_con_500(self, cliente, monkeypatch):
        import app as modulo

        def _caido():
            raise ConnectionError("CH caído")
        monkeypatch.setattr(modulo, "get_ch_client", _caido)
        c, _, _ = cliente
        r = c.post("/pacientes/eliminar-masivo", data={"cantidad": "10"})
        assert r.status_code == 302
