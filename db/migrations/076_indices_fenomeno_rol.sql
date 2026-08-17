-- 076_indices_fenomeno_rol.sql
--
-- DOS ÍNDICES QUE FALTABAN, MEDIDOS SOBRE EL TABLERO fenómeno × rol.
--
-- Al bajar el costo espacial de `/cobertura` (074 y 075) el que quedó arriba fue
-- otro, que nadie había medido: `coberturaFenomenoRol(24)` —la misma consulta
-- que imprime `cli.py cobertura` como `tabla_fenomeno_rol_vigente`— tardaba
-- **10,6 s**. No cambia ninguna consulta: son índices, y un índice no puede
-- cambiar un resultado.
--
-- DÓNDE SE IBA EL TIEMPO (EXPLAIN ANALYZE, no intuición)
-- ----------------------------------------------------------------------------
-- 1. El CTE `vig` —la última amenaza por `(tramo_id, ventana_horas)` de las
--    últimas 24 h, 202.867 filas candidatas— se resolvía con un Index Scan por
--    `ix_amenazas_calculado_en` más un `external merge` a disco: **4,08 s**, casi
--    todo I/O aleatorio sobre el heap (67.752 buffers, la mayoría desde disco).
--    El índice para eso ya existía con la clave EXACTA que pide el `DISTINCT ON`
--    (`ix_amenazas_tramo_ventana` = tramo_id, ventana_horas, calculado_en DESC),
--    pero le faltaba `id` en la fila, así que no habilitaba un Index Only Scan y
--    el planificador lo descartaba. Con `INCLUDE (id)` el mismo CTE tarda
--    **0,13 s** y no hay sort: el índice ya viene en el orden del `DISTINCT ON`.
--    Se REEMPLAZA el índice en vez de agregar otro: misma clave, mismo nombre,
--    12 bytes más por fila (14 MB en total) y una tabla caliente que no gana un
--    cuarto índice que mantener en cada corrida del motor.
--    `estado` va en el mismo `INCLUDE` porque paga dos veces: el CTE
--    `con_amenaza` de `cobertura_red` agrupa por `tramo_id` contando
--    `estado <> 'INFO'`, y con `estado` en la fila del índice ese agregado
--    también pasa a ser Index Only Scan sin sort: **3,58 s → 0,11 s**. Sin
--    `estado` hay que ir al heap de 313 MB por cada una de las 249.183 filas.
-- 2. El lado de la evidencia se resolvía recorriendo las 442.338 filas de
--    `amenaza_evidencia` para quedarse con las ~72.000 que cuelgan de una amenaza
--    vigente, y —esto es lo caro— leyendo `detalle` de todas ellas. Medido por
--    partes sobre la misma consulta:
--
--      * el join solo, con `count(*)`                              0,12 s
--      * + los agregados con DISTINCT                              2,33 s
--      * + el `LATERAL` sobre `detalle -> 'fuentes'`               7,49 s
--
--    y tocar `detalle` SIN el `LATERAL` ya cuesta 4,77 s: no es la función
--    generadora, es leer un jsonb de 685 bytes de promedio por fila en un heap de
--    349 MB con `shared_buffers = 128MB`. Un índice parcial sobre "tiene fuentes"
--    no sirve: 306.041 de 442.338 filas tienen el array, así que no filtra nada.
--
--    Lo que sí sirve es un índice CUBRIENTE que lleve `detalle -> 'fuentes'` como
--    clave de expresión: con `fenomeno`, `rol`, `senal` y `aporte` en el `INCLUDE`
--    la consulta entera se resuelve por Index Only Scan y no toca el heap. La
--    expresión ocupa poco (los arrays de fuentes tienen a lo sumo 7 elementos) y
--    el índice queda en 25 MB, contra los 349 MB de heap que dejó de leer. Se
--    probó también la variante NO parcial y sin expresión (reemplazando
--    `ix_amenaza_evidencia_amenaza`) y es PEOR —4,9 a 7,7 s—, así que va como
--    índice nuevo, con el mismo predicado que ya usa
--    `ix_amenaza_evidencia_fenomeno_rol`.
--
-- RESULTADO MEDIDO: 10,6 s → 0,55–2,8 s en la misma consulta, con el mismo
-- resultado (15 filas idénticas, comparadas fila por fila). Un índice no puede
-- cambiar un resultado; la comparación es contra el descuido, no contra el riesgo.
--
-- LO QUE ESTO NO ARREGLA, DICHO EXPLÍCITAMENTE
-- ----------------------------------------------------------------------------
-- Los ~2 s de variación que quedan son los agregados con DISTINCT
-- (`count(DISTINCT amenaza_id)`, `array_agg(DISTINCT senal)`) sobre 71.760 filas:
-- con `work_mem = 4MB` obligan a un `external merge` de 26 MB a disco. Eso no es
-- un índice que falte, es el volumen de `amenazas` (249.183 filas y creciendo
-- ~20.000 por corrida) contra la memoria de trabajo configurada. Cuando moleste,
-- las salidas son subir `work_mem` para esa consulta o acumular el tablero por
-- corrida en vez de recontarlo — y la segunda es una decisión de diseño, porque
-- un tablero acumulado por corrida ya no es "lo vigente ahora".

DROP INDEX IF EXISTS ix_amenazas_tramo_ventana;
CREATE INDEX ix_amenazas_tramo_ventana
    ON amenazas (tramo_id, ventana_horas, calculado_en DESC)
    INCLUDE (id, estado);

comment on index ix_amenazas_tramo_ventana is
    'Amenaza vigente por tramo y ventana. El INCLUDE habilita dos Index Only '
    'Scan: el del DISTINCT ON del tablero fenomeno x rol (4,08 s -> 0,13 s) y el '
    'del agregado por tramo de cobertura_red (3,58 s -> 0,11 s).';

DROP INDEX IF EXISTS ix_amenaza_evidencia_vigente;
CREATE INDEX ix_amenaza_evidencia_vigente
    ON amenaza_evidencia (amenaza_id, (detalle -> 'fuentes'))
    INCLUDE (fenomeno, rol, senal, aporte)
    WHERE fenomeno IS NOT NULL;

comment on index ix_amenaza_evidencia_vigente is
    'Evidencia con fenomeno declarado: cubre el tablero fenomeno x rol por '
    'completo (Index Only Scan, sin tocar el heap de 349 MB). La clave de '
    'expresion `detalle -> ''fuentes''` esta justamente para no destostar el jsonb '
    'entero por fila; parcial a proposito (la variante no parcial mide peor).';
