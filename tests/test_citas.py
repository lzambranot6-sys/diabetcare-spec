"""Pruebas de transición de estados de citas (PROG → ATEN / NOAS / CANC)."""

import pytest


@pytest.fixture
def cita_programada(operativo_ready):
    """Crea una cita PROG de prueba y la elimina al final."""
    conn = operativo_ready
    with conn.cursor() as cur:
        cur.execute("SELECT id_estado_cita FROM cat_estado_cita WHERE codigo = 'PROG'")
        row = cur.fetchone()
        if not row:
            pytest.skip("cat_estado_cita sin código PROG")
        id_prog = row[0]

        cur.execute("SELECT id_paciente FROM pacientes ORDER BY id_paciente LIMIT 1")
        pac = cur.fetchone()
        cur.execute("SELECT id_medico FROM medicos ORDER BY id_medico LIMIT 1")
        med = cur.fetchone()
        cur.execute("SELECT id_clinica FROM clinicas ORDER BY id_clinica LIMIT 1")
        cli = cur.fetchone()
        if not (pac and med and cli):
            pytest.skip("Faltan pacientes/médicos/clínicas en PG")

        cur.execute(
            """
            INSERT INTO citas (id_paciente, id_medico, id_clinica, id_estado_cita,
                               fecha_hora, motivo, notas)
            VALUES (%s, %s, %s, %s, NOW() + interval '1 day', 'Prueba pytest', 'auto')
            RETURNING id_cita
            """,
            (pac[0], med[0], cli[0], id_prog),
        )
        id_cita = cur.fetchone()[0]
    conn.commit()
    yield id_cita
    with conn.cursor() as cur:
        cur.execute("DELETE FROM citas WHERE id_cita = %s", (id_cita,))
    conn.commit()


def test_cita_marcar_no_asistio(admin_client, operativo_ready, cita_programada):
    id_cita = cita_programada
    resp = admin_client.post(
        f"/citas/{id_cita}/estado",
        data={"estado": "NOAS"},
        follow_redirects=True,
    )
    assert resp.status_code == 200

    with operativo_ready.cursor() as cur:
        cur.execute(
            """
            SELECT e.codigo FROM citas ci
            JOIN cat_estado_cita e ON ci.id_estado_cita = e.id_estado_cita
            WHERE ci.id_cita = %s
            """,
            (id_cita,),
        )
        assert cur.fetchone()[0] == "NOAS"


def test_cita_marcar_atendida(admin_client, operativo_ready, cita_programada):
    id_cita = cita_programada
    resp = admin_client.post(
        f"/citas/{id_cita}/estado",
        data={"estado": "ATEN"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    with operativo_ready.cursor() as cur:
        cur.execute(
            """
            SELECT e.codigo FROM citas ci
            JOIN cat_estado_cita e ON ci.id_estado_cita = e.id_estado_cita
            WHERE ci.id_cita = %s
            """,
            (id_cita,),
        )
        assert cur.fetchone()[0] == "ATEN"


def test_citas_buscar_pacientes_incluye_reciente(admin_client, operativo_ready):
    """Pacientes activos en PG deben aparecer al agendar citas."""
    conn = operativo_ready
    with conn.cursor() as cur:
        cur.execute("SELECT id_clinica FROM clinicas ORDER BY id_clinica LIMIT 1")
        row = cur.fetchone()
        if not row:
            import pytest
            pytest.skip("Sin clínicas en PG")
        id_cli = row[0]
        cur.execute(
            """
            INSERT INTO pacientes
              (codigo_paciente, nombres, apellidos, id_clinica, activo)
            VALUES ('PAC-TESTCITAS', 'ZzzTestCitas', 'Busqueda', %s, TRUE)
            RETURNING id_paciente
            """,
            (id_cli,),
        )
        id_pg = cur.fetchone()[0]
    conn.commit()
    try:
        resp = admin_client.get("/citas/buscar-pacientes?q=ZzzTestCitas")
        assert resp.status_code == 200
        data = resp.get_json()
        assert any(p["id"] == id_pg for p in data)
        resp_vacio = admin_client.get("/citas/buscar-pacientes")
        assert resp_vacio.status_code == 200
        assert isinstance(resp_vacio.get_json(), list)
    finally:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM pacientes WHERE id_paciente = %s", (id_pg,))
        conn.commit()
