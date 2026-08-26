# Módulo Martín: Capas de datos y verbos disponibles

## Capas de consulta

### 1. nivel_rio
**Tabla real:** `niveles_rio` (migración 026)  
**Columnas:** `codigo_estacion`, `nombre_estacion`, `rio`, `nivel_cm`, `lluvia_mm`, `medido_en`, `capturado_en`, `geom`  
**Filtros obligatorios:** Ninguno por código; es una serie abierta  
**Qué NO afirma:** NO son hechos viales. Son mediciones de aguas arriba (ANA Brasil, Paraná/Uruguay/Paraguay). El nivel en cm es local a cada regla de medición; no es comparable entre estaciones. El motor los traduce a riesgo de crecida.

### 2. caudal_rio
**Tabla real:** `niveles_rio`, columna `caudal_m3s`  
**Columnas:** Mismas que `nivel_rio`, pero `caudal_m3s` es **derivado de la curva de descarga**, no medido directo.  
**Filtros obligatorios:** `WHERE caudal_m3s IS NOT NULL` — Existe en **sólo 21 de 458 estaciones**. No es dato universal.  
**Qué NO afirma:** No hay umbral de caudal publicado. La columna sirve para calibración interna; no genera señal del motor.

### 3. lluvia_acumulada
**Tres fuentes, tres significados distintos:**

#### a) Lluvia puntual observada (Open-Meteo + estaciones)
- **Tabla:** `weather_samples` (migración 025, 040)
- **Filtros:** `WHERE es_pronostico = false AND fuente IN ('open-meteo', 'ina-pluviometro', 'era5', 'smn-tiepre')`
- **Columnas:** `lat_r, lon_r, precipitacion_mm, medido_en, fuente`
- **Acumulados:** dependen de `fuente`: 1 h en Open-Meteo/INA/SMN, 24 h en `ina-pluviometro-diario`

#### b) Lluvia puntual INA (39 estaciones, 24 h máximo retenido)
- **Tabla:** `weather_samples` con `fuente = 'ina-pluviometro'`
- **Qué NO puede afirmar:** La vista horaria retiene sólo 24 h. Sin el scheduler corriendo cada 60 min, cada hora se pierde para siempre (es el único dato que no tiene backfill posible).

#### c) Lluvia media areal (PMA)
- **Tabla:** `pma_subcuenca` (migración 121)
- **Columnas:** `sitecode, nombre, area_km2, geom` (polígono de cuenca)
- **Serie en:** tabla `pma_subcuenca_serie` (si existe), acumulado de 12 h/24 h **según la fuente CPC/NOAA**
- **Cobertura:** 118 de 274 subcuencas intersectan `red_vial`; ~44,5% de los 20.345 tramos
- **Qué NO es:** No es lluvia sobre la calzada. Es lluvia promedio sobre un polígono de cuenca. Llega con ~2 días de atraso. **NO enciende ninguna señal del motor** (no hay umbral de lámina areal publicado).

### 4. lluvia_pronostico
**Tabla:** `weather_samples` (migración 025)  
**Filtros obligatorios:** `WHERE es_pronostico = true AND fuente IN ('open-meteo', 'ensemble_clima')`  
**Columnas:** `lat_r, lon_r, precipitacion_mm, medido_en, emitido_en`  
**Retención:** Pronósticos se purgan a 180 días (migración 025); observaciones nunca se borran.  
**Qué NO afirma:** Un pronóstico emitido para una hora que ya pasó sin lluvia **no** significa que no llovió; significa que el pronóstico de hace N horas falló. Es el input del backtest, no validación en vivo.

### 5. alertas_smn
**Tabla real:** `observations` + `events` (fuente `smn_alertas` o `smn_cap`)  
**Filtros obligatorios:** 
- `WHERE tipo_evento = 'alerta_meteorologica'`
- `WHERE estado_evento = 'activo'` (si se consulta estado actual)
- `WHERE naturaleza_ventana = 'anunciada'` o `'pronosticada'`

**Columnas:** Del evento: `tipo, severidad, geom, ocurrido_desde, ocurrido_hasta, zona` (por polígono SMN)  
**Qué NO afirma:** El nivel de alerta (naranja, rojo) NO se traduce directo a "corte de ruta". La severidad es meteorológica (intensidad del fenómeno); el impacto vial depende del fenómeno Y el lugar. Un naranja de lluvia en llanura y otro en cordillera a 3.500 m son afirmaciones distintas.

### 6. estado_rutas
**Tablas reales:** `observations` + `events` (múltiples fuentes viales)  
**Fuentes que lo alimentan:**
- `smn_alertas`, `pasos_gna`, `pasos_ar`, `rutas_ra`, `ruta0`, `vialidad_neuquen`, `vialidad_santa_cruz_agvp`, `vialidad_san_juan`, `vialidad_mendoza`

**Filtros obligatorios:**
- `WHERE estado_evento = 'activo'` (para estado vigente)
- `WHERE tipo_evento IN ('corte_completo', 'trafico_lento', 'demora', 'frontera_cerrada', ...)`
- Algunas fuentes: `WHERE NOT sospechoso` (si disponible; ver `rutas_ra`)

**Qué NO afirma:** 
- Un evento `vencido` o `desmentido` no significa que la ruta esté abierta, significa que **ese reporte específico terminó**.
- Si un evento sale de `amenaza_vigente` pero no de `events`, la ruta puede estar cortada de verdad pero sin reporte fresco en las últimas 6 h.
- La ausencia de un evento en `events` NO prueba que la ruta está abierta (un sistema ciego mira `NULL`).

