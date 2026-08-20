-- 119_estaciones_sin_ingesta.sql
--
-- El hueco DECLARADO del catálogo de la Cuenca del Plata (migración 117 +
-- `estaciones_cuenca_plata`), como vista, para que se pueda publicar en
-- `/cobertura` y en `cli.py cobertura` sin repetir la consulta en dos lugares.
--
-- POR QUÉ ES UNA VISTA Y NO UN NÚMERO EN UN INFORME: son 79 estaciones de las
-- que sabemos DÓNDE están y DÓNDE publican, y de las que no leemos nada. Eso no
-- es lo mismo que no saber que existen, y la diferencia sólo existe si está
-- publicada. Un hueco que no se muestra se lee como cobertura completa.
--
-- Qué cuenta como "con ingesta": que la tabla de medición del operador tenga al
-- menos una fila de esa estación. No alcanza con que exista una fila en
-- `sources`: una fuente dada de alta que todavía no escribió nada no cubre
-- nada. Por eso se pregunta por el DATO y no por la configuración.
--
-- ⚠️ `activa = false` en esta vista NO es un hueco: es una abstención declarada,
-- con el motivo en `notas` (hoy sólo Ladário, que es la misma regla que
-- `ana:66825000`). Quien publique este número tiene que separar las dos cosas,
-- igual que `sin_continuidad_vial` se publica aparte del hueco de red en
-- `/cobertura`: contar una decisión como una falta empeora el semáforo por
-- haber decidido bien.
--
-- `ana` e `ina` no aparecen como hueco porque escriben en `niveles_rio`;
-- `dmh_py` tampoco, desde su primera corrida. Lo que queda listado es lo que
-- todavía no tiene endpoint verificado: COPEL, COREBE, UNL-FICH, SENAMHI
-- Bolivia, Pilcomayo.net, GdR Santa Fe y las tres redes provinciales.

BEGIN;

CREATE OR REPLACE VIEW estaciones_sin_ingesta AS
SELECT e.operador,
       e.codigo,
       e.nombre,
       e.rio,
       e.pais,
       e.red,
       e.url_publicacion,
       e.activa,
       e.notas,
       e.geom
  FROM estaciones_hidro e
 WHERE e.url_publicacion IS NOT NULL
   AND NOT EXISTS (
        SELECT 1 FROM niveles_rio n WHERE n.codigo_estacion = e.codigo
   );

COMMENT ON VIEW estaciones_sin_ingesta IS
    'Estaciones de las que sabemos dónde están y dónde publican, y de las que '
    'NO leemos nada. Es un hueco DECLARADO, que es distinto de un hueco '
    'invisible: la lista es lo que lo vuelve medible y lo que dice a quién hay '
    'que ir a verificarle el endpoint. Se puebla desde el catálogo congelado '
    '`estaciones_cuenca_plata` (migración 117). Una estación sale de acá sola, '
    'el día que su fuente escriba la primera fila en `niveles_rio`.';

COMMIT;
