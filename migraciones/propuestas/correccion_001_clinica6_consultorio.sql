-- PROPUESTA · NO APLICADA · requiere autorización expresa del propietario.
--
-- Qué hace: reclasifica la clínica 6 («Consultorio de Dr. Leonidas Zambrano»,
-- ciudad «Online», un solo médico: el 7) como consultorio independiente de
-- ese médico, que es lo que creó el registro antiguo antes de pg_004.
--
-- Efectos:
--   * Deja de figurar como institución: nadie más podrá pedir afiliarse.
--   * El Dr. Zambrano (médico 7) sigue viendo exactamente los mismos
--     pacientes y citas: id_clinica no cambia en ninguna tabla.
--   * No borra filas ni mueve pacientes. Solo cambia 2 columnas de 1 fila.
--   * La ciudad «Online» NO se toca aquí (ver bloque opcional al final).
--
-- Salvaguardas: solo actúa si la fila sigue como se midió (tipo institución,
-- nombre «Consultorio de …», único médico con afiliación aprobada = 7). Si
-- algo cambió, no modifica nada.
-- Prueba: scripts/probar_propuesta.py --db <base de ensayo> <este archivo>
-- (ejecuta en una transacción y hace ROLLBACK).

UPDATE clinicas c
   SET tipo = 'consultorio_independiente', id_medico_titular = 7
 WHERE c.id_clinica = 6
   AND c.tipo = 'institucion'
   AND c.nombre ILIKE 'Consultorio de %'
   AND (SELECT array_agg(cm.id_medico) FROM clinica_medico cm
         WHERE cm.id_clinica = 6 AND cm.estado = 'aprobada') = ARRAY[7]
   AND NOT EXISTS (SELECT 1 FROM clinicas o WHERE o.tipo = 'consultorio_independiente'
                    AND o.id_medico_titular = 7);

-- Opcional (decisión aparte): guardar «sin ciudad» en lugar de «Online» en
-- los consultorios. La interfaz ya lo muestra como «Sin sede física
-- registrada (atención en línea)» sin cambiar el dato.
-- UPDATE clinicas SET ciudad = '' WHERE lower(btrim(ciudad)) = 'online'
--    AND tipo = 'consultorio_independiente';
