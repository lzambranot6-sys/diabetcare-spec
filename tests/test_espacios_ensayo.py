"""Fase 3 · Modelo de consultorios independientes y afiliaciones (pg_004), en ENSAYO.

    python scripts/migrar.py aplicar --db diabetcare_fase3_ensayo --migracion pg_004_espacios
    python scripts/pruebas_ensayo.py --db diabetcare_fase3_ensayo tests/test_espacios_ensayo.py

Cada prueba trabaja en UNA transacción que se revierte al final: no deja
datos en la base de ensayo.
"""

from __future__ import annotations

import os

import pytest

pytestmark = pytest.mark.skipif(
    os.getenv("DIABETCARE_PRUEBAS_ENSAYO") != "1" or "fase3" not in os.getenv("DB_NAME", ""),
    reason="Requiere la base de ensayo de Fase 3 con pg_004 (scripts/pruebas_ensayo.py)",
)


@pytest.fixture
def conn():
    import psycopg2
    from config import DB_CONFIG

    c = psycopg2.connect(**DB_CONFIG)
    try:
        yield c
    finally:
        c.rollback()
        c.close()


@pytest.fixture
def ctx():
    import app as modulo

    with modulo.app.test_request_context("/"):
        yield modulo


def _usuario(conn, uid):
    import auth

    return auth.load_user_from_db(conn, uid)


def _crear_independiente(cur, nombre="Dra. Prueba Independiente"):
    """Lo mismo que hace /registro con el modelo activo."""
    import espacios

    cur.execute("INSERT INTO clinicas (nombre, ciudad, activa) VALUES (%s, 'Online', TRUE) "
                "RETURNING id_clinica", (f"Consultorio de {nombre}",))
    id_cli = cur.fetchone()[0]
    cur.execute("INSERT INTO medicos (nombre, especialidad, id_clinica, activo) "
                "VALUES (%s, 'Medicina General', %s, TRUE) RETURNING id_medico", (nombre, id_cli))
    id_med = cur.fetchone()[0]
    espacios.marcar_consultorio(cur, id_cli, id_med)
    cur.execute("INSERT INTO usuarios (username, password_hash, nombre, id_clinica, id_medico, activo) "
                "VALUES (%s, 'x', %s, %s, %s, TRUE) RETURNING id_usuario",
                (f"indep_{id_med}", nombre, id_cli, id_med))
    uid = cur.fetchone()[0]
    cur.execute("INSERT INTO usuario_rol (id_usuario, id_rol) SELECT %s, id_rol FROM rol WHERE codigo = 'medico'", (uid,))
    cur.execute("INSERT INTO pacientes (codigo_paciente, nombres, apellidos, id_clinica, activo) "
                "VALUES (%s, 'Paciente', 'Privado', %s, TRUE) RETURNING id_paciente",
                (f"IND-{id_med}", id_cli))
    return id_cli, id_med, uid, cur.fetchone()[0]


def test_ninguna_clinica_existente_se_reclasifica(conn):
    cur = conn.cursor()
    # Las clínicas que ya existían (1..9) siguen siendo instituciones, y todo
    # consultorio procede de un alta por /registro (origen 'registro').
    cur.execute("SELECT count(*) FROM clinicas WHERE id_clinica <= 9 AND tipo <> 'institucion'")
    assert cur.fetchone()[0] == 0
    cur.execute("SELECT count(*) FROM clinicas c WHERE c.tipo <> 'institucion' AND NOT EXISTS ("
                " SELECT 1 FROM clinica_medico cm WHERE cm.id_clinica = c.id_clinica"
                " AND cm.origen = 'registro')")
    assert cur.fetchone()[0] == 0


def test_usuarios_existentes_conservan_su_ambito(conn, ctx):
    cur = conn.cursor()
    cur.execute("SELECT id_usuario, COALESCE(id_clinica, 0) FROM usuarios WHERE activo AND "
                "username NOT LIKE 'revisor_%%'")
    for uid, clinica in cur.fetchall():
        u = _usuario(conn, uid)
        if u is None:
            continue
        if u.roles & {"medico", "admin_clinica"} and not u.is_admin:
            assert u.id_clinica == clinica, (uid, u.id_clinica, clinica)
            assert not u.sin_ambito


