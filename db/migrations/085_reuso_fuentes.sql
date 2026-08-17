-- 085_reuso_fuentes.sql
--
-- REUSO COMERCIAL Y REDISTRIBUCIÓN, POR FUENTE: DOS PREGUNTAS QUE NO SON
-- "TIENE LICENCIA".
--
-- `sources.licencia` / `requiere_atribucion` (migración 071) ya contestan
-- "¿bajo qué licencia está esto, si se sabe?". Esta migración contesta dos
-- preguntas DISTINTAS, sobre las que `docs/licencias_fuentes.md` es
-- explícito: **acceso técnico ≠ permiso de reuso comercial ≠ permiso de
-- redistribución**. Se puede leer un dato público (acceso) sin tener permiso
-- de venderlo (reuso comercial) ni de entregárselo a un tercero (redistribución)
-- — el caso de manual del portal MinSeg/SINAME: capas visibles con "acceso
-- institucional para el fin por el que se otorgó", que no es lo mismo que
-- "libre para reventa".
--
-- `reuso_comercial` = ¿se puede usar este dato para vender un producto?
-- `redistribucion`  = ¿se puede entregar el dato (o derivados) a un tercero?
--
-- `desconocido` NO ES `permitido` (misma regla que dejó la 071 para
-- `licencia IS NULL`): es "no lo sabemos", no "es libre". Es el DEFAULT a
-- propósito, para que una fuente nueva sin relevar caiga del lado seguro.
--
-- DE DÓNDE SALE CADA VALOR
-- ---------------------------------------------------------------------------
-- `docs/licencias_fuentes.md` (32 fuentes relevadas, estado al 2026-08-17),
-- que a su vez cita `FUENTE.md` de cada fuente, las migraciones 071/080 y el
-- bundle de reconocimiento SINAME. Los UPDATE de abajo citan la fila de esa
-- tabla; el detalle completo (por qué, con qué matices) queda ahí y no se
-- duplica acá.
--
-- Cuatro decisiones que se apartan de la lectura más literal del documento,
-- documentadas en el UPDATE correspondiente: `focos_viirs` (NO usa el canal
-- protegido de SINAME, verificado en `sources/snmf/focos.py` — usa un
-- FeatureServer de Esri público sin credencial), `conae` (régimen mixto por
-- rama, no cabe en una sola categoría con fidelidad), `clima`/`reanalisis`
-- (columnas DISTINTAS: `reuso_comercial` prohibido hoy por el plan gratuito,
-- `redistribucion` sí permitida con atribución — no es el mismo valor en las
-- dos columnas) e `inundacion` (misma distinción: prohibido comercialmente,
-- permitida la redistribución no comercial).

ALTER TABLE sources
    ADD COLUMN IF NOT EXISTS reuso_comercial text NOT NULL DEFAULT 'desconocido',
    ADD COLUMN IF NOT EXISTS redistribucion  text NOT NULL DEFAULT 'desconocido';

DO $$ BEGIN
    ALTER TABLE sources
        ADD CONSTRAINT ck_sources_reuso_comercial
        CHECK (reuso_comercial IN ('permitido', 'prohibido', 'requiere_autorizacion', 'desconocido'));
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    ALTER TABLE sources
        ADD CONSTRAINT ck_sources_redistribucion
        CHECK (redistribucion IN ('permitido', 'prohibido', 'requiere_autorizacion', 'desconocido'));
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

COMMENT ON COLUMN sources.reuso_comercial IS
    '¿Se puede usar este dato para vender un producto? `desconocido` (default) '
    'NO significa "permitido": significa "no relevado" (misma regla que '
    '`licencia IS NULL` de la migración 071). Para `clima`/`reanalisis`/'
    '`inundacion`: "prohibido" es del PLAN GRATUITO de Open-Meteo, no de la '
    'licencia -- pasar a plan pago (`customer-api.open-meteo.com`) lo levanta. '
    'Fuente de la verdad: docs/licencias_fuentes.md.';
COMMENT ON COLUMN sources.redistribucion IS
    '¿Se puede entregar el dato (o un derivado) a un tercero? Independiente de '
    '`reuso_comercial`: hay fuentes con redistribución permitida con atribución '
    'pero reuso comercial prohibido hoy (`clima`, `reanalisis`, `inundacion`, '
    'planes gratuitos de Open-Meteo). `desconocido` (default) NO es "permitido". '
    'Fuente de la verdad: docs/licencias_fuentes.md.';

-- ---------------------------------------------------------------------------
-- SMN con licencia CC BY 4.0 explícita y sin canal protegido de por medio.
-- ---------------------------------------------------------------------------
UPDATE sources SET reuso_comercial = 'permitido', redistribucion = 'permitido'
 WHERE clave = 'smn_cap';

