-- 079_fallos_parseo.sql
--
-- COLA DE FALLOS DE PARSEO (DLQ) Y FINGERPRINT DE FORMA DEL PAYLOAD.
--
-- Port de `app/services/ingestion.py` (`_persist_parse_failure`,
-- `payload_schema_fingerprint`) de la app de referencia, en solo lectura
-- (`/Users/sebpelella/Desktop/LOGISTICA-APP`), ver CLAUDE.md. La lógica de
-- registro/reintento vive en `ingest/core/dlq.py`; esta migración es sólo
-- el esquema.
--
-- QUÉ PROBLEMA RESUELVE
-- ---------------------------------------------------------------------------
-- Hasta esta migración, si `FuenteBase.extraer()` reventaba (`AttributeError`,
-- `KeyError`, `IndexError`... porque cambió el HTML/JSON de la fuente), el
-- runner (`core/runner.ejecutar_fuente`) lo atrapaba en el try/except POR
-- DOCUMENTO, ponía `estado = 'parcial'` en la corrida y seguía con el
-- siguiente. Pero como el INSERT en `raw_documents` pasaba DESPUÉS de
-- `extraer()`, ese documento no dejaba NINGÚN rastro: ni el texto/bytes
-- originales (ya bajados y descartados en memoria), ni una fila que dijera
-- "esto falló". La única pista era una línea de log. Desde esta migración
-- `core/runner.py` inserta el crudo ANTES de intentar normalizarlo — la
-- razón de ser de esta cola es un crudo inmutable que sobrevive a un fallo
-- de parseo — y si el parseo revienta, la fila cae acá en vez de perderse.
--
-- QUÉ CUENTA COMO "EL PARSEO", Y POR QUÉ NO ES SÓLO `extraer()`
-- ---------------------------------------------------------------------------
-- La cola cubre `extraer()` **y** `persistir_extra()`, y sin la segunda mitad
-- la promesa de arriba sería falsa justo para la mitad de las fuentes:
-- `clima`, `conae`, `ina`, `ana`, `tiepre`, `fwi`, `inundacion` y `snmf`
-- tienen `extraer()` que devuelve `[]` por contrato —no producen
-- observaciones, producen series— y todo su parseo vive en ese hook. Si
-- Open-Meteo, ANA o GloFAS cambian de forma, la excepción sale de ahí; sin
-- cobertura, el rollback por documento se llevaba el INSERT del crudo, que es
-- exactamente la pérdida que esta cola existe para evitar. Y `tiepre` **no
-- tiene backfill posible** (CLAUDE.md): lo que se pierde ahí no se recupera.
--
-- La diferencia técnica entre los dos casos importa: `extraer(doc)` no recibe
-- cursor, así que su excepción deja la transacción usable. `persistir_extra`
-- escribe, así que una excepción después de su primer `execute` deja la
-- transacción ABORTADA y el INSERT de esta tabla fallaría también. Por eso el
-- runner lo envuelve en un SAVEPOINT: volver a él devuelve la transacción a un
-- estado usable con el crudo todavía adentro. No es una precaución, es un
-- requisito.
--
-- DISTINTA DE `extraction_failures` (migración 009)
-- ---------------------------------------------------------------------------
-- `extraction_failures` es del LLM: JSON inválido que el modelo devuelve
-- para UN item dentro de un documento, atrapado DENTRO de `extraer()` (ver
-- p. ej. `sources/medios/fuente.py:_anotar_fallo`) sin interrumpir el resto
-- del documento. `parse_failures` es el parseo DETERMINÍSTICO del scraper
-- completo: la excepción se lleva el documento entero. Las dos tablas conviven
-- a propósito: miden fallos de naturaleza distinta (un ítem vs. el documento
-- completo) en puntos distintos del pipeline, y fusionarlas perdería esa
-- distinción sin ganar nada.
--
-- Un argumento que quedó derogado por esta misma migración: los comentarios de
-- `_anotar_fallo` justificaban su `raw_document_id = NULL` diciendo que el crudo
-- "todavía no existía en ese punto". Ahora existe. El motivo real de que siga en
-- NULL es más chico —`extraer(doc)` no recibe el id del crudo— así que llenarla
-- es un pendiente, no una imposibilidad. La distinción entre las tablas se
-- sostiene por el párrafo de arriba, no por ése.
--
-- LO QUE ESTA COLA NO RESUELVE (medido, no supuesto)
-- ---------------------------------------------------------------------------
--   * **No tiene salida ni pantalla.** `dlq.listar_pendientes` existe y no
--     tiene llamador: el único aviso al operador sigue siendo un `log.warning`
--     y el `estado = 'parcial'` de la corrida, o sea la misma cosa que esta
--     migración cita arriba como insuficiente. Un `cli.py fallos listar` está
--     escrito y sin integrar.
--   * **Para las fuentes con LLM casi nunca se va a activar**, porque las tres
--     (`medios`, `dvba`, `vialidad_nacional`) atrapan todo adentro de
--     `extraer()`. Su modo de falla real —el LLM se cae, el crudo queda con 0
--     observaciones y sin fila en ninguna cola— sigue tan invisible como antes.
--   * **No hay backoff ni tope de `intentos`.** Una fuente con el parser roto y
--     un timestamp adentro del payload (hash distinto en cada fetch) escribe un
--     crudo + una fila por ciclo, indefinidamente. Con `ina` (~370 kB, migración
--     066) cada 15 min son ~96 filas y ~35 MB por día. No hay dedup por
--     `(source_id, fingerprint_forma)` que lo frene, y la clave única es por
--     documento, así que `fingerprint_forma` **no agrupa nada en la práctica**
--     hasta que alguien escriba el `GROUP BY`.
--   * **Para `smn_cap` el reintento automático es inalcanzable.** Esa fuente no
--     vuelve a pedir una URL que ya esté en `raw_documents` en los últimos 3
--     días, y el gancho sólo se dispara si el documento se vuelve a descargar.
--     Antes de esta migración un CAP que reventaba no dejaba crudo y se
--     reintentaba solo en 15 min; ahora hay que rescatarlo con `reprocess`. Los
--     avisos CAP duran 6–12 h, así que a los 3 días ya venció. Probabilidad
--     baja (su `extraer()` es fail-closed casi entero), pérdida permanente.
--   * **Un reintento cuenta como `nuevos`** en `ingestion_runs.items_nuevos`, que
--     deja de equivaler a "crudos nuevos". Se ve en `/fuentes`. Es una serie
--     histórica que cambia de significado sin aviso.
--
-- LA CLAVE ÚNICA ES DE TRES CAMPOS A PROPÓSITO
-- ---------------------------------------------------------------------------
-- `(raw_document_id, version_parser, fingerprint_forma)`. Un fix del parser
-- (alguien sube `FuenteBase.version_parser`) o un cambio de forma del
-- payload generan una fila NUEVA en vez de pisar la vieja: queda auditable
-- qué versión del parser falló contra qué forma de payload, y una fila
-- resuelta con la versión N no se confunde con una fila pendiente de la
-- versión N+1 sobre el mismo crudo.

