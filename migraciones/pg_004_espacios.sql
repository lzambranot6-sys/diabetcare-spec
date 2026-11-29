-- pg_004_espacios.sql — Fase 3: médicos independientes y afiliaciones (opción B).
--
-- Aditiva: no modifica ni elimina filas existentes.
--  * clinicas.tipo: 'institucion' (valor por defecto para TODAS las existentes)
--    o 'consultorio_independiente' (espacio privado de un médico). Ninguna
--    clínica existente se clasifica como consultorio: eso lo decide el
--    propietario, una a una (ver PROPUESTA_MODELO_CLINICAS.md).
--  * clinicas.id_medico_titular: médico dueño de un consultorio.
--  * clinica_medico: afiliaciones médico <-> institución con estado
--    (pendiente / aprobada / rechazada / revocada). Se crea una fila
--    'aprobada' (origen 'migracion') por cada vínculo actual medicos.id_clinica,
--    para que nadie pierda acceso.
-- Requiere pg_001..pg_003 aplicadas (orden de scripts/migrar.py).

ALTER TABLE clinicas ADD COLUMN IF NOT EXISTS tipo VARCHAR(30) NOT NULL DEFAULT 'institucion';
ALTER TABLE clinicas ADD COLUMN IF NOT EXISTS id_medico_titular INT;

DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_clinicas_tipo') THEN
  ALTER TABLE clinicas ADD CONSTRAINT ck_clinicas_tipo
    CHECK (tipo IN ('institucion', 'consultorio_independiente'));
END IF; END $$;

DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_clinicas_id_medico_titular') THEN
  ALTER TABLE clinicas ADD CONSTRAINT fk_clinicas_id_medico_titular
    FOREIGN KEY (id_medico_titular) REFERENCES medicos(id_medico);
END IF; END $$;

-- Un médico tiene como mucho un consultorio independiente.
CREATE UNIQUE INDEX IF NOT EXISTS ux_clinicas_consultorio_titular
    ON clinicas (id_medico_titular) WHERE tipo = 'consultorio_independiente';

CREATE TABLE IF NOT EXISTS clinica_medico (
    id_clinica    INT NOT NULL REFERENCES clinicas(id_clinica),
    id_medico     INT NOT NULL REFERENCES medicos(id_medico),
    estado        VARCHAR(20) NOT NULL DEFAULT 'pendiente'
                  CHECK (estado IN ('pendiente', 'aprobada', 'rechazada', 'revocada')),
    origen        VARCHAR(20) NOT NULL DEFAULT 'solicitud'
                  CHECK (origen IN ('solicitud', 'migracion', 'registro', 'admin')),
    solicitado_por INT REFERENCES usuarios(id_usuario),
    solicitado_en  TIMESTAMP NOT NULL DEFAULT NOW(),
    resuelto_por   INT REFERENCES usuarios(id_usuario),
    resuelto_en    TIMESTAMP,
    PRIMARY KEY (id_clinica, id_medico)
);
CREATE INDEX IF NOT EXISTS ix_clinica_medico_medico ON clinica_medico (id_medico, estado);

-- Vínculos actuales -> afiliaciones aprobadas (no cambia ningún acceso).
INSERT INTO clinica_medico (id_clinica, id_medico, estado, origen, resuelto_en)
SELECT m.id_clinica, m.id_medico, 'aprobada', 'migracion', NOW()
FROM medicos m
WHERE m.id_clinica IS NOT NULL
ON CONFLICT (id_clinica, id_medico) DO NOTHING;
