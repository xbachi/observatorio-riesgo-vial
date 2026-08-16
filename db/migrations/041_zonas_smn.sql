-- Zonas del SMN como GEOGRAFIA DE REFERENCIA (no son hechos reportados).
--
-- ---------------------------------------------------------------------------
-- EL PROBLEMA
-- ---------------------------------------------------------------------------
-- Los umbrales meteorologicos con los que el motor decide si llueve "mucho" no
-- son globales: el SMN los publica REGIONALIZADOS (Umbrales.pdf, 2da edicion
-- julio 2024). 40 mm en 12 h es amarillo en el NEA y es rojo largo en la
-- Patagonia sur. Para aplicar el umbral que corresponde hay que saber en que
-- region cae cada tramo de `red_vial`, y hoy no se puede:
--
--   * `red_vial.provincia` es NULL en TODA la red nacional. Los mojones de DNV
--     traen `distrito` (la jurisdiccion administrativa de Vialidad), que no es
--     la provincia y no se puede derivar de ella.
--   * Aunque estuviera, no alcanzaria: el umbral distingue CORDILLERA de
--     LLANURA dentro de la misma provincia. "CORDILLERA DE MENDOZA" y
--     "MENDOZA" no comparten ni el umbral de lluvia ni el de nieve ni el de
--     viento.
--
-- ---------------------------------------------------------------------------
-- LA SOLUCION: reusar una capa que ya ingerimos
-- ---------------------------------------------------------------------------
-- La capa `Alertas_SMN` de la que sale la fuente `smn_alertas` trae, ademas de
-- los niveles de alerta, los 168 POLIGONOS de las zonas meteorologicas del SMN,
-- que TESELAN el pais. Y sus nombres ya distinguen altitud
-- ("CORDILLERA MENDOZA SUR" vs "MENDOZA", "CORDILLERA NEUQUEN NORTE" vs
-- "NEUQUEN"). O sea: la geografia que hace falta ya la estamos bajando cada 30
-- minutos y la estabamos tirando.
--
-- No hace falta ninguna fuente nueva. Se persisten los poligonos y
-- `tramo -> zona -> region` sale de un ST_Intersects calculado una sola vez.
--
-- ---------------------------------------------------------------------------
-- POR QUE ESTAS TABLAS NO SON `events` NI `observations`
-- ---------------------------------------------------------------------------
-- Un poligono de zona NO es un hecho reportado sobre la ruta: no tiene
-- vigencia, no vence, no se contradice con otra fuente, no se deduplica. Es
-- geografia de referencia, del mismo orden que `corredores` o `celdas_clima`.
-- Por eso se escriben desde el hook `persistir_extra(cur, doc)` de la fuente
-- (el mismo camino por el que `clima` escribe `weather_samples`) y no desde
-- `extraer`, que sigue devolviendo SOLO las alertas.
--
-- Consecuencia practica: estas dos tablas SI se pueden reescribir. Un upsert
-- sobre `zonas_smn` no pierde evidencia -- la evidencia sigue entera en
-- `raw_documents`, que no se toca nunca.
--
-- ---------------------------------------------------------------------------
-- `tramo_zona_smn`: materializado, mismo criterio que `tramo_celda_clima`
-- ---------------------------------------------------------------------------
-- El cruce es cuasi-estatico: las zonas del SMN cambian cuando el SMN
-- rezonifica (años), la red cuando se corre `red-vial cargar`. Resolverlo en
-- cada corrida del motor seria pagar un ST_Intersects de 20.345 tramos x 168
-- poligonos varias veces por hora para obtener siempre el mismo resultado. Se
-- calcula una vez, igual que el mapeo tramo -> celda de la migracion 040.
--
-- Se guarda `metros` (distancia tramo-zona) y `contenido`: un tramo puede
-- cruzar mas de una zona, y se marca cual es la principal (la de mayor
-- solape). El motor lee la principal; el resto queda disponible sin recalcular.
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS zonas_smn (
    -- `id` del feature en la capa del SMN: unico por zona (168/168) y estable.
    -- Es la misma llave sobre la que se arma `observations.id_externo`.
    id_smn      integer PRIMARY KEY,
    nombre      text NOT NULL,
    -- Region de umbrales del SMN (ver ingest/config/umbrales_smn.yaml). El
    -- mapeo nombre -> region esta en ingest/config/zonas_smn.yaml, que es
    -- editable: NO se infiere del poligono.
    region      text,
    -- cordillera | sierra | llanura. Segundo eje del umbral: el SMN aplica
    -- tablas distintas de nieve y de viento segun altitud DENTRO de la misma
    -- region de lluvia (Umbrales.pdf, notas de nevadas y de viento).
    altitud     text,
    -- true donde el SMN emite alertas de viento Zonda (Cuyo y NOA, desde los
    -- 38S hacia el norte; PreguntasFrecuentes.pdf, pregunta 14).
    zonda       boolean NOT NULL DEFAULT false,
    geom        geography(MULTIPOLYGON, 4326) NOT NULL,
    actualizada_en timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT zonas_smn_altitud_valida
        CHECK (altitud IS NULL OR altitud IN ('cordillera', 'sierra', 'llanura'))
);

