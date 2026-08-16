-- 038_events_clave_estable.sql
--
-- `events.clave_estable`: identidad del HECHO, que sobrevive al reproceso.
--
-- ---------------------------------------------------------------------------
-- EL PROBLEMA, MEDIDO
-- ---------------------------------------------------------------------------
-- `events` tenia ids hasta 37.038 con 281 filas vivas, y 28.385 de 30.536 filas
-- de `amenaza_evidencia` habian perdido el enlace a su evento. Sin identidad
-- estable no hay calibracion, ni backtest, ni auditoria: no se puede decir "el
-- 12 de agosto le dimos 0,8 a ESTE hecho y no paso".
--
-- La causa se reprodujo entera: `cli.py reprocess --raw-document 493`
-- (smn_alertas, 83 observaciones) regeneraba los 83 eventos de golpe,
-- 36.956-37.038 -> 43.377-43.459. El mecanismo NO es el que se sospechaba
-- ("reprocess borra, huerfanos limpia"): es mas basico y mas grave.
--
-- Hasta hoy la unica identidad del evento vivia en `observations.id_externo`
-- (`dedup._evento_por_id_externo` busca el evento haciendo JOIN con las
-- observaciones). Pero `reprocesar_raw_document` BORRA esas observaciones antes
-- de volver a consolidar. O sea: **el reproceso destruye la llave de busqueda
-- antes de usarla**. Cuando la observacion nueva llega, no hay a que engancharse
-- y se crea un evento nuevo; el viejo queda huerfano y lo barre
-- `eliminar_eventos_huerfanos`. El id se quema y la evidencia queda colgada.
--
-- Fuentes que ya eran idempotentes: `pasos_ar` (se resuelve por `localidad`,
-- que se compara contra `events.localidad`, columna del evento) y `tomtom`
-- (mismo raw, mismos km y vigencia => `son_mismo_evento` los reengancha por
-- geometria). Las que se rompian son justo las que no tienen ruta ni localidad
-- y dependian del `id_externo` de la observacion: `smn_alertas`, `rutas_ra`.
--
-- ---------------------------------------------------------------------------
-- LA SOLUCION: LA LLAVE VIVE EN EL EVENTO
-- ---------------------------------------------------------------------------
-- La clave se calcula una vez, al crear el evento, y se guarda EN `events`.
-- Borrar todas las observaciones ya no borra la identidad: el cascaron conserva
-- su clave y la observacion reprocesada se vuelve a colgar del mismo id.
--
-- Formato (ver `core/dedup.clave_estable_de_observacion`, que tiene que dar
-- exactamente estas mismas cadenas):
--   1. `<fuente>:<id_externo>`  cuando la fuente publica un identificador propio.
--      Es la llave mas fuerte y hoy cubre las 281 filas vivas.
--   2. `<tipo>:<localidad>`     para pasos fronterizos (`frontera_*`): un paso es
--      un LUGAR, no una progresiva, y ninguna de las tres fuentes publica ruta.
--   3. `<tipo>:<ruta>:<tramo>:<dia>` para hechos de ruta, con `tramo` = decena de
--      km redondeada hacia abajo y `dia` = fecha (ART) de `ocurrido_desde`, o en
--      su defecto `vigencia_desde` o `publicado_en`.
--   4. NULL cuando no hay con que: sin ruta, sin localidad y sin id propio no
--      existe llave honesta. Se deja NULL (la UNIQUE admite muchos NULL) y ese
--      evento sigue dependiendo de la dedup geometrica de siempre.
--
-- ---------------------------------------------------------------------------
-- POR QUE ESTOS CAMPOS Y NO OTROS (la parte que ya nos mordio)
-- ---------------------------------------------------------------------------
-- Todo lo que entra en la clave tiene que ser una propiedad DEL HECHO, no de la
-- corrida que lo vio. Quedan deliberadamente afuera:
--   * `primera_vez_visto` / `creado_en` / `ultima_actualizacion`: son de nuestro
--     reloj, cambian en cada corrida y volverian a crear un evento por ciclo;
--   * cualquier indice de ventana o de posicion en un array (el bug que ya
--     tuvimos en SMN: la ventana N de un pronostico deja de ser la ventana N a
--     la hora siguiente);
--   * `run_id`, `raw_document_id` y demas identificadores de captura.
-- `dia` usa `ocurrido_desde` (cuando pasa el hecho) y jamas `primera_vez_visto`,
-- justamente para que reprocesar manana un crudo de ayer de la misma clave.
--
-- El `tramo` de decena de km es un ancla GRUESA a proposito: la tolerancia de
-- dedup es +/-15 km, asi que dos reportes del mismo corte a km 99 y km 101 caen
-- en decenas distintas. Eso NO es una regresion: la clave es un camino rapido y
-- exacto que se consulta ANTES de la dedup, y cuando no acierta se cae en
-- `buscar_evento_candidato` de siempre, que sigue siendo la red de seguridad.
-- La clave nunca empeora la dedup, solo agrega un enganche que sobrevive al
-- borrado de observaciones.

