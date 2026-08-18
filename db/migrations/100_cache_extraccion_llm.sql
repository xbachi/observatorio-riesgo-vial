-- 100_cache_extraccion_llm.sql
--
-- Caché PERSISTENTE de extracción LLM + tope mensual de gasto en dólares.
--
-- Por qué existe (medido 2026-08-18): el proyecto gastó US$55-115/mes y agotó
-- el saldo de la cuenta de Anthropic. `vialidad_nacional` es 82-92 % de ese
-- gasto, y el log de CADA corrida productiva dice lo mismo: "33 llamadas
-- sobre 36 candidatos, US$0.50 de US$0.50" — las MISMAS 33 llamadas, con el
-- MISMO texto, corrida tras corrida. Ya había un `cache[pendiente.texto]` en
-- `_aplicar_llm` (sources/vialidad_nacional/fuente.py), pero es en memoria:
-- muere al terminar la corrida y no ahorra nada entre corridas.
--
-- `cache_extraccion_llm` es ese caché llevado a disco. Clave
-- (fuente, modelo, prompt_hash, texto_hash): si el prompt cambia (se ajusta
-- `extraer_evento.md`) o el modelo cambia, la clave cambia y no hay hit
-- falso con una extracción vieja de otro criterio. `resultado` guarda el
-- `ResultadoExtraccion` serializado tal como lo devolvió el LLM, NO el
-- `Observacion` final que arma la fuente (ese post-procesamiento puede
-- cambiar sin que cambie lo que el modelo respondió). `resultado = NULL` es
-- un HIT válido, no un miss: significa que el LLM ya contestó "nada que
-- extraer de este texto" (`{"observaciones": []}`), y esa respuesta hay que
-- cachearla igual que cualquier otra — si no, un texto sin hecho vial se le
-- vuelve a mandar al LLM en cada corrida para que vuelva a decir que no hay
-- nada.
--
-- Qué NO es: no es un caché de HTTP (eso lo resuelve `contenido_hash` de
-- `raw_documents`, a nivel de documento entero) ni reemplaza la dedup del
-- runner — éste opera un nivel más abajo, sobre UN texto suelto dentro de un
-- documento (una fila de la Sheet de Vialidad Nacional, una nota de un
-- feed). Dos documentos distintos pueden compartir texto y compartir hit.
--
-- `ultimo_uso_en` + su índice: para poder purgar filas frías más adelante
-- (no hay purga automática todavía, es deuda declarada, no una promesa).
--
-- De paso, esta misma migración agrega el TOPE MENSUAL de gasto de LLM en
-- dólares (pieza 3 del mismo trabajo): hoy sólo existe un tope POR CORRIDA
-- (`VN_PRESUPUESTO_LLM_USD`, US$0.50) y nada frena un mes entero — fue
-- justamente lo que vació el saldo sin aviso. `api_call_counters`
-- (`core/cuotas.py`) ya es el mecanismo genérico para cuotas mensuales por
-- fuente, pero su columna `llamadas` es un `integer` de LLAMADAS: no se le
-- mete un gasto en dólares ahí adentro, sería la misma clase de confusión de
-- unidades que este proyecto evita en todos lados (confianza vs
-- probabilidad_ocurrencia, lead time vs distancia a la ingesta, etc.). Por
-- eso dos columnas nuevas y separadas, y con nombre que no deja dudas:
-- `gasto_usd` (lo que se gastó en el período) y `tope_usd` (el tope de ESE
-- período, igual que `tope` ya guarda el tope de llamadas de ese período).

CREATE TABLE IF NOT EXISTS cache_extraccion_llm (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    fuente        text NOT NULL,
    modelo        text NOT NULL,
    prompt_hash   text NOT NULL,   -- sha256 del prompt: si cambia el prompt, cambia la clave
    texto_hash    text NOT NULL,   -- sha256 del texto de entrada
    resultado     jsonb,           -- NULL = el LLM contestó "nada que extraer" (es un resultado válido y hay que cachearlo)
    creado_en     timestamptz NOT NULL DEFAULT now(),
    ultimo_uso_en timestamptz NOT NULL DEFAULT now(),
    veces_usado   integer NOT NULL DEFAULT 1,
    UNIQUE (fuente, modelo, prompt_hash, texto_hash)
);

CREATE INDEX IF NOT EXISTS ix_cache_extraccion_llm_ultimo_uso
    ON cache_extraccion_llm (ultimo_uso_en);

ALTER TABLE api_call_counters ADD COLUMN IF NOT EXISTS gasto_usd numeric(12,6) NOT NULL DEFAULT 0;
ALTER TABLE api_call_counters ADD COLUMN IF NOT EXISTS tope_usd  numeric(10,2);
