-- 125_ensemble_clima.sql
--
-- PRONOSTICO POR CONJUNTO (ensemble): 50 corridas del mismo modelo con
-- condiciones iniciales apenas distintas. No dice "van a caer 30 mm": dice
-- "de 50 futuros posibles, 12 pasan los 20 mm".
--
-- POR QUE ESTO IMPORTA MAS QUE UNA FUENTE MAS
-- Todo el motor produce una PROBABILIDAD, y hasta hoy esa probabilidad sale de
-- pesos elegidos por criterio operativo sobre un pronostico DETERMINISTA. El
-- propio JSON de `amenazas` lo dice en cada fila:
-- `"peso": "juicio_propio_sin_calibrar"`.
--
-- Un ensemble cambia eso en un punto y solo en uno, pero es el punto que
-- importa: la probabilidad de que se SUPERE UN UMBRAL METEOROLOGICO deja de
-- ser un numero inventado y pasa a ser una frecuencia contada sobre miembros.
-- Y el umbral con el que se cuenta es OFICIAL (los del SMN, `umbrales_smn.yaml`),
-- asi que ninguna de las dos mitades la ponemos nosotros.
--
-- LO QUE SIGUE SIN SER: probabilidad de que la ruta se corte. Que llueva mas de
-- 20 mm y que la RN9 quede intransitable son dos hechos distintos, y el segundo
-- necesita `impactos`, no meteorologia. Esta tabla acerca la primera mitad y no
-- toca la segunda. Confundirlas seria exactamente el error que el proyecto
-- viene evitando en cada capa.
--
-- POR QUE NO CORRE SOBRE LAS 2.163 CELDAS
-- Medido 2026-08-21: la respuesta de ECMWF IFS025 con 50 miembros, 168 h y una
-- variable pesa 49 kB POR PUNTO. Sobre la grilla entera son 106 MB de crudo por
-- corrida, y `raw_documents` no se borra nunca: 77 GB al año. Es el mismo
-- motivo por el que `ina_wfs` no pide la serie embebida en cada corrida.
--
-- La solucion no es recortar por recortar: un ensemble solo INFORMA donde el
-- resultado es incierto. Donde el determinista dice 0 mm, los 50 miembros dicen
-- 0 mm y no hay nada que contar. Por eso la fuente corre sobre las celdas que
-- el pronostico determinista de `clima` marca con lluvia en la ventana, y el
-- corte se guarda en cada fila (`umbral_disparo_mm`) para que se sepa QUE se
-- miro y, sobre todo, que NO se miro. Medido el 2026-08-21: 82 celdas de 2.163
-- con >= 1 mm en 72 h, o sea 4 MB por corrida en vez de 106. En un dia de
-- temporal seran mas, que es justo cuando se lo quiere.
--
-- POR QUE ACUMULADOS Y NO HORAS
-- Guardar 50 miembros x 168 h x N celdas es la misma explosion por otro lado. Y
-- el motor no lee horas: lee ACUMULADOS en las ventanas del SMN (12 h y 24 h)
-- dentro de las ventanas de amenaza (6/12/24/72/168 h). Asi que se acumula por
-- miembro ANTES de guardar, que es la cantidad que se va a consultar.
--
-- `miembros` se guarda entero, no solo los percentiles: los umbrales del SMN
-- son regionales y pueden cambiar, y con los percentiles no se puede recalcular
-- la frecuencia de excedencia contra un umbral nuevo. Con los 50 numeros, si.

BEGIN;

CREATE TABLE IF NOT EXISTS ensemble_clima (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    modelo        text NOT NULL,
    lat           double precision NOT NULL,
    lon           double precision NOT NULL,
    lat_r         numeric(7,4) GENERATED ALWAYS AS (round(lat::numeric, 4)) STORED,
    lon_r         numeric(7,4) GENERATED ALWAYS AS (round(lon::numeric, 4)) STORED,
    variable      text NOT NULL,
    ventana_horas integer NOT NULL,
    -- Cuando se emitio la corrida del modelo, y que pedazo de futuro cubre esta
    -- fila. `desde` es el arranque de la acumulacion y `hasta` su cierre.
    emitido_en    timestamptz NOT NULL,
    desde         timestamptz NOT NULL,
    hasta         timestamptz NOT NULL,
    n_miembros    integer NOT NULL,
    miembros      numeric(8,2)[] NOT NULL,
    minimo        numeric(8,2) NOT NULL,
    p10           numeric(8,2) NOT NULL,
    p50           numeric(8,2) NOT NULL,
    p90           numeric(8,2) NOT NULL,
    maximo        numeric(8,2) NOT NULL,
    media         numeric(8,2) NOT NULL,
    -- El corte del determinista que hizo que esta celda entrara a la corrida.
    -- Va en la fila para que la AUSENCIA sea legible: una celda sin fila no es
    -- "el ensemble dijo que no llueve", es "no se lo preguntamos".
    umbral_disparo_mm numeric(6,2),
    capturado_en  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (modelo, lat_r, lon_r, variable, ventana_horas, emitido_en),
    CONSTRAINT ensemble_clima_ventana_positiva CHECK (ventana_horas > 0),
    CONSTRAINT ensemble_clima_miembros_no_vacio CHECK (cardinality(miembros) > 0),
    CONSTRAINT ensemble_clima_n_coincide CHECK (cardinality(miembros) = n_miembros),
    CONSTRAINT ensemble_clima_orden CHECK (hasta > desde)
);

