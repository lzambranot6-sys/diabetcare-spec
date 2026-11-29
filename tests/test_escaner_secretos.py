"""Pruebas del escáner de secretos y de los hooks de git (Fase 1, Tarea 9).

Este archivo contiene CASOS SINTÉTICOS con forma de secreto para comprobar el
escáner; por eso está en RUTAS_PERMITIDAS de scripts/escanear_secretos.py.
No tocan bases de datos: los hooks se prueban en repositorios temporales.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

# ---------------------------------------------------------------------------
# Tarea 9 — detección de secretos antes de commit / push
# ---------------------------------------------------------------------------

sys.path.insert(0, str(ROOT / "scripts"))
import escanear_secretos as esc  # noqa: E402

_FICTICIO = "Zq7" + "pL0ngV4lor"  # valor ficticio construido para no dispararse aquí


class TestEscanerSecretos:
    @pytest.mark.parametrize("ruta,linea", [
        ("a.py", f'DB_PASSWORD = "{_FICTICIO}"'),
        ("a.py", f'cfg = {{"password": "{_FICTICIO}"}}'),
        ("a.py", f'os.getenv("SECRET_KEY", "{_FICTICIO}")'),
        ("a.py", f'generate_password_hash("{_FICTICIO}")'),
        ("a.py", f"url = 'postgresql://user:{_FICTICIO}@host/db'"),
        ("a.py", "-----BEGIN RSA " + "PRIVATE KEY-----"),
        ("a.py", "token = 'ghp_" + "a" * 36 + "'"),
        ("x.yaml", f"    DB_PASSWORD: {_FICTICIO}"),
        ("x.yaml", f'    AIRFLOW__CORE__FERNET_KEY: "{_FICTICIO}"'),
        ("a.html", "admin / admin" + "123"),
    ])
    def test_detecta(self, ruta, linea):
        assert esc.escanear_texto(ruta, linea), linea

    @pytest.mark.parametrize("ruta,linea", [
        ("a.py", 'password = request.form.get("password") or ""'),
        ("a.py", 'DB_PASSWORD = requerir("DB_PASSWORD")'),
        ("a.py", 'password = os.getenv("SMTP_PASSWORD") or ""'),
        ("a.py", 'p = "${DB_PASSWORD}"'),
        ("x.yaml", '    DB_PASSWORD: "${DB_PASSWORD:?Define DB_PASSWORD en .env}"'),
        ("x.yaml", "    url: postgresql+psycopg2://airflow:${AIRFLOW_DB_PASSWORD:?x}@postgres/airflow"),
        ("a.html", '<input type="password" name="password">'),
        ("a.py", f'X_PASSWORD = "{_FICTICIO}"  # secreto-permitido: prueba'),
    ])
    def test_no_detecta_inofensivos(self, ruta, linea):
        assert not esc.escanear_texto(ruta, linea), linea

    @pytest.mark.parametrize("ruta", [
        ".env", "config/.env", ".env.local", "backups/x.json",
        "outbox_portal/20260101_correo.txt", "volcado.dump", "clave.pem",
        "app.py.bak", "config.py.orig", "settings.old", "app.py~", "app_backup.py",
        "x.bak.1", "clickhouse_backup.tar.gz", "pg_dump_2026.sql", "db-dump.sql",
        "datos.sqlite", "copia.7z",
    ])
    def test_rutas_prohibidas(self, ruta):
        assert esc.revisar_ruta(ruta)

    @pytest.mark.parametrize("ruta", [".env.example", "outbox_portal/.gitkeep", "app.py",
                                      "db/migrations/001_init.sql", "backups_util.py",
                                      "templates/error_csrf.html"])
    def test_rutas_permitidas(self, ruta):
        assert not esc.revisar_ruta(ruta)

    def test_no_imprime_valores(self, tmp_path, capsys):
        h = esc.escanear_texto("a.py", f'DB_PASSWORD = "{_FICTICIO}"')
        assert _FICTICIO not in " ".join(str(x) for x in h)


class TestHooksEnRepoTemporal:
    """Commit real en un repositorio desechable (no toca el repositorio del proyecto)."""

    @pytest.fixture
    def repo(self, tmp_path):
        env = {**os.environ, "DIABETCARE_PYTHON": sys.executable}

        def git(*a, check=True):
            return subprocess.run(["git", *a], cwd=tmp_path, capture_output=True,
                                  text=True, check=check, env=env)
        git("init", "-q")
        git("config", "user.email", "pruebas@example.invalid")
        git("config", "user.name", "Pruebas")
        git("config", "commit.gpgsign", "false")
        git("config", "core.hooksPath", (ROOT / ".githooks").as_posix())
        (tmp_path / "scripts").mkdir()
        (tmp_path / "scripts" / "escanear_secretos.py").write_bytes(
            (ROOT / "scripts" / "escanear_secretos.py").read_bytes())
        git("add", "scripts")
        git("commit", "-q", "-m", "inicial")
        return tmp_path, git

    def test_bloquea_commit_con_secreto(self, repo):
        ruta, git = repo
        (ruta / "config.py").write_text(f'DB_PASSWORD = "{_FICTICIO}"\n', encoding="utf-8")
        git("add", "config.py")
        r = git("commit", "-m", "con secreto", check=False)
        assert r.returncode != 0
        assert "asignacion-secreto" in r.stderr and _FICTICIO not in r.stderr + r.stdout

    def test_bloquea_env(self, repo):
        ruta, git = repo
        (ruta / ".env").write_text("X=1\n", encoding="utf-8")
        git("add", "-f", ".env")
        r = git("commit", "-m", "env", check=False)
        assert r.returncode != 0 and "ruta-prohibida" in r.stderr

    def test_permite_commit_limpio(self, repo):
        ruta, git = repo
        (ruta / "config.py").write_text('DB_PASSWORD = requerir("DB_PASSWORD")\n', encoding="utf-8")
        git("add", "config.py")
        r = git("commit", "-m", "limpio", check=False)
        assert r.returncode == 0, r.stderr

    def test_escaneo_de_rango(self, repo):
        ruta, git = repo
        (ruta / "a.yaml").write_text(f"DB_PASSWORD: {_FICTICIO}\n", encoding="utf-8")
        git("add", "a.yaml")
        git("commit", "-q", "--no-verify", "-m", "saltado")
        r = subprocess.run([sys.executable, "scripts/escanear_secretos.py", "--rango", "HEAD~1..HEAD"],
                           cwd=ruta, capture_output=True, text=True)
        assert r.returncode == 1 and "a.yaml:1" in r.stderr

    def test_arbol_del_proyecto_limpio(self):
        """El árbol de trabajo (versionado + no ignorado) no contiene secretos."""
        r = subprocess.run([sys.executable, "scripts/escanear_secretos.py", "--todo"],
                           cwd=ROOT, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
