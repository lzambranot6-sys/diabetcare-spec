"""Regresión A/B de rutas: compara dos versiones de la app sobre bases de ENSAYO.

Cada versión se ejecuta en su propio proceso con un GUARDIÁN que:
  - solo permite conexiones PostgreSQL a la base de ensayo indicada
    (cualquier otro dbname lanza excepción antes de conectar);
  - bloquea ClickHouse, SMTP y HTTP saliente (requests);
  - no lee `.env` de la versión probada: las credenciales del servidor de
    ensayo y las contraseñas demo se pasan por entorno y nunca se imprimen.

Por cada rol (anónimo + usuarios demo) hace login real, recorre todas las
rutas que aceptan GET (los parámetros <int:x> se rellenan con 1) y registra
código HTTP, destino de redirección y <title>. Para el anónimo también envía
POST vacíos a las rutas solo-POST (el before_request corta antes del handler).
Los POST autenticados NO se ejecutan (serían mutaciones).

Uso:
    python scripts/regresion_ab.py ejecutar --raiz DIR --db BASE --salida X.json
    python scripts/regresion_ab.py comparar A.json B.json [--informe X.md]
    python scripts/regresion_ab.py ab --raiz-a DIR --db-a BASE --raiz-b DIR --db-b BASE --dir SALIDA
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import secrets
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
ROLES = ("admin", "medico", "analista", "jefe", "clinica", "paciente")
MARCAS_ENSAYO = ("pruebas", "ensayo")


# ---------------------------------------------------------------- guardián
class BloqueadoPorGuardian(ConnectionError):
    pass


def instalar_guardian(db_ensayo: str, ch_permitido: tuple[str, int] | None = None) -> None:
    """ch_permitido=(host, puerto): único ClickHouse admitido (el de ENSAYO);
    sin él, ClickHouse queda bloqueado por completo."""
    import psycopg2

    if not any(m in db_ensayo for m in MARCAS_ENSAYO):
        raise SystemExit("La base de ensayo debe contener 'pruebas' o 'ensayo'.")
    original = psycopg2.connect

    def _dbname(args, kwargs):
        if "dbname" in kwargs:
            return kwargs["dbname"]
        if "database" in kwargs:
            return kwargs["database"]
        dsn = args[0] if args else kwargs.get("dsn", "")
        m = re.search(r"dbname=(\S+)", dsn or "")
        if m:
            return m.group(1).strip("'\"")
        if dsn and "://" in dsn:
            return urlparse(dsn).path.lstrip("/")
        return None

    def connect_guardado(*args, **kwargs):
        db = _dbname(args, kwargs)
        if db != db_ensayo:
            raise BloqueadoPorGuardian(f"conexión PG a '{db}' bloqueada (solo {db_ensayo})")
        return original(*args, **kwargs)

    psycopg2.connect = connect_guardado

    try:
        import clickhouse_connect

        original_ch = clickhouse_connect.get_client

        def ch_bloqueado(*a, **k):
            destino = (str(k.get("host", "")), int(k.get("port", 0) or 0))
            if ch_permitido and destino == (ch_permitido[0], int(ch_permitido[1])):
                return original_ch(*a, **k)
            raise BloqueadoPorGuardian(f"ClickHouse {destino} bloqueado (solo el de ensayo)")

        clickhouse_connect.get_client = ch_bloqueado
        try:
            import clickhouse_connect.driver as _drv
            _drv.create_client = ch_bloqueado
        except Exception:
            pass
    except ImportError:
        pass

    import smtplib

    class _SMTPBloqueado:
        def __init__(self, *a, **k):
            raise BloqueadoPorGuardian("SMTP bloqueado en regresión")

    smtplib.SMTP = _SMTPBloqueado
    smtplib.SMTP_SSL = _SMTPBloqueado

    try:
        import requests

        def http_bloqueado(self, method, url, *a, **k):
            raise BloqueadoPorGuardian(f"HTTP {method} bloqueado en regresión")

        requests.Session.request = http_bloqueado
    except ImportError:
        pass


# ---------------------------------------------------------------- ejecución
class _CapturaErrores(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.ERROR)
        self.mensajes: list[str] = []

    def emit(self, record):
        try:
            self.mensajes.append(record.getMessage()[:300])
        except Exception:
            pass


def _ruta_ejemplo(rule) -> str | None:
    valores = {}
    for arg in rule.arguments:
        conv = rule._converters.get(arg)
        nombre = type(conv).__name__ if conv else ""
        valores[arg] = 1 if "Integer" in nombre else "1"
    try:
        return rule.build(valores, append_unknown=False)[1]
    except Exception:
        return None


def _resumen(resp) -> dict:
    out = {"status": resp.status_code}
    loc = resp.headers.get("Location")
    if loc:
        p = urlparse(loc)
        out["location"] = p.path + (f"?{p.query}" if p.query else "")
    if resp.mimetype == "text/html":
        m = re.search(rb"<title>(.*?)</title>", resp.data or b"", re.S | re.I)
        if m:
            out["title"] = re.sub(r"\s+", " ", m.group(1).decode("utf-8", "replace")).strip()[:120]
    return out


def ejecutar(raiz: Path, db_ensayo: str, salida: Path) -> int:
    instalar_guardian(db_ensayo)
    os.chdir(raiz)
    sys.path.insert(0, str(raiz))
    import _rutas  # noqa: E402,F401  (carpetas del proyecto)

    # Versión antigua (pre-Fase 1): config.DB_CONFIG con valores fijos.
    import config as _cfg

    _cfg.DB_CONFIG.update(
        host=os.environ["DB_HOST"], port=int(os.environ["DB_PORT"]),
        user=os.environ["DB_USER"], password=os.environ["DB_PASSWORD"], dbname=db_ensayo,
    )

    import app as modulo

    flask_app = modulo.app
    flask_app.config.update(WTF_CSRF_ENABLED=False, PROPAGATE_EXCEPTIONS=False, TESTING=False)
    captura = _CapturaErrores()
    flask_app.logger.addHandler(captura)
    logging.getLogger().addHandler(captura)

    reglas = sorted(flask_app.url_map.iter_rules(), key=lambda r: (r.rule, r.endpoint))
    mapa = [
        {"rule": r.rule, "endpoint": r.endpoint,
         "methods": sorted(m for m in r.methods if m not in ("HEAD", "OPTIONS"))}
        for r in reglas if r.endpoint != "static"
    ]
    resultados: dict[str, dict] = {}
    logins: dict[str, dict] = {}

    import threading
    import time

    LIMITE_SEG = 30

    def visitar(cliente, rol, metodo, regla, url):
        """Cada petición corre en un hilo con tiempo límite: una ruta que se
        cuelga (p. ej. un interbloqueo) se registra como TIMEOUT y el
        recorrido continúa."""
        captura.mensajes.clear()
        print(f"[{rol}] {metodo} {url}", file=sys.stderr, flush=True)
        caja: dict = {}

        def _peticion():
            try:
                caja["r"] = _resumen(
                    cliente.open(url, method=metodo, data={} if metodo == "POST" else None))
            except Exception as e:  # el arnés nunca debe caer por una ruta
                caja["r"] = {"status": "EXC", "error": f"{type(e).__name__}: {str(e)[:200]}"}

        t0 = time.monotonic()
        hilo = threading.Thread(target=_peticion, daemon=True)
        hilo.start()
        hilo.join(LIMITE_SEG)
        r = caja.get("r") or {"status": "TIMEOUT"}
        r["seg"] = round(time.monotonic() - t0, 2)
        if captura.mensajes:
            r["errores"] = captura.mensajes[:3]
        resultados[f"{rol}|{metodo}|{regla.rule}"] = r
        return r

    for rol in ("anonimo", *ROLES):
        cliente = flask_app.test_client()
        if rol != "anonimo":
            pwd = os.environ.get(f"DEMO_{rol.upper()}_PASSWORD")
            if not pwd:
                logins[rol] = {"status": "SIN_PASSWORD"}
                continue
            resp = cliente.post("/login", data={"username": rol, "password": pwd})
            logins[rol] = _resumen(resp)
            if resp.status_code != 302:
                continue
        get_reglas = [r for r in reglas if r.endpoint != "static" and "GET" in r.methods]
        # logout al final para no cerrar la sesión a mitad del recorrido
        get_reglas.sort(key=lambda r: "logout" in r.endpoint)
        for regla in get_reglas:
            url = _ruta_ejemplo(regla)
            if url is None:
                continue
            r = visitar(cliente, rol, "GET", regla, url)
            if (rol != "anonimo" and r.get("status") == 302
                    and str(r.get("location", "")).startswith("/login")
                    and "logout" not in regla.endpoint):
                # la ruta cerró la sesión: se vuelve a entrar para seguir
                cliente = flask_app.test_client()
                cliente.post("/login", data={"username": rol,
                                             "password": os.environ[f"DEMO_{rol.upper()}_PASSWORD"]})
        if rol == "anonimo":
            for regla in reglas:
                if regla.endpoint == "static" or "GET" in regla.methods:
                    continue
                url = _ruta_ejemplo(regla)
                if url and "POST" in regla.methods:
                    visitar(cliente, rol, "POST", regla, url)

    salida.write_text(json.dumps(
        {"raiz": str(raiz), "db": db_ensayo, "mapa": mapa, "logins": logins,
         "resultados": resultados}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(resultados)} combinaciones registradas -> {salida}")
    return 0


# ---------------------------------------------------------------- lanzador
def _entorno_hijo(db_ensayo: str) -> dict:
    """Entorno del proceso probado: credenciales del servidor de ensayo y
    contraseñas demo desde el `.env` del proyecto ACTUAL (sin imprimirlas)."""
    from dotenv import dotenv_values

    vals = dotenv_values(ROOT / ".env")
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("DB_", "CLICKHOUSE_", "SMTP_", "POCKETBASE_", "DEMO_"))}
    env.update({
        "DIABETCARE_NO_DOTENV": "1",
        "DB_HOST": vals.get("DB_HOST") or "localhost",
        "DB_PORT": vals.get("DB_PORT") or "5432",
        "DB_USER": vals.get("DB_USER") or "postgres",
        "DB_PASSWORD": vals.get("DB_PASSWORD") or "",
        "DB_NAME": db_ensayo,
        "CLICKHOUSE_HOST": "127.0.0.1", "CLICKHOUSE_PORT": "1",
        "CLICKHOUSE_USER": "sin_acceso", "CLICKHOUSE_PASSWORD": "ficticia",
        "SECRET_KEY": secrets.token_urlsafe(48),
        "FLASK_DEBUG": "0", "SMTP_HOST": "",
        "POCKETBASE_EMAIL": "", "POCKETBASE_PASSWORD": "",
        "PYTHONIOENCODING": "utf-8",
    })
    for rol in ROLES:
        k = f"DEMO_{rol.upper()}_PASSWORD"
        if vals.get(k):
            env[k] = vals[k]
    return env


def lanzar(raiz: Path, db: str, salida: Path) -> int:
    cmd = [sys.executable, str(Path(__file__).resolve()), "ejecutar",
           "--raiz", str(raiz), "--db", db, "--salida", str(salida)]
    return subprocess.call(cmd, env=_entorno_hijo(db), cwd=raiz)


# ---------------------------------------------------------------- comparación
def comparar(a_path: Path, b_path: Path, informe: Path | None) -> int:
    A = json.loads(a_path.read_text(encoding="utf-8"))
    B = json.loads(b_path.read_text(encoding="utf-8"))
    lineas = ["# Regresión A/B de rutas", "",
              f"- A: `{A['raiz']}` (base `{A['db']}`)",
              f"- B: `{B['raiz']}` (base `{B['db']}`)", ""]

    mA = {(m["rule"], m["endpoint"]): m["methods"] for m in A["mapa"]}
    mB = {(m["rule"], m["endpoint"]): m["methods"] for m in B["mapa"]}
    lineas.append(f"## Mapa de rutas: A={len(mA)} · B={len(mB)}")
    solo_a = sorted(set(mA) - set(mB))
    solo_b = sorted(set(mB) - set(mA))
    metodos = sorted(k for k in set(mA) & set(mB) if mA[k] != mB[k])
    for k in solo_a:
        lineas.append(f"- Solo en A: `{k[0]}` ({k[1]})")
    for k in solo_b:
        lineas.append(f"- Solo en B: `{k[0]}` ({k[1]})")
    for k in metodos:
        lineas.append(f"- Métodos cambiados `{k[0]}`: {mA[k]} → {mB[k]}")
    if not (solo_a or solo_b or metodos):
        lineas.append("- Sin diferencias (mismas reglas, endpoints y métodos).")

    lineas += ["", "## Login por rol", "", "| Rol | A | B |", "|---|---|---|"]
    for rol in ROLES:
        la, lb = A["logins"].get(rol, {}), B["logins"].get(rol, {})
        fa = f"{la.get('status')} {la.get('location', '')}".strip()
        fb = f"{lb.get('status')} {lb.get('location', '')}".strip()
        lineas.append(f"| {rol} | {fa} | {fb} |")

    rA, rB = A["resultados"], B["resultados"]
    claves = sorted(set(rA) | set(rB))
    difs = []
    for k in claves:
        a, b = rA.get(k), rB.get(k)
        ka = a and (a.get("status"), a.get("location"), a.get("title"))
        kb = b and (b.get("status"), b.get("location"), b.get("title"))
        if ka != kb:
            difs.append((k, a, b))

    def estados(r):
        c = {}
        for v in r.values():
            c[str(v.get("status"))] = c.get(str(v.get("status")), 0) + 1
        return dict(sorted(c.items()))

    lineas += ["", f"## Combinaciones rol/método/ruta: A={len(rA)} · B={len(rB)} · distintas={len(difs)}",
               f"- Códigos A: {estados(rA)}", f"- Códigos B: {estados(rB)}", "",
               "| Combinación | A | B |", "|---|---|---|"]

    def fmt(r):
        if r is None:
            return "—"
        s = str(r.get("status"))
        if r.get("location"):
            s += f" → {r['location']}"
        if r.get("title") and r.get("status") != 302:
            s += f" «{r['title']}»"
        return s.replace("|", "\\|")

    for k, a, b in difs:
        lineas.append(f"| `{k}` | {fmt(a)} | {fmt(b)} |")

    errores_b = [(k, v) for k, v in rB.items() if v.get("status") in (500, "EXC")]
    lineas += ["", f"## Errores 500 en B ({len(errores_b)})", ""]
    for k, v in errores_b:
        msg = "; ".join(v.get("errores", [])) or v.get("error", "")
        lineas.append(f"- `{k}`: {msg[:200]}")

    texto = "\n".join(lineas) + "\n"
    if informe:
        informe.write_text(texto, encoding="utf-8")
        print(f"Informe -> {informe}")
    else:
        print(texto)
    print(f"Combinaciones distintas: {len(difs)} · 500 en B: {len(errores_b)}")
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("ejecutar")
    e.add_argument("--raiz", type=Path, required=True)
    e.add_argument("--db", required=True)
    e.add_argument("--salida", type=Path, required=True)
    c = sub.add_parser("comparar")
    c.add_argument("a", type=Path)
    c.add_argument("b", type=Path)
    c.add_argument("--informe", type=Path)
    ab = sub.add_parser("ab")
    ab.add_argument("--raiz-a", type=Path, required=True)
    ab.add_argument("--db-a", required=True)
    ab.add_argument("--raiz-b", type=Path, default=ROOT)
    ab.add_argument("--db-b", required=True)
    ab.add_argument("--dir", type=Path, required=True)
    args = ap.parse_args(argv)

    if args.cmd == "ejecutar":
        return ejecutar(args.raiz.resolve(), args.db, args.salida.resolve())
    if args.cmd == "comparar":
        return comparar(args.a, args.b, args.informe)
    args.dir.mkdir(parents=True, exist_ok=True)
    ja, jb = args.dir / "a.json", args.dir / "b.json"
    if lanzar(args.raiz_a.resolve(), args.db_a, ja) != 0:
        return 1
    if lanzar(args.raiz_b.resolve(), args.db_b, jb) != 0:
        return 1
    return comparar(ja, jb, args.dir / "regresion_ab.md")


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
