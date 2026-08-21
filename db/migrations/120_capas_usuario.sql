-- 120_capas_usuario.sql
--
-- Archivos geoespaciales que sube una persona desde el explorador 3D.
--
-- Hasta hoy el KML/KMZ se parseaba en el navegador y se descartaba al recargar
-- la página. Esa decisión estaba tomada por licencia —el Observatorio recibe
-- archivos de terceros cuya redistribución no siempre está permitida
-- (`sources.reuso_comercial`)— y se revirtió a pedido explícito: lo que se sube
-- tiene que quedar. El razonamiento de licencia no desaparece, cambia de lugar:
-- esto es un dashboard INTERNO, subir un archivo acá no lo publica, y quien lo
-- sube es quien decide. Por eso hay borrado real (abajo).
--
-- QUÉ ESTATUTO TIENE ESTO, que es lo que ordena el resto:
--
-- **No es una fuente y no es evidencia.** No produce `observations` ni
-- `events`, no alimenta el motor, no entra a ninguna métrica. Es una capa que
-- alguien quiso mirar sobre el mapa. Por eso NO va en `raw_documents` —que es
-- crudo de una fuente y no se borra nunca— ni en `sources`.
--
-- **Se borra de verdad, y es la única tabla del proyecto donde eso está bien.**
-- El resto del esquema no borra: un evento sin observaciones es la única
-- excepción y es residuo técnico. Acá el borrado es la funcionalidad: alguien
-- subió un archivo que no va y lo quiere sacar. Un `visto_hasta` dejaría el
-- archivo ocupando espacio para siempre sin que nadie pueda verlo, que es lo
-- peor de los dos mundos.
--
-- SE GUARDAN LAS DOS COSAS, el original y lo parseado, y no es redundancia:
--
-- * `contenido` son los bytes tal como llegaron. Es lo único que permite
--   volver a parsear si el parser mejora, y lo único que permite bajar de
--   vuelta el archivo que alguien subió hace seis meses.
-- * `geojson` es el resultado de parsearlo. Sin esto cada carga de la pantalla
--   tendría que re-parsear un KMZ de 4.893 puntos, que es trabajo repetido
--   sobre un archivo que por definición no cambia.
--
-- `contenido_hash` es sha256 de los bytes y es ÚNICO: subir dos veces el mismo
-- archivo no crea dos capas. Mismo criterio que `raw_documents`. El nombre del
-- archivo NO participa de la identidad: `comisarias.kmz` y `comisarias (1).kmz`
-- con los mismos bytes son el mismo archivo.

CREATE TABLE IF NOT EXISTS capas_usuario (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    nombre          text        NOT NULL,
    -- `kml` o `kmz`: se detecta por los bytes, no por la extensión del nombre
    -- (el KMZ de hospitales del CIPET se llama `cipet_hospitales.shp.kmz`).
    formato         text        NOT NULL,
    contenido       bytea       NOT NULL,
    contenido_hash  text        NOT NULL,
    bytes           integer     NOT NULL,

    geojson         jsonb       NOT NULL,
    -- Rasgos con geometría utilizable, y los que el archivo traía pero no se
    -- pudieron dibujar. Los dos se publican en la pantalla: un archivo de 900
    -- puntos que dibuja 400 no es "un archivo de 400 puntos".
    cantidad        integer     NOT NULL,
    descartados     integer     NOT NULL DEFAULT 0,
    -- `[oeste, sur, este, norte]`. NULL si no quedó ninguna coordenada.
    bbox            double precision[],
    -- `name`/`id` del `<Schema>` del KML, cuando lo declara. En los archivos del
    -- CIPET es lo que nombra la categoría.
    esquema         text,

    -- Color con el que se dibuja, para que una capa no cambie de color entre
    -- sesiones ni al borrarse otra. Índice en la paleta, no un hex: la paleta
    -- vive en el front (`tokens-3d.ts`) y puede cambiar sin migrar datos.
    indice_color    integer     NOT NULL DEFAULT 0,
    visible         boolean     NOT NULL DEFAULT true,

    subido_en       timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT capas_usuario_hash_unico UNIQUE (contenido_hash),
    CONSTRAINT capas_usuario_formato_valido CHECK (formato IN ('kml', 'kmz')),
    -- Una capa sin ningún rasgo dibujable no se guarda: dejaría una fila
    -- encendida en el panel que no dibuja nada.
    CONSTRAINT capas_usuario_con_rasgos CHECK (cantidad > 0),
    CONSTRAINT capas_usuario_bbox_valido CHECK (bbox IS NULL OR array_length(bbox, 1) = 4)
);

-- El panel lista por fecha de subida, más nueva primero.
CREATE INDEX IF NOT EXISTS ix_capas_usuario_subido_en
    ON capas_usuario (subido_en DESC);

COMMENT ON TABLE capas_usuario IS
    'Archivos KML/KMZ subidos a mano desde el explorador 3D. No es una fuente, '
    'no produce eventos y no entra al motor: es contexto que alguien quiso '
    'mirar. Única tabla del proyecto donde el borrado es la funcionalidad.';

COMMENT ON COLUMN capas_usuario.contenido IS
    'Bytes originales. Permite re-parsear si el parser mejora y volver a bajar '
    'el archivo. No se modifica nunca.';

COMMENT ON COLUMN capas_usuario.contenido_hash IS
    'sha256 de `contenido`. Único: subir dos veces el mismo archivo no crea dos '
    'capas, aunque el nombre difiera.';

COMMENT ON COLUMN capas_usuario.descartados IS
    'Placemark que el archivo traía y no se pudieron dibujar. Se publica al '
    'lado de `cantidad` a propósito.';
