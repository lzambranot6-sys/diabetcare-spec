-- pg_002_tablas_faltantes.sql — Fase 2, tarea 8: tablas que la app usa y no existen.
--
-- /farmacia, /recetas y /personal consultan medicamentos, recetas y empleados,
-- que no existen en la base (se perdieron antes de la Fase 0; ningún respaldo
-- las conserva). Esta migración las CREA VACÍAS con la estructura de
-- init_hospital.py, pero SIN sus DROP TABLE ... CASCADE.
--
-- IMPORTANTE: crear las tablas NO recupera datos. Hay 184 prescripciones,
-- 25 filas de inventario_farmacia y 3 interacciones que referencian
-- id_medicamento 1..5; sus FK hacia medicamentos se crean NOT VALID para no
-- tocar esos registros. El catálogo probable está en pg_003 (aparte, porque
-- es una reconstrucción que requiere confirmación).
-- Idempotente: IF NOT EXISTS en tablas y comprobación por nombre en FK.

CREATE TABLE IF NOT EXISTS medicamentos (
    id_medicamento SERIAL PRIMARY KEY,
    codigo VARCHAR(40) NOT NULL UNIQUE,
    nombre_generico VARCHAR(150) NOT NULL,
    nombre_comercial VARCHAR(150),
    id_via INT REFERENCES cat_via_administracion(id_via),
    id_unidad INT REFERENCES cat_unidad_medida(id_unidad),
    concentracion VARCHAR(60),
    activo BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE IF NOT EXISTS recetas (
    id_receta SERIAL PRIMARY KEY,
    numero_receta VARCHAR(40) NOT NULL UNIQUE,
    id_prescripcion INT REFERENCES prescripciones(id_prescripcion),
    id_paciente INT NOT NULL REFERENCES pacientes(id_paciente),
    fecha_emision DATE NOT NULL DEFAULT CURRENT_DATE,
    dispensada BOOLEAN DEFAULT FALSE,
    fecha_dispensacion TIMESTAMP
);

CREATE TABLE IF NOT EXISTS empleados (
    id_empleado SERIAL PRIMARY KEY,
    nombres VARCHAR(120) NOT NULL,
    apellidos VARCHAR(120) NOT NULL,
    id_cargo INT REFERENCES cargos(id_cargo),
    id_departamento INT REFERENCES departamentos(id_departamento),
    id_clinica INT REFERENCES clinicas(id_clinica),
    fecha_ingreso DATE,
    activo BOOLEAN NOT NULL DEFAULT TRUE
);

-- FK hacia medicamentos desde tablas que ya tienen datos: NOT VALID
-- (conservan sus filas; solo se controlan escrituras nuevas).
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_prescripciones_id_medicamento') THEN
  ALTER TABLE prescripciones ADD CONSTRAINT fk_prescripciones_id_medicamento
    FOREIGN KEY (id_medicamento) REFERENCES medicamentos(id_medicamento) NOT VALID;
END IF; END $$;

DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_inventario_farmacia_id_medicamento') THEN
  ALTER TABLE inventario_farmacia ADD CONSTRAINT fk_inventario_farmacia_id_medicamento
    FOREIGN KEY (id_medicamento) REFERENCES medicamentos(id_medicamento) NOT VALID;
END IF; END $$;

DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_interacciones_medicamentosas_id_medicamento_a') THEN
  ALTER TABLE interacciones_medicamentosas ADD CONSTRAINT fk_interacciones_medicamentosas_id_medicamento_a
    FOREIGN KEY (id_medicamento_a) REFERENCES medicamentos(id_medicamento) NOT VALID;
END IF; END $$;

DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_interacciones_medicamentosas_id_medicamento_b') THEN
  ALTER TABLE interacciones_medicamentosas ADD CONSTRAINT fk_interacciones_medicamentosas_id_medicamento_b
    FOREIGN KEY (id_medicamento_b) REFERENCES medicamentos(id_medicamento) NOT VALID;
END IF; END $$;
