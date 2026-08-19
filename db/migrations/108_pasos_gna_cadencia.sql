-- 108_pasos_gna_cadencia.sql
--
-- `pasos_gna` pasa de 180 a 30 min, y el motivo por el que estaba en 180 era
-- una lectura equivocada del dato.
--
-- ===========================================================================
-- LO QUE DECIA LA NOTA DE LA 021, Y POR QUE ERA FALSO
-- ===========================================================================
-- La migración 021 dejó escrito: "180 min: la capa viene con dias de atraso,
-- consultarla seguido no aporta". Eso es cierto de los registros DORMIDOS del
-- padrón (el 2026-08-15 había 17 filas con marca de 2021-2022, que la propia
-- fuente descarta por `DIAS_DATO_VIGENTE`) y es falso de los operativos, que
-- son los únicos que producen eventos.
--
-- Medido el 2026-08-19: las aperturas matutinas de GNA se cargaron entre las
-- 07:06 y las 11:21 ART, varias por hora. La última corrida había sido a las
-- 05:51 (la de 08:51 no ocurrió, el scheduler reinició a las 09:01) y la
-- siguiente a las 12:01: **durante ~6 h el dashboard mostró 35 pasos cerrados
-- que el portal daba abiertos**. No es un problema de frescura del dato de
-- GNA: es nuestro intervalo de lectura.
--
-- 30 min es la misma cadencia que ya tiene `pasos_ar`, que reporta sobre los
-- mismos pasos: dos fuentes del mismo hecho leídas a ritmos distintos producen
-- contradicciones que son nuestras y no del mundo.
--
-- COSTO: la capa es autenticada (`ClienteSiname`) pero no tiene cuota ni tope
-- (no está en `api_call_counters`, y `TOPE_MENSUAL_PASOS_GNA` no existe). Son
-- 48 requests/día en vez de 8, contra un feature service de 98 filas. El
-- documento crudo se dedupea por `contenido_hash` (`serializar_estable` con
-- orden por `objectid`), así que una lectura sin novedad no escribe una fila
-- nueva en `raw_documents`: reafirma los eventos que sostiene y nada más.

UPDATE sources
   SET frecuencia_minutos = 30
 WHERE clave = 'pasos_gna';

-- ---------------------------------------------------------------------------
-- La nota de la fuente decía dos cosas que hoy son falsas: la cadencia y que
-- `actualizacion` va a `vigencia_desde` (dejó de ir hace varias migraciones).
-- Se reescribe entera en vez de parchearla, y se agrega lo que faltaba: que el
-- `objectid` NO es una identidad estable.
-- ---------------------------------------------------------------------------
UPDATE sources
   SET notas =
       'Capa autenticada (ClienteSiname), 98 pasos con coordenadas. Solo sirve '
       '`estado_actual`: motivo_cierre, cierre_motivo y observaciones vienen '
       'NULL en todos. La marca `actualizacion` es POR REGISTRO y va a '
       '`publicado_en` (no a vigencia_desde): un registro que GNA no toca hace '
       'mas de 90 dias no se emite. OJO CON EL objectid: NO es identidad, es '
       'numero de fila. La capa paso de 99 a 98 registros el 2026-08-18 y se '
       'renumero entera (San Francisco 89 -> 88, el 89 quedo para San '
       'Sebastian): con id_externo = objectid se fusionaron 14 eventos de '
       'pasos distintos. Desde entonces id_externo es el nombre canonico '
       '(sources/pasos/comun.clave_paso). Cadencia 30 min: las aperturas '
       'matutinas se cargan entre las 07 y las 11 ART, varias por hora. '
       'Sin LLM.'
 WHERE clave = 'pasos_gna';