CREATE INDEX IF NOT EXISTS ix_ensemble_clima_punto
    ON ensemble_clima (lat_r, lon_r, variable, ventana_horas, emitido_en DESC);
CREATE INDEX IF NOT EXISTS ix_ensemble_clima_emitido
    ON ensemble_clima (emitido_en DESC);

COMMENT ON TABLE ensemble_clima IS
    'Distribucion del acumulado pronosticado por los miembros de un ensemble, '
    'por celda de grilla y por ventana. MEDICION/pronostico: no produce '
    'observations ni events. Ver el encabezado de la migracion 125 y '
    'ingest/sources/clima_ensemble/FUENTE.md.';
COMMENT ON COLUMN ensemble_clima.miembros IS
    'El acumulado de CADA miembro en la ventana, entero y sin resumir. Se '
    'guarda completo a proposito: los umbrales del SMN son regionales y pueden '
    'cambiar, y con solo los percentiles no se puede recalcular la frecuencia '
    'de excedencia contra un umbral nuevo. Con los 50 numeros, si.';
COMMENT ON COLUMN ensemble_clima.umbral_disparo_mm IS
    'Acumulado del pronostico DETERMINISTA que hizo entrar esta celda a la '
    'corrida. NULL = la celda entro por otra razon (p. ej. una corrida forzada '
    'con --todas). Existe para que la ausencia sea legible: una celda sin fila '
    'no significa que el ensemble haya dicho que no llueve, significa que no se '
    'le pregunto.';
COMMENT ON COLUMN ensemble_clima.emitido_en IS
    'Inicio de la ventana que devolvio la API, que es lo mas cercano a la hora '
    'de emision de la corrida del modelo que el endpoint publica. NO es la hora '
    'de nuestra corrida: dos corridas nuestras contra la misma corrida del '
    'modelo escriben la MISMA fila, que es lo que hace el upsert idempotente.';

-- ------------------------------------------------------------------- la fuente

INSERT INTO sources (clave, nombre, tipo, categoria_confianza, url_base,
                     corredores, frecuencia_minutos, activa, notas,
                     licencia, requiere_atribucion, reuso_comercial, redistribucion)
VALUES
    ('clima_ensemble',
     'Open-Meteo - Ensemble ECMWF IFS025 (probabilidad de superar umbral)',
     'api', 'oficial',
     'https://ensemble-api.open-meteo.com/v1/ensemble',
     '{}', 480, true,
     'MEDICION/pronostico: extraer() siempre [], escribe en ensemble_clima via '
     'persistir_extra. NO enciende todavia ninguna senal del motor: encenderla '
     'cambia lo que el tablero dice y eso se hace con evidencia escrita, como '
     'se hizo con rio_pronostico (docs/validacion_rio_pronostico.md). Corre '
     'SOLO sobre las celdas que el determinista de `clima` marca con lluvia en '
     'la ventana (82 de 2.163 el 2026-08-21): sobre la grilla entera serian 106 '
     'MB de crudo por corrida y 77 GB/año en raw_documents, y donde el '
     'determinista dice 0 mm los 50 miembros dicen 0 mm. Comparte la cuota '
     '`open_meteo` con `clima`, `inundacion` y `reanalisis`. Ver '
     'ingest/sources/clima_ensemble/FUENTE.md.',
     -- Mismo canal y mismo plan que `clima`: CC BY 4.0 el dato, pero el plan
     -- GRATUITO de Open-Meteo es de uso no comercial por contrato. Ver
     -- docs/licencias_fuentes.md; `desconocido` no aplica aca, el termino se
     -- conoce y es restrictivo.
     'CC BY 4.0', true, 'prohibido', 'permitido')
ON CONFLICT (clave) DO NOTHING;

COMMIT;
