-- 117_fuente_pna_web_y_dmh_py.sql
--
-- Dos fuentes de nivel de río que se leen de la WEB PÚBLICA, sin credencial
-- SINAME, y una consecuencia de modelo que las dos obligan.
--
-- `pna_web`: la Prefectura publica la misma altura que hoy entra por SINAME
-- (`DSIG_Altura_Rios`) en su propio sitio, una página por puerto, con el mismo
-- `id` que `puertos_pna.id_externo`. Verificado 2026-08-20 contra el puerto 280
-- (Rosario): HTTP 200 sin login, 728 lecturas de 12 h — un año — más los
-- umbrales `Alerta: 5.00 Mts` / `Evacuación: 5.30 Mts`. Cierra la fila
-- `pna | No identificado` de docs/independencia_siname.md §1 y agrega algo que
-- la capa SINAME no da: HISTORIA. La capa devuelve el último valor por puerto;
-- la web devuelve 365 días, así que una base nueva arranca con serie en vez de
-- con un punto.
--
-- `dmh_py`: la Dirección de Meteorología e Hidrología de Paraguay publica el
-- nivel diario del Paraná y del Paraguay por estación
-- (`nivel-rio/vermas.php?id=...`, verificado 2026-08-20 contra Encarnación:
-- HTTP 200 vía https, 60 días diarios). Mismo rol que `ana` y por la misma
-- razón: Bahía Negra, Concepción, Asunción y Pilar están DÍAS aguas arriba de
-- Formosa y Corrientes. Es medición fuera del país, que es justamente lo que
-- la vuelve anticipación y no confirmación.
--
-- Las dos son MEDICIÓN: `extraer()` devuelve `[]`, no producen `observations`
-- ni `events`, y ninguna enciende una señal nueva del motor. `pna_web` escribe
-- en `alturas_pna` y `dmh_py` en `niveles_rio`, las dos tablas que ya existen.
--
-- LA CONSECUENCIA DE MODELO: `alturas_pna` tenía clave `(id_externo,
-- medido_en)`, que alcanzaba mientras hubiera UNA sola fuente. Con dos, esa
-- clave hace que la que corra segunda PISE a la primera, y el resultado es una
-- serie donde no se puede saber quién estaba mirando en cada momento — que es
-- exactamente la pregunta que un backtest le hace a la ingesta. Por eso
-- `fuente` entra a la clave. El DEFAULT 'siname' fecha correctamente lo que ya
-- está: todas las filas de hoy entraron por la capa SINAME.
--
-- Se preserva a propósito la posibilidad de que las dos fuentes informen la
-- MISMA lectura con valores distintos. No se deduplica ni se elige ganador acá:
-- una discrepancia entre el portal del MinSeg y el sitio de Prefectura es un
-- dato sobre las fuentes, no ruido a limpiar.

BEGIN;

-- ------------------------------------------------------------------ alturas_pna

ALTER TABLE alturas_pna
    ADD COLUMN IF NOT EXISTS fuente text NOT NULL DEFAULT 'siname';

COMMENT ON COLUMN alturas_pna.fuente IS
    'Por dónde entró ESTA lectura: `siname` (capa DSIG_Altura_Rios del portal '
    'del MinSeg, con credencial) o `pna_web` (sitio público de Prefectura, sin '
    'credencial). Es parte de la clave: las dos pueden informar el mismo '
    '(id_externo, medido_en) y no se pisan, porque cuál de las dos estaba '
    'mirando es dato, no ruido.';

ALTER TABLE alturas_pna DROP CONSTRAINT IF EXISTS alturas_pna_id_externo_medido_en_key;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'alturas_pna_fuente_estacion_medido'
    ) THEN
        ALTER TABLE alturas_pna
            ADD CONSTRAINT alturas_pna_fuente_estacion_medido
            UNIQUE (fuente, id_externo, medido_en);
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS ix_alturas_pna_fuente_estacion_medido
    ON alturas_pna (fuente, id_externo, medido_en DESC);

