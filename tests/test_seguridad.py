"""Pruebas de seguridad de la Fase 1.

Diseñadas para ejecutarse AISLADAS (python scripts/pruebas_aisladas.py):
no conectan a PostgreSQL ni a ClickHouse reales. Las rutas que consultan la
BD se prueban con mocks.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

pytestmark = pytest.mark.skipif(
    os.getenv("DIABETCARE_PRUEBAS_AISLADAS") != "1",
    reason="Ejecutar con: python scripts/pruebas_aisladas.py",
)


def _env_sin(*quitar, **extra):
    env = {k: v for k, v in os.environ.items() if k not in quitar}
    env["DIABETCARE_NO_DOTENV"] = "1"
    env.update(extra)
    return env


def _py(code, env):
    return subprocess.run(
        [sys.executable, "-c", "import _rutas; " + code], cwd=ROOT, env=env,
        capture_output=True, text=True, timeout=120,
    )


# ---------------------------------------------------------------------------
# Tarea 1 — credenciales desde variables de entorno
# ---------------------------------------------------------------------------

class TestConfigEntorno:
    def test_config_exige_db_password(self):
        r = _py("import config", _env_sin("DB_PASSWORD"))
        assert r.returncode != 0
        assert "DB_PASSWORD" in r.stderr and "ConfigError" in r.stderr

    def test_ch_exige_password_al_conectar(self):
        r = _py("import ch_config; ch_config.get_ch_client()",
                _env_sin("CLICKHOUSE_PASSWORD"))
        assert r.returncode != 0
        assert "CLICKHOUSE_PASSWORD" in r.stderr and "ConfigError" in r.stderr

    def test_app_exige_secret_key(self):
        r = _py("import app", _env_sin("SECRET_KEY"))
        assert r.returncode != 0
        assert "SECRET_KEY" in r.stderr

    def test_app_rechaza_secret_key_corta(self):
        r = _py("import app", _env_sin("SECRET_KEY", SECRET_KEY="corta"))  # secreto-permitido: valor ficticio
        assert r.returncode != 0
        assert "32 caracteres" in r.stderr

    def test_app_importa_sin_tocar_bd(self):
        """Importar la app no abre conexiones: funciona con BD inalcanzables."""
        r = _py("import app; print('IMPORT_OK')", _env_sin())
        assert r.returncode == 0, r.stderr
        assert "IMPORT_OK" in r.stdout

    def test_entorno_de_prueba_es_inalcanzable(self):
        from config import DB_CONFIG
        assert DB_CONFIG["port"] == 1 and DB_CONFIG["host"] == "127.0.0.1"
        assert os.environ["CLICKHOUSE_PORT"] == "1"

    def test_sin_secretos_por_defecto_en_config(self):
        for f in ("nucleo/config.py", "nucleo/ch_config.py", "app.py", "nucleo/env_config.py"):
            txt = (ROOT / f).read_text(encoding="utf-8")
            assert not re.search(
                r"""getenv\(\s*["'][A-Z_]*(PASSWORD|SECRET)[A-Z_]*["']\s*,\s*["'][^"']+["']""",
                txt,
            ), f"{f} tiene un secreto con valor por defecto"

    def test_compose_sin_passwords_literales(self):
        for f in ("orquestacion/clickhouse/docker-compose.clickhouse.yaml", "orquestacion/airflow/docker-compose.yaml"):
            txt = (ROOT / f).read_text(encoding="utf-8")
            for linea in txt.splitlines():
                if re.search(r"(PASSWORD|FERNET_KEY)\s*:", linea):
                    assert "${" in linea, f"{f}: {linea.split(':')[0].strip()} sin variable"
            assert re.search(r"--password\s+\"\$\{", txt) or "--password" not in txt


# ---------------------------------------------------------------------------
# Tarea 2 — .env.example
# ---------------------------------------------------------------------------

def _vars_example():
    out = {}
    for linea in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        s = linea.strip().lstrip("#").strip()
        m = re.match(r"^([A-Z][A-Z0-9_]+)=(.*)$", s)
        if m:
            out[m.group(1)] = (m.group(2), not linea.strip().startswith("#"))
    return out


_INTERNAS = {"DIABETCARE_NO_DOTENV", "DIABETCARE_PRUEBAS_AISLADAS", "DIABETCARE_PRUEBAS_ENSAYO",
             "DIABETCARE_ROOT"}


def _vars_usadas():
    usadas = set()
    for f in ROOT.rglob("*.py"):
        if any(p in f.parts for p in (".venv", "venv", "__pycache__", ".git")):
            continue
        txt = f.read_text(encoding="utf-8", errors="ignore")
        usadas |= set(re.findall(
            r"""(?:getenv|environ\.get|opcional|requerir|flag)\(\s*["']([A-Z][A-Z0-9_]+)["']""", txt))
    for f in ("orquestacion/clickhouse/docker-compose.clickhouse.yaml", "orquestacion/airflow/docker-compose.yaml"):
        usadas |= set(re.findall(r"\$\{([A-Z][A-Z0-9_]+)", (ROOT / f).read_text(encoding="utf-8")))
    return usadas - _INTERNAS


class TestEnvExample:
    def test_cubre_todas_las_variables(self):
        faltan = _vars_usadas() - set(_vars_example())
        assert not faltan, f"Faltan en .env.example: {sorted(faltan)}"

    def test_sin_valores_sensibles(self):
        for nombre, (valor, _activa) in _vars_example().items():
            if re.search(r"PASSWORD|SECRET|FERNET|TOKEN|KEY", nombre):
                assert valor == "", f"{nombre} no debe tener valor en .env.example"

    def test_env_real_ignorado_y_example_versionable(self):
        def ignorado(ruta):
            return subprocess.run(["git", "check-ignore", "-q", ruta], cwd=ROOT).returncode == 0
        assert ignorado(".env")
        assert not ignorado(".env.example")


# ---------------------------------------------------------------------------
# Tarea 4 — debug desactivado por defecto y cookies seguras
# ---------------------------------------------------------------------------

class TestDebugYCookies:
    def test_debug_desactivado_por_defecto(self):
        r = _py("import app; print(app.app.debug, app.app.config['DEBUG'])",
                _env_sin("FLASK_DEBUG"))
        assert r.returncode == 0, r.stderr
        assert r.stdout.strip() == "False False"

    def test_debug_activable_por_entorno(self):
        r = _py("import app; print(app.app.config['DEBUG'])", _env_sin(FLASK_DEBUG="1"))
        assert r.stdout.strip() == "True"

    def test_app_run_no_tiene_debug_fijo(self):
        txt = (ROOT / "app.py").read_text(encoding="utf-8")
        assert not re.search(r"app\.run\([^)]*debug\s*=\s*True", txt)

    def test_opciones_de_cookie(self):
        import app as modulo
        cfg = modulo.app.config
        assert cfg["SESSION_COOKIE_HTTPONLY"] is True
        assert cfg["SESSION_COOKIE_SAMESITE"] == "Lax"
        assert cfg["PERMANENT_SESSION_LIFETIME"].total_seconds() == 8 * 3600


# ---------------------------------------------------------------------------
# Tarea 5 — validación de redirecciones next
# ---------------------------------------------------------------------------

from seguridad import destino_interno_seguro  # noqa: E402

HOST = "localhost:5000"


@pytest.mark.parametrize("destino,esperado", [
    ("/pacientes", "/pacientes"),
    ("/pacientes?page=2&q=ana", "/pacientes?page=2&q=ana"),
    ("/", "/"),
    ("http://localhost:5000/citas?x=1", "/citas?x=1"),
    ("https://localhost:5000/", "/"),
    ("https://evil.com", None),
    ("http://evil.com/pacientes", None),
    ("//evil.com", None),
    ("///evil.com", None),
    ("/\\evil.com", None),
    ("\\\\evil.com", None),
    ("\\evil.com", None),
    ("javascript:alert(1)", None),
    ("data:text/html,hola", None),
    ("evil.com", None),
    (" /pacientes", None),
    ("/pacientes\r\nSet-Cookie: x=1", None),
    ("http://localhost:5000.evil.com/", None),
    ("http://user@evil.com", None),
    ("", None),
    (None, None),
])
def test_destino_interno_seguro(destino, esperado):
    assert destino_interno_seguro(destino, HOST) == esperado


class TestRedireccionesEnRutas:
    """Login con usuario mockeado: no toca PostgreSQL."""

    @pytest.fixture
    def cliente(self, monkeypatch):
        import app as modulo
        from auth import User

        usuario = User(1, "admin", ["admin"], "Admin")
        monkeypatch.setattr(modulo, "authenticate", lambda conn, u, p: usuario)
        monkeypatch.setattr(modulo, "load_user_from_db", lambda conn, uid: usuario)
        monkeypatch.setattr(modulo, "_audit_login_attempt", lambda *a, **k: None)
        monkeypatch.setattr(modulo, "_iniciar_sesion", lambda conn, user: "token-prueba")
        monkeypatch.setattr(modulo, "_session_is_active", lambda: True)
        monkeypatch.setattr(modulo, "get_db_connection", _conexion_falsa)
        modulo.app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
        with modulo.app.test_client() as c:
            yield c

    @pytest.mark.parametrize("nxt", ["https://evil.com", "//evil.com", "/\\evil.com"])
    def test_login_ignora_next_externo(self, cliente, nxt):
        r = cliente.post("/login", query_string={"next": nxt},
                         data={"username": "admin", "password": "x"})
        assert r.status_code == 302
        assert r.headers["Location"] == "/"

    def test_login_respeta_next_interno(self, cliente):
        r = cliente.post("/login", query_string={"next": "/citas?page=2"},
                         data={"username": "admin", "password": "x"})
        assert r.headers["Location"] == "/citas?page=2"

    def test_login_acepta_next_absoluto_mismo_host(self, cliente):
        r = cliente.post("/login", query_string={"next": "http://localhost/historias"},
                         data={"username": "admin", "password": "x"})
        assert r.headers["Location"] == "/historias"


from contextlib import contextmanager  # noqa: E402


@contextmanager
def _conexion_falsa():
    class _Cur:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def execute(self, *a, **k): pass
        def fetchone(self): return None
        def fetchall(self): return []
    class _Conn:
        def cursor(self, *a, **k): return _Cur()
        def commit(self): pass
        def rollback(self): pass
    yield _Conn()


# ---------------------------------------------------------------------------
# Tarea 6 — /reload solo por POST y con rol admin
# ---------------------------------------------------------------------------

def _cliente_como(monkeypatch, roles):
    import app as modulo
    from auth import User

    usuario = User(7, "u", roles, "Usuario")
    monkeypatch.setattr(modulo, "load_user_from_db", lambda conn, uid: usuario)
    monkeypatch.setattr(modulo, "_session_is_active", lambda: True)
    monkeypatch.setattr(modulo, "get_db_connection", _conexion_falsa)
    modulo.app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
    c = modulo.app.test_client()
    if roles:
        with c.session_transaction() as s:
            s["_user_id"] = "7"
            s["_fresh"] = True
    return c, modulo


class TestReload:
    def test_get_no_permitido(self, monkeypatch):
        c, _ = _cliente_como(monkeypatch, ["admin"])
        assert c.get("/reload").status_code == 405

    def test_anonimo_va_al_login(self, monkeypatch):
        c, _ = _cliente_como(monkeypatch, [])
        r = c.post("/reload")
        assert r.status_code == 302 and "/login" in r.headers["Location"]

    def test_no_admin_es_rechazado(self, monkeypatch):
        c, modulo = _cliente_como(monkeypatch, ["medico"])
        lanzado = []
        monkeypatch.setattr(modulo.threading, "Thread",
                            lambda *a, **k: lanzado.append(1))
        r = c.post("/reload")
        assert r.status_code == 302 and not lanzado

    def test_admin_post_no_recarga_ni_toca_bd(self, monkeypatch):
        """Fase 2 (decisión H, opción A): la ruta se conserva pero la recarga
        la gestiona el ETL; no lanza hilos ni ejecuta SQL."""
        c, modulo = _cliente_como(monkeypatch, ["admin"])
        lanzado, sql = [], []
        monkeypatch.setattr(modulo, "reload_dataset", lambda: sql.append("recarga"))

        import threading as _th

        resultado = {}
        # El hilo de la prueba se crea ANTES de parchear threading.Thread
        # (es el mismo módulo que usa la app).
        hilo = _th.Thread(target=lambda: resultado.update(r=c.post("/reload")), daemon=True)
        monkeypatch.setattr(modulo.threading, "Thread",
                            lambda *a, **k: lanzado.append(1))
        hilo.start()
        hilo.join(10)
        assert not hilo.is_alive(), "POST /reload se bloqueó"
        r = resultado["r"]
        assert r.status_code == 200
        assert r.get_json()["status"] == "gestionado_por_etl"
        assert not lanzado and not sql

    def test_status_requiere_login(self, monkeypatch):
        c, _ = _cliente_como(monkeypatch, [])
        r = c.get("/reload/status")
        assert r.status_code == 302 and "/login" in r.headers["Location"]


# ---------------------------------------------------------------------------
# Tarea 7 — validación de sesión que falla de forma segura
# ---------------------------------------------------------------------------

def _conexion_con_fila(fila):
    @contextmanager
    def _cm():
        class _Cur:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def execute(self, *a, **k): pass
            def fetchone(self): return fila
        class _Conn:
            def cursor(self, *a, **k): return _Cur()
        yield _Conn()
    return _cm


@contextmanager
def _conexion_rota():
    raise RuntimeError("PostgreSQL caído")
    yield  # pragma: no cover


class TestSesionFallaSegura:
    def _ctx(self):
        import app as modulo
        return modulo, modulo.app.test_request_context("/")

    def test_sin_token_es_invalida(self):
        modulo, ctx = self._ctx()
        with ctx:
            assert modulo._session_is_active() is False

    def test_error_de_bd_es_invalida(self, monkeypatch):
        modulo, ctx = self._ctx()
        monkeypatch.setattr(modulo, "get_db_connection", _conexion_rota)
        with ctx:
            modulo.session["sess_token"] = "abc"
            assert modulo._session_is_active() is False

    def test_token_no_registrado_es_invalida(self, monkeypatch):
        modulo, ctx = self._ctx()
        monkeypatch.setattr(modulo, "get_db_connection", _conexion_con_fila(None))
        with ctx:
            modulo.session["sess_token"] = "abc"
            assert modulo._session_is_active() is False

    def test_token_valido_es_activa(self, monkeypatch):
        modulo, ctx = self._ctx()
        monkeypatch.setattr(modulo, "get_db_connection", _conexion_con_fila((1,)))
        with ctx:
            modulo.session["sess_token"] = "abc"
            assert modulo._session_is_active() is True

    def test_ruta_protegida_con_bd_caida_redirige_al_login(self, monkeypatch):
        import app as modulo
        from auth import User

        usuario = User(7, "u", ["admin"], "Usuario")
        monkeypatch.setattr(modulo, "load_user_from_db", lambda conn, uid: usuario)
        monkeypatch.setattr(modulo, "get_db_connection", _conexion_falsa)
        monkeypatch.setattr(modulo, "_session_is_active", lambda: False)
        modulo.app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
        c = modulo.app.test_client()
        with c.session_transaction() as s:
            s["_user_id"] = "7"
            s["sess_token"] = "abc"
        r = c.get("/usuarios")
        assert r.status_code == 302 and "/login" in r.headers["Location"]

    def test_login_falla_si_no_se_registra_la_sesion(self, monkeypatch):
        import app as modulo
        from auth import User

        usuario = User(1, "admin", ["admin"], "Admin")
        monkeypatch.setattr(modulo, "authenticate", lambda conn, u, p: usuario)
        monkeypatch.setattr(modulo, "_audit_login_attempt", lambda *a, **k: None)
        monkeypatch.setattr(modulo, "_iniciar_sesion", lambda conn, user: None)
        monkeypatch.setattr(modulo, "_login_stats", lambda: {})
        monkeypatch.setattr(modulo, "get_db_connection", _conexion_falsa)
        modulo.app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
        c = modulo.app.test_client()
        r = c.post("/login", data={"username": "admin", "password": "x"})
        assert r.status_code == 200
        assert "forma segura" in r.get_data(as_text=True)
        with c.session_transaction() as s:
            assert "_user_id" not in s and "sess_token" not in s

    def test_login_renueva_la_sesion(self, monkeypatch):
        """Evita fijación de sesión: los datos previos se descartan."""
        import app as modulo
        from auth import User

        usuario = User(1, "admin", ["admin"], "Admin")
        monkeypatch.setattr(modulo, "authenticate", lambda conn, u, p: usuario)
        monkeypatch.setattr(modulo, "_audit_login_attempt", lambda *a, **k: None)
        monkeypatch.setattr(modulo, "_iniciar_sesion", lambda conn, user: "tok")
        monkeypatch.setattr(modulo, "get_db_connection", _conexion_falsa)
        modulo.app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
        c = modulo.app.test_client()
        with c.session_transaction() as s:
            s["dato_previo"] = "atacante"
        c.post("/login", data={"username": "admin", "password": "x"})
        with c.session_transaction() as s:
            assert "dato_previo" not in s
            assert s["sess_token"] == "tok" and s["_user_id"] == "1"


# ---------------------------------------------------------------------------
# Tarea 3 — protección CSRF
# ---------------------------------------------------------------------------

_FORM = re.compile(r"<form\b[^>]*>", re.I | re.S)
_POST = re.compile(r"method\s*=\s*[\"']?post\b", re.I)
_TOKEN = '<input type="hidden" name="csrf_token" value="{{ csrf_token() }}">'


def _plantillas():
    return sorted(ROOT.glob("web/templates/**/*.html"))


class TestCSRF:
    @pytest.fixture
    def app_csrf(self, monkeypatch):
        import app as modulo
        monkeypatch.setattr(modulo, "_login_stats", lambda: {})
        monkeypatch.setattr(modulo, "get_db_connection", _conexion_falsa)
        monkeypatch.setattr(modulo, "authenticate", lambda conn, u, p: None)
        monkeypatch.setattr(modulo, "_audit_login_attempt", lambda *a, **k: None)
        anterior = modulo.app.config.get("WTF_CSRF_ENABLED", True)
        modulo.app.config.update(TESTING=True, WTF_CSRF_ENABLED=True)
        yield modulo
        modulo.app.config["WTF_CSRF_ENABLED"] = anterior

    def test_todos_los_formularios_post_tienen_token(self):
        sin_token = []
        total = 0
        for f in _plantillas():
            txt = f.read_text(encoding="utf-8")
            for m in _FORM.finditer(txt):
                if _POST.search(m.group(0)):
                    total += 1
                    if not txt[m.end():].startswith(_TOKEN):
                        sin_token.append(f"{f.relative_to(ROOT)}:{txt[:m.start()].count(chr(10)) + 1}")
        assert total >= 61
        assert not sin_token, f"Formularios POST sin csrf_token: {sin_token}"

    def test_base_expone_meta_csrf(self):
        txt = (ROOT / "web" / "templates" / "base.html").read_text(encoding="utf-8")
        assert '<meta name="csrf-token" content="{{ csrf_token() }}">' in txt

    def test_post_sin_token_devuelve_400(self, app_csrf):
        c = app_csrf.app.test_client()
        r = c.post("/login", data={"username": "a", "password": "b"})
        assert r.status_code == 400
        assert "Solicitud no válida" in r.get_data(as_text=True)

    def test_post_con_token_invalido_devuelve_400(self, app_csrf):
        c = app_csrf.app.test_client()
        c.get("/login")
        r = c.post("/login", data={"username": "a", "password": "b", "csrf_token": "falso"})
        assert r.status_code == 400

    def test_post_con_token_valido_pasa(self, app_csrf):
        c = app_csrf.app.test_client()
        html = c.get("/login").get_data(as_text=True)
        token = re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)
        r = c.post("/login", data={"username": "a", "password": "b", "csrf_token": token})
        assert r.status_code == 200
        assert "incorrectos" in r.get_data(as_text=True)

    def test_cabecera_x_csrftoken_aceptada(self, app_csrf):
        c = app_csrf.app.test_client()
        html = c.get("/login").get_data(as_text=True)
        token = re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)
        r = c.post("/login", data={"username": "a", "password": "b"},
                   headers={"X-CSRFToken": token})
        assert r.status_code == 200

    def test_accion_protegida_sin_token_400_y_sin_efecto(self, app_csrf, monkeypatch):
        from auth import User

        usuario = User(7, "u", ["admin"], "Admin")
        monkeypatch.setattr(app_csrf, "load_user_from_db", lambda conn, uid: usuario)
        monkeypatch.setattr(app_csrf, "_session_is_active", lambda: True)
        llamado = []
        monkeypatch.setitem(app_csrf.app.view_functions, "clinicas_crear",
                            lambda: llamado.append(1) or "ejecutada")
        c = app_csrf.app.test_client()
        with c.session_transaction() as s:
            s["_user_id"] = "7"
        r = c.post("/clinicas/crear", data={"nombre": "X", "ciudad": "Y"})
        assert r.status_code == 400
        assert not llamado, "la vista no debe ejecutarse sin token"


