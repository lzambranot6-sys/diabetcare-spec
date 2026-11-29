# Propuesta: médicos independientes y clínicas (decisión K)

**Estado (19-nov-2026, Fase 3):** el propietario eligió la **opción B**. Implementada y probada en
ensayo (`migraciones/pg_004_espacios.sql`, `espacios.py`, `rutas_espacios.py`,
`tests/test_espacios_ensayo.py`). **No aplicada en la base real.** Sin `pg_004` la app funciona
como antes.

Supuestos aplicados mientras no se decidan (fáciles de cambiar):
- Un médico puede tener varias afiliaciones aprobadas y elige el espacio activo en la barra.
- Aprueba, rechaza o revoca: el admin global **o** el admin de esa institución.
- Las clínicas 6–9 siguen siendo `institucion` (no se reclasifican sin tu decisión), por lo que
  aparecen en la lista de instituciones a las que afiliarse.

---

**Estado original:** propuesta para decidir. No se ha aplicado ninguna migración de este modelo.
**Fecha:** 19-nov-2026 · Fase 2 · Datos medidos en la base de ensayo (copia de la real del 18-nov).

## 1. Situación actual

| Hecho | Consecuencia |
|---|---|
| `medicos.id_clinica` es `NOT NULL` | Hoy no puede existir un médico sin clínica. |
| `/registro` crea una clínica nueva por cada médico que se registra | Contradice la decisión K. Las clínicas 6–9 tienen 1 médico y 1–4 pacientes cada una: casi seguro son esos "consultorios" automáticos. |
| 17 tablas PG y la tabla de hechos de ClickHouse se acotan por `id_clinica` | Todo el aislamiento actual descansa en `id_clinica`. |
| No existe vínculo médico↔clínica más allá de `medicos.id_clinica` | Un médico no puede pertenecer a varias clínicas ni solicitar afiliarse. |
| Planes: `MEDICO_INDIVIDUAL` (destinatario `medico`) y `CLINICA_*` | El cobro ya distingue individual y clínica. |

Cierre seguro aplicado en Fase 2: un médico o admin de clínica **sin** clínica no accede a datos (`/cuenta/sin-ambito`). Hoy no afecta a nadie. Es un parche temporal hasta que se decida el modelo.

## 2. Alternativas

### A. Espacio de trabajo explícito (tabla nueva `espacios_trabajo`)
Cada dato pertenece a un espacio (`tipo = institucion | independiente`). Las 17 tablas y ClickHouse pasan a usar `id_espacio`.
- **A favor:** el modelo más limpio y explícito.
- **En contra:** migración grande (17 tablas + CH), reescritura de todas las consultas acotadas, alto riesgo de regresión. Encaja mejor en la Fase 3 (reestructuración).

### B. Reutilizar `clinicas` como espacio, con tipo y titular ⭐ recomendada
- `clinicas.tipo`: `institucion` | `consultorio_independiente`.
- `clinicas.id_medico_titular`: solo para consultorios.
- Tabla nueva `clinica_medico (id_clinica, id_medico, rol, estado, solicitado_en, aprobado_por, aprobado_en)` para las **afiliaciones autorizadas** (solicitud → aprobación del admin de la institución).
- Un consultorio independiente es un ámbito privado del médico: no se muestra como clínica, no admite afiliaciones ni admin de clínica, y nadie más ve sus pacientes.
- **A favor:** todo el aislamiento existente (`id_clinica` en 17 tablas y en CH) sigue valiendo sin tocar consultas; la migración es pequeña y aditiva.
- **En contra:** técnicamente el independiente sigue teniendo una fila en `clinicas`. No es una "clínica artificial" para el usuario (se presenta como su consultorio), pero sí a nivel de datos. Hay que decidir si eso te parece aceptable.

### C. `id_clinica` opcional y ámbito por médico para independientes
`medicos.id_clinica` admite NULL; los pacientes del independiente se acotan por un nuevo `pacientes.id_medico_responsable`.
- **A favor:** no hay fila de clínica para el independiente.
- **En contra:** cada consulta acotada (24+ puntos en `app.py`, más CH) necesita la doble condición "clínica O médico". Es fácil olvidar una y provocar una **fuga de datos entre profesionales**. No lo recomiendo.

## 3. Propuesta concreta (opción B), por pasos

1. **pg_004** (aditiva, sin tocar filas): `ALTER TABLE clinicas ADD COLUMN tipo VARCHAR(30) NOT NULL DEFAULT 'institucion'`, `ADD COLUMN id_medico_titular INT REFERENCES medicos`, tabla `clinica_medico` y una fila de afiliación por cada `medicos.id_clinica` actual (estado `aprobada`, origen `migracion`).
2. **Clasificación de las clínicas 6–9:** marcar como `consultorio_independiente` **solo las que tú confirmes**. No se reasigna ni se borra nada.
3. **`/registro`:** deja de crear una "clínica". Crea un consultorio independiente (tipo y titular), o una solicitud de afiliación a una institución existente (estado `pendiente`; sin acceso a sus datos hasta que se apruebe).
4. **Permisos:** el admin de una institución aprueba o rechaza las afiliaciones. Un médico afiliado ve los datos de la institución activa en su sesión. El independiente solo ve su consultorio.
5. **Varias afiliaciones:** si un médico pertenece a varias, elige el ámbito al iniciar sesión (selector), y `current_user.id_clinica` pasa a ser el ámbito activo.
6. **Pruebas:** matriz de aislamiento (independiente A ↔ independiente B ↔ institución) en ensayo, y regresión A/B.

## 4. Decisiones que necesito

1. ¿Opción B (recomendada), A o C?
2. Clínicas 6–9: ¿son consultorios automáticos de médicos individuales? ¿Las marco como `consultorio_independiente`?
3. ¿Un médico puede pertenecer a varias instituciones a la vez? (Afecta al paso 5.)
4. ¿Quién aprueba una afiliación: solo el admin de esa institución, o también el admin global?
