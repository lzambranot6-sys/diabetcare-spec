"""Escáner de secretos para DiabetCare (repositorio PÚBLICO).

Nunca imprime el valor detectado: solo archivo, línea y regla.

Modos:
    python scripts/escanear_secretos.py --staged        # lo preparado para commit (hook pre-commit)
    python scripts/escanear_secretos.py --rango A..B    # commits a publicar (hook pre-push)
    python scripts/escanear_secretos.py --todo          # árbol de trabajo (versionado + no ignorado)

Código de salida: 0 = limpio, 1 = hallazgos, 2 = error de uso.

Falsos positivos: añade al final de la línea el comentario
    secreto-permitido
(p. ej. `# secreto-permitido: valor ficticio de prueba`) o incluye la ruta en
RUTAS_PERMITIDAS con una justificación.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import PurePosixPath

TAM_MAX = 10 * 1024 * 1024  # 10 MB
MARCA_PERMITIDO = "secreto-permitido"

# Archivos que nunca deben versionarse (datos sensibles / secretos).
RUTAS_PROHIBIDAS = [
    (re.compile(r"(^|/)\.env$"), "archivo .env (usa .env.example)"),
    (re.compile(r"(^|/)\.env\.(?!example$)[^/]+$"), "variante de .env"),
    (re.compile(r"(^|/)backups/"), "respaldo de datos clínicos"),
    (re.compile(r"(^|/)outbox_portal/(?!\.gitkeep$)"), "correos del portal (datos personales)"),
    (re.compile(r"\.(dump|backup|sql\.gz)$"), "volcado de base de datos"),
    (re.compile(r"\.(pem|key|p12|pfx)$"), "clave o certificado privado"),
    (re.compile(r"(\.(bak|orig|old)|~)$|\.bak\.[^/]+$|[_.-]backup\.[^/]+$"),
     "copia de respaldo de un archivo (puede contener secretos)"),
    (re.compile(r"(^|/)(clickhouse_backup[^/]*|pg_dump[^/]*|[^/]*[_.-]dump\.sql)$"),
     "respaldo de base de datos"),
    (re.compile(r"\.(sqlite3?|tgz|7z|rar)$"), "base de datos o archivo comprimido"),
]

# Rutas cuyo contenido no se analiza (con motivo).
RUTAS_PERMITIDAS = {
    "scripts/escanear_secretos.py": "contiene los propios patrones de detección",
    "tests/test_escaner_secretos.py": "casos sintéticos para probar el escáner",
}

_VALOR = r"""["']([^"'\s]{4,})["']"""
REGLAS = [
    ("asignacion-secreto", re.compile(
        r"""(?i)\b[\w.-]*(password|passwd|pwd|secret|token|api_?key|fernet)[\w.-]*["']?\s*[:=]\s*""" + _VALOR)),
    ("getenv-secreto-por-defecto", re.compile(
        r"""(?i)getenv\(\s*["'][A-Z0-9_]*(PASSWORD|SECRET|TOKEN|KEY)[A-Z0-9_]*["']\s*,\s*["'][^"']+["']""")),
    ("compose-secreto-literal", re.compile(
        r"""(?i)^\s*-?\s*[A-Z0-9_]*(PASSWORD|SECRET|TOKEN|FERNET_KEY)[A-Z0-9_]*\s*[:=]\s*(?!["']?\$\{)["']?[^\s"'#$][^\s"'#]{2,}""")),
    ("hash-de-password-literal", re.compile(r"""generate_password_hash\(\s*["'][^"']+["']""")),
    ("url-con-credenciales", re.compile(r"""[a-z][a-z0-9+.-]*://[^/\s:@'"]+:(?!\$\{)[^/\s@'"]+@""", re.I)),
    ("clave-privada", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("token-github", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b")),
    ("clave-aws", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("token-slack", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b")),
    ("password-demo-conocida", re.compile(r"\b(admin|medico|analista|jefe|clinica|paciente|test)1" r"23\b")),
]

# Valores que no son secretos aunque aparezcan tras "password =".
VALORES_INOFENSIVOS = re.compile(
    r"""(?ix)^(
        \$\{.*\} | \{\{.*\}\} | <[^>]+> | \*+ | x+ |
        cambia[-_ ]?esto | changeme | your[-_].* | tu[-_].* | ejemplo | example |
        password | contraseña | none | null | true | false | ficticia | falso
    )$""")

# Reglas que solo aplican a archivos de configuración (no a código Python).
SOLO_CONFIG = {"compose-secreto-literal"}
EXT_CONFIG = (".yaml", ".yml", ".env", ".ini", ".cfg", ".toml", ".properties", ".conf")

EXT_BINARIAS = (".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".parquet", ".gz",
                ".zip", ".pyc", ".docx", ".xlsx", ".woff", ".woff2", ".ttf")


@dataclass
class Hallazgo:
    ruta: str
    linea: int
    regla: str

    def __str__(self):
        return f"{self.ruta}:{self.linea}: {self.regla}" if self.linea else f"{self.ruta}: {self.regla}"


def revisar_ruta(ruta: str) -> list[Hallazgo]:
    ruta = str(PurePosixPath(ruta.replace("\\", "/")))
    return [Hallazgo(ruta, 0, f"ruta-prohibida ({motivo})")
            for patron, motivo in RUTAS_PROHIBIDAS if patron.search(ruta)]


def escanear_texto(ruta: str, texto: str) -> list[Hallazgo]:
    ruta = ruta.replace("\\", "/")
    if ruta in RUTAS_PERMITIDAS or ruta.lower().endswith(EXT_BINARIAS):
        return []
    es_config = ruta.lower().endswith(EXT_CONFIG) or "/.env" in f"/{ruta}" or         ruta.rsplit("/", 1)[-1].lower().startswith("dockerfile")
    hallazgos = []
    for n, linea in enumerate(texto.splitlines(), 1):
        if MARCA_PERMITIDO in linea:
            continue
        for nombre, patron in REGLAS:
            if nombre in SOLO_CONFIG and not es_config:
                continue
            m = patron.search(linea)
            if not m:
                continue
            if nombre == "asignacion-secreto" and VALORES_INOFENSIVOS.match(m.group(2)):
                continue
            hallazgos.append(Hallazgo(ruta, n, nombre))
            break
    return hallazgos


# ---------------------------------------------------------------------------
# Fuentes de contenido
# ---------------------------------------------------------------------------

def _git(*args, binario=False):
    r = subprocess.run(["git", *args], capture_output=True, check=True)
    return r.stdout if binario else r.stdout.decode("utf-8", errors="replace")


def _decodificar(datos: bytes) -> str | None:
    if b"\x00" in datos[:8000]:
        return None  # binario
    return datos.decode("utf-8", errors="replace")


def escanear_staged() -> list[Hallazgo]:
    hallazgos = []
    rutas = _git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z").split("\0")
    for ruta in filter(None, rutas):
        hallazgos += revisar_ruta(ruta)
        tam = int(_git("cat-file", "-s", f":{ruta}").strip() or 0)
        if tam > TAM_MAX:
            hallazgos.append(Hallazgo(ruta, 0, f"archivo grande ({tam // 1024 // 1024} MB > 10 MB)"))
            continue
        texto = _decodificar(_git("show", f":{ruta}", binario=True))
        if texto is not None:
            hallazgos += escanear_texto(ruta, texto)
    return hallazgos


def escanear_rango(rango: str) -> list[Hallazgo]:
    """Revisa las líneas AÑADIDAS en los commits del rango (para pre-push)."""
    hallazgos = []
    # El rango puede ser "A..B" o "SHA --not --remotes" (rama nueva en pre-push).
    diff = _git("log", "-p", "--no-color", "--format=", "--unified=0", *rango.split())
    ruta, n = None, 0
    for linea in diff.splitlines():
        if linea.startswith("+++ "):
            ruta = linea[6:] if linea.startswith("+++ b/") else None
            if ruta:
                hallazgos += revisar_ruta(ruta)
        elif linea.startswith("@@"):
            m = re.search(r"\+(\d+)", linea)
            n = int(m.group(1)) - 1 if m else 0
        elif ruta and linea.startswith("+"):
            n += 1
            for h in escanear_texto(ruta, linea[1:]):
                hallazgos.append(Hallazgo(ruta, n, h.regla))
    return hallazgos


def escanear_todo() -> list[Hallazgo]:
    hallazgos = []
    rutas = _git("ls-files", "--cached", "--others", "--exclude-standard", "-z").split("\0")
    for ruta in filter(None, rutas):
        hallazgos += revisar_ruta(ruta)
        try:
            with open(ruta, "rb") as f:
                datos = f.read(TAM_MAX + 1)
        except OSError:
            continue
        if len(datos) > TAM_MAX:
            hallazgos.append(Hallazgo(ruta, 0, "archivo grande (> 10 MB)"))
            continue
        texto = _decodificar(datos)
        if texto is not None:
            hallazgos += escanear_texto(ruta, texto)
    return hallazgos


def main(argv=None) -> int:
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--staged", action="store_true")
    g.add_argument("--rango")
    g.add_argument("--todo", action="store_true")
    args = ap.parse_args(argv)

    try:
        if args.staged:
            hallazgos, origen = escanear_staged(), "cambios preparados"
        elif args.rango:
            hallazgos, origen = escanear_rango(args.rango), f"commits {args.rango}"
        else:
            hallazgos, origen = escanear_todo(), "árbol de trabajo"
    except subprocess.CalledProcessError as e:
        print(f"escanear_secretos: error de git: {e}", file=sys.stderr)
        return 2

    if not hallazgos:
        print(f"escanear_secretos: sin secretos en {origen}.")
        return 0
    print(f"escanear_secretos: {len(hallazgos)} posible(s) secreto(s) en {origen} "
          "(no se muestran valores):", file=sys.stderr)
    for h in hallazgos:
        print(f"  - {h}", file=sys.stderr)
    print("\nMueve el valor a .env (ver .env.example). Si es un falso positivo, añade "
          f"'{MARCA_PERMITIDO}' en un comentario de esa línea.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
