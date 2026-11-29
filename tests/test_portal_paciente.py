"""Portal del paciente — cita destacada en /mi-salud."""

import secrets

import pytest
from werkzeug.security import generate_password_hash


def _login(client, username, password):
    return client.post(
        "/login",
        data={"username": username, "password": password},
        follow_redirects=False,
    )


@pytest.fixture
def paciente_portal_ctx(operativo_ready):
    """Paciente + usuario portal aislados para pruebas de home."""
    conn = operativo_ready
    # Fase 3: código y usuario únicos por ejecución. Antes eran fijos y, si la
    # limpieza fallaba (p. ej. por las FK de pg_001), la siguiente ejecución
    # chocaba con los restos (clave duplicada).
    sufijo = secrets.token_hex(3)
    username = f"test_portalhome_{sufijo}"
    codigo = f"PAC-TESTPORTAL-{sufijo}"
    password = secrets.token_urlsafe(16)  # usuario temporal de la prueba
    citas = []

    with conn.cursor() as cur:
        cur.execute("SELECT id_clinica FROM clinicas ORDER BY id_clinica LIMIT 1")
        cli = cur.fetchone()
        cur.execute("SELECT id_medico FROM medicos ORDER BY id_medico LIMIT 1")
        med = cur.fetchone()
        cur.execute("SELECT id_rol FROM rol WHERE codigo = 'paciente'")
        rol = cur.fetchone()
        if not (cli and med and rol):
            pytest.skip("Faltan clínicas, médicos o rol paciente en PG")
        id_cli, id_med, id_rol = cli[0], med[0], rol[0]

        cur.execute(
            """
            INSERT INTO pacientes
              (codigo_paciente, nombres, apellidos, id_clinica, activo)
            VALUES (%s, 'Test', 'PortalHome', %s, TRUE)
            RETURNING id_paciente
            """,
            (codigo, id_cli),
        )
        id_pac = cur.fetchone()[0]

        cur.execute("DELETE FROM usuario_rol WHERE id_usuario IN (SELECT id_usuario FROM usuarios WHERE username = %s)", (username,))
        cur.execute("DELETE FROM usuarios WHERE username = %s", (username,))
        cur.execute(
            """
            INSERT INTO usuarios
              (username, password_hash, nombre, id_clinica, id_paciente, activo)
            VALUES (%s, %s, %s, %s, %s, TRUE)
            RETURNING id_usuario
            """,
            (username, generate_password_hash(password), "Test Portal", id_cli, id_pac),
        )
        id_usr = cur.fetchone()[0]
        cur.execute(
            "INSERT INTO usuario_rol (id_usuario, id_rol) VALUES (%s, %s) ON CONFLICT DO NOTHING",
            (id_usr, id_rol),
        )
    conn.commit()

    ctx = {
        "conn": conn,
        "id_pac": id_pac,
        "id_med": id_med,
        "id_cli": id_cli,
        "username": username,
        "password": password,
        "citas": citas,
    }
    yield ctx

    # Limpieza SOLO de lo que creó esta prueba. Con las FK de pg_001 un usuario
    # con sesiones o auditoría no se puede borrar: se eliminan antes esos
    # registros suyos. Si algo falla, se revierte y se avisa (sin abortar).
    conn.rollback()
    try:
        with conn.cursor() as cur:
            for id_cita in citas:
                cur.execute("DELETE FROM citas WHERE id_cita = %s", (id_cita,))
            for tabla in ("sesiones_usuario", "auditoria_log"):
                cur.execute(f"DELETE FROM {tabla} WHERE id_usuario = %s", (id_usr,))
            cur.execute("DELETE FROM intentos_login WHERE username = %s", (username,))
            cur.execute("DELETE FROM usuario_rol WHERE id_usuario = %s", (id_usr,))
            cur.execute("DELETE FROM usuarios WHERE id_usuario = %s", (id_usr,))
            cur.execute("DELETE FROM pacientes WHERE id_paciente = %s", (id_pac,))
        conn.commit()
    except Exception as e:  # pragma: no cover - solo informativo
        conn.rollback()
        import warnings
        warnings.warn(f"No se pudieron limpiar los datos de la prueba del portal: {e}")


@pytest.fixture
def paciente_portal_client(app_client, paciente_portal_ctx):
    resp = _login(
        app_client,
        paciente_portal_ctx["username"],
        paciente_portal_ctx["password"],
    )
    if resp.status_code not in (302, 200):
        pytest.skip(f"Login paciente falló (HTTP {resp.status_code})")
    yield app_client, paciente_portal_ctx


def _insert_cita(ctx, *, days_offset, estado_codigo):
    conn = ctx["conn"]
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id_estado_cita FROM cat_estado_cita WHERE codigo = %s",
            (estado_codigo,),
        )
        row = cur.fetchone()
        if not row:
            pytest.skip(f"Estado {estado_codigo} no configurado")
        id_estado = row[0]
        interval = f"{abs(days_offset)} day"
        sign = "+" if days_offset >= 0 else "-"
        cur.execute(
            f"""
            INSERT INTO citas (id_paciente, id_medico, id_clinica, id_estado_cita,
                               fecha_hora, motivo, notas)
            VALUES (%s, %s, %s, %s, NOW() {sign} interval '{interval}',
                    'Prueba portal home', 'auto')
            RETURNING id_cita
            """,
            (ctx["id_pac"], ctx["id_med"], ctx["id_cli"], id_estado),
        )
        id_cita = cur.fetchone()[0]
    conn.commit()
    ctx["citas"].append(id_cita)
    return id_cita


def test_portal_home_muestra_proxima_cita(paciente_portal_client):
    client, ctx = paciente_portal_client
    _insert_cita(ctx, days_offset=3, estado_codigo="PROG")

    resp = client.get("/mi-salud", follow_redirects=True)
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "Bienvenido de nuevo" in html
    assert "próxima cita" in html
    assert "Ver mis citas" in html
    assert "Última cita" not in html


def test_portal_home_muestra_ultima_cita_sin_futuras(paciente_portal_client):
    client, ctx = paciente_portal_client
    _insert_cita(ctx, days_offset=-5, estado_codigo="ATEN")

    resp = client.get("/mi-salud", follow_redirects=True)
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "Bienvenido de nuevo" in html
    assert "última cita" in html
    assert "próxima cita" not in html.lower()
    assert "Ver mis citas" in html
