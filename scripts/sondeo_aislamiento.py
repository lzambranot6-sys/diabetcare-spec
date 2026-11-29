"""Sondeo de aislamiento entre clínicas sobre una base de ENSAYO.

Inicia sesión (real) con un usuario de una clínica y:
  1. pide cada ruta GET con parámetros usando IDs de pacientes/citas/órdenes/
     tamizajes/derivaciones de OTRAS clínicas, y marca FUGA si la respuesta
     es 200 y contiene el código del paciente ajeno;
  2. recorre las rutas GET sin parámetros y marca FUGA si el HTML contiene
     códigos de pacientes de otras clínicas.

Usa el guardián de regresion_ab (solo PG de ensayo; ClickHouse/SMTP/HTTP
bloqueados), así que las pantallas que dependen de ClickHouse no se
evalúan (aparecen como 503).

Uso:
    python scripts/sondeo_aislamiento.py --db diabetcare_fase3_ensayo \
        --usuario revisor_medico --password-archivo RUTA
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import _rutas  # noqa: E402,F401  (carpetas del proyecto)
sys.path.insert(0, str(ROOT / "scripts"))

# parámetro de ruta -> SQL que devuelve (id, codigo_paciente) de objetos de OTRA clínica
SONDAS = {
    "id_paciente": "SELECT p.id_paciente, p.codigo_paciente FROM pacientes p WHERE p.id_clinica <> %(c)s AND p.id_clinica IS NOT NULL",
    "ch_id": "SELECT p.id_registro_tamizaje, p.codigo_paciente FROM pacientes p WHERE p.id_clinica <> %(c)s AND p.id_registro_tamizaje IS NOT NULL",
    "id_cita": "SELECT ci.id_cita, p.codigo_paciente FROM citas ci JOIN pacientes p ON p.id_paciente = ci.id_paciente WHERE p.id_clinica <> %(c)s",
    "id_orden": "SELECT o.id_orden, p.codigo_paciente FROM ordenes_laboratorio o JOIN pacientes p ON p.id_paciente = o.id_paciente WHERE p.id_clinica <> %(c)s",
    "id_tamizaje": "SELECT t.id_tamizaje, p.codigo_paciente FROM tamizaje_diabetes t JOIN pacientes p ON p.id_paciente = t.id_paciente WHERE p.id_clinica <> %(c)s",
    "id_derivacion": "SELECT d.id_derivacion, p.codigo_paciente FROM derivaciones d JOIN pacientes p ON p.id_paciente = d.id_paciente WHERE p.id_clinica <> %(c)s",
    "id_diagnostico": "SELECT d.id_diagnostico, p.codigo_paciente FROM diagnosticos d JOIN historias_clinicas h ON h.id_historia = d.id_historia JOIN pacientes p ON p.id_paciente = h.id_paciente WHERE p.id_clinica <> %(c)s",
    "id_prescripcion": "SELECT pr.id_prescripcion, p.codigo_paciente FROM prescripciones pr JOIN pacientes p ON p.id_paciente = pr.id_paciente WHERE p.id_clinica <> %(c)s",
}


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--usuario", required=True)
    ap.add_argument("--password-archivo", required=True)
    ap.add_argument("--muestras", type=int, default=3)
    ap.add_argument("--salida", default=None)
    a = ap.parse_args(argv)
    if not any(m in a.db for m in ("pruebas", "ensayo")):
        print("Solo bases de ensayo.")
        return 2
    from dotenv import dotenv_values

    v = dotenv_values(ROOT / ".env")
    for k in list(os.environ):
        if k.startswith(("DB_", "CLICKHOUSE_", "SMTP_", "POCKETBASE_")):
            del os.environ[k]
    os.environ.update(DIABETCARE_NO_DOTENV="1", DB_HOST=v.get("DB_HOST") or "localhost",
                      DB_PORT=v.get("DB_PORT") or "5432", DB_USER=v.get("DB_USER") or "postgres",
                      DB_PASSWORD=v.get("DB_PASSWORD") or "", DB_NAME=a.db,
                      CLICKHOUSE_HOST="127.0.0.1", CLICKHOUSE_PORT="1",
                      CLICKHOUSE_PASSWORD="ficticia", SECRET_KEY=os.urandom(32).hex(),
                      SMTP_HOST="")
    import regresion_ab

    regresion_ab.instalar_guardian(a.db)
    import psycopg2
    import app as modulo
    from config import DB_CONFIG

    modulo.app.config.update(WTF_CSRF_ENABLED=False, PROPAGATE_EXCEPTIONS=False)
    c = modulo.app.test_client()
    r = c.post("/login", data={"username": a.usuario,
                               "password": Path(a.password_archivo).read_text().strip()})
    if r.status_code != 302:
        print("No se pudo iniciar sesión")
        return 1
    conn = psycopg2.connect(**DB_CONFIG)
    conn.set_session(readonly=True)
    cur = conn.cursor()
    cur.execute("SELECT id_clinica FROM usuarios WHERE username = %s", (a.usuario,))
    clinica = cur.fetchone()[0] or 0
    cur.execute("SELECT codigo_paciente FROM pacientes WHERE id_clinica <> %s", (clinica,))
    ajenos = {r[0] for r in cur.fetchall() if r[0]}

    hallazgos, evaluadas, no_sondeadas = [], [], []
    excluir = {"logout", "static", "reload", "pacientes_eliminar_masivo"}
    for regla in modulo.app.url_map.iter_rules():
        if regla.endpoint in excluir or "GET" not in regla.methods:
            continue
        args = list(regla.arguments)
        if not args:
            resp = c.get(regla.rule)
            html = resp.get_data(as_text=True) if resp.status_code == 200 else ""
            html = re.sub(r'placeholder="[^"]*"', "", html)  # textos de ejemplo
            vistos = {cod for cod in ajenos if re.search(rf"(?<![\w-]){re.escape(cod)}(?![\w])", html)}
            evaluadas.append((regla.rule, resp.status_code))
            if vistos:
                hallazgos.append({"ruta": regla.rule, "tipo": "listado", "status": resp.status_code,
                                  "codigos_ajenos": len(vistos), "ejemplos": sorted(vistos)[:3]})
            continue
        if len(args) != 1 or args[0] not in SONDAS:
            no_sondeadas.append(regla.rule)
            continue
        cur.execute(SONDAS[args[0]] + " LIMIT %(n)s", {"c": clinica, "n": a.muestras})
        for id_obj, codigo in cur.fetchall():
            url = regla.build({args[0]: int(id_obj)}, append_unknown=False)[1]
            resp = c.get(url)
            evaluadas.append((url, resp.status_code))
            html = resp.get_data(as_text=True) if resp.status_code == 200 else ""
            if codigo and codigo in html:
                hallazgos.append({"ruta": regla.rule, "tipo": "detalle", "url": url,
                                  "status": resp.status_code})
    # Parámetros de query (no forman parte de la regla): ?id_paciente=
    for ruta in ("/recetas", "/laboratorio", "/citas", "/historias", "/seguimiento-diabetes",
                 "/derivaciones"):
        cur.execute(SONDAS["id_paciente"] + " LIMIT %(n)s", {"c": clinica, "n": a.muestras})
        for id_obj, codigo in cur.fetchall():
            url = f"{ruta}?id_paciente={int(id_obj)}"
            resp = c.get(url)
            evaluadas.append((url, resp.status_code))
            html = resp.get_data(as_text=True) if resp.status_code == 200 else ""
            html = re.sub(r'placeholder="[^"]*"', "", html)
            if codigo and re.search(rf"(?<![\w-]){re.escape(codigo)}(?![\w])", html):
                hallazgos.append({"ruta": ruta, "tipo": "query", "url": url, "status": resp.status_code})
    conn.close()
    res = {"usuario": a.usuario, "clinica": clinica, "evaluadas": len(evaluadas),
           "fugas": hallazgos, "no_sondeadas": sorted(no_sondeadas),
           "codigos_503": sorted({u for u, s in evaluadas if s == 503})}
    texto = json.dumps(res, ensure_ascii=False, indent=1)
    if a.salida:
        Path(a.salida).write_text(texto, encoding="utf-8")
    print(f"evaluadas={len(evaluadas)} fugas={len(hallazgos)} no_sondeadas={len(no_sondeadas)}")
    for h in hallazgos:
        print("FUGA", h)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
