-- Origen de `puentes_limitados.geom`.
--
-- Hasta ahora `geom` solo podia venir de una fuente (interpolacion sobre
-- `mojones_km`, ver migracion 018 y `geom_por_ruta_km`), asi que alcanzaba con
-- el booleano `geom_derivada`. Desde que `puentes cargar --wfs` puede
-- completarla ademas con `dnv:Puentes_2024` (el WFS propio de Vialidad
-- Nacional, ver `sources/red_vial/sigvial.py` y `SIGVIAL.md`), hay DOS metodos
-- de derivacion posibles y conviene poder distinguirlos: el WFS ubica un punto
-- real del puente, la interpolacion sobre mojones aproxima entre dos vecinos.
--
-- `geom_derivada` sigue existiendo (sigue siendo true en ambos casos: ninguno
-- viene del PDF, que nunca publico coordenadas) y no se toca.
ALTER TABLE puentes_limitados
    ADD COLUMN IF NOT EXISTS geom_fuente text;

COMMENT ON COLUMN puentes_limitados.geom_fuente IS
    'Como se obtuvo geom: ''mojones_km'' (interpolacion ruta+km sobre '
    'mojones_km, ver geom_por_ruta_km) o ''dnv_wfs_puentes_2024'' (match '
    'ruta+km contra el WFS dnv:Puentes_2024, tolerancia 2 km, ver '
    'sources/vialidad_nacional/puentes.py::completar_geom_wfs). NULL si geom '
    'tambien es NULL.';

-- Backfill: todo lo que ya tiene geom hoy llego por interpolacion sobre
-- mojones_km (es la unica fuente que existia antes de esta migracion).
UPDATE puentes_limitados
   SET geom_fuente = 'mojones_km'
 WHERE geom IS NOT NULL
   AND geom_fuente IS NULL;
