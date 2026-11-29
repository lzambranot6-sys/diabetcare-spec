## Context

El portal del paciente ya expone `/mi-salud` con una sección "Próxima cita" alimentada por `portal_home()` en `app.py`. La query actual filtra `fecha_hora >= NOW()` y estados `PROG`/`CONF`. Si no hay resultado, el template muestra un flash informativo sin datos del historial. La grilla de accesos rápidos ya incluye "Mis citas" → `/mi-salud/citas`.

Ver `proposal.md` para la motivación y `specs/portal-paciente/spec.md` para los requisitos.

## Goals / Non-Goals

**Goals:**

- Implementar la lógica opción A: próxima cita si existe; si no, última cita del historial.
- Presentar la información como tarjeta destacada (notificación in-page) con CTA a citas.
- Reutilizar lookups existentes (`_nombre_medico_lookup`, `_nombre_clinica_lookup`) y el patrón de tuplas del portal.
- Añadir cobertura de prueba para el caso sin cita futura.

**Non-Goals:**

- Página de detalle de cita individual en el portal.
- Notificaciones push, email o tabla `notificacion_paciente` para este aviso (es UI in-page, no notificación persistente).
- Cambiar el redirect post-login (sigue pasando por `/` → `portal_home`).
- Modificar permisos de staff ni flujo de creación de citas.

## Decisions

### 1. Dos queries secuenciales en lugar de una query unificada

**Decisión:** Mantener la query de `proxima` existente; si devuelve `None`, ejecutar una segunda query `ultima` con `ORDER BY fecha_hora DESC LIMIT 1` sin filtro de estado ni fecha.

**Alternativa descartada:** Una sola query con `CASE`/`UNION` — más compacta pero menos legible y duplica lógica de priorización en SQL.

**Rationale:** Cambio mínimo, fácil de testear y alineado con el código actual.

### 2. Modelo de datos al template: `cita_destacada` + `tipo`

**Decisión:** Pasar al template un objeto/tupla unificada `cita_destacada` y un flag `cita_tipo` (`"proxima"` | `"ultima"`) en lugar de dos variables independientes `proxima`/`ultima`.

**Alternativa descartada:** Mantener solo `proxima` y reutilizarla para última — confuso semánticamente en el template.

**Rationale:** El template elige el título ("Próxima cita" vs "Última cita") y si muestra badge de estado (relevante sobre todo para última).

### 3. Estilo visual: reutilizar `.card` existente

**Decisión:** Conservar la sección `.card` actual, ajustando el encabezado según `cita_tipo`. No introducir nuevo componente CSS salvo un badge de estado opcional con clases `.badge` ya usadas en `portal_citas.html`.

**Alternativa descartada:** Banner tipo flash — los flashes son transitorios; esta información es persistente en el home.

### 4. Tests en pytest con fixture de paciente

**Decisión:** Extender o crear test que verifique:
- Paciente con cita futura → título "Próxima cita" en HTML.
- Paciente solo con cita pasada → título "Última cita" y presencia del botón "Ver todas mis citas".

**Rationale:** Comportamiento observable sin depender de JS.

## Risks / Trade-offs

- **[Riesgo] Paciente con muchas citas canceladas ve una cancelada como "última"** → Aceptable por spec; el estado se muestra explícitamente en el badge.
- **[Riesgo] Duplicar query en cada visita al home** → Impacto negligible (LIMIT 1, índice en `id_paciente`); no requiere caché.
- **[Trade-off] No es notificación del sistema de avisos** → El usuario pidió "notificación" en sentido visual; no se mezcla con `notificacion_paciente` para evitar duplicar avisos.

## Migration Plan

1. Desplegar cambios en `app.py` y `portal_home.html`.
2. Sin migración de BD ni datos.
3. Rollback: revertir los dos archivos; comportamiento vuelve al actual (solo próxima o mensaje vacío).

## Open Questions

Ninguna — el alcance quedó definido en la exploración (opción A).
