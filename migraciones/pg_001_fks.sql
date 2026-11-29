-- pg_001_fks.sql — Fase 2, tarea 8: recrear las claves foráneas que faltan.
--
-- Origen: las FK declaradas en init_*.py que no existen en la base (en su
-- mayoría apuntan a clinicas/medicos/usuarios/rol, que fueron recreadas tras
-- el DROP ... CASCADE del 2026-11-12, perdiendo las FK entrantes).
--
-- Reglas (decisión I): NO se borra ni se modifica ningún registro. Cada FK se
-- crea NOT VALID (solo controla escrituras nuevas) y se VALIDA únicamente
-- donde el análisis en ensayo no encontró huérfanos. Las que tienen
-- huérfanos quedan NOT VALID; los registros se conservan.
-- Idempotente: cada FK se crea solo si no existe una con ese nombre.
-- Efecto en la app: borrar una clínica/médico/usuario/rol referenciado
-- pasará a fallar (NO ACTION) salvo rol_permiso/rol_rol_bd (ON DELETE CASCADE,
-- como declara init_hospital.py / init_seguridad.py).

-- accesos_recurso.id_usuario -> usuarios.id_usuario  (huérfanos en ensayo: 0; declarada en init_hospital.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_accesos_recurso_id_usuario') THEN
  ALTER TABLE accesos_recurso ADD CONSTRAINT fk_accesos_recurso_id_usuario FOREIGN KEY (id_usuario) REFERENCES usuarios(id_usuario) NOT VALID;
END IF; END $$;
ALTER TABLE accesos_recurso VALIDATE CONSTRAINT fk_accesos_recurso_id_usuario;

-- alertas_clinicas.atendida_por -> usuarios.id_usuario  (huérfanos en ensayo: 0; declarada en init_hospital.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_alertas_clinicas_atendida_por') THEN
  ALTER TABLE alertas_clinicas ADD CONSTRAINT fk_alertas_clinicas_atendida_por FOREIGN KEY (atendida_por) REFERENCES usuarios(id_usuario) NOT VALID;
END IF; END $$;
ALTER TABLE alertas_clinicas VALIDATE CONSTRAINT fk_alertas_clinicas_atendida_por;

-- auditoria_log.id_usuario -> usuarios.id_usuario  (huérfanos en ensayo: 73; declarada en init_hospital.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_auditoria_log_id_usuario') THEN
  ALTER TABLE auditoria_log ADD CONSTRAINT fk_auditoria_log_id_usuario FOREIGN KEY (id_usuario) REFERENCES usuarios(id_usuario) NOT VALID;
END IF; END $$;

-- bitacora_cambios.id_usuario -> usuarios.id_usuario  (huérfanos en ensayo: 0; declarada en init_hospital.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_bitacora_cambios_id_usuario') THEN
  ALTER TABLE bitacora_cambios ADD CONSTRAINT fk_bitacora_cambios_id_usuario FOREIGN KEY (id_usuario) REFERENCES usuarios(id_usuario) NOT VALID;
END IF; END $$;
ALTER TABLE bitacora_cambios VALIDATE CONSTRAINT fk_bitacora_cambios_id_usuario;

-- citas.id_clinica -> clinicas.id_clinica  (huérfanos en ensayo: 0; declarada en init_hospital.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_citas_id_clinica') THEN
  ALTER TABLE citas ADD CONSTRAINT fk_citas_id_clinica FOREIGN KEY (id_clinica) REFERENCES clinicas(id_clinica) NOT VALID;
END IF; END $$;
ALTER TABLE citas VALIDATE CONSTRAINT fk_citas_id_clinica;

-- citas.id_medico -> medicos.id_medico  (huérfanos en ensayo: 0; declarada en init_hospital.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_citas_id_medico') THEN
  ALTER TABLE citas ADD CONSTRAINT fk_citas_id_medico FOREIGN KEY (id_medico) REFERENCES medicos(id_medico) NOT VALID;
END IF; END $$;
ALTER TABLE citas VALIDATE CONSTRAINT fk_citas_id_medico;

-- citas_seguimiento.id_medico -> medicos.id_medico  (huérfanos en ensayo: 0; declarada en init_hospital.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_citas_seguimiento_id_medico') THEN
  ALTER TABLE citas_seguimiento ADD CONSTRAINT fk_citas_seguimiento_id_medico FOREIGN KEY (id_medico) REFERENCES medicos(id_medico) NOT VALID;
END IF; END $$;
ALTER TABLE citas_seguimiento VALIDATE CONSTRAINT fk_citas_seguimiento_id_medico;

-- departamentos.id_clinica -> clinicas.id_clinica  (huérfanos en ensayo: 0; declarada en init_hospital.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_departamentos_id_clinica') THEN
  ALTER TABLE departamentos ADD CONSTRAINT fk_departamentos_id_clinica FOREIGN KEY (id_clinica) REFERENCES clinicas(id_clinica) NOT VALID;
END IF; END $$;
ALTER TABLE departamentos VALIDATE CONSTRAINT fk_departamentos_id_clinica;

-- derivaciones.id_medico_destino -> medicos.id_medico  (huérfanos en ensayo: 0; declarada en init_diabetes_flujo.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_derivaciones_id_medico_destino') THEN
  ALTER TABLE derivaciones ADD CONSTRAINT fk_derivaciones_id_medico_destino FOREIGN KEY (id_medico_destino) REFERENCES medicos(id_medico) NOT VALID;
END IF; END $$;
ALTER TABLE derivaciones VALIDATE CONSTRAINT fk_derivaciones_id_medico_destino;

-- derivaciones.id_medico_origen -> medicos.id_medico  (huérfanos en ensayo: 0; declarada en init_diabetes_flujo.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_derivaciones_id_medico_origen') THEN
  ALTER TABLE derivaciones ADD CONSTRAINT fk_derivaciones_id_medico_origen FOREIGN KEY (id_medico_origen) REFERENCES medicos(id_medico) NOT VALID;
END IF; END $$;
ALTER TABLE derivaciones VALIDATE CONSTRAINT fk_derivaciones_id_medico_origen;

-- diagnosticos.id_medico -> medicos.id_medico  (huérfanos en ensayo: 0; declarada en init_hospital.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_diagnosticos_id_medico') THEN
  ALTER TABLE diagnosticos ADD CONSTRAINT fk_diagnosticos_id_medico FOREIGN KEY (id_medico) REFERENCES medicos(id_medico) NOT VALID;
END IF; END $$;
ALTER TABLE diagnosticos VALIDATE CONSTRAINT fk_diagnosticos_id_medico;

-- enfermeras.id_clinica -> clinicas.id_clinica  (huérfanos en ensayo: 0; declarada en init_hospital.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_enfermeras_id_clinica') THEN
  ALTER TABLE enfermeras ADD CONSTRAINT fk_enfermeras_id_clinica FOREIGN KEY (id_clinica) REFERENCES clinicas(id_clinica) NOT VALID;
END IF; END $$;
ALTER TABLE enfermeras VALIDATE CONSTRAINT fk_enfermeras_id_clinica;

-- episodios_clinicos.id_medico -> medicos.id_medico  (huérfanos en ensayo: 0; declarada en init_hospital.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_episodios_clinicos_id_medico') THEN
  ALTER TABLE episodios_clinicos ADD CONSTRAINT fk_episodios_clinicos_id_medico FOREIGN KEY (id_medico) REFERENCES medicos(id_medico) NOT VALID;
END IF; END $$;
ALTER TABLE episodios_clinicos VALIDATE CONSTRAINT fk_episodios_clinicos_id_medico;

-- equipos_laboratorio.id_clinica -> clinicas.id_clinica  (huérfanos en ensayo: 0; declarada en init_hospital.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_equipos_laboratorio_id_clinica') THEN
  ALTER TABLE equipos_laboratorio ADD CONSTRAINT fk_equipos_laboratorio_id_clinica FOREIGN KEY (id_clinica) REFERENCES clinicas(id_clinica) NOT VALID;
END IF; END $$;
ALTER TABLE equipos_laboratorio VALIDATE CONSTRAINT fk_equipos_laboratorio_id_clinica;

-- factura_suscripcion.id_clinica -> clinicas.id_clinica  (huérfanos en ensayo: 0; declarada en init_suscripciones.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_factura_suscripcion_id_clinica') THEN
  ALTER TABLE factura_suscripcion ADD CONSTRAINT fk_factura_suscripcion_id_clinica FOREIGN KEY (id_clinica) REFERENCES clinicas(id_clinica) NOT VALID;
END IF; END $$;
ALTER TABLE factura_suscripcion VALIDATE CONSTRAINT fk_factura_suscripcion_id_clinica;

-- factura_suscripcion.id_medico -> medicos.id_medico  (huérfanos en ensayo: 0; declarada en init_suscripciones.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_factura_suscripcion_id_medico') THEN
  ALTER TABLE factura_suscripcion ADD CONSTRAINT fk_factura_suscripcion_id_medico FOREIGN KEY (id_medico) REFERENCES medicos(id_medico) NOT VALID;
END IF; END $$;
ALTER TABLE factura_suscripcion VALIDATE CONSTRAINT fk_factura_suscripcion_id_medico;

-- factura_suscripcion.id_usuario_confirmo -> usuarios.id_usuario  (huérfanos en ensayo: 1; declarada en init_suscripciones.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_factura_suscripcion_id_usuario_confirmo') THEN
  ALTER TABLE factura_suscripcion ADD CONSTRAINT fk_factura_suscripcion_id_usuario_confirmo FOREIGN KEY (id_usuario_confirmo) REFERENCES usuarios(id_usuario) NOT VALID;
END IF; END $$;

-- factura_suscripcion.id_usuario_destino -> usuarios.id_usuario  (huérfanos en ensayo: 3; declarada en init_suscripciones.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_factura_suscripcion_id_usuario_destino') THEN
  ALTER TABLE factura_suscripcion ADD CONSTRAINT fk_factura_suscripcion_id_usuario_destino FOREIGN KEY (id_usuario_destino) REFERENCES usuarios(id_usuario) NOT VALID;
END IF; END $$;

-- facturas.id_clinica -> clinicas.id_clinica  (huérfanos en ensayo: 0; declarada en init_hospital.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_facturas_id_clinica') THEN
  ALTER TABLE facturas ADD CONSTRAINT fk_facturas_id_clinica FOREIGN KEY (id_clinica) REFERENCES clinicas(id_clinica) NOT VALID;
END IF; END $$;
ALTER TABLE facturas VALIDATE CONSTRAINT fk_facturas_id_clinica;

-- historias_clinicas.id_clinica -> clinicas.id_clinica  (huérfanos en ensayo: 0; declarada en init_hospital.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_historias_clinicas_id_clinica') THEN
  ALTER TABLE historias_clinicas ADD CONSTRAINT fk_historias_clinicas_id_clinica FOREIGN KEY (id_clinica) REFERENCES clinicas(id_clinica) NOT VALID;
END IF; END $$;
ALTER TABLE historias_clinicas VALIDATE CONSTRAINT fk_historias_clinicas_id_clinica;

-- historias_clinicas.id_medico_titular -> medicos.id_medico  (huérfanos en ensayo: 0; declarada en init_hospital.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_historias_clinicas_id_medico_titular') THEN
  ALTER TABLE historias_clinicas ADD CONSTRAINT fk_historias_clinicas_id_medico_titular FOREIGN KEY (id_medico_titular) REFERENCES medicos(id_medico) NOT VALID;
END IF; END $$;
ALTER TABLE historias_clinicas VALIDATE CONSTRAINT fk_historias_clinicas_id_medico_titular;

-- horarios_personal.id_clinica -> clinicas.id_clinica  (huérfanos en ensayo: 0; declarada en init_hospital.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_horarios_personal_id_clinica') THEN
  ALTER TABLE horarios_personal ADD CONSTRAINT fk_horarios_personal_id_clinica FOREIGN KEY (id_clinica) REFERENCES clinicas(id_clinica) NOT VALID;
END IF; END $$;
ALTER TABLE horarios_personal VALIDATE CONSTRAINT fk_horarios_personal_id_clinica;

-- horarios_personal.id_medico -> medicos.id_medico  (huérfanos en ensayo: 0; declarada en init_hospital.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_horarios_personal_id_medico') THEN
  ALTER TABLE horarios_personal ADD CONSTRAINT fk_horarios_personal_id_medico FOREIGN KEY (id_medico) REFERENCES medicos(id_medico) NOT VALID;
END IF; END $$;
ALTER TABLE horarios_personal VALIDATE CONSTRAINT fk_horarios_personal_id_medico;

-- inventario_farmacia.id_clinica -> clinicas.id_clinica  (huérfanos en ensayo: 0; declarada en init_hospital.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_inventario_farmacia_id_clinica') THEN
  ALTER TABLE inventario_farmacia ADD CONSTRAINT fk_inventario_farmacia_id_clinica FOREIGN KEY (id_clinica) REFERENCES clinicas(id_clinica) NOT VALID;
END IF; END $$;
ALTER TABLE inventario_farmacia VALIDATE CONSTRAINT fk_inventario_farmacia_id_clinica;

-- ordenes_laboratorio.id_clinica -> clinicas.id_clinica  (huérfanos en ensayo: 0; declarada en init_hospital.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_ordenes_laboratorio_id_clinica') THEN
  ALTER TABLE ordenes_laboratorio ADD CONSTRAINT fk_ordenes_laboratorio_id_clinica FOREIGN KEY (id_clinica) REFERENCES clinicas(id_clinica) NOT VALID;
END IF; END $$;
ALTER TABLE ordenes_laboratorio VALIDATE CONSTRAINT fk_ordenes_laboratorio_id_clinica;

-- ordenes_laboratorio.id_medico -> medicos.id_medico  (huérfanos en ensayo: 0; declarada en init_hospital.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_ordenes_laboratorio_id_medico') THEN
  ALTER TABLE ordenes_laboratorio ADD CONSTRAINT fk_ordenes_laboratorio_id_medico FOREIGN KEY (id_medico) REFERENCES medicos(id_medico) NOT VALID;
END IF; END $$;
ALTER TABLE ordenes_laboratorio VALIDATE CONSTRAINT fk_ordenes_laboratorio_id_medico;

-- pacientes.id_clinica -> clinicas.id_clinica  (huérfanos en ensayo: 0; declarada en init_hospital.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_pacientes_id_clinica') THEN
  ALTER TABLE pacientes ADD CONSTRAINT fk_pacientes_id_clinica FOREIGN KEY (id_clinica) REFERENCES clinicas(id_clinica) NOT VALID;
END IF; END $$;
ALTER TABLE pacientes VALIDATE CONSTRAINT fk_pacientes_id_clinica;

-- planes_tratamiento.id_medico -> medicos.id_medico  (huérfanos en ensayo: 0; declarada en init_hospital.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_planes_tratamiento_id_medico') THEN
  ALTER TABLE planes_tratamiento ADD CONSTRAINT fk_planes_tratamiento_id_medico FOREIGN KEY (id_medico) REFERENCES medicos(id_medico) NOT VALID;
END IF; END $$;
ALTER TABLE planes_tratamiento VALIDATE CONSTRAINT fk_planes_tratamiento_id_medico;

-- prescripciones.id_medico -> medicos.id_medico  (huérfanos en ensayo: 0; declarada en init_hospital.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_prescripciones_id_medico') THEN
  ALTER TABLE prescripciones ADD CONSTRAINT fk_prescripciones_id_medico FOREIGN KEY (id_medico) REFERENCES medicos(id_medico) NOT VALID;
END IF; END $$;
ALTER TABLE prescripciones VALIDATE CONSTRAINT fk_prescripciones_id_medico;

-- resultados_laboratorio.validado_por -> usuarios.id_usuario  (huérfanos en ensayo: 0; declarada en init_hospital.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_resultados_laboratorio_validado_por') THEN
  ALTER TABLE resultados_laboratorio ADD CONSTRAINT fk_resultados_laboratorio_validado_por FOREIGN KEY (validado_por) REFERENCES usuarios(id_usuario) NOT VALID;
END IF; END $$;
ALTER TABLE resultados_laboratorio VALIDATE CONSTRAINT fk_resultados_laboratorio_validado_por;

-- rol_permiso.id_rol -> rol.id_rol  (huérfanos en ensayo: 2; declarada en init_seguridad.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_rol_permiso_id_rol') THEN
  ALTER TABLE rol_permiso ADD CONSTRAINT fk_rol_permiso_id_rol FOREIGN KEY (id_rol) REFERENCES rol(id_rol) ON DELETE CASCADE NOT VALID;
END IF; END $$;

-- rol_rol_bd.id_rol -> rol.id_rol  (huérfanos en ensayo: 0; declarada en init_seguridad.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_rol_rol_bd_id_rol') THEN
  ALTER TABLE rol_rol_bd ADD CONSTRAINT fk_rol_rol_bd_id_rol FOREIGN KEY (id_rol) REFERENCES rol(id_rol) ON DELETE CASCADE NOT VALID;
END IF; END $$;
ALTER TABLE rol_rol_bd VALIDATE CONSTRAINT fk_rol_rol_bd_id_rol;

-- sesiones_usuario.id_usuario -> usuarios.id_usuario  (huérfanos en ensayo: 35; declarada en init_hospital.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_sesiones_usuario_id_usuario') THEN
  ALTER TABLE sesiones_usuario ADD CONSTRAINT fk_sesiones_usuario_id_usuario FOREIGN KEY (id_usuario) REFERENCES usuarios(id_usuario) NOT VALID;
END IF; END $$;

-- signos_vitales.registrado_por -> usuarios.id_usuario  (huérfanos en ensayo: 0; declarada en init_hospital.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_signos_vitales_registrado_por') THEN
  ALTER TABLE signos_vitales ADD CONSTRAINT fk_signos_vitales_registrado_por FOREIGN KEY (registrado_por) REFERENCES usuarios(id_usuario) NOT VALID;
END IF; END $$;
ALTER TABLE signos_vitales VALIDATE CONSTRAINT fk_signos_vitales_registrado_por;

-- sucursales.id_clinica -> clinicas.id_clinica  (huérfanos en ensayo: 0; declarada en init_hospital.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_sucursales_id_clinica') THEN
  ALTER TABLE sucursales ADD CONSTRAINT fk_sucursales_id_clinica FOREIGN KEY (id_clinica) REFERENCES clinicas(id_clinica) NOT VALID;
END IF; END $$;
ALTER TABLE sucursales VALIDATE CONSTRAINT fk_sucursales_id_clinica;

-- suscripcion.id_clinica -> clinicas.id_clinica  (huérfanos en ensayo: 0; declarada en init_suscripciones.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_suscripcion_id_clinica') THEN
  ALTER TABLE suscripcion ADD CONSTRAINT fk_suscripcion_id_clinica FOREIGN KEY (id_clinica) REFERENCES clinicas(id_clinica) NOT VALID;
END IF; END $$;
ALTER TABLE suscripcion VALIDATE CONSTRAINT fk_suscripcion_id_clinica;

-- suscripcion.id_medico -> medicos.id_medico  (huérfanos en ensayo: 0; declarada en init_suscripciones.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_suscripcion_id_medico') THEN
  ALTER TABLE suscripcion ADD CONSTRAINT fk_suscripcion_id_medico FOREIGN KEY (id_medico) REFERENCES medicos(id_medico) NOT VALID;
END IF; END $$;
ALTER TABLE suscripcion VALIDATE CONSTRAINT fk_suscripcion_id_medico;

-- suscripcion.id_usuario -> usuarios.id_usuario  (huérfanos en ensayo: 3; declarada en init_suscripciones.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_suscripcion_id_usuario') THEN
  ALTER TABLE suscripcion ADD CONSTRAINT fk_suscripcion_id_usuario FOREIGN KEY (id_usuario) REFERENCES usuarios(id_usuario) NOT VALID;
END IF; END $$;

-- tamizaje_diabetes.id_clinica -> clinicas.id_clinica  (huérfanos en ensayo: 0; declarada en init_hospital.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_tamizaje_diabetes_id_clinica') THEN
  ALTER TABLE tamizaje_diabetes ADD CONSTRAINT fk_tamizaje_diabetes_id_clinica FOREIGN KEY (id_clinica) REFERENCES clinicas(id_clinica) NOT VALID;
END IF; END $$;
ALTER TABLE tamizaje_diabetes VALIDATE CONSTRAINT fk_tamizaje_diabetes_id_clinica;

-- tamizaje_diabetes.id_medico -> medicos.id_medico  (huérfanos en ensayo: 0; declarada en init_hospital.py)
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_tamizaje_diabetes_id_medico') THEN
  ALTER TABLE tamizaje_diabetes ADD CONSTRAINT fk_tamizaje_diabetes_id_medico FOREIGN KEY (id_medico) REFERENCES medicos(id_medico) NOT VALID;
END IF; END $$;
ALTER TABLE tamizaje_diabetes VALIDATE CONSTRAINT fk_tamizaje_diabetes_id_medico;
