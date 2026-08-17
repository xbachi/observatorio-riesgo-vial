-- 067_linaje_raiz.sql
--
-- UN ESPEJO NO ES UN TESTIGO NUEVO.
--
-- `core/confianza.calcular_confianza` suma `bonus_fuente_extra` (+0,15) por
-- cada "fuente independiente" adicional que reporta el mismo hecho, y hasta hoy
-- "independiente" significaba nada más que `sources.id` distinto. Un medio que
-- republica textualmente el parte de Vialidad sumaba +0,15 como si hubiera ido
-- a mirar la ruta. No fue: es el mismo testigo, reimpreso. La corroboración
-- entre fuentes es el único mecanismo que tiene el observatorio para subir la
-- confianza por encima de la base de la categoría, así que confundir eco con
-- corroboración no es un detalle de redondeo: infla exactamente el número que
-- después decide si una amenaza cruza a WATCH y si sale una alerta.
--
-- El proyecto ya sabía que esto pasaba y lo venía mitigando A MANO, fuente por
-- fuente: `sources/ruta0/FUENTE.md:82-90` documenta la decisión de NO ingerir
-- los dos bloques que ruta0 republica (los pasos fronterizos, que ya cubren
-- `pasos_ar`/`pasos_gna`/`pasos_cl`, y el panel "Alertas Vialidad Nacional",
-- que es el mismo parte de `vialidad_nacional`) justamente "para no inflar la
-- confianza sin agregar información". Esa mitigación no escala: depende de que
-- quien escribe cada scraper se acuerde, no deja rastro consultable, y no puede
-- aplicarse cuando la fuente republica y reportea en el mismo feed.
--
-- SEMÁNTICA DE `linaje_raiz`
-- ----------------------------------------------------------------------------
-- Es la `clave` de la fuente ORIGINAL de la información:
--   * fuente que produce información propia  ⇒ `linaje_raiz = su propia clave`;
--   * espejo / republicador                  ⇒ `linaje_raiz` = clave del origen.
-- Dos observaciones con el mismo `linaje_raiz` cuentan como UN testigo. Es una
-- CLAVE DE IGUALDAD ("¿es el mismo testimonio?"), no una jerarquía ni una
-- procedencia editorial: no se usa para nada más que para colapsar antes de
-- contar fuentes independientes.
--
-- POR QUÉ NO HAY FOREIGN KEY A `sources(clave)`
-- ----------------------------------------------------------------------------
-- Porque el emisor original puede ser alguien que NO ingerimos, y ése es
-- justamente el caso más común: dos fuentes que republican la misma resolución
-- de un organismo que no tiene feed propio siguen siendo un solo testigo, y
-- tienen que poder compartir un `linaje_raiz` que no es clave de ninguna fila.
-- Una FK haría imposible expresar eso y empujaría a inventar una fuente falsa.
-- A cambio, al final de esta migración hay una verificación de una sola vez
-- (no una constraint) sobre las filas que esta migración escribe, para que un
-- error de tipeo falle acá y no se convierta en un linaje huérfano silencioso.
--
-- POR QUÉ TRIGGER Y NO `DEFAULT`
-- ----------------------------------------------------------------------------
-- El default correcto es "tu propia `clave`" y un DEFAULT declarativo no puede
-- leer otra columna de la fila. Sin trigger, cada `INSERT INTO sources` de cada
-- migración futura tendría que acordarse de poner `linaje_raiz`, y la que se
-- olvide deja un NULL que rompe el conteo (NULL = fuente sin linaje = vuelve a
-- contar como testigo propio, o peor, colapsa con los otros NULL). El trigger
-- lo rellena antes de que se evalúe el NOT NULL, así que las 8 migraciones que
-- ya insertan fuentes siguen andando sin tocarlas.

ALTER TABLE sources
    ADD COLUMN IF NOT EXISTS linaje_raiz text;

-- Backfill: toda fuente existente es su propia raíz mientras no se demuestre lo
-- contrario. El default conservador es "es un testigo propio": no colapsar de
-- más es más importante que colapsar de menos, porque colapsar de más borra
-- corroboración real y eso baja confianza en hechos que sí están corroborados.
UPDATE sources SET linaje_raiz = clave WHERE linaje_raiz IS NULL;

CREATE OR REPLACE FUNCTION sources_linaje_raiz_por_defecto()
RETURNS trigger AS $$
BEGIN
    IF NEW.linaje_raiz IS NULL THEN
        NEW.linaje_raiz := NEW.clave;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS tr_sources_linaje_raiz ON sources;
CREATE TRIGGER tr_sources_linaje_raiz
    BEFORE INSERT OR UPDATE ON sources
    FOR EACH ROW EXECUTE FUNCTION sources_linaje_raiz_por_defecto();

ALTER TABLE sources
    ALTER COLUMN linaje_raiz SET NOT NULL;

COMMENT ON COLUMN sources.linaje_raiz IS
    'Clave de la fuente ORIGINAL de la informacion. Una fuente propia apunta a '
    'su propia clave; un espejo apunta al origen. Dos observaciones con el mismo '
    'linaje_raiz cuentan como UN testigo en core/confianza (no suman '
    'bonus_fuente_extra). Puede apuntar a un emisor que no ingerimos: es una '
    'clave de igualdad, no una FK.';

