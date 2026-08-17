-- 071_licencia_fuentes.sql
--
-- LICENCIA Y ATRIBUCIÓN POR FUENTE: el dato que se necesita justo cuando ya es
-- tarde.
--
-- ===========================================================================
-- POR QUÉ
-- ===========================================================================
-- Hoy la licencia de cada fuente vive en prosa, dispersa: una sección
-- `## Licencia` en cinco `sources/*/FUENTE.md`, un `## Legal` en otros dos, un
-- comentario suelto en `db/migrations/027_pronostico_caudal.sql:20` y un par de
-- líneas en `docs/`. Es información que nadie mira mientras el observatorio es
-- interno y que hace falta entera y de golpe el día que algo se publica, se
-- comparte o se comercializa. Dos columnas en `sources` la vuelven consultable.
--
-- NO HAY LÓGICA NUEVA. Nada valida, nada bloquea, nada se calcula con esto. Es
-- un dato que se lee.
--
-- ===========================================================================
-- QUÉ SIGNIFICA `licencia = NULL` (importante, es la mitad del valor de esto)
-- ===========================================================================
-- NULL significa **«no lo sabemos / no está documentado»**, y NO significa
-- «no tiene licencia» ni «es libre». Las 26 fuentes que quedan en NULL quedan
-- así a propósito: no se dedujo la licencia de ningún organismo porque
-- «seguro es abierta». Un dato ausente y honesto es utilizable; uno inventado
-- contamina exactamente la decisión que esta columna existe para sostener.
--
-- Por eso las dos columnas son independientes: hay fuentes con
-- `licencia IS NULL` y `requiere_atribucion = true` — la documentación dice
-- «corresponde citar» sin nombrar ninguna licencia. Ese par no es una
-- contradicción: es el estado real del conocimiento.
--
-- ===========================================================================
-- DE DÓNDE SALE CADA VALOR (toda cita es a un archivo del repo)
-- ===========================================================================
-- `clima`        CC BY 4.0 — ingest/sources/clima/FUENTE.md:279 («API bajo
--                CC BY 4.0 — requiere atribución a Open-Meteo»). OJO: el
--                :283 aclara que el PLAN GRATUITO es de uso no comercial por
--                contrato, no por licencia; la restricción existe pero no es
--                de la licencia CC BY. Atribución ya puesta en el pie de
--                `web/app/layout.tsx` (:291) — no es decorativa.
-- `reanalisis`   CC BY 4.0 — **valor DERIVADO, único caso**: su propio
--                FUENTE.md no tiene sección de licencia, pero :64 documenta
--                que pega contra `archive-api.open-meteo.com`, o sea la misma
--                API de Open-Meteo cuya licencia declara clima/FUENTE.md:279.
--                Si se prefiere el criterio estricto («sólo lo que dice el
--                FUENTE.md de la propia fuente»), esta fila va a NULL y no se
--                pierde nada más.
-- `inundacion`   CC BY-NC 4.0 — ingest/sources/inundacion/FUENTE.md:64,
--                db/migrations/027_pronostico_caudal.sql:20 y docs/glofas.md:131
--                dicen los tres «CC BY 4.0 no comercial, con atribución»
--                (GloFAS / Copernicus vía Open-Meteo). Se guarda con el
--                identificador estándar que corresponde a esa descripción.
-- `smn_alertas`  CC BY 4.0 — docs/fuentes_candidatas.md:18-19 («el feed
--                declara `Copyright 2025 SMN ... Licencia CC BY 4.0` → uso
--                comercial permitido con atribución. Es la única fuente del
--                lote con licencia explícita») y docs/fuentes_portal_minseg.md:109.
--                Matiz que conviene no perder: la declaración CC BY 4.0 es del
--                feed CAP público del SMN; lo que ingerimos es el mismo
--                contenido de alertas republicado en la capa del portal del
--                Min. de Seguridad, que ADEMÁS tiene condiciones de acceso
--                propias (`access: org`, token — ver sources/siname/FUENTE.md).
-- `conae`        Mixta, y mezclarla sería el error — ver
--                ingest/sources/conae/FUENTE.md:532-551, que distingue tres
--                regímenes sobre capas que las tres ingerimos: agua en
--                superficie (`*_FLD`) CC BY 4.0; productos SAOCOM de acceso
--                libre pero NO abiertos, con leyenda literal obligatoria
--                «Producto SAOCOM® - ©CONAE - año de adquisición. Todos los
--                derechos reservados» y restricción de uso comercial; y API /
--                percentiles / número de curva SIN declaración publicada.
--
-- Sólo `requiere_atribucion` (la doc pide citar pero no nombra licencia):
-- `ana`          ingest/sources/ana/FUENTE.md:192-195 — ANA / SGB-CPRM, «de
--                acceso abierto. Corresponde citar la fuente al publicar».
-- `tiepre`       ingest/sources/tiepre/FUENTE.md:257-260 — «Datos abiertos del
--                SMN. Corresponde citar al SMN como fuente».
-- `dnv_obras`    ingest/sources/dnv_obras/FUENTE.md:133-137 — «sin términos de
--                uso publicados en el propio GeoServer. Atribuir como
--                "Dirección Nacional de Vialidad — SIG Vial"».
-- `pasos_ar`,
-- `pasos_gna`    ingest/sources/pasos/FUENTE.md:157-160 — «Atribuir
--                "Ministerio de Seguridad de la Nación". Datos públicos, sin
--                términos explícitos».
-- `pasos_cl`     idem :157-160 — «Dirección de Vialidad, MOP Chile».
-- `aparcaderos`  ingest/sources/aparcaderos/FUENTE.md:92-95 — «Atribuir
--                "Ministerio de Seguridad de la Nación". Capa interna del
--                portal, acceso con usuario institucional».
--
-- ===========================================================================
-- LAS QUE VALDRÍA LA PENA AVERIGUAR (hoy NULL, y no es lo mismo NULL que NULL)
-- ===========================================================================
-- Por orden de lo que costaría si aparece una restricción:
--   1. `tomtom`      — la única fuente PAGA y comercial del lote. Sus términos
--                      existen y son contractuales; no están en el repo.
--                      `sources/tomtom/MAPEO.md` documenta el presupuesto de
--                      llamadas, nada sobre redistribución del dato.
--   2. `ruta0`       — sitio PRIVADO, scrapeado. `sources/ruta0/FUENTE.md:3-5`:
--                      «sin API, sin contrato, sin términos de uso para datos.
--                      Se integra por decisión explícita del usuario». Queda en
--                      NULL/false porque eso es lo que se sabe: no hay permiso
--                      documentado, que no es lo mismo que haberlo.
--   3. `rutas_ra`, `vialidad_nacional`, `ina*`, `shn`, `snmf`, `focos_viirs`,
--      `smn_acp`     — fuentes oficiales que hoy sostienen buena parte del
--                      motor y de las que no hay ni una línea de licencia
--                      relevada. La de mayor valor es `smn_acp`: es la única
--                      anticipación de 1 a 3 h del sistema.
--   4. `medios`      — RSS de medios privados; el contenido es de terceros con
--                      derechos propios, y hoy no hay nada relevado al respecto.
-- ===========================================================================

