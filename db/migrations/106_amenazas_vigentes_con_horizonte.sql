-- 106 — `amenazas_vigentes` deja de recorrer la tabla entera y deja de llamar
-- "vigente" a una fila que nadie recalculó en días.
--
-- LO QUE ESTABA MAL, Y SON DOS COSAS DISTINTAS QUE SE ARREGLAN CON LA MISMA LÍNEA
-- ============================================================================
--
-- 1. COSTO. La vista es un `DISTINCT ON (tramo_id, ventana_horas)` sobre TODA
--    `amenazas`: 709.372 filas el 19/08 y +206.073 por día. Medido ese día
--    (después de los índices de la 104, en caliente):
--
--      SELECT count(*) FROM amenazas_vigentes WHERE ventana_horas = 24;
--        → Index Only Scan (142.032 filas) + Incremental Sort → **1,71 s**
--
--    Antes de la 104 eran 2,98 s, y bajo carga la auditoría midió 3–8 s. El
--    problema no es el número de hoy sino su forma: crece LINEAL con el
--    histórico, así que con el `statement_timeout` de 30 s (migración 102) las
--    pantallas que la leen pasaban a 500 en una o dos semanas. Un `DISTINCT ON`
--    que recorre cuatro días de historia para quedarse con la fila de ahora
--    hace 13 veces más trabajo del que necesita, y esa proporción empeora sola.
--
-- 2. SEMÁNTICA. La vista se llama "vigentes" y no filtraba NADA por antigüedad:
--    retenía 21.331 pares sin latido hace más de 13 h (16.058 hace más de 25 h).
--    Combinado con el bug A-4 —un tramo que salía del cálculo no escribía nada,
--    así que su última fila quedaba vigente para siempre— eso puso **126 filas
--    CRITICAL forzadas por cierre, sobre 26 tramos y 13 eventos ya `vencido`**,
--    en la pantalla que un transportista lee para decidir si sale. El tramo 8504
--    (RP214) estuvo 28 h en CRITICAL con el evento 106696 cerrado.
--
-- EL FILTRO, Y DE DÓNDE SALE EL NÚMERO
-- ============================================================================
-- `calculado_en >= now() - interval '24 hours'`.
--
-- 24 h = 2 × `retencion.heartbeat_horas` (12 h en `reglas_probabilidad.yaml`).
-- Es el mismo criterio y el mismo número que ya usa el motor en
-- `SQL_FENOMENO_ROL_VIGENTE` (`tabla_fenomeno_rol_vigente(cur, horas=24)`), y no
-- se elige más corto por una razón concreta: el motor **no reescribe una fila
-- que no cambió**, así que el silencio normal de un tramo estable dura hasta un
-- latido entero. Con un horizonte de 12 h, cualquier corrida salteada
-- (`scheduler` reiniciado, la máquina dormida) haría desaparecer amenazas vivas.
-- El factor 2 es exactamente ese margen: un latido perdido no borra nada, dos sí.
--
-- El filtro va ANTES del `DISTINCT ON` y eso es lo que lo hace barato. Es
-- equivalente a filtrar después: `calculado_en` es máximo en la fila más nueva
-- de cada par, así que si la última no llega al horizonte ninguna otra llega.
-- Medido, misma consulta que arriba:
--
--      SELECT count(*) FROM amenazas_vigentes WHERE ventana_horas = 24;
--        → 1,71 s  →  **0,86 s**   (el `ventana_horas = 24` se empuja adentro)
--      SELECT count(*) FROM amenazas_vigentes;   (todas las ventanas)
--        → 2,98 s  →  **2,15 s**
--
-- El número absoluto importa menos que su forma: el trabajo pasa a estar acotado
-- por UN DÍA de escrituras (~212.000 filas) en vez de por el histórico completo,
-- así que deja de crecer. Es la diferencia entre una consulta que hay que volver
-- a arreglar en dos semanas y una que no.
--
-- POR QUÉ NO SE FILTRA TAMBIÉN POR `hasta > now()`  (medido, no omitido)
-- ============================================================================
-- Parece la otra mitad obvia del arreglo —hay 15.059 pares con `hasta` en el
-- pasado— y **es un error**. `hasta = calculado_en + ventana_horas`, así que
-- `hasta > now()` es idéntico a `calculado_en > now() - ventana_horas`: no es un
-- criterio de vigencia del HECHO, es un horizonte por ventana más corto que el
-- latido. Y el latido son 12 h mientras la ventana más corta son 6 h, así que
-- una amenaza estable de 6 h pasa a tener `hasta` vencido mucho antes de que el
-- motor la reescriba, sin que nada haya cambiado en el mundo.
--
-- Medido el 19/08 sobre la última fila de cada par: agregar `hasta > now()`
-- sacaría de la vista **4 CRITICAL forzados por autoridad de la ventana de 6 h**
-- (tramos 1862, 2799, 13263 y 14299, recalculados hace 6,7–9,3 h) que el motor
-- sigue afirmando en cada corrida. Ocultar un corte vigente es peor que mostrar
-- una fila cuya ventana declarada terminó, sobre todo cuando la fila trae
-- `desde`/`hasta` y el consumidor puede verlo.
--
-- Ese filtro se vuelve correcto el día que `retencion.heartbeat_horas` sea menor
-- o igual que la ventana más corta (hoy 12 > 6). Mientras tanto, el arreglo de
-- fondo del CRITICAL fantasma no es este filtro sino la fila de cierre que
-- escribe `core.probabilidad.amenaza_de_cierre` (A-4): cuando un tramo sale del
-- cálculo se registra una fila INFO con probabilidad 0, y la vista deja de
-- mostrarlo porque el motor lo dijo, no porque un reloj lo tapó.
--
-- COLUMNAS: NINGUNA CAMBIA
-- ============================================================================
-- Mismas 19 columnas, mismo orden, mismos tipos: `web/lib/consultas.ts` hace
-- `SELECT *` sobre esta vista en `listarAmenazas`, `amenazasDelTramo` y
-- `geojsonAmenazas`. `CREATE OR REPLACE VIEW` sólo permite AGREGAR al final, así
-- que si algo se hubiera movido de lugar esta migración fallaría sola. Y sigue
-- valiendo la regla que instaló la 083: **si le agregás una columna a
-- `amenazas`, agregala también acá, al final.**

