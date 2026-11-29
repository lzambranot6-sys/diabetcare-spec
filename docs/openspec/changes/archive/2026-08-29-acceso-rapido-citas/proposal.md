## Why

Los pacientes que entran al portal no ven información de citas de forma inmediata cuando no tienen una cita futura programada. El home actual solo muestra "Próxima cita" si existe una cita pendiente (`PROG`/`CONF`); en caso contrario aparece un mensaje genérico sin contexto del historial. Esto obliga al paciente a navegar manualmente para saber cuándo fue su última atención.

## What Changes

- Mostrar en `/mi-salud` una tarjeta destacada (notificación in-page) con la cita más relevante al entrar como paciente.
- Prioridad **opción A**: si hay próxima cita futura (`PROG`/`CONF`), mostrarla; si no, mostrar la **última cita** del historial (cualquier estado).
- Incluir botón de acceso rápido **"Ver todas mis citas"** que enlaza a `/mi-salud/citas`.
- Mantener la grilla de accesos existente; no se elimina el acceso rápido actual a citas.
- Sin cambios en permisos, login ni en la vista de listado de citas.

## Capabilities

### New Capabilities

- `portal-paciente`: Comportamiento del home del portal del paciente respecto a la visualización de citas y accesos rápidos.

### Modified Capabilities

<!-- Ninguna: no existen specs previos en el repositorio -->

## Impact

- **Backend**: `app.py` — función `portal_home()` (query adicional para última cita cuando no hay próxima).
- **Frontend**: `templates/portal_home.html` — bloque de notificación/tarjeta de cita y CTA.
- **Tests**: nuevo o ampliado test de portal paciente (con/sin cita futura).
- **Sin impacto** en ClickHouse, Airflow, rutas de staff ni modelo de datos.
