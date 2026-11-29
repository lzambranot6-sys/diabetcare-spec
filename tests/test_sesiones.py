"""Sesiones concurrentes: mismo usuario en varios clientes/navegadores."""

from conftest import password_prueba


def test_multi_sesion_mismo_usuario(app_client, operativo_ready):
    from app import app

    c1 = app.test_client()
    c2 = app.test_client()
    app.config["TESTING"] = True

    r1 = c1.post("/login", data={"username": "admin", "password": password_prueba("admin")})
    r2 = c2.post("/login", data={"username": "admin", "password": password_prueba("admin")})
    assert r1.status_code in (302, 200)
    assert r2.status_code in (302, 200)

    assert c1.get("/").status_code == 200
    assert c2.get("/").status_code == 200

    # Cerrar sesión en un cliente no debe tumbar el otro
    c1.get("/logout", follow_redirects=True)
    assert c2.get("/").status_code == 200
    assert c1.get("/", follow_redirects=False).status_code == 302