-- --------------------------------------------------------------- estaciones_hidro

-- Dónde publica ESTA estación. Hasta ahora la URL vivía implícita en el código
-- de cada fuente, que alcanza mientras haya un endpoint por operador. El
-- catálogo de la Cuenca del Plata rompe ese supuesto: son 11 operadores, y de
-- varios sabemos dónde mirar pero todavía no cómo leerlo. La URL es lo que
-- convierte "no ingerimos esto" en "no ingerimos esto TODAVÍA, y acá está".
ALTER TABLE estaciones_hidro
    ADD COLUMN IF NOT EXISTS url_publicacion text;

COMMENT ON COLUMN estaciones_hidro.url_publicacion IS
    'Dónde publica esta estación su nivel. Puede ser una página por estación '
    '(pna_web, dmh_py) o el portal del operador cuando no hay endpoint por '
    'estación (COREBE, Pilcomayo.net). Que esté cargada NO implica que haya '
    'ingesta: una estación sin fuente es un hueco declarado, y se publica como '
    'tal en /cobertura.';

-- ------------------------------------------------------------------------ sources

INSERT INTO sources (clave, nombre, tipo, categoria_confianza, url_base,
                     corredores, frecuencia_minutos, activa, notas,
                     licencia, requiere_atribucion, reuso_comercial, redistribucion)
VALUES
    ('pna_web',
     'Prefectura Naval Argentina - Altura de los ríos (sitio público)',
     'scraper', 'oficial',
     'https://contenidosweb.prefecturanaval.gob.ar/alturas/',
     '{}', 360, true,
     'MEDICIÓN: extraer() siempre [], escribe en alturas_pna con fuente = '
     '''pna_web'' vía persistir_extra (persistir_extra_en_reproceso = True: '
     'upsert idempotente por (fuente, id_externo, medido_en), no toca ningún '
     'evento). Una página por puerto de puertos_pna (migración 098); el `id` de '
     'la URL es el mismo `cod_puerto`. El parámetro `tiempo` del formulario '
     '(7/30/180/365) lo IGNORA el servidor: medido 2026-08-20, tiempo=7 y '
     'tiempo=365 devuelven las mismas 728 filas desde 2025-08-20. Por eso no '
     'hay modo backfill: cada corrida trae el año entero y el upsert lo vuelve '
     'barato. Los umbrales de la página se comparan contra puertos_pna y una '
     'discrepancia se LOGUEA, no se pisa: son dos publicaciones del mismo '
     'organismo y cuál está desactualizada no lo decide el scraper. Ver '
     'ingest/sources/pna_web/FUENTE.md.',
     -- El sitio no publica términos de uso. `desconocido` NO es `permitido`
     -- (migración 085): la auditoría `pytest -m auditoria` lo lista hasta que
     -- alguien lo confirme con el organismo.
     NULL, true, 'desconocido', 'desconocido'),

    ('dmh_py',
     'DMH Paraguay - Nivel de los ríos Paraguay y Paraná',
     'scraper', 'oficial',
     'https://www.meteorologia.gov.py/nivel-rio/',
     '{}', 720, true,
     'MEDICIÓN aguas arriba, mismo rol que `ana`: escribe en niveles_rio con '
     'pais = ''PY'', extraer() siempre []. Una página por estación '
     '(vermas.php?id=...), catálogo en config/estaciones_hidro.yaml con '
     'operador = ''dmh_py''. El nivel se publica en METROS y se guarda en cm, '
     'como el resto de niveles_rio. Cadencia diaria de la fuente: 12 h de '
     'nuestro lado alcanza y sobra. http redirige a https con 301: se pide '
     'https directo. Ver ingest/sources/dmh_py/FUENTE.md.',
     NULL, true, 'desconocido', 'desconocido')
ON CONFLICT (clave) DO NOTHING;

COMMIT;
