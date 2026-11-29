-- pg_005_sesiones_tz_horarios.sql — Fase 3 (preparada y probada SOLO en ensayo).
--
-- No borra ni modifica el contenido de ninguna fila; solo cambia tipos y
-- añade restricciones.
--
-- 1) Sesiones con zona horaria. inicio, fin y expira_en eran TIMESTAMP sin
--    zona: el valor depende del TimeZone de la conexión que lo escribió. Si
--    alguna conexión usa otra zona (p. ej. UTC), las sesiones parecerían
--    vencer 5 horas antes o después. Pasan a TIMESTAMPTZ interpretando los
--    valores existentes en la zona de esta conexión, que debe ser la del
--    servidor (la que usó la app al escribirlos). scripts/migrar.py conecta
--    sin cambiar la zona, así que se cumple.
-- 2) Horarios: cada fila debe tener exactamente una persona (médico o
--    enfermería) y no puede repetirse persona + día + turno. Es la última
--    defensa contra duplicados por concurrencia (la app ya serializa por
--    persona y valida solapamientos entre turnos distintos).
--    Medido en ensayo el 21-nov-2026: 21 horarios, 0 duplicados, 0 filas
--    sin persona o con dos personas.

ALTER TABLE sesiones_usuario
    ALTER COLUMN inicio    TYPE TIMESTAMPTZ USING inicio::timestamptz,
    ALTER COLUMN fin       TYPE TIMESTAMPTZ USING fin::timestamptz,
    ALTER COLUMN expira_en TYPE TIMESTAMPTZ USING expira_en::timestamptz;

DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_horarios_una_persona') THEN
  ALTER TABLE horarios_personal ADD CONSTRAINT ck_horarios_una_persona
    CHECK (num_nonnulls(id_medico, id_enfermera) = 1);
END IF; END $$;

CREATE UNIQUE INDEX IF NOT EXISTS ux_horarios_medico_dia_turno
    ON horarios_personal (id_medico, dia_semana, id_turno) WHERE id_medico IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS ux_horarios_enfermera_dia_turno
    ON horarios_personal (id_enfermera, dia_semana, id_turno) WHERE id_enfermera IS NOT NULL;