-- ---------------------------------------------------------------------------
-- Canal protegido del portal MinSeg/SINAME (`sources/siname/cliente.py`,
-- `ClienteSiname`, verificado por grep): "acceso institucional para el fin
-- por el que se otorgó" no es un permiso de reuso comercial ni de
-- redistribución -- es justo el caso que `requiere_autorizacion` existe para
-- nombrar. `focos_viirs` NO entra acá: ver la nota aparte más abajo.
-- ---------------------------------------------------------------------------
UPDATE sources SET reuso_comercial = 'requiere_autorizacion', redistribucion = 'requiere_autorizacion'
 WHERE clave IN ('smn_alertas', 'smn_acp', 'rutas_ra', 'pasos_gna', 'fwi', 'snmf', 'aparcaderos');

-- `focos_viirs`: a pesar de vivir en el mismo directorio `sources/snmf/` que
-- `snmf` (incendios, que sí usa `ClienteSiname`), `focos_viirs` pega directo
-- contra un FeatureServer público de Esri
-- (`services9.arcgis.com/.../Satellite_VIIRS_.../FeatureServer/0`) SIN
-- credencial -- verificado en `sources/snmf/focos.py`, comentario explícito
-- "Sin credencial: es la via que evita depender de la MAP_KEY de FIRMS". No
-- es el canal protegido de SINAME, así que no comparte el
-- `requiere_autorizacion` del resto del lote. `docs/licencias_fuentes.md` ya
-- lo señala como "no relevado en B" (A afirma "público con atribución" para
-- FIRMS, pero ni FIRMS ni los términos del FeatureServer de Esri están
-- verificados acá): se queda en el `desconocido` por defecto.

-- ---------------------------------------------------------------------------
-- TomTom: términos contractuales del plan pagado, no están en el repo.
-- ---------------------------------------------------------------------------
UPDATE sources SET reuso_comercial = 'requiere_autorizacion', redistribucion = 'requiere_autorizacion'
 WHERE clave = 'tomtom';

-- ---------------------------------------------------------------------------
-- Open-Meteo (clima, reanalisis, inundacion): el plan GRATUITO es de uso NO
-- comercial por contrato (no por la licencia CC BY, que sí lo permitiría) --
-- pasar a `customer-api.open-meteo.com` antes de vender. La redistribución
-- SÍ está permitida hoy, con atribución (CC BY 4.0 / CC BY-NC 4.0 según la
-- fuente): son preguntas distintas, columnas distintas, valores distintos.
-- ---------------------------------------------------------------------------
UPDATE sources SET reuso_comercial = 'prohibido', redistribucion = 'permitido'
 WHERE clave IN ('clima', 'reanalisis', 'inundacion');

-- ---------------------------------------------------------------------------
-- CONAE: régimen MIXTO por rama (`*_FLD` de agua superficial es CC BY 4.0;
-- SAOCOM exige leyenda literal y restringe uso comercial; API/percentiles/
-- número de curva -- la rama que hoy sostiene el modulador -- no tiene
-- declaración publicada). Ninguna categoría única representa esto con
-- fidelidad; se elige el valor conservador que además es accionable
-- (`requiere_autorizacion`: hay una gestión concreta pendiente con CONAE
-- para SAOCOM, ver docs/licencias_fuentes.md "Hay que resolver antes de
-- vender" punto 4) en vez de `desconocido` (que sugeriría que no hay nada
-- que hacer más que preguntar). El detalle por rama vive en el doc, no acá.
-- ---------------------------------------------------------------------------
UPDATE sources SET reuso_comercial = 'requiere_autorizacion', redistribucion = 'requiere_autorizacion'
 WHERE clave = 'conae';

-- ---------------------------------------------------------------------------
-- Contenido de terceros sin acuerdo (medios: derechos de los medios sobre su
-- propio texto; ruta0: sitio privado, "sin API, sin contrato, sin términos").
-- ---------------------------------------------------------------------------
UPDATE sources SET reuso_comercial = 'prohibido', redistribucion = 'prohibido'
 WHERE clave IN ('medios', 'ruta0');

-- ---------------------------------------------------------------------------
-- El resto queda en el DEFAULT `desconocido` (no relevado, no es "permitido"):
-- vialidad_nacional, vialidad_cordoba, vialidad_santa_fe, vialidad_buenos_aires,
-- tiepre, pasos_ar, pasos_cl, ana, ina, ina_wfs, ina_pluviometros, shn,
-- focos_viirs (ver nota arriba), dnv_obras, fadeeac, dvba, orsep. No hace
-- falta un UPDATE explícito -- ya es el valor por defecto de la columna --
-- pero se listan acá para que quede constancia de que SE REVISARON y no que
-- nadie llegó a mirarlas.
