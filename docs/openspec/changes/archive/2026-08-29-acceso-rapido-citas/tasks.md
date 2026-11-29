## 1. Backend — lógica de cita destacada

- [x] 1.1 En `portal_home()` (`app.py`), mantener la query de próxima cita (`fecha_hora >= NOW()`, estados `PROG`/`CONF`) y verificar que sigue devolviendo la cita futura más cercana
- [x] 1.2 Añadir query de última cita (`ORDER BY fecha_hora DESC LIMIT 1`, sin filtro de estado/fecha) que solo se ejecuta si `proxima` es `None`, y verificar con paciente de prueba que devuelve la cita más reciente del historial
- [x] 1.3 Unificar el resultado en variables `cita_destacada` (tupla con fecha, médico, clínica, estado nombre, estado código, motivo) y `cita_tipo` (`"proxima"` | `"ultima"`) pasadas al template, y verificar que `render_template` recibe ambas

## 2. Frontend — tarjeta y acceso rápido

- [x] 2.1 Actualizar `portal_home.html` para mostrar tarjeta con título "Próxima cita" o "Última cita" según `cita_tipo`, incluyendo fecha, médico, clínica, motivo y badge de estado, y verificar visualmente en `/mi-salud`
- [x] 2.2 Incluir botón "Ver todas mis citas" (`/mi-salud/citas`) dentro de la tarjeta cuando `cita_destacada` existe, y verificar que el enlace navega al listado de citas
- [x] 2.3 Conservar mensaje informativo cuando no hay ninguna cita y mantener la grilla de accesos "Mis citas", verificando que ambos comportamientos siguen presentes

## 3. Pruebas

- [x] 3.1 Crear o ampliar test de portal paciente: paciente con cita futura `PROG`/`CONF` recibe HTML con "Próxima cita" y botón "Ver todas mis citas" — verificar con `pytest` que pasa
- [x] 3.2 Añadir test: paciente solo con cita pasada recibe HTML con "Última cita" (no "Próxima cita") y botón "Ver todas mis citas" — verificar con `pytest` que pasa
- [x] 3.3 Ejecutar `pytest tests/ -k portal` (o suite relevante) y verificar que no hay regresiones