COMMENT ON TABLE zonas_smn IS
    'Las 168 zonas meteorologicas del SMN como GEOGRAFIA DE REFERENCIA, no como '
    'hechos reportados: no tienen vigencia, no vencen y no se deduplican. Se '
    'reescriben en cada corrida de smn_alertas desde persistir_extra(); la '
    'evidencia cruda queda en raw_documents. Ver db/migrations/041_zonas_smn.sql.';
COMMENT ON COLUMN zonas_smn.region IS
    'Region de umbrales del SMN. El mapeo lo define ingest/config/zonas_smn.yaml, '
    'no el poligono: NULL = zona sin region asignada (= tramo sin umbral).';
COMMENT ON COLUMN zonas_smn.altitud IS
    'cordillera|sierra|llanura. El SMN usa tablas de nieve y de viento distintas '
    'segun altitud dentro de una misma region de lluvia.';

CREATE INDEX IF NOT EXISTS ix_zonas_smn_geom   ON zonas_smn USING gist (geom);
CREATE INDEX IF NOT EXISTS ix_zonas_smn_region ON zonas_smn (region);


CREATE TABLE IF NOT EXISTS tramo_zona_smn (
    tramo_id     bigint  NOT NULL REFERENCES red_vial(id)  ON DELETE CASCADE,
    zona_id      integer NOT NULL REFERENCES zonas_smn(id_smn) ON DELETE CASCADE,
    -- true = zona con la que el tramo tiene mayor solape (la que usa el motor).
    -- Un tramo de 10 km puede cruzar el borde entre dos zonas.
    principal    boolean NOT NULL DEFAULT false,
    -- 0 cuando el tramo cae DENTRO de la zona. > 0 solo en el fallback por
    -- cercania (tramo que no intersecta ningun poligono).
    metros       double precision NOT NULL DEFAULT 0,
    calculado_en timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tramo_id, zona_id)
);

COMMENT ON TABLE tramo_zona_smn IS
    'Zona del SMN de cada tramo de red_vial, materializado (cuasi-estatico, '
    'igual que tramo_celda_clima). Un tramo puede cruzar varias zonas: '
    '`principal` marca la de mayor solape.';
COMMENT ON COLUMN tramo_zona_smn.metros IS
    '0 = el tramo cae dentro del poligono. > 0 = se asigno por cercania porque '
    'no intersectaba ninguna zona (ver refrescar_tramo_zona_smn).';

CREATE INDEX IF NOT EXISTS ix_tramo_zona_smn_zona ON tramo_zona_smn (zona_id);
-- El motor pregunta "que zona/region tiene este tramo": una fila por tramo.
CREATE UNIQUE INDEX IF NOT EXISTS ix_tramo_zona_smn_principal
    ON tramo_zona_smn (tramo_id) WHERE principal;


