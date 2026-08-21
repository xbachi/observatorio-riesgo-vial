-- Neuquén: parte diario de transitabilidad de la DPV (PDF en URL fija).
--
-- Es la primera fuente vial provincial con URL fija, timestamp explícito en el
-- propio documento y vocabulario de estados cerrado (T/TCP/TP/I/S-I). Cubre la
-- red provincial, las nacionales de la provincia y los 5 pasos internacionales.
-- Ver ingest/sources/provincias/neuquen/FUENTE.md.
--
-- 60 min: el parte es diario (a veces 2 por día) y se sobreescribe sin aviso;
-- el `contenido_hash` descarta los repetidos sin costo, y un documento idéntico
-- REAFIRMA los eventos que sostiene, que es lo correcto para una capa de estado.

INSERT INTO sources (clave, nombre, tipo, categoria_confianza, url_base, corredores,
                     frecuencia_minutos, activa, linaje_raiz, notas)
VALUES (
    'vialidad_neuquen',
    'Neuquén - DPV (parte diario de transitabilidad)',
    'scraper',
    'oficial',
    'https://w2.dpvneuquen.gov.ar/ParteDiario.pdf',
    ARRAY[]::text[],
    60,
    true,
    -- Fuente propia: no cuelga de ningún portal intermediario.
    'vialidad_neuquen',
    'PDF en URL fija con sello propio. Snapshot: la ausencia cierra. Sin LLM. '
    'Los pasos internacionales salen SIN ruta: la columna se titula "Descripción" '
    'y sus códigos no son todos rutas nacionales (N013 = Paso Icalma, y RN13 no existe).'
)
ON CONFLICT (clave) DO UPDATE
   SET nombre = EXCLUDED.nombre,
       url_base = EXCLUDED.url_base,
       frecuencia_minutos = EXCLUDED.frecuencia_minutos,
       notas = EXCLUDED.notas;

-- Licencia: sitio oficial sin términos publicados. `desconocido` NO es `permitido`
-- (migración 085); queda para el relevamiento de docs/licencias_fuentes.md.
UPDATE sources
   SET reuso_comercial = 'desconocido',
       redistribucion  = 'desconocido'
 WHERE clave = 'vialidad_neuquen';
