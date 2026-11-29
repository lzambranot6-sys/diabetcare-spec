-- pg_003_catalogo_medicamentos.sql — RECONSTRUCCIÓN PROBABLE (requiere confirmación).
--
-- Las prescripciones (184), el inventario (25) y las interacciones (3) usan
-- id_medicamento 1..5. La semilla de init_hospital.py inserta exactamente estos
-- 5 medicamentos, en este orden, sobre una tabla SERIAL nueva (IDs 1..5). Es
-- muy probable que el catálogo perdido fuera este, pero NO es verificable:
-- no existe respaldo de la tabla original. Aplicar solo con autorización
-- explícita. No modifica ninguna fila existente (ON CONFLICT DO NOTHING).
-- Requiere pg_002.

INSERT INTO medicamentos (id_medicamento, codigo, nombre_generico, nombre_comercial, id_via, id_unidad, concentracion)
SELECT v.id, v.codigo, v.generico, v.comercial,
       (SELECT id_via FROM cat_via_administracion WHERE codigo = v.via),
       (SELECT id_unidad FROM cat_unidad_medida WHERE codigo = v.unidad),
       v.concentracion
FROM (VALUES
    (1, 'MET500', 'Metformina',        'Glucophage', 'ORAL', 'MG', '500 mg'),
    (2, 'INSGLA', 'Insulina glargina', 'Lantus',     'SC',   'UI', '100 UI/ml'),
    (3, 'GLI5',   'Glibenclamida',     'Daonil',     'ORAL', 'MG', '5 mg'),
    (4, 'SITA',   'Sitagliptina',      'Januvia',    'ORAL', 'MG', '100 mg'),
    (5, 'EMPA',   'Empagliflozina',    'Jardiance',  'ORAL', 'MG', '10 mg')
) AS v(id, codigo, generico, comercial, via, unidad, concentracion)
ON CONFLICT DO NOTHING;

-- La secuencia continúa después del máximo (nunca retrocede).
SELECT setval(pg_get_serial_sequence('medicamentos', 'id_medicamento'),
              GREATEST((SELECT COALESCE(max(id_medicamento), 1) FROM medicamentos),
                       (SELECT last_value FROM medicamentos_id_medicamento_seq)));
