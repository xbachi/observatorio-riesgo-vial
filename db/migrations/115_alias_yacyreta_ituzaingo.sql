-- 115 — Yacyretá se busca por su nombre y aparece bajo el de su localidad
--
-- POR QUÉ
-- -------
-- El reporte hidrológico semanal del INA (ver `docs/briefing_hidrologico_ina.md`)
-- nombra 22 secciones de control. Al cruzarlas contra `estaciones_hidro` el
-- 2026-08-20 aparecieron 15 de 17 de las citadas en prosa, y las dos que
-- faltaban fallaban por razones distintas:
--
--   - **Yacyretá** SÍ está: es la fila `ina:15`, "Ituzaingó" (río PARANAMED),
--     que es la localidad de la represa. Es la misma sección; lo que falta es
--     que alguien que busque "Yacyretá" —el nombre con el que la nombra el
--     organismo que emite el reporte— la encuentre. Se escribe el alias en
--     `notas`, que el upsert del catálogo a5 NO pisa a propósito
--     (`sources/ina/catalogo.py`: `activa` y `notas` son decisión humana).
--
--   - **Confluencia** NO está, y se decide NO darla de alta. El INA la publica
--     como sección de CAUDAL (m³/s), no de nivel, y no publica para ella un
--     `nivel_alerta_cm`. Una fila sin umbral no entra a `prior_crecida_estacion`
--     (que exige `nivel_alerta_cm IS NOT NULL`) ni puede disparar `rio_umbral`
--     ni `rio_pronostico`: sería una estación muda ocupando lugar en el
--     catálogo y sugiriendo una cobertura que no existe. Si algún día se
--     ingiere caudal del INA (`public2:ultimos_caudales_con_timeseries`, hoy
--     sin usar), ahí es donde entra.
--
-- Idempotente y guardada: en una base recién migrada `estaciones_hidro` está
-- vacía hasta que corre `cli.py ina catalogo`, y entonces esto no hace nada.
-- Es el comportamiento correcto: la nota se vuelve a aplicar corriendo la
-- migración, o se pierde sólo si nadie la corre.

UPDATE estaciones_hidro
   SET notas = trim(both ' ' from
           coalesce(notas || ' | ', '') ||
           'Alias: Yacyreta. El INA la nombra "Yacyreta" en sus reportes '
           '(afluente y efluente); el catalogo la publica por su localidad. '
           'Misma seccion de control.'),
       actualizado_en = now()
 WHERE operador = 'ina'
   AND codigo = '15'
   AND nombre = 'Ituzaingó'
   AND (notas IS NULL OR notas NOT LIKE '%Alias: Yacyreta%');