def test_independiente_trabaja_en_su_consultorio(conn, ctx):
    id_cli, _, uid, _ = _crear_independiente(conn.cursor())
    u = _usuario(conn, uid)
    assert u.id_clinica == id_cli and u.en_consultorio
    assert [e.etiqueta for e in u.espacios] == ["Mi consultorio"]


def test_aislamiento_en_ambos_sentidos(conn, ctx):
    import ambitos

    cur = conn.cursor()
    id_cli, _, uid, id_pac = _crear_independiente(cur)
    indep = _usuario(conn, uid)
    medico_clinica_1 = _usuario(conn, 2)
    assert ambitos.paciente_en_ambito(cur, indep, id_pac)
    assert not ambitos.paciente_en_ambito(cur, medico_clinica_1, id_pac)
    cur.execute("SELECT id_paciente FROM pacientes WHERE id_clinica = 1 AND activo LIMIT 1")
    assert not ambitos.paciente_en_ambito(cur, indep, cur.fetchone()[0])


def test_flujo_de_afiliacion(conn, ctx):
    import espacios
    from flask import session

    cur = conn.cursor()
    _, id_med, uid, _ = _crear_independiente(cur)
    espacios.solicitar(cur, id_med, 1, uid)
    assert [e.id_clinica for e in _usuario(conn, uid).espacios] != [1]
    assert 1 not in {e.id_clinica for e in _usuario(conn, uid).espacios}  # pendiente: sin acceso

    admin_otra = _usuario(conn, 5)  # admin de clínica de la institución 1 en ensayo
    assert admin_otra.id_clinica == 1
    cur.execute("SELECT id_usuario FROM usuarios WHERE id_clinica = 2 AND activo LIMIT 1")
    with pytest.raises(espacios.AfiliacionNoPermitida):
        from auth import User
        espacios.resolver(cur, User(99, "x", ["admin_clinica"], "X", id_clinica=2), 1, id_med, "aprobar")

    assert espacios.resolver(cur, admin_otra, 1, id_med, "aprobar") == "aprobada"
    u = _usuario(conn, uid)
    assert {e.id_clinica for e in u.espacios} >= {1} and len(u.espacios) == 2

    session[espacios.CLAVE_SESION] = 1
    u = _usuario(conn, uid)
    assert u.id_clinica == 1 and not u.en_consultorio

    espacios.resolver(cur, admin_otra, 1, id_med, "revocar")
    u = _usuario(conn, uid)  # la sesión sigue pidiendo la 1, pero ya no está permitida
    assert u.id_clinica != 1 and u.en_consultorio


def test_consultorio_no_admite_afiliaciones_ni_se_lista(conn, ctx):
    import espacios

    cur = conn.cursor()
    id_cli, id_med, uid, _ = _crear_independiente(cur, "Dr. Uno")
    _, id_med2, uid2, _ = _crear_independiente(cur, "Dr. Dos")
    with pytest.raises(espacios.AfiliacionNoPermitida):
        espacios.solicitar(cur, id_med2, id_cli, uid2)
    assert id_cli not in {i for i, *_ in espacios.instituciones_disponibles(cur, id_med2)}
    cur.execute("SELECT id_clinica FROM clinicas WHERE activa = TRUE"
                + espacios.condicion_instituciones(cur))
    assert id_cli not in {r[0] for r in cur.fetchall()}


# ---------------------------------------------------------------------------
# Reglas aprobadas por el propietario (19-nov-2026)
# ---------------------------------------------------------------------------
def _admin_de(cur, id_clinica):
    """Crea (en la transacción de la prueba) un admin real de esa institución."""
    from auth import User

    cur.execute("INSERT INTO usuarios (username, password_hash, nombre, id_clinica, activo) "
                "VALUES (%s, 'x', 'Admin prueba', %s, TRUE) RETURNING id_usuario",
                (f"adm_prueba_{id_clinica}", id_clinica))
    uid = cur.fetchone()[0]
    return User(uid, f"adm_prueba_{id_clinica}", ["admin_clinica"], "Adm", id_clinica=id_clinica)


