# Seguridad en DiabetCare

El repositorio es **público**. Ningún secreto (contraseñas, claves, tokens) ni
dato sensible (datos clínicos, correos de pacientes, volcados de BD) debe
entrar en git.

## 1. Configuración local (`.env`)

```bash
cp .env.example .env      # luego rellena los valores en .env
python -c "import secrets; print(secrets.token_urlsafe(48))"   # para SECRET_KEY
```

- `.env` está en `.gitignore`; `.env.example` es la plantilla pública sin valores.
- Sin las variables obligatorias (`SECRET_KEY`, `DB_PASSWORD`,
  `CLICKHOUSE_PASSWORD`) la app se detiene con un mensaje claro: no existen
  contraseñas por defecto en el código.
- Airflow lee el mismo archivo: `cd P6_airflow && docker compose --env-file ../.env up -d`.
- Usuarios demo: los scripts `init_*.py` toman las contraseñas de
  `DEMO_<USUARIO>_PASSWORD` y se detienen **antes de tocar la BD** si faltan.
  La pista de usuarios demo en el login solo aparece con `SHOW_DEMO_HINT=1`.

## 2. Hooks de git (una vez por clon)

```bash
git config core.hooksPath .githooks
```

- `pre-commit`: bloquea el commit si lo preparado contiene secretos, `.env`,
  `backups/`, `outbox_portal/`, volcados, claves privadas o archivos > 10 MB.
- `pre-push`: revisa las líneas añadidas en los commits que se van a publicar.
- Revisión manual: `python scripts/escanear_secretos.py --todo`
  (o `--rango origin/master..HEAD` antes de un push).
- Nunca muestran los valores detectados. Falso positivo: añade el comentario
  `secreto-permitido` en esa línea.

## 3. Protecciones de la aplicación

| Protección | Dónde |
|---|---|
| CSRF en todo POST (campo `csrf_token` / cabecera `X-CSRFToken`); error → HTTP 400 | `app.py`, plantillas |
| `debug` desactivado por defecto (`FLASK_DEBUG=1` solo en local) | `app.py` |
| Cookies `HttpOnly`, `SameSite=Lax`, `Secure` configurable | `app.py` |
| Redirecciones `next` solo a rutas internas | `seguridad.py` |
| `/reload` solo por POST y rol admin | `app.py` |
| Sesión inválida si falta el token o no se puede validar (falla segura) | `app.py` |

## 4. Pruebas sin tocar las bases reales

```bash
python scripts/pruebas_aisladas.py            # pruebas de seguridad
python scripts/pruebas_aisladas.py tests/     # toda la suite, aislada
```

Ignora `.env` y apunta PostgreSQL y ClickHouse a `127.0.0.1:1` (puerto cerrado):
ninguna prueba puede leer ni escribir datos reales. Las pruebas que necesitan
BD se saltan. Ejecutar `pytest` directamente usa el `.env` y **sí** escribe en
la BD configurada (sesiones, auditoría, citas de prueba).