DO $$ BEGIN
    CREATE TYPE estado_fallo_parseo AS ENUM ('pendiente', 'resuelto');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

CREATE TABLE IF NOT EXISTS parse_failures (
    id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_id         bigint NOT NULL REFERENCES sources(id),
    raw_document_id   bigint NOT NULL REFERENCES raw_documents(id),
    -- Corrida en la que se detectó ESTE intento. Nullable porque un reintento
    -- puede pasar en cualquier corrida futura, no sólo en la que originó el
    -- fallo, y esa corrida es la que importa para leer costo/latencia, no la
    -- primera.
    ingestion_run_id  bigint REFERENCES ingestion_runs(id),
    -- `FuenteBase.version_parser` en el momento del fallo. Sube a mano cuando
    -- se arregla el parser: por eso es parte de la clave única en vez de
    -- pisar la fila vieja (ver la nota de arriba).
    version_parser    text NOT NULL,
    -- SHA-256 de la FORMA del payload (`core/dlq.fingerprint_forma_payload`),
    -- nunca del contenido: agrupa fallos por forma sin guardar nada sensible.
    fingerprint_forma text NOT NULL,
    tipo_error        text NOT NULL,
    -- Mensaje de la excepción, redactado (`core/dlq.redactar_detalle_error`)
    -- y topeado a 1000 caracteres: esta tabla se lee desde un dashboard.
    detalle_error     text NOT NULL,
    estado            estado_fallo_parseo NOT NULL DEFAULT 'pendiente',
    intentos          integer NOT NULL DEFAULT 1 CHECK (intentos > 0),
    primera_vez_visto timestamptz NOT NULL DEFAULT now(),
    ultima_vez_visto  timestamptz NOT NULL DEFAULT now(),
    resuelto_en       timestamptz,
    CONSTRAINT parse_failures_unica
        UNIQUE (raw_document_id, version_parser, fingerprint_forma)
);

CREATE INDEX IF NOT EXISTS ix_parse_failures_estado_visto
    ON parse_failures (estado, ultima_vez_visto DESC);
CREATE INDEX IF NOT EXISTS ix_parse_failures_source
    ON parse_failures (source_id);

COMMENT ON TABLE parse_failures IS
    'DLQ de fallos de parseo determinístico (`FuenteBase.extraer()` entero '
    'tira una excepción). Distinta de `extraction_failures` (JSON inválido '
    'del LLM, por ítem): ver el comentario de esta migración.';
COMMENT ON COLUMN parse_failures.version_parser IS
    'FuenteBase.version_parser en el momento del fallo. Sube a mano cuando '
    'se arregla el parser: por eso es parte de la clave única en vez de '
    'pisar la fila vieja.';
COMMENT ON COLUMN parse_failures.fingerprint_forma IS
    'SHA-256 de la FORMA del payload (claves, no contenido). No sensible: '
    'agrupa fallos con la misma forma aunque el contenido cambie.';
COMMENT ON COLUMN parse_failures.detalle_error IS
    'str(excepción) redactado y topeado a 1000 caracteres (core/dlq.py). '
    'Nunca credenciales: esta tabla se lee desde un dashboard.';
COMMENT ON COLUMN parse_failures.estado IS
    'pendiente = sigue fallando o nadie reintentó. resuelto = el runner '
    'volvió a llamar extraer() sobre este raw_document y funcionó '
    '(core/runner.py, gancho de reintento en `_procesar_documento`).';
