"""Verifica TODOS los informes del catálogo (vista y PDF) sobre bases de ENSAYO.

Inicia sesión con usuarios reales de la base de ensayo y, para cada informe
que el usuario puede ver: abre la vista y el PDF y anota estado, errores,
filas, si el PDF es válido y cuántas páginas tiene. Opcionalmente guarda los
PDF para revisarlos.

Guardián: solo PostgreSQL de ensayo y el ClickHouse de ensayo (18123).

Uso:
    python scripts/verificar_informes.py --db diabetcare_fase3_ensayo \
        --usuarios revisor_admin,revisor_medico --password-archivo RUTA [--pdf-dir DIR]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import _rutas  # noqa: E402,F401  (carpetas del proyecto)
sys.path.insert(0, str(ROOT / "scripts"))


def entorno(db: str) -> None:
    from dotenv import dotenv_values

    import clickhouse_ensayo as che

    v = dotenv_values(ROOT / ".env")
    for k in list(os.environ):
        if k.startswith(("DB_", "CLICKHOUSE_", "SMTP_", "POCKETBASE_")):
            del os.environ[k]
    os.environ.update(
        DIABETCARE_NO_DOTENV="1", DB_HOST=v.get("DB_HOST") or "localhost",
        DB_PORT=v.get("DB_PORT") or "5432", DB_USER=v.get("DB_USER") or "postgres",
        DB_PASSWORD=v.get("DB_PASSWORD") or "", DB_NAME=db,
        CLICKHOUSE_HOST="127.0.0.1", CLICKHOUSE_PORT=str(che.PUERTO), CLICKHOUSE_USER="default",
        CLICKHOUSE_PASSWORD=che.CLAVE_ENSAYO.read_text().strip(),
        SECRET_KEY=os.urandom(32).hex(), SMTP_HOST="",
        AFILIACION_EXCLUIR_CLINICAS="6",
    )
    import regresion_ab

    regresion_ab.instalar_guardian(db, ("127.0.0.1", che.PUERTO))


def paginas_pdf(data: bytes) -> int:
    return len(re.findall(rb"/Type\s*/Page[^s]", data))


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="diabetcare_fase3_ensayo")
    ap.add_argument("--usuarios", default="revisor_admin,revisor_medico")
    ap.add_argument("--password-archivo", required=True)
    ap.add_argument("--pdf-dir", default=None)
    ap.add_argument("--solo", default="", help="ids de informe separados por coma")
    ap.add_argument("--salida", default=None)
    a = ap.parse_args(argv)
    if not any(m in a.db for m in ("pruebas", "ensayo")):
        print("Solo bases de ensayo.")
        return 2
    entorno(a.db)
    import app as modulo
    from informes import CATALOGO

    modulo.app.config.update(WTF_CSRF_ENABLED=False, PROPAGATE_EXCEPTIONS=False)
    pw = Path(a.password_archivo).read_text().strip()
    solo = {s for s in a.solo.split(",") if s}
    resultados = []
    for usuario in a.usuarios.split(","):
        c = modulo.app.test_client()
        r = c.post("/login", data={"username": usuario, "password": pw})
        if r.status_code != 302:
            print(f"{usuario}: login fallido")
            continue
        listado = c.get("/informes").get_data(as_text=True)
        visibles = set(re.findall(r'href="/informes/([a-z0-9_]+)"', listado))
        for inf in CATALOGO:
            iid = inf["id"]
            if solo and iid not in solo:
                continue
            if iid not in visibles and inf.get("runner"):
                # No aparece en su catálogo: debe estar denegado.
                d = c.get(f"/informes/{iid}")
                resultados.append({"usuario": usuario, "id": iid, "visible": False,
                                   "vista": d.status_code, "denegado": d.status_code == 302})
                continue
            t0 = time.monotonic()
            v = c.get(f"/informes/{iid}")
            html = v.get_data(as_text=True)
            fila = {"usuario": usuario, "id": iid, "runner": bool(inf.get("runner")),
                    "vista": v.status_code, "seg": round(time.monotonic() - t0, 2)}
            if v.status_code == 302:
                fila["redirige"] = v.headers.get("Location", "")
            m2 = re.search(r"No se pudo ejecutar el informe[^<]{0,160}", html)
            if m2:
                fila["error"] = m2.group(0).strip()[:160]
            fila["filas_tabla"] = html.count("<tr") - html.count("<thead")
            if inf.get("runner") and v.status_code == 200:
                p = c.get(f"/informes/{iid}/pdf")
                ok = p.status_code == 200 and p.data[:4] == b"%PDF"
                fila.update(pdf=p.status_code, pdf_ok=ok, pdf_kb=round(len(p.data) / 1024, 1),
                            paginas=paginas_pdf(p.data) if ok else 0)
                if ok and a.pdf_dir:
                    Path(a.pdf_dir).mkdir(parents=True, exist_ok=True)
                    (Path(a.pdf_dir) / f"{usuario}__{iid}.pdf").write_bytes(p.data)
            resultados.append(fila)
    if a.salida:
        Path(a.salida).write_text(json.dumps(resultados, ensure_ascii=False, indent=1), encoding="utf-8")
    for f in resultados:
        if f.get("visible") is False:
            marca = "OK " if f.get("denegado") else "!! "
        else:
            marca = "OK " if f["vista"] == 200 and not f.get("error") and f.get("pdf_ok", True) else "!! "
        print(marca, json.dumps(f, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
