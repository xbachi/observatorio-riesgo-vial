-- 031_pasos_estado_normal.sql
--
-- Arregla dos cosas de las fuentes `pasos_*` que se veian juntas en la portada
-- como "73 pasos cerrados".
--
-- ---------------------------------------------------------------------------
-- 1. QUE PUBLICA GNA (y por que 73 estaba mal)
--
-- La capa `Pasos_Fronterizos_GNA` NO es un parte de novedades: es un PADRON de
-- los 99 pasos del pais, cada uno con un `estado_actual` y una marca
-- `actualizacion` propia de la fila. Esa marca es la ultima vez que alguien
-- toco el registro, no el momento en que el paso se cerro.
--
-- Evidencia del crudo (`raw_documents` id 495, capturado 2026-08-15):
--   * 81 de los 99 registros tienen marca del 2026-08-04 o 05 -> un refresco
--     masivo. Los 38 pasos ABIERTOS estan todos en ese lote.
--   * 17 registros quedaron con marca de 2021-2022, todos CERRADO.
--   * los tres campos de motivo (`motivo_cierre`, `cierre_motivo`,
--     `observaciones`) vienen NULL en los 99: GNA nunca dice POR QUE.
--
-- El pipeline guardaba esa marca en `observations.vigencia_desde`, y el
-- dashboard la leia como el inicio del hecho. De ahi salia
-- "Paso Ojotas - cerrado - 24/09/2021 -> sin fin", presentado como vigente y
-- con 70 % de confianza. Nadie afirmo eso: GNA solo dejo de tocar esa fila.
--
-- ---------------------------------------------------------------------------
-- 2. CIERRE QUE ES NOTICIA vs CIERRE QUE ES EL ESTADO NORMAL
--
-- El padron del Ministerio de Seguridad (`pasosinternacionales/listado`, 155
-- filas) trae `fecha_schema` en formato OSM `opening_hours`. Cruzado con los 61
-- CERRADO de GNA da el diagnostico:
--
--   22 pasos con `24/7 off` (o `off`): el padron declara que NO ABREN NUNCA.
--    1 paso  con `Jun-Oct off` (Agua Negra): cerrado por temporada, y agosto
--            cae dentro del tramo.
--   24 pasos con horario declarado: cierre operativo real (agosto, cordillera).
--   14 pasos sin `fecha_schema`: no se puede saber.
--
-- Un cierre estructural o de temporada no es una novedad operativa y no puede
-- competir en el feed con un corte de hoy. Es la misma decision que ya estaba
-- tomada para el cierre nocturno ("Fuera de Horario de Atencion al Publico") y
-- para el estacional de Agua Negra, extendida al padron entero. La tabla de
-- regimen por paso vive en `ingest/config/pasos_fronterizos.yaml`; el filtro,
-- en `sources/pasos/comun.cierre_es_estado_normal`.
--
-- A eso se suma la frescura: un registro que GNA no toca hace mas de 90 dias
-- no es una afirmacion operativa vigente (los que se descartan hoy por esto
-- tienen entre 1.508 y 1.786 dias).
--
-- ---------------------------------------------------------------------------
-- 3. QUE HACE ESTA MIGRACION
--
-- No borra nada. Los eventos que dejan de sostenerse cambian de estado, las
-- observaciones quedan donde estan y la evidencia sigue intacta en
-- `raw_documents`, que es inmutable. La unica excepcion a "un evento no se
-- borra" sigue siendo la de `dedup.eliminar_eventos_huerfanos`, y aca no
-- aplica: estos eventos SI tienen observacion detras.
--
-- No hace falta ninguna columna nueva. La antiguedad del dato viaja en
-- `publicado_en`, que existe desde la 022 y que `web/` ya muestra como
-- "parte del X (hace N d)" — la misma decision que con los aparcaderos. El
-- marcador de "esto es estructural" tampoco hace falta: un cierre estructural
-- directamente deja de emitirse, igual que los 41 CERRADO de `origen` 0 que
-- `pasos_ar` ya descartaba.

-- ---------------------------------------------------------------------------
-- 3.1 Ejes temporales de las fuentes `pasos_*` (arregla la regla de la 022).
--
-- La 022 dejo escrito que estas fuentes son "de publicacion", pero el codigo
-- nunca lo implemento: seguia escribiendo en `vigencia_desde` y las
-- observaciones nuevas entraban con `naturaleza_ventana = 'desconocida'`.
--
--   `publicado_en`      <- la fecha del parte (lo que habia en `vigencia_desde`).
--   `naturaleza_ventana` = 'observada': el estado de un paso constatado por
--        Gendarmeria / el Ministerio / Vialidad de Chile es un hecho, no un
--        anuncio ni un pronostico.
--   `ocurrido_desde` / `ocurrido_hasta` = NULL: ninguna de las tres fuentes
--        dice cuando empezo el cierre. La ventana del hecho es desconocida y
--        se deja vacia en vez de inventarla con la fecha del parte.
-- ---------------------------------------------------------------------------
UPDATE observations o
   SET publicado_en       = COALESCE(o.publicado_en, o.vigencia_desde),
       ocurrido_desde     = NULL,
       ocurrido_hasta     = NULL,
       naturaleza_ventana = 'observada'
  FROM sources s
 WHERE s.id = o.source_id
   AND s.clave IN ('pasos_ar', 'pasos_gna', 'pasos_cl');