-- ---------------------------------------------------------------------------
-- refrescar_tramo_zona_smn(): recalcula el cruce tramo -> zona
-- ---------------------------------------------------------------------------
-- Idempotente: borra y rehace el mapeo completo (es derivado, no hay historia
-- que perder). NO toca `zonas_smn`, que la escribe la fuente.
--
-- `p_metros_fallback`: los poligonos del SMN teselan la Argentina continental,
-- pero el borde es una linea generalizada y hay tramos costeros o de frontera
-- que quedan unos metros AFUERA de todo poligono. Para esos se busca la zona
-- mas cercana dentro de este radio. El default (5 km) es deliberadamente
-- chico: si un tramo esta a mas de 5 km de toda zona, NO es un problema de
-- borde y se lo deja SIN zona a proposito, para que aparezca en el conteo. Un
-- tramo sin region es un tramo sin umbral, y eso hay que verlo, no taparlo
-- asignandole una region por defecto.
CREATE OR REPLACE FUNCTION refrescar_tramo_zona_smn(p_metros_fallback double precision DEFAULT 5000)
RETURNS TABLE (tramos_mapeados bigint, tramos_por_cercania bigint, tramos_sin_zona bigint)
LANGUAGE plpgsql AS $$
BEGIN
    DELETE FROM tramo_zona_smn;

    -- 1) Cruce real. `principal` = la zona con la que comparte mas longitud.
    --    ST_Intersection sobre geometry (no geography): aca solo se necesita
    --    ORDENAR los solapes, no medirlos en metros, y sobre geography
    --    ST_Intersection es mucho mas caro.
    INSERT INTO tramo_zona_smn (tramo_id, zona_id, principal, metros)
    SELECT x.tramo_id, x.zona_id,
           x.solape = max(x.solape) OVER (PARTITION BY x.tramo_id),
           0
      FROM (
          SELECT r.id AS tramo_id, z.id_smn AS zona_id,
                 ST_Length(ST_Intersection(r.geom::geometry, z.geom::geometry)) AS solape
            FROM red_vial r
            JOIN zonas_smn z ON ST_Intersects(r.geom::geometry, z.geom::geometry)
           WHERE r.geom IS NOT NULL
      ) x;

    -- Un tramo puede empatar en solape con dos zonas (cae justo sobre el
    -- borde): el indice unico parcial lo rechazaria. Se deja una sola.
    DELETE FROM tramo_zona_smn t
     USING (
        SELECT tramo_id, min(zona_id) AS zona_id
          FROM tramo_zona_smn WHERE principal GROUP BY tramo_id HAVING count(*) > 1
     ) d
     WHERE t.tramo_id = d.tramo_id AND t.principal AND t.zona_id <> d.zona_id;

    -- 2) Fallback por cercania, solo para los que no intersectaron nada.
    --    `DISTINCT ON (r.id)` es obligatorio, no cosmetico: el LIMIT 4 del
    --    LATERAL devuelve hasta 4 zonas y varias pueden caer dentro del radio,
    --    y las 4 entrarian como `principal` (el indice unico parcial las
    --    rechaza). Se queda la mas cercana.
    --
    --    Se piden 4 candidatas y recien despues se ordena por `ST_Distance`,
    --    por lo mismo que hace `refrescar_grilla_clima` en la migracion 040:
    --    el operador `<->` de geography ordena sobre la ESFERA y `ST_Distance`
    --    mide sobre el ELIPSOIDE, y con dos zonas casi equidistantes no eligen
    --    la misma.
    INSERT INTO tramo_zona_smn (tramo_id, zona_id, principal, metros)
    SELECT DISTINCT ON (r.id) r.id, c.id_smn, true, c.metros
      FROM red_vial r
      CROSS JOIN LATERAL (
          SELECT z.id_smn, ST_Distance(r.geom, z.geom) AS metros
            FROM zonas_smn z
           ORDER BY z.geom <-> r.geom
           LIMIT 4
      ) c
     WHERE r.geom IS NOT NULL
       AND NOT EXISTS (SELECT 1 FROM tramo_zona_smn t WHERE t.tramo_id = r.id)
       AND c.metros <= p_metros_fallback
     ORDER BY r.id, c.metros;

    RETURN QUERY
    SELECT (SELECT count(DISTINCT tramo_id) FROM tramo_zona_smn),
           (SELECT count(*) FROM tramo_zona_smn WHERE metros > 0),
           (SELECT count(*) FROM red_vial r
             WHERE r.geom IS NOT NULL
               AND NOT EXISTS (SELECT 1 FROM tramo_zona_smn t WHERE t.tramo_id = r.id));
END;
$$;

COMMENT ON FUNCTION refrescar_tramo_zona_smn(double precision) IS
    'Recalcula tramo_zona_smn (borra y rehace: es derivado). Los tramos a mas '
    'de p_metros_fallback de toda zona quedan SIN zona a proposito, y se '
    'devuelven contados.';


-- Vista de diagnostico: el motor no la usa, sirve para responder "cuantos
-- tramos quedaron sin umbral y donde", que es la pregunta que justifica toda
-- esta migracion.
CREATE OR REPLACE VIEW v_cobertura_zonas_smn AS
SELECT COALESCE(z.region, '(sin region)') AS region,
       count(*)                            AS tramos,
       count(*) FILTER (WHERE t.metros > 0) AS por_cercania
  FROM red_vial r
  LEFT JOIN tramo_zona_smn t ON t.tramo_id = r.id AND t.principal
  LEFT JOIN zonas_smn z      ON z.id_smn   = t.zona_id
 WHERE r.geom IS NOT NULL
 GROUP BY 1;

COMMENT ON VIEW v_cobertura_zonas_smn IS
    'Tramos de red_vial por region de umbrales del SMN. La fila "(sin region)" '
    'son los tramos SIN umbral regionalizado: hay que mirarla, no taparla.';
