-- 096_provincias_partes.sql
--
-- LAS PROVINCIAS, PARTIDAS EN PEDAZOS CHICOS. SIN PERDER UN VÉRTICE.
--
-- ===========================================================================
-- EL PROBLEMA, MEDIDO
-- ===========================================================================
-- `ign:provincia` trae Tierra del Fuego con el reclamo antártico y las islas
-- del Atlántico Sur a detalle de costa completo: **3.269.176 vértices, 50 MB**
-- en un solo polígono (Buenos Aires le sigue con 370.226). Un índice GiST
-- indexa el *bounding box*, así que cualquier tramo cuyo bbox toque el de esa
-- provincia obliga a evaluar el polígono entero.
--
-- Resultado medido: asignar la provincia a los 20.345 tramos de `red_vial`
-- tardaba **más de 10 minutos** y había que matarlo.
--
-- ===========================================================================
-- LA SOLUCIÓN, Y POR QUÉ NO ES SIMPLIFICAR
-- ===========================================================================
-- Simplificar (`ST_SimplifyPreserveTopology`) sería más rápido y estaría MAL:
-- mueve los bordes, y el borde es exactamente lo que decide de qué provincia es
-- un tramo. Es el mismo criterio que se aplicó a las 168 zonas del SMN.
--
-- `ST_Subdivide` parte cada polígono en pedazos con un tope de vértices cuya
-- unión es **idéntica** al original: no se pierde ni se mueve nada. Con 255
-- vértices por pedazo, las 24 provincias dan 33.941 partes y cada bbox pasa a
-- ser chico, que es lo que hace útil al índice.
--
-- Medido después: el join espacial contra los 20.282 tramos con geometría pasó
-- de más de 10 minutos a **2,4 segundos**. Reconstruir la tabla cuesta 30 s.
--
-- ===========================================================================
-- QUÉ ES Y QUÉ NO
-- ===========================================================================
-- Es un DERIVADO de `provincias`, no una fuente: se reconstruye entera desde
-- ella y no se edita a mano. `provincias` sigue siendo el catálogo con la
-- geometría oficial completa; esta tabla existe sólo para que las consultas
-- espaciales sean usables.

CREATE TABLE IF NOT EXISTS provincias_partes (
    id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    in1     text NOT NULL REFERENCES provincias(in1) ON DELETE CASCADE,
    geom    geometry(Polygon, 4326) NOT NULL
);

COMMENT ON TABLE provincias_partes IS
    'DERIVADO de `provincias`: cada poligono partido con ST_Subdivide(255). La '
    'union de las partes de una provincia es IDENTICA a su geometria original '
    '(no se simplifica: mover un borde cambiaria de que provincia es un tramo). '
    'Existe porque Tierra del Fuego tiene 3.269.176 vertices con el reclamo '
    'antartico y hacia inusable cualquier join espacial. Ver migracion 096.';

COMMENT ON COLUMN provincias_partes.geom IS
    '`geometry`, no `geography`: ST_Subdivide es de geometry y el join se hace '
    'en el mismo tipo. La precision en grados alcanza de sobra para decidir '
    'membresia provincial de un tramo de 10 km.';

CREATE INDEX IF NOT EXISTS ix_provincias_partes_geom
    ON provincias_partes USING gist (geom);
CREATE INDEX IF NOT EXISTS ix_provincias_partes_in1
    ON provincias_partes (in1);