-- ===========================================================================
-- LOS ESPEJOS REALES DE HOY
-- ===========================================================================
-- `fadeeac` republica a `dvba`. No es una inferencia nuestra, está escrito en
-- las dos fichas y en una tercera:
--
--   * `sources/fadeeac/FUENTE.md:6-8` — "FADEEAC **republica**: el emisor
--     oficial es la Agencia Provincial de Transporte, y quien lo publica con
--     fecha propia es la DVBA".
--   * `sources/dvba/FUENTE.md:21-22`  — "Es el **emisor oficial** de las mismas
--     restricciones que republica FADEEAC".
--   * `sources/ruta0/FUENTE.md:140`   — "FADEEAC republica a la DVBA con el
--     emisor identificado".
--
-- Y es un republicador PURO, no un medio de contenido mixto: la fuente ingiere
-- una única página de WordPress (`restricciones-a-la-circulacion`) y nada más;
-- no tiene un solo campo de reporteo propio.
--
-- ⚠️ ESTO CONTRADICE UNA DECISIÓN ESCRITA, A PROPÓSITO. El punto 2 de
-- `sources/dvba/FUENTE.md` celebraba el efecto contrario: "Cuando coincide con
-- FADEEAC el evento sube a dos fuentes independientes: confianza 0.70 (oficial)
-- + 0.15 (fuente extra)". Ese 0,85 es exactamente el número que esta migración
-- viene a corregir: DVBA publicando la restricción y FADEEAC republicándola no son dos
-- observaciones del mundo, son una sola noticia leída dos veces. Con el
-- linaje, el evento queda en 0,70 — la base de la fuente oficial, que es lo que
-- realmente sabemos. El valor de `dvba` que esa ficha describe en su punto 1
-- (publicar con fecha propia, y por eso permitir medir anticipación real) no se
-- toca: eso no depende de la confianza.
UPDATE sources SET linaje_raiz = 'dvba' WHERE clave = 'fadeeac';

-- La `notas` de `dvba` (019_fuentes_restricciones.sql) afirma lo mismo que la
-- ficha y por lo tanto tambien quedo falsa. Se corrige el dato, no sólo la
-- prosa: `sources.notas` es lo que ve `cli.py sources list`.
UPDATE sources
   SET notas = replace(
        notas,
        'permite medir la anticipacion real y, cuando coinciden, el evento sube a dos fuentes independientes.',
        'permite medir la anticipacion real. Cuando coinciden NO suman fuente extra: '
        '`fadeeac` republica a esta fuente (linaje_raiz = dvba, migracion 067) y las dos '
        'son un solo testigo, asi que el evento queda en 0.70.')
 WHERE clave = 'dvba'
   AND notas LIKE '%sube a dos fuentes independientes%';

-- ===========================================================================
-- LO QUE MIRAMOS Y DECIDIMOS **NO** MARCAR (y por qué)
-- ===========================================================================
-- Se revisaron los 23 `sources/*/FUENTE.md`. Estos casos aparecen al buscar
-- "republica / reproduce / espejo / mismo parte" y NINGUNO califica:
--
--  * `ruta0` — republica a `vialidad_nacional` y a los `pasos_*`, pero NO es un
--    espejo puro: de sus 111 tramos con novedad, 106 son reportes de viajeros
--    (`sources/ruta0/FUENTE.md:70-80`), que son material genuinamente propio.
--    Marcarlo como espejo de `vialidad_nacional` borraría esa evidencia
--    independiente. Su parte de eco ya está mitigada donde corresponde: en el
--    scraper, que no ingiere los bloques republicados. La regla general no
--    reemplaza esa decisión, la complementa — el linaje colapsa fuentes
--    enteras, no tramos sueltos de una fuente mixta.
--  * `rutas_ra` vs `vialidad_nacional` — comparten el ORIGEN del dato ("misma
--    novedad, cargada por los distritos de la DNV y las vialidades
--    provinciales", `sources/rutas_ra/FUENTE.md:12`), pero la ficha no
--    documenta que una republique a la otra: son dos portales distintos, con
--    geometría distinta (`rutas_ra` es la única que da la traza) y cobertura
--    distinta (incluye red provincial). Es el candidato más fuerte a marcarse
--    en el futuro, y hay que medirlo antes: cuántos eventos comparten los dos y
--    con cuánta discrepancia. NO se marca por corazonada.
--  * `pasos_ar` / `pasos_gna` / `pasos_cl` — dos de las tres se publican en el
--    mismo portal del Min. de Seguridad, pero la ficha entera existe porque las
--    tres se contradicen entre sí y ese cruce es el producto
--    (`sources/pasos/FUENTE.md:3`, y las discordancias AR-vs-GNA de la línea
--    134). Fuentes que discrepan no son copias.
--  * `smn_alertas` / `smn_acp` — mismo organismo, productos distintos (alertas
--    vs. avisos a corto plazo). Mismo emisor no es republicación; si alguna vez
--    se decide que dos productos del mismo organismo no corroboran, ésa es otra
--    discusión y otra columna.
--  * `snmf` — es NASA FIRMS republicado por Esri (`sources/snmf/FUENTE.md:102`),
--    pero FIRMS no lo ingerimos por otra vía, así que no hay con quién colapsar.

-- Verificación de una sola vez (NO es una constraint, ver el encabezado): que
-- lo que esta migración acaba de escribir apunte a una fuente que existe.
DO $$
DECLARE
    huerfanas text;
BEGIN
    SELECT string_agg(s.clave || ' -> ' || s.linaje_raiz, ', ')
      INTO huerfanas
      FROM sources s
     WHERE s.linaje_raiz <> s.clave
       AND NOT EXISTS (SELECT 1 FROM sources o WHERE o.clave = s.linaje_raiz);
    IF huerfanas IS NOT NULL THEN
        RAISE EXCEPTION 'linaje_raiz apunta a claves inexistentes: %', huerfanas;
    END IF;
END $$;