-- ---------------------------------------------------------------------------
-- 3.2 Eventos que el criterio nuevo ya no sostiene.
--
-- (a) Pasos que el padron declara no habilitados (`24/7 off`) o estacionales
--     dentro de su tramo `off`. La lista son los nombres canonicos que escribe
--     `comun.nombre_canonico`, que es lo que va en `events.localidad`. Es una
--     foto del YAML: si manana el Ministerio habilita un paso, se corrige alla,
--     no aca.
-- (b) Eventos sin ninguna observacion publicada en los ultimos 90 dias.
--
-- En los dos casos se exige que TODAS las observaciones del evento vengan de
-- `pasos_*`: si un medio o cualquier otra fuente tambien lo reporto, el hecho
-- lo sostiene alguien mas y no se toca.
--
-- `vencido` y no un estado nuevo: es exactamente lo que dice el evento, que
-- ninguna fuente lo esta sosteniendo ahora. Es ademas lo que `marcar_vencidos`
-- haria solo a las 6 h de la primera corrida con el codigo nuevo; aca se
-- adelanta para que la portada no muestre el numero viejo mientras tanto.
-- ---------------------------------------------------------------------------
WITH solo_pasos AS (
    SELECT e.id
      FROM events e
     WHERE e.estado = 'activo'
       AND e.tipo IN ('frontera_cerrada', 'frontera_demora')
       AND EXISTS (SELECT 1 FROM observations o WHERE o.event_id = e.id)
       AND NOT EXISTS (
             SELECT 1
               FROM observations o
               JOIN sources s ON s.id = o.source_id
              WHERE o.event_id = e.id
                AND s.clave NOT IN ('pasos_ar', 'pasos_gna', 'pasos_cl')
           )
),
estado_normal AS (
    SELECT e.id
      FROM events e
      JOIN solo_pasos p ON p.id = e.id
     WHERE e.tipo = 'frontera_cerrada'
       AND e.localidad = ANY (ARRAY[
             -- no habilitados: `fecha_schema` = '24/7 off' (o 'off')
             'Alfa Cullen', 'Azufre', 'Azules', 'Buta Mallin', 'Cajon Maipo',
             'Calderon', 'Canadon Alfa', 'Casa Piedra', 'Cerro Redondo',
             'Condor Daniel Posesion', 'Condor Ii', 'Damas',
             'Integracion Planalto', 'Jama Norte', 'Jama Sur', 'Lenas',
             'Llaretas', 'Pircas Negras', 'Puentecillas', 'Quebrada Fria',
             'Reigolil', 'Vergara',
             -- estacional dentro de su tramo `off` (Jun-Oct)
             'Agua Negra'
           ])
),
dato_viejo AS (
    SELECT e.id
      FROM events e
      JOIN solo_pasos p ON p.id = e.id
     WHERE NOT EXISTS (
             SELECT 1
               FROM observations o
              WHERE o.event_id = e.id
                AND (o.publicado_en IS NULL
                     OR o.publicado_en > now() - interval '90 days')
           )
)
UPDATE events e
   SET estado = 'vencido'
 WHERE e.id IN (SELECT id FROM estado_normal UNION SELECT id FROM dato_viejo);

-- ---------------------------------------------------------------------------
-- 3.3 Reconsolidacion de los ejes en `events`, con el mismo criterio que
-- `core/dedup.py::recalcular_evento` (identico a lo que hizo la 022).
-- ---------------------------------------------------------------------------
WITH consolidado AS (
    SELECT o.event_id,
           min(o.ocurrido_desde) AS ocurrido_desde,
           max(o.ocurrido_hasta) AS ocurrido_hasta,
           min(o.publicado_en)   AS publicado_en,
           (ARRAY['desconocida', 'pronosticada', 'anunciada', 'observada'])[
               max(CASE o.naturaleza_ventana
                       WHEN 'observada'    THEN 4
                       WHEN 'anunciada'    THEN 3
                       WHEN 'pronosticada' THEN 2
                       ELSE 1
                   END)
           ] AS naturaleza
      FROM observations o
     WHERE o.event_id IS NOT NULL
       AND EXISTS (
             SELECT 1 FROM sources s
              WHERE s.id = o.source_id
                AND s.clave IN ('pasos_ar', 'pasos_gna', 'pasos_cl')
           )
     GROUP BY o.event_id
)
UPDATE events e
   SET ocurrido_desde     = c.ocurrido_desde,
       ocurrido_hasta     = c.ocurrido_hasta,
       publicado_en       = c.publicado_en,
       naturaleza_ventana = c.naturaleza::naturaleza_ventana
  FROM consolidado c
 WHERE c.event_id = e.id;
