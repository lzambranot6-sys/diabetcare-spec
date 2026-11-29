"""Smoke tests del sistema DiabetCare (post-login, rutas clave)."""

import pytest


def test_login_page_public(app_client):
    resp = app_client.get("/login")
    assert resp.status_code == 200
    assert b"Iniciar" in resp.data or b"login" in resp.data.lower()


def test_protected_route_redirects_to_login(app_client):
    resp = app_client.get("/", follow_redirects=False)
    assert resp.status_code == 302
    assert "/login" in resp.headers.get("Location", "")


def test_admin_login_success(admin_client):
    resp = admin_client.get("/", follow_redirects=False)
    assert resp.status_code == 200


def test_admin_nav_modules(admin_client, operativo_ready):
    resp = admin_client.get("/")
    html = resp.data.decode("utf-8", errors="replace")
    assert "Dashboard" in html or "DiabetCare" in html
    for path in ("/citas", "/pacientes", "/informes"):
        resp = admin_client.get(path, follow_redirects=False)
        assert resp.status_code == 200, f"{path} no accesible para admin"


def test_registro_paciente_public(app_client):
    resp = app_client.get("/registro-paciente")
    assert resp.status_code == 200


def test_theme_toggle_script_in_base(admin_client):
    resp = admin_client.get("/")
    assert b"theme.js" in resp.data or b"dc-theme" in resp.data