ALTER TABLE sources
    ADD COLUMN IF NOT EXISTS licencia             text,
    ADD COLUMN IF NOT EXISTS requiere_atribucion  boolean NOT NULL DEFAULT false;

COMMENT ON COLUMN sources.licencia IS
    'Identificador corto de la licencia de los datos, tal como está documentada '
    'en sources/<fuente>/FUENTE.md o en la migración de la fuente. NULL = no lo '
    'sabemos / no está documentado, que NO es lo mismo que "no tiene licencia" '
    'ni que "es libre". No se deduce nunca: se releva o queda en NULL.';

COMMENT ON COLUMN sources.requiere_atribucion IS
    'true si la documentación de la fuente exige citar/atribuir al publicar. Es '
    'independiente de `licencia`: hay fuentes con licencia NULL y atribución '
    'obligatoria (la doc dice "corresponde citar" sin nombrar licencia). El '
    'texto exacto de la atribución vive en el FUENTE.md de cada fuente.';

-- ---------------------------------------------------------------------------
-- Poblado. Sólo las fuentes con evidencia documentada en el repo; el resto
-- queda con el default (NULL / false) a propósito.
-- ---------------------------------------------------------------------------
UPDATE sources s
   SET licencia            = d.licencia,
       requiere_atribucion = d.requiere_atribucion
  FROM (
    VALUES
      -- clave,          licencia,        requiere_atribucion
      ('clima',          'CC BY 4.0',     true),
      ('reanalisis',     'CC BY 4.0',     true),
      ('inundacion',     'CC BY-NC 4.0',  true),
      ('smn_alertas',    'CC BY 4.0',     true),
      ('conae',          'mixta: CC BY 4.0 (agua superficial) + CONAE restringida '
                         '(SAOCOM, uso comercial limitado) + sin declarar (API, '
                         'percentiles, número de curva)', true),
      -- Atribución exigida, licencia no declarada en ninguna parte.
      ('ana',            NULL::text,            true),
      ('tiepre',         NULL::text,            true),
      ('dnv_obras',      NULL::text,            true),
      ('pasos_ar',       NULL::text,            true),
      ('pasos_gna',      NULL::text,            true),
      ('pasos_cl',       NULL::text,            true),
      ('aparcaderos',    NULL::text,            true)
  ) AS d(clave, licencia, requiere_atribucion)
 WHERE s.clave = d.clave;
