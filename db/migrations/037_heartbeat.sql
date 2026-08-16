-- 037_heartbeat.sql
--
-- `heartbeats`: prueba de vida de los procesos largos del observatorio.
--
-- ---------------------------------------------------------------------------
-- POR QUE HACE FALTA
-- ---------------------------------------------------------------------------
-- Hasta ahora la unica evidencia de que el scheduler estaba corriendo era que
-- aparecieran `ingestion_runs` nuevas. Eso NO alcanza y el modo de falla es
-- silencioso: si el proceso muere, no hay corridas nuevas, y "no hay corridas
-- nuevas" es indistinguible de "las fuentes no publicaron nada". El sistema se
-- queda quieto y parece sano.
--
-- Esto deja de ser un detalle operativo con `tiepre` (SMN): su archivo se borra
-- al dia siguiente y no admite backfill. Cada dia que el scheduler no corra se
-- pierde para siempre. Hace falta poder responder "el proceso esta vivo AHORA"
-- sin depender de que las fuentes tengan novedades.
--
-- ---------------------------------------------------------------------------
-- ULTIMO LATIDO, NO HISTORIAL
-- ---------------------------------------------------------------------------
-- Una fila por componente (PK sobre `componente`) y upsert: la pregunta que
-- responde la tabla es "cuanto hace que no late", que solo necesita el ultimo
-- valor. Guardar la serie completa serian ~288 filas por dia por componente
-- para responder exactamente lo mismo. El historial de que SI se hizo ya vive
-- en `ingestion_runs`, que nunca se borra.
--
-- `pid` y `arrancado_en` estan para el diagnostico con launchd: si el latido
-- esta al dia pero el `pid` cambia todo el tiempo, el proceso se esta muriendo
-- y `KeepAlive` lo relanza en loop, que es una falla distinta de "murio y no
-- volvio" y se arregla distinto.

create table if not exists heartbeats (
    componente   text primary key,
    latido_en    timestamptz not null default now(),
    pid          integer,
    arrancado_en timestamptz,
    detalle      jsonb not null default '{}'::jsonb
);

comment on table heartbeats is
    'Prueba de vida de los procesos largos (scheduler). Una fila por componente '
    'con el ultimo latido: sirve para distinguir "no hay novedades" de "el '
    'proceso murio".';

comment on column heartbeats.componente is
    'Nombre logico del proceso. Hoy solo `scheduler`.';

comment on column heartbeats.latido_en is
    'Momento del ultimo latido. Con el job cada 5 min, mas de ~15 min de atraso '
    'significa que el proceso no esta corriendo.';

comment on column heartbeats.pid is
    'PID del proceso que latio. Si cambia entre latidos, launchd lo esta '
    'relanzando (falla distinta de "murio y no volvio").';

comment on column heartbeats.arrancado_en is
    'Cuando arranco ESTE proceso. Junto con `pid` permite ver reinicios.';
