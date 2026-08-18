-- 097_retirar_smn_acp.sql
--
-- SE RETIRA `smn_acp`: EL MISMO PRODUCTO ENTRA POR UN CANAL PÚBLICO.
--
-- ===========================================================================
-- QUÉ HACÍA Y POR QUÉ SE VA
-- ===========================================================================
-- `smn_acp` lee `Hosted/SMN_aviso_corto_plazo` del portal del MinSeg, que
-- necesita la credencial `SINAME_USUARIO`/`SINAME_PASSWORD`. Son los avisos
-- meteorológicos a muy corto plazo del SMN (tormentas, 1-3 h).
--
-- El SMN publica ESE MISMO producto en un feed CAP abierto,
-- `ssl.smn.gob.ar/feeds/CAP/avisocortoplazo/rss_acpCAP.xml`, y `smn_cap` ya lo
-- baja. Verificado el 2026-08-18 sobre los crudos guardados: de los 157
-- documentos de `smn_cap`, **10 vienen del feed de corto plazo** y produjeron
-- sus 10 observaciones. No es un plan: ya está pasando.
--
-- ===========================================================================
-- QUÉ SE PIERDE, MEDIDO
-- ===========================================================================
-- Poco, y hay que decir POR QUÉ es poco sin adornarlo. `smn_acp` entra con
-- `tipo = 'otro'` y `severidad NULL`, así que no alimenta ningún fenómeno del
-- motor. Pero **no es inerte**, y llamarlo así (como decía una versión previa
-- de la documentación) estaba mal: un aporte sin fenómeno igual se combina por
-- noisy-OR (`core/probabilidad.py`, motivo `sin_fenomeno`), y son 4.250 filas
-- de `amenaza_evidencia` con aporte de hasta 0,031. O sea: movía la
-- probabilidad sin poder decir de qué fenómeno hablaba.
--
-- El fenómeno SÍ era legible —está en el campo `descriptio` de la capa— y no se
-- leía por un defecto de una línea (`fuente.py` hace
-- `tipo_de_titulo(titulo or descripcion)` y `titulo` nunca viene vacío).
-- Arreglar eso habría sido peor que retirarlo: haría que el mismo aviso del SMN
-- se contara como DOS testigos independientes junto a `smn_cap`, que es
-- exactamente el bug de corroboración que cerró `e315ac6`.
--
-- ===========================================================================
-- `activa = false`, NO borrar
-- ===========================================================================
-- Es el apagado HUMANO y permanente (distinto de `pausada_hasta`, que es el
-- cortacircuito automático). La fila de `sources` se queda, y con ella los
-- `ingestion_runs`, los `raw_documents` y las `observations` históricas: nada
-- de eso se toca nunca. Los eventos que abrió siguen su curso normal de
-- vencimiento; no se cierran a mano, porque un cambio nuestro de
-- infraestructura no es un hecho del mundo.

UPDATE sources
   SET activa = false,
       motivo_desactivacion =
           'Retirada 2026-08-18: el mismo producto (avisos del SMN a muy corto '
           'plazo) entra por `smn_cap` desde el feed CAP publico '
           'ssl.smn.gob.ar/feeds/CAP/avisocortoplazo/, sin credencial SINAME. '
           'Verificado: 10 de los 157 crudos de smn_cap vienen de ese feed. '
           'Ver db/migrations/097 y docs/independencia_siname.md.'
 WHERE clave = 'smn_acp';

DO $$
DECLARE n integer;
BEGIN
    SELECT count(*) INTO n FROM sources WHERE clave = 'smn_acp' AND NOT activa;
    IF n <> 1 THEN
        RAISE EXCEPTION 'smn_acp deberia quedar en activa=false y hay % filas asi', n;
    END IF;
    -- Contracara: la que la reemplaza tiene que estar viva. Retirar una fuente
    -- sin verificar que la sustituta anda deja un hueco en silencio.
    SELECT count(*) INTO n FROM sources WHERE clave = 'smn_cap' AND activa;
    IF n <> 1 THEN
        RAISE EXCEPTION 'smn_cap tiene que estar activa para poder retirar smn_acp';
    END IF;
END $$;
