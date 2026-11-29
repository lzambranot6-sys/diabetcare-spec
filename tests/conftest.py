import csv
import pytest

# ---------------------------------------------------------------------------
# DB_CONFIG is imported from config.py (shared constant)
# ---------------------------------------------------------------------------
from config import DB_CONFIG

# ---------------------------------------------------------------------------
# Fixture: test_db_connection
# Provides a live psycopg2 connection to the diabetcare database.
# Yields the connection and closes it after the test.
# ---------------------------------------------------------------------------
@pytest.fixture
def test_db_connection():
    try:
        import psycopg2
        conn = psycopg2.connect(**DB_CONFIG)
        yield conn
        conn.close()
    except Exception as exc:
        pytest.skip(f"PostgreSQL not available: {exc}")


# ---------------------------------------------------------------------------
# Fixture: isolated_db
# Base de datos DESECHABLE para tests destructivos (DROP / TRUNCATE).
# test_init_db y test_load_csv borraban tablas de la base real
# (clinicas, medicos, diabetes_clinical) porque usaban DB_CONFIG tal cual.
# Mientras dura el test, DB_CONFIG (el mismo dict que importan init_db y
# load_csv) apunta a "<dbname>_pytest"; al terminar se restaura.
# ---------------------------------------------------------------------------
import os as _os

TEST_DB_NAME = _os.getenv("DB_TEST_NAME", f"{DB_CONFIG['dbname']}_pytest")


@pytest.fixture
def isolated_db():
    import psycopg2
    from psycopg2 import sql

    real = dict(DB_CONFIG)
    if TEST_DB_NAME == real["dbname"]:
        pytest.fail("DB_TEST_NAME no puede ser la base real")
    try:
        admin = psycopg2.connect(**{**real, "dbname": "postgres"})
        admin.autocommit = True
        with admin.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (TEST_DB_NAME,))
            if not cur.fetchone():
                cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(TEST_DB_NAME)))
        admin.close()
    except Exception as exc:
        pytest.skip(f"PostgreSQL not available: {exc}")

    DB_CONFIG["dbname"] = TEST_DB_NAME
    try:
        conn = psycopg2.connect(**DB_CONFIG)
        try:
            yield conn
        finally:
            conn.close()
    finally:
        DB_CONFIG.clear()
        DB_CONFIG.update(real)


# ---------------------------------------------------------------------------
# Fixture: app_client
# Provides a Flask test client.  The import is deferred so that tests can
# run even before app.py exists — the fixture will be skipped automatically
# if app.py is not yet present.
# ---------------------------------------------------------------------------
@pytest.fixture
def app_client():
    try:
        from app import app  # noqa: PLC0415
        app.config["TESTING"] = True
        app.config["WTF_CSRF_ENABLED"] = False
        with app.test_client() as client:
            yield client
    except ImportError:
        pytest.skip("app.py not yet available")


def password_prueba(usuario: str) -> str:
    """Contraseña de un usuario real para pruebas que inician sesión.

    Se toma de TEST_<USUARIO>_PASSWORD (.env); si no está, la prueba se salta.
    Repositorio público: nunca escribir contraseñas en los tests.
    """
    import os

    from env_config import cargar_env

    cargar_env()
    valor = os.getenv(f"TEST_{usuario.upper()}_PASSWORD")
    if not valor:
        pytest.skip(f"Define TEST_{usuario.upper()}_PASSWORD en .env para esta prueba")
    return valor


def _login_client(client, username: str, password: str):
    return client.post(
        "/login",
        data={"username": username, "password": password},
        follow_redirects=False,
    )


@pytest.fixture
def admin_client(app_client):
    resp = _login_client(app_client, "admin", password_prueba("admin"))
    if resp.status_code not in (302, 200):
        pytest.skip(f"Login admin falló (HTTP {resp.status_code})")
    yield app_client


@pytest.fixture
def medico_client(app_client):
    resp = _login_client(app_client, "medico", password_prueba("medico"))
    if resp.status_code not in (302, 200):
        pytest.skip(f"Login medico falló (HTTP {resp.status_code})")
    yield app_client


@pytest.fixture
def operativo_ready(test_db_connection):
    """Salta si no está aplicado init_operativo / init_hospital."""
    with test_db_connection.cursor() as cur:
        cur.execute(
            "SELECT EXISTS (SELECT 1 FROM information_schema.tables "
            "WHERE table_schema = 'public' AND table_name = 'medicos')"
        )
        if not cur.fetchone()[0]:
            pytest.skip("Esquema operativo no inicializado (python init_operativo.py)")
    return test_db_connection


# ---------------------------------------------------------------------------
# Fixture: sample_csv_builder
# Factory fixture that creates a temporary CSV file with the 16 expected
# clinical columns and returns its path.
#
# Usage inside a test:
#   def test_something(sample_csv_builder):
#       path = sample_csv_builder([{"year": 2021, "gender": "Male", ...}])
# ---------------------------------------------------------------------------

CSV_COLUMNS = [
    "year",
    "gender",
    "age",
    "location",
    "race:AfricanAmerican",
    "race:Asian",
    "race:Caucasian",
    "race:Hispanic",
    "race:Other",
    "hypertension",
    "heart_disease",
    "smoking_history",
    "bmi",
    "hbA1c_level",
    "blood_glucose_level",
    "diabetes",
]


@pytest.fixture
def sample_csv_builder(tmp_path):
    """Return a factory function that writes rows to a temp CSV and yields its path."""

    created_files = []

    def _build(rows: list[dict], filename: str = "sample.csv") -> str:
        """
        Build a CSV file at tmp_path/filename from *rows*.

        Each dict in *rows* must contain the 16 expected column keys.
        Missing keys default to empty string.  Returns the absolute path
        to the created file as a string.
        """
        filepath = tmp_path / filename
        with open(filepath, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=CSV_COLUMNS)
            writer.writeheader()
            for row in rows:
                # Fill missing columns with empty string
                complete_row = {col: row.get(col, "") for col in CSV_COLUMNS}
                writer.writerow(complete_row)
        created_files.append(filepath)
        return str(filepath)

    yield _build