alter table events add column if not exists clave_estable text;

-- Backfill de las filas vivas. Se deriva de los campos YA consolidados del
-- evento (que salen de sus observaciones) mas el `id_externo` de la observacion
-- mas vieja que lo sostiene: eso hace el backfill determinista y reproducible.
with candidata as (
    select e.id,
           case
               when x.clave_ext is not null
                   then x.clave_ext
               when e.tipo::text in ('frontera_cerrada', 'frontera_demora')
                    and e.localidad is not null
                   then e.tipo::text || ':'
                        || lower(btrim(regexp_replace(e.localidad, '\s+', ' ', 'g')))
               when e.ruta is not null and e.km_desde is not null
                   then e.tipo::text || ':' || e.ruta || ':'
                        || (floor(e.km_desde / 10) * 10)::bigint::text || ':'
                        || coalesce(
                               ((coalesce(e.ocurrido_desde, e.vigencia_desde, e.publicado_en)
                                 at time zone 'America/Argentina/Buenos_Aires')::date)::text,
                               'sin-fecha')
               else null
           end as clave
      from events e
      left join lateral (
          select s.clave || ':' || o.id_externo as clave_ext
            from observations o
            join sources s on s.id = o.source_id
           where o.event_id = e.id
             and o.id_externo is not null
           order by o.id
           limit 1
      ) x on true
),
-- Si dos eventos derivan la misma clave (posible entre eventos viejos que la
-- dedup dejo separados), se queda con ella el mas antiguo y el otro va a NULL:
-- perder la clave solo lo devuelve a la dedup geometrica, mientras que
-- fusionarlos a mano aca reescribiria historia que nadie pidio reescribir.
unica as (
    select id, clave,
           row_number() over (partition by clave order by id) as orden
      from candidata
     where clave is not null
)
update events e
   set clave_estable = u.clave
  from unica u
 where u.id = e.id
   and u.orden = 1;

-- UNIQUE simple, no indice parcial: en Postgres los NULL son distintos entre si,
-- asi que la restriccion deja convivir muchos eventos sin clave y a la vez
-- garantiza que `consolidar_observacion` pueda usar `ON CONFLICT (clave_estable)`
-- como upsert atomico (sin ventana de carrera entre el SELECT y el INSERT).
alter table events add constraint events_clave_estable_key unique (clave_estable);

comment on column events.clave_estable is
    'Identidad del hecho, derivada al crear el evento y jamas reescrita. '
    'Formatos: `<fuente>:<id_externo>` | `<tipo>:<localidad>` (pasos) | '
    '`<tipo>:<ruta>:<decena_km>:<dia_ART>`. NULL cuando no hay llave honesta. '
    'Ver core/dedup.clave_estable_de_observacion.';