CREATE OR REPLACE VIEW amenazas_vigentes AS
SELECT DISTINCT ON (tramo_id, ventana_horas)
       id,
       tramo_id,
       ventana_horas,
       calculado_en,
       desde,
       hasta,
       probabilidad,
       estado,
       forzada_por_cierre,
       senales,
       version_reglas,
       exposicion,
       vulnerabilidad,
       riesgo,
       riesgo_detalle,
       -- Migración 061: de qué está hecha la amenaza (`solo_origen_oficial`,
       -- `mixta`, `solo_juicio_propio`) y el rastro de procedencia.
       -- Desde A-4 puede ser NULL también en una fila nueva: una fila de CIERRE
       -- no tiene señales, así que no hay de qué esté hecha.
       composicion,
       procedencia,
       -- Migración 072. `NULL` no es `false`: significa que nadie evaluó la
       -- cobertura de esta amenaza, y "no miramos si estábamos mirando" no es
       -- "estábamos mirando".
       cobertura_degradada
  FROM amenazas a
 -- 2 × `retencion.heartbeat_horas` (12 h). Ver arriba por qué 24 y por qué no
 -- se filtra además por `hasta`. Si el latido del YAML cambia, este número
 -- tiene que cambiar con él: lo verifica `tests/test_amenazas_vigentes.py`.
 WHERE calculado_en >= now() - interval '24 hours'
 ORDER BY tramo_id, ventana_horas, calculado_en DESC;

comment on view amenazas_vigentes is
    'La última amenaza de cada (tramo, ventana), SIEMPRE QUE se haya recalculado '
    'en las últimas 24 h (2 x el latido de 12 h del motor). Una fila más vieja '
    'que eso no es vigente: es un tramo que dejó de evaluarse y quedó pegado '
    '(migración 106; hubo 126 CRITICAL fantasma). Expone la fila COMPLETA: si le '
    'agregás una columna a `amenazas`, agregala acá al final. NO filtra por '
    '`hasta` a propósito — ver el comentario de la migración 106.';

-- ---------------------------------------------------------------------------
-- Verificación de una sola vez (no una constraint)
-- ---------------------------------------------------------------------------
DO $$
DECLARE
    v_faltan  text;
    v_pares   bigint;
    v_vista   bigint;
    v_viejas  bigint;
BEGIN
    -- (a) la invariante que instaló la 083 y que esta migración conserva: la
    -- vista expone TODAS las columnas de la tabla.
    SELECT string_agg(column_name, ', ' ORDER BY column_name) INTO v_faltan
      FROM (
        SELECT column_name FROM information_schema.columns WHERE table_name = 'amenazas'
        EXCEPT
        SELECT column_name FROM information_schema.columns WHERE table_name = 'amenazas_vigentes'
      ) f;
    IF v_faltan IS NOT NULL THEN
        RAISE EXCEPTION 'amenazas_vigentes no expone: %. Agregalas al final de la vista', v_faltan;
    END IF;

    -- (b) el conjunto de filas es EXACTAMENTE el de pares cuya última fila entra
    -- en el horizonte. La 083 verificaba "una fila por par con amenaza"; esa
    -- igualdad ya no vale a propósito, y lo que hay que fijar es la nueva: que
    -- el filtro se haya aplicado ANTES del `DISTINCT ON` y no después. Si se
    -- hubiera aplicado después el resultado sería el mismo conjunto, pero si el
    -- `DISTINCT ON` se hubiera roto, esto lo agarra.
    SELECT count(*) INTO v_pares FROM (
        SELECT DISTINCT ON (tramo_id, ventana_horas) calculado_en
          FROM amenazas
         ORDER BY tramo_id, ventana_horas, calculado_en DESC) u
     WHERE u.calculado_en >= now() - interval '24 hours';
    SELECT count(*) INTO v_vista FROM amenazas_vigentes;
    IF v_pares <> v_vista THEN
        RAISE EXCEPTION 'amenazas_vigentes devuelve % filas y hay % pares con última fila fresca',
            v_vista, v_pares;
    END IF;

    -- (c) y que efectivamente haya sacado algo: si el filtro no hiciera nada
    -- (por ejemplo si alguien lo dejara en un intervalo enorme), la migración
    -- pasaría sin arreglar el problema que dice arreglar. Es informativo, no
    -- bloqueante: en una base recién creada no hay nada viejo que sacar.
    SELECT count(*) INTO v_viejas FROM (
        SELECT DISTINCT ON (tramo_id, ventana_horas) calculado_en
          FROM amenazas
         ORDER BY tramo_id, ventana_horas, calculado_en DESC) u
     WHERE u.calculado_en < now() - interval '24 hours';
    RAISE NOTICE 'amenazas_vigentes: % pares vigentes, % pares retirados por antigüedad',
        v_vista, v_viejas;
END $$;