# ---------------------------------------------------------------------------
# Tarea 8 — usuarios y contraseñas demo
# ---------------------------------------------------------------------------

_DEMO_LITERAL = re.compile(r"\b(admin|medico|analista|jefe|clinica|paciente|test)123\b")
_EXCLUIR: set[str] = set()  # app.py.bak se archivó fuera del repositorio


def _archivos_versionables():
    r = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT, capture_output=True, text=True, check=True,
    )
    for f in r.stdout.splitlines():
        if f in _EXCLUIR or not f.endswith((".py", ".html", ".yaml", ".yml", ".md", ".txt", ".js")):
            continue
        p = ROOT / f
        if p.exists():
            yield f, p.read_text(encoding="utf-8", errors="ignore")


class TestDemo:
    def test_sin_passwords_demo_literales(self):
        con_literal = [f for f, txt in _archivos_versionables() if _DEMO_LITERAL.search(txt)]
        assert not con_literal, f"Contraseñas demo escritas en: {con_literal}"

    def test_semilla_se_detiene_sin_passwords_antes_de_tocar_bd(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("DEMO_")}
        env["DIABETCARE_NO_DOTENV"] = "1"
        # Base desechable (puerto cerrado igualmente): el guardián de Fase 2
        # (guardia_bd) deja pasar y se comprueba la parada por contraseñas.
        env["DB_NAME"] = "diabetcare_no_existe_pytest"
        for script in ("init_operativo.py", "init_portal_paciente.py", "init_suscripciones.py"):
            r = subprocess.run([sys.executable, str(ROOT / "datos" / "bd" / script)], cwd=ROOT, env=env,
                               capture_output=True, text=True, timeout=60)
            assert r.returncode != 0, script
            assert "ConfigError" in r.stderr and "DEMO_" in r.stderr, script
            assert "No se pudo conectar" not in r.stdout, f"{script} intentó conectar antes"

    def test_verificar_passwords_demo(self, monkeypatch):
        from env_config import ConfigError, verificar_passwords_demo
        monkeypatch.setenv("DEMO_ADMIN_PASSWORD", "x")
        monkeypatch.delenv("DEMO_MEDICO_PASSWORD", raising=False)
        verificar_passwords_demo("admin")
        with pytest.raises(ConfigError, match="DEMO_MEDICO_PASSWORD"):
            verificar_passwords_demo("admin", "medico")

    @pytest.fixture
    def login_html(self, monkeypatch):
        import app as modulo
        monkeypatch.setattr(modulo, "_login_stats", lambda: {})
        modulo.app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)

        def _render():
            return modulo.app.test_client().get("/login").get_data(as_text=True)
        return _render

    def test_pista_demo_oculta_por_defecto(self, login_html, monkeypatch):
        monkeypatch.delenv("SHOW_DEMO_HINT", raising=False)
        monkeypatch.setenv("DEMO_ADMIN_PASSWORD", "valor-demo-xyz")
        html = login_html()
        assert "login-hint" not in html and "valor-demo-xyz" not in html

    def test_pista_demo_activable(self, login_html, monkeypatch):
        monkeypatch.setenv("SHOW_DEMO_HINT", "1")
        monkeypatch.setenv("DEMO_ADMIN_PASSWORD", "valor-demo-xyz")
        html = login_html()
        assert "login-hint" in html and "admin / valor-demo-xyz" in html

    def test_pruebas_con_login_real_toman_password_del_entorno(self):
        for f in ("tests/conftest.py", "tests/test_informes.py", "tests/test_sesiones.py"):
            txt = (ROOT / f).read_text(encoding="utf-8")
            assert "password_prueba(" in txt, f

