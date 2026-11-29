# portal-paciente Specification

## Purpose

Define el comportamiento del home del portal del paciente (`/mi-salud`) para mostrar de forma inmediata la cita más relevante y facilitar el acceso al listado completo de citas.

## Requirements

### Requirement: Tarjeta de cita destacada en el home del paciente

El sistema SHALL mostrar en `/mi-salud` una tarjeta visible (notificación in-page) con la cita más relevante del paciente autenticado, ubicada antes de la grilla de accesos rápidos.

#### Scenario: Paciente con próxima cita programada o confirmada

- **WHEN** un paciente autenticado accede a `/mi-salud` y tiene al menos una cita futura con estado `PROG` o `CONF`
- **THEN** el sistema muestra la tarjeta titulada "Próxima cita" con fecha/hora, médico, clínica, estado y motivo (si existe)
- **AND** la cita mostrada es la futura más cercana en el tiempo

#### Scenario: Paciente sin próxima cita pero con historial

- **WHEN** un paciente autenticado accede a `/mi-salud`, no tiene citas futuras `PROG`/`CONF`, pero sí tiene al menos una cita en el historial
- **THEN** el sistema muestra la tarjeta titulada "Última cita" con la cita más reciente por fecha/hora (cualquier estado)
- **AND** se muestra el estado de esa cita (por ejemplo Atendida, Cancelada, No asistió)

#### Scenario: Paciente sin citas

- **WHEN** un paciente autenticado accede a `/mi-salud` y no tiene ninguna cita registrada
- **THEN** el sistema no muestra la tarjeta de cita
- **AND** muestra un mensaje informativo indicando que no hay citas próximas

### Requirement: Acceso rápido al listado de citas

El sistema SHALL incluir en la tarjeta de cita un botón de acceso rápido que lleve al apartado de citas del portal.

#### Scenario: CTA visible cuando hay cita destacada

- **WHEN** se muestra la tarjeta "Próxima cita" o "Última cita"
- **THEN** el sistema muestra un botón con texto "Ver todas mis citas"
- **AND** al pulsarlo el paciente navega a `/mi-salud/citas`

#### Scenario: Acceso rápido persistente en la grilla

- **WHEN** un paciente autenticado accede a `/mi-salud`
- **THEN** la grilla de accesos rápidos mantiene la tarjeta "Mis citas" enlazando a `/mi-salud/citas`

### Requirement: Restricción de acceso al portal del paciente

El sistema SHALL mostrar la tarjeta de cita y el acceso rápido únicamente a usuarios con rol paciente vinculados a un `id_paciente` válido.

#### Scenario: Usuario no paciente intenta acceder

- **WHEN** un usuario sin rol paciente o sin `id_paciente` intenta acceder a `/mi-salud`
- **THEN** el sistema redirige fuera del portal del paciente según las reglas existentes
- **AND** no muestra la tarjeta de cita