def test_regla_varias_afiliaciones(conn, ctx):
    """Un médico puede afiliarse a varias instituciones y elegir en cuál trabaja."""
    import espacios
    from flask import session

    cur = conn.cursor()
    id_cons, id_med, uid, _ = _crear_independiente(cur)
    for inst in (1, 2):
        espacios.solicitar(cur, id_med, inst, uid)
    espacios.resolver(cur, _usuario(conn, 5), 1, id_med, "aprobar")   # admin de la institución 1
    espacios.resolver(cur, _usuario(conn, 1), 2, id_med, "aprobar")   # admin global
    u = _usuario(conn, uid)
    assert {e.id_clinica for e in u.espacios} == {id_cons, 1, 2}
    for inst in (1, 2, id_cons):
        session[espacios.CLAVE_SESION] = inst
        assert _usuario(conn, uid).id_clinica == inst


def test_regla_quien_aprueba(conn, ctx):
    """Aprueba el admin de ESA institución o el admin global; nadie más."""
    import espacios
    from auth import User

    cur = conn.cursor()
    _, id_med, uid, _ = _crear_independiente(cur)
    espacios.solicitar(cur, id_med, 2, uid)
    for no_autorizado in (_usuario(conn, 5),                       # admin de OTRA institución
                          User(2, "m", ["medico"], "M", id_clinica=2),  # médico de la misma
                          _usuario(conn, uid)):                     # el propio solicitante
        with pytest.raises(espacios.AfiliacionNoPermitida):
            espacios.resolver(cur, no_autorizado, 2, id_med, "aprobar")
    assert espacios.resolver(cur, _admin_de(cur, 2), 2, id_med, "aprobar") == "aprobada"
    with pytest.raises(espacios.AfiliacionNoPermitida):
        espacios.resolver(cur, _usuario(conn, 5), 2, id_med, "revocar")
    assert espacios.resolver(cur, _usuario(conn, 1), 2, id_med, "revocar") == "revocada"


def test_regla_licencia_por_espacio(conn, ctx):
    """La licencia de clínica cubre al médico mientras trabaja en ella; en su
    consultorio se aplica su propio plan."""
    import espacios
    from flask import session

    cur = conn.cursor()
    id_cons, id_med, uid, _ = _crear_independiente(cur)
    for inst in (1, 2):  # 1 tiene plan de clínica activo; 2 no
        espacios.solicitar(cur, id_med, inst, uid)
        espacios.resolver(cur, _usuario(conn, 1), inst, id_med, "aprobar")

    session[espacios.CLAVE_SESION] = id_cons
    u = _usuario(conn, uid)
    assert (u.tiene_licencia, u.origen_licencia) == (False, None)       # sin plan propio
    session[espacios.CLAVE_SESION] = 1
    u = _usuario(conn, uid)
    assert (u.tiene_licencia, u.origen_licencia) == (True, "clinica")   # cubierto por la 1
    session[espacios.CLAVE_SESION] = 2
    assert _usuario(conn, uid).tiene_licencia is False                  # la 2 no tiene plan

    espacios.resolver(cur, _usuario(conn, 1), 1, id_med, "revocar")
    session[espacios.CLAVE_SESION] = 1
    u = _usuario(conn, uid)
    assert u.id_clinica != 1 and u.tiene_licencia is False              # revocada: sin cobertura

    cur.execute("INSERT INTO suscripcion (id_plan, id_medico, estado) "
                "SELECT id_plan, %s, 'ACTIVA' FROM plan_suscripcion WHERE codigo = 'MEDICO_INDIVIDUAL'",
                (id_med,))
    session[espacios.CLAVE_SESION] = id_cons
    u = _usuario(conn, uid)
    assert (u.tiene_licencia, u.origen_licencia) == (True, "individual")  # su propio plan


def test_clinica_excluida_no_admite_solicitudes(conn, ctx, monkeypatch):
    """Clínica 6 (en verificación): ni se ofrece ni admite solicitudes directas."""
    import espacios

    monkeypatch.setenv(espacios.VARIABLE_EXCLUIDAS, "6")
    cur = conn.cursor()
    _, id_med, uid, _ = _crear_independiente(cur)
    assert 6 not in {i for i, *_ in espacios.instituciones_disponibles(cur, id_med)}
    with pytest.raises(espacios.AfiliacionNoPermitida, match="no admite"):
        espacios.solicitar(cur, id_med, 6, uid)
    espacios.solicitar(cur, id_med, 1, uid)  # las demás siguen funcionando
    monkeypatch.delenv(espacios.VARIABLE_EXCLUIDAS)
    assert 6 in {i for i, *_ in espacios.instituciones_disponibles(cur, id_med)}
