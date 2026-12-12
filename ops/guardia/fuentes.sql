-- Perfil de arranque para una base nueva. Cambiar sólo al autorizar otras fuentes.
\set ON_ERROR_STOP on
DO $$
BEGIN
    IF current_database() <> 'observatorio_guardia' OR
       EXISTS (SELECT 1 FROM sources WHERE clave IN ('demo_piloto','demo_parte'))
    THEN RAISE EXCEPTION 'Se requiere una base independiente de guardia'; END IF;
    UPDATE sources SET activa = clave IN (
        'manual', 'smn_cap', 'shn', 'tiepre', 'vialidad_nacional',
        'dnv_obras', 'pasos_ar', 'inpres', 'ina'
    );
END $$;
