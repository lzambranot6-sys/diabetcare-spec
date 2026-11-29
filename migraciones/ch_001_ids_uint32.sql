-- ch_001_ids_uint32.sql — Fase 2, tarea 2 (ClickHouse). NO ENSAYADA: ClickHouse
-- estaba detenido durante la Fase 2. Requiere, en este orden:
--   1. respaldo de ClickHouse verificado (destino a decidir por el propietario);
--   2. ensayo en una instancia/base de pruebas;
--   3. autorización expresa para aplicarla en la real.
--
-- Motivo: id_clinica / id_medico (y id_usuario en dim_usuario) son UInt8:
-- máximo 255. Hoy los máximos son clínica 9 y médico 10, pero un id 256
-- fallaría o se truncaría. Se pasa a UInt32 (como id_paciente).
--
-- Tabla de hechos: id_clinica / id_medico no forman parte del ORDER BY
-- (id_paciente), así que MODIFY COLUMN es válido (mutación que reescribe
-- partes; conversión sin pérdida de UInt8 a UInt32).
ALTER TABLE diabetcare.diabetes_clinical
    MODIFY COLUMN id_clinica UInt32,
    MODIFY COLUMN id_medico  UInt32
SETTINGS mutations_sync = 2;

-- Dimensiones: el id es la clave de ordenación y su tipo no se puede cambiar
-- en sitio. Se crea la tabla nueva, se copian las filas y se intercambian
-- de forma atómica (motor de base Atomic). La tabla anterior queda como
-- *_uint8_respaldo (NO se elimina; borrarla requiere autorización).
CREATE TABLE IF NOT EXISTS diabetcare.dim_clinica_u32 (
    id_clinica UInt32,
    nombre     String,
    ciudad     String
) ENGINE = MergeTree() ORDER BY id_clinica;
INSERT INTO diabetcare.dim_clinica_u32 SELECT id_clinica, nombre, ciudad FROM diabetcare.dim_clinica;
EXCHANGE TABLES diabetcare.dim_clinica AND diabetcare.dim_clinica_u32;
RENAME TABLE diabetcare.dim_clinica_u32 TO diabetcare.dim_clinica_uint8_respaldo;

CREATE TABLE IF NOT EXISTS diabetcare.dim_medico_u32 (
    id_medico    UInt32,
    nombre       String,
    especialidad String,
    id_clinica   UInt32
) ENGINE = MergeTree() ORDER BY id_medico;
INSERT INTO diabetcare.dim_medico_u32 SELECT id_medico, nombre, especialidad, id_clinica FROM diabetcare.dim_medico;
EXCHANGE TABLES diabetcare.dim_medico AND diabetcare.dim_medico_u32;
RENAME TABLE diabetcare.dim_medico_u32 TO diabetcare.dim_medico_uint8_respaldo;

CREATE TABLE IF NOT EXISTS diabetcare.dim_usuario_u32 (
    id_usuario     UInt32,
    username       String,
    password_hash  String,
    rol            String,
    nombre         String,
    id_clinica     UInt32
) ENGINE = MergeTree() ORDER BY id_usuario;
INSERT INTO diabetcare.dim_usuario_u32
    SELECT id_usuario, username, password_hash, rol, nombre, id_clinica FROM diabetcare.dim_usuario;
EXCHANGE TABLES diabetcare.dim_usuario AND diabetcare.dim_usuario_u32;
RENAME TABLE diabetcare.dim_usuario_u32 TO diabetcare.dim_usuario_uint8_respaldo;

-- Verificación (ejecutar tras aplicar; los conteos deben coincidir con los
-- de *_uint8_respaldo y los tipos deben ser UInt32):
--   SELECT name, type FROM system.columns WHERE database = 'diabetcare'
--     AND name IN ('id_clinica', 'id_medico', 'id_usuario') ORDER BY table, name;
--   SELECT count() FROM diabetcare.dim_clinica; SELECT count() FROM diabetcare.dim_clinica_uint8_respaldo;