### 7. amenazas_activas
**Tabla real:** `amenaza_vigente` (migración 129)  
**Filtros obligatorios:**
- `WHERE estado = 'CRITICAL' OR estado = 'WARNING' OR estado = 'WATCH'` (según relevancia)
- `WHERE ventana_horas IN (6, 12, 24, 72, 168)` (cinco ventanas definidas)
- Implícito: última amenaza por `(tramo_id, ventana_horas)` (es la definición de `amenaza_vigente`)

**Columnas:** `tramo_id, ventana_horas, probabilidad, estado, riesgo, calculado_en, composicion, cobertura_degradada`  
**Qué NO afirma:**
- `cobertura_degradada = NULL` NO es lo mismo que `false`. `NULL` significa "no se evaluó". Una amenaza NULL en cobertura se calculó con fuentes ciegas (ver migración 072).
- `probabilidad = NULL` es distinto de `probabilidad = 0`. El NULL significa que ninguna fuente informó una probabilidad real (TomTom es el único).
- **Circulares:** un acierto que coincide con el hecho que figura en su propia evidencia no es predicción verificada.

### 8. cortes_historicos
**Tabla real:** `eventos_historicos` (migración 142) + `observaciones_historicas`  
**NO van a `events` explícitamente** — Son 24.679 + 30.997 filas (bases A/B/C). Cargarlos en `events` multiplicaría su tamaño por 20.  
**Columnas:** `fuente` (A/B/C), `tipo_historico, nivel2_inferido, fecha, provincia, departamento, geom, geo_precision`  
**Filtros obligatorios:**
- `WHERE NOT es_historico` (si existe la columna; usarla para separar set gold)
- `WHERE geo_precision IN ('punto', 'localidad')` si se hace match espacial (el 96% son centroides de localidad; el match no es afirmable)

**Qué NO afirma:**
- La **ausencia** de un evento en estas bases no significa que no ocurrió. Hay sólo positivos.
- `nivel2_inferido` NO calibra — se propagó por localidad, así que calibrar por localidad sobre eso enseña la propagación, no el fenómeno.
- `condicion_origen = 'extraccion_texto'` (283 eventos sobre ~16.500) nunca cuenta como negativo observado. Que sólo el 1,7% de inundaciones haya cortado una ruta es implausible; mide si el redactor escribió la palabra.

---

## Verbos (herramientas del modelo)

### 1. `mostrar_capa(capa: str, filtros?: dict, ventana?: int) -> list`
Devuelve filas de la capa especificada, opcionalmente filtradas.  
**Parámetros:**
- `capa`: una de las 8 arriba listadas
- `filtros` (opcional): dict con restricciones (ej. `{"provincia": "Córdoba"}`, `{"desde": "2026-08-20"}`)
- `ventana` (opcional): para amenazas, 6|12|24|72|168

**Resuelve contra:** La tabla real correspondiente con sus filtros obligatorios ya aplicados.

### 2. `apagar_capa(capa: str) -> bool`
Deja de mostrar una capa. Útil para desambiguar cuando dos capas solapan (ej. dos fuentes de `estado_rutas`).

### 3. `ir_a(ruta: str, km_desde?: float, km_hasta?: float, provincia?: str)`
Enfoca a un tramo específico. Resuelve en `red_vial` por `(ruta, km_desde)`.

### 4. `rango_temporal(desde: ISO8601, hasta?: ISO8601)`
Filtra por ventana temporal. Resuelve contra:
- Para `events`: `ocurrido_desde` (cuando pasó el hecho)
- Para `weather_samples`: `medido_en`
- Para `amenazas_activas`: `calculado_en`

### 5. `comparar(capa_a: str, capa_b: str, region?: str) -> divergencias`
Compara dos capas sobre el mismo espacio. Ej. `comparar("estado_rutas", "amenazas_activas", "Córdoba")`.  
**Resuelve:** Match geográfico por tramo o zona; reporta qué tiene una y no la otra.

### 6. `buscar_estacion(tipo: 'nivel_rio'|'lluvia', nombre?: str, rio?: str) -> list`
Busca una estación específica.  
**Para nivel_rio:** resuelve en `codigo_estacion`, `nombre_estacion`, `rio`  
**Para lluvia:** resuelve en `weather_samples.fuente` + punto geográfico

### 7. `guardar_vista(nombre: str, capa: str, filtros: dict) -> uuid`
Persiste una combinación de capa + filtros como vista reutilizable (stored view en la sesión).

---

## Discrepancias encontradas vs. propuesta

1. **Caudal es raro, no universal:** `caudal_rio` existe sólo en 21 de 458 estaciones. Una consulta que espera caudal en cualquier río va a fallar silenciosamente en 95% de los casos.

2. **Lluvia tiene tres unidades distintas:** `lluvia_acumulada` no es un número. Es 1 h de puntual (Open-Meteo), 1 h (INA), 24 h (INA-diario), o lamina areal en 12/24 h (PMA). Sumarlas multiplica por dos.

3. **PMA NO enciende señal:** No hay umbral de lámina areal publicado. Sirve para calibración, no para decisión operativa. Confundirla con lluvia puntual da amenazas falsas.

4. **Alertas SMN no son cortes:** `alertas_smn` es un pronóstico meteorológico de intensidad en un área grande. Que haya alerta naranja en una zona NO significa que una ruta esté cortada; el impacto depende del terreno.

5. **Eventos históricos son corpus, no operación:** No entran a `events`. Son 32k filas. Cargarlas ahí destruiría toda métrica de anticipación porque `stats` y el motor verían historicos de 1970 como si fueran vigentes.

