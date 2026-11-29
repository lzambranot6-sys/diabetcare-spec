"""Sincronización incremental PG → ClickHouse (sin BD: ClickHouse simulado)."""

import sync_dimensiones as sd


class CHFalso:
    def __init__(self, tablas=None):
        self.t = {k: [list(r) for r in v] for k, v in (tablas or {}).items()}
        self.comandos = []

    def command(self, sql, settings=None):
        self.comandos.append(sql)
        if "ALTER TABLE diabetcare.dim_" in sql and " UPDATE " in sql:
            tabla = sql.split("diabetcare.")[1].split()[0]
            id_ = int(sql.rsplit("=", 1)[1])
            cols = sd.COLUMNAS[tabla]
            asign = sql.split(" UPDATE ")[1].rsplit(" WHERE ", 1)[0]
            for fila in self.t.get(tabla, []):
                if fila[0] == id_:
                    for parte in asign.split(", "):
                        c, v = parte.split(" = ", 1)
                        fila[cols.index(c)] = int(v) if v.isdigit() else v.strip("'")

    def query(self, sql):
        tabla = sql.split("diabetcare.")[1].split()[0]

        class R:
            pass
        r = R()
        r.result_rows = [tuple(f) for f in self.t.get(tabla, [])]
        if "HAVING count() > 1" in sql:
            ids = [f[0] for f in self.t.get(tabla, [])]
            r.result_rows = [(i,) for i in set(ids) if ids.count(i) > 1]
        return r

    def insert(self, tabla, filas, column_names=None):
        self.t.setdefault(tabla.split(".")[1], []).extend([list(f) for f in filas])


PG = {"dim_clinica": [[1, " Clínica  Central ", "Guayaquil"], [15, "Consultorio", ""]],
      "dim_medico": [[1, "Dr. Carlos", "Endo", 1], [16, "Dra. Demo", None, 15]]}


def test_transformar_normaliza_y_descarta_invalidos():
    datos = {"dim_clinica": PG["dim_clinica"] + [[0, "x", "y"], [1, "repetida", "z"]],
             "dim_medico": PG["dim_medico"]}
    filas, problemas = sd.transformar(datos)
    assert filas["dim_clinica"][0] == [1, "Clínica Central", "Guayaquil"]
    assert len(filas["dim_clinica"]) == 2 and len(problemas) == 2


def test_cargar_inserta_actualiza_y_nunca_borra():
    ch = CHFalso({"dim_clinica": [[1, "Clínica Central", "Quito"], [99, "Solo en CH", "X"]],
                  "dim_medico": [[1, "Dr. Carlos", "Endo", 1]]})
    filas, _ = sd.transformar(PG)
    res = sd.cargar(ch, filas)
    assert res["dim_clinica"] == {"insertadas": 1, "actualizadas": 1, "sin_cambios": 0, "solo_en_clickhouse": [99]}
    assert not any("DROP" in c or "TRUNCATE" in c or "DELETE" in c for c in ch.comandos)
    assert [99, "Solo en CH", "X"] in ch.t["dim_clinica"]


def test_cargar_es_idempotente():
    ch = CHFalso()
    filas, _ = sd.transformar(PG)
    sd.cargar(ch, filas)
    segunda = sd.cargar(ch, filas)
    assert all(v["insertadas"] == 0 and v["actualizadas"] == 0 for v in segunda.values())
    assert len(ch.t["dim_clinica"]) == 2 and len(ch.t["dim_medico"]) == 2
