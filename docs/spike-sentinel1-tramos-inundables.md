# Spike — ¿un catálogo `tramos_inundables` con dato gratuito?

**Veredicto: viable, con una condición que cambia el diseño.** El dato existe, es gratis, no pide
credencial y se lee en segundos desde una laptop; lo que NO entra es procesar el país de un saque.
El cuello de botella no es la descarga (1,45 MiB para un corredor entero) sino el **cruce
geométrico**, y eso decide la forma del catálogo: se construye **por lotes**, offline, una vez, y no
en cada corrida.

Y una advertencia que tiene que sobrevivir a cualquier refactor: **lo que este catálogo mide es
dónde hubo agua, no dónde se corta la ruta.** Son dos afirmaciones distintas y confundirlas
convierte una capa de contexto en una predicción sin calibrar.

> Todo lo que sigue está **medido**, no estimado. Reproducible con
> `ingest/scripts/spike_sentinel1.py`.

## 0. Por qué el título dice Sentinel-1 y el spike no procesa SAR

La idea entró como "usar Sentinel-1 para ver qué tramos se inundan". Procesar SAR crudo —bajar GRD,
calibrar, filtrar el speckle, umbralizar retrodispersión, corregir el terreno— es un proyecto con
GPU, no un spike. Y no hace falta: hay **productos derivados de agua ya listos**, gratis, hechos
justamente con ese procesamiento.

- **JRC Global Surface Water** v1.4 (2021) — *ocurrencia* de agua superficial 1984–2021 a 30 m,
  derivada de Landsat. Es el **histórico**: contesta "acá hubo agua el 62 % de los meses observados".
  GeoTIFF público en `storage.googleapis.com`, sin credencial, con soporte de `Range`. **Es lo que
  este spike mide.**
- **Copernicus Global Flood Monitoring (GFM)** — ensemble de tres algoritmos sobre Sentinel-1, con
  *observed flood extent* y *exclusion mask*, en near-real-time. Es la **mitad viva**: contesta "hoy
  hay agua acá". Se sirve por GloFAS/EWDS (`ewds.climate.copernicus.eu/api` responde, pero **exige
  registro y clave**), bajo la misma licencia CEMS que ya se relevó para `inundacion`
  (ver `docs/licencias_fuentes.md` §`inundacion`: **sin cláusula NC**, atribución
  *"Generated using Copernicus Emergency Management Service information [Year]"*).
- **Copernicus Data Space (STAC + `pystac-client`) sobre GRD crudo** queda como **plan B** y no se
  midió: no hay razón para pagarlo mientras los derivados contesten la pregunta.

## 1. ¿Corre? ¿Cuánto cuesta el dato?

Sí, y es barato. Medido el 2026-08-20 sobre el AOI por defecto —el bajo del Paraná junto a la RN9
entre Rosario y San Nicolás, `-60,70 -33,70 -60,00 -33,00` (0,7° × 0,7°)—:

| | |
| --- | --- |
| Tesela completa | **64,5 MB** (`occurrence_70W_30S`, 40.000 × 40.000 px) |
| **Bajado de verdad** | **1,45 MiB** en 28 peticiones `Range` |
| Píxeles leídos | 7.840.000 (2.800 × 2.800) |
| Lectura | 2,3 s |
| Poligonización | 0,14 s |
| Cruce contra `red_vial` | 0,7 s |
| **Total** | **≈ 6,5 s** |

El GeoTIFF está tileado en bloques de 256 px, así que `/vsicurl` baja sólo las ventanas que hacen
falta: **1,45 MiB de 64,5 MB, un 2,2 %**. Los bytes están contados de los rangos HTTP que pide GDAL,
no del tamaño del archivo.

**Dependencias**: `rasterio` + `numpy`, agregadas como **grupo opcional** en
`ingest/pyproject.toml` (`[project.optional-dependencies] spike`). No entran a las deps base: la
máquina que corre la ingesta cada 15 minutos no tiene por qué cargar GDAL.

    uv sync --extra spike
    uv run python scripts/spike_sentinel1.py --dry-run

## 2. ¿Hay señal? — el umbral es la perilla, y no está calibrada

`occurrence` es el **porcentaje de observaciones válidas 1984–2021 en que ese píxel tuvo agua**. El
umbral decide qué significa "inundable", y es lo que separa un catálogo útil de una obviedad. Mismo
AOI, mismo raster, tres umbrales:

| Umbral | Polígonos de agua | Tramos de `red_vial` tocados (radio 2.000 m) |
| --- | --- | --- |
| ≥ 90 % (cauce permanente) | 992 | **11** |
| ≥ 50 % (default del script) | 1.658 | **27** |
| ≥ 20 % (hasta una sola temporada) | 4.289 | **38** |

Los 11 del 90 % son el río: no dicen nada que no se sepa. Los 38 del 20 % incluyen bañados que se
llenan una vez por década. **El 50 % es una elección arbitraria y así está declarada en el código.**
Calibrar esa perilla es exactamente el trabajo que este spike no hace, y para el que existe
`impactos`: contra qué tramos se cortaron de verdad.

Los tramos que salen tienen sentido geográfico —RP21 (que corre pegada al Paraná), RP10S, RN188,
RN9 km 240–260—, lo cual es un chequeo de sanidad, **no una validación**.

Detalle que no se puede aflojar: en GSW el valor **255 es "sin observaciones", y no es 0**. Un píxel
sin dato no es tierra firme. El script lo excluye de la máscara en vez de contarlo como seco.

## 3. Lo que rompe: el cruce, no la descarga

Con un AOI grande —`-62 -35 -58 -30`, 4° × 5°, Santa Fe / Entre Ríos / bajo Delta—:

| | |
| --- | --- |
| Bajado | 24,24 MiB en 575 peticiones |
| Píxeles | 320.000.000 |
| Lectura + poligonización | ≈ 61 s |
| Polígonos de agua | **41.657** |
| Cruce en **una sola** consulta | ❌ **`statement_timeout` (30 s)** |
| Cruce **por lotes** de 2.000 | ✅ 14,45 s → **838 tramos** |

El `ALTER DATABASE observatorio SET statement_timeout = '30s'` es el cinturón del proyecto y el
spike **no lo levanta**: `core.probabilidad.reconstruir_match` es la única excepción legítima. Que
el cruce no entre es un **resultado**, no un fallo del script.

**Una hipótesis que se midió y salió mal, y por eso queda escrita:** se probó disolver los polígonos
contiguos antes del cruce (`ST_Union` + `ST_Dump`, opción `--disolver`), esperando bajar el conteo un
orden de magnitud. Bajó de **41.657 a 41.613: un 0,1 %**. Los polígonos del Delta no son fragmentos
contiguos de una misma mancha sino **lagunas genuinamente separadas**, y disolver no tiene nada que
unir. La opción quedó en el script con el número al lado para que nadie vuelva a intentarlo.

Lo que sí funciona es **trocear** (`--lote N`, default 2.000 polígonos por consulta). No reduce el
trabajo total —lo parte en consultas que entran bajo el timeout—, y ese total es el número que
dimensiona el catálogo nacional: con lotes de 2.000, el mismo AOI de 4° × 5° **cruza entero en
14,45 s** y devuelve **838 tramos**. O sea que a esta escala el cuello no es el tiempo sino el
**tamaño de la consulta**: 41.657 polígonos contra 20.345 tramos no entran en una sola.

Ese AOI son 20 grados² de los ~230 que cubren el territorio continental. Extrapolando linealmente
—**estimación, no medición**— el barrido nacional queda en el orden de **15 min de lectura + 3 min
de cruce**, con ~280 MiB bajados. Es un rato de laptop una vez, no un job.

## 4. Qué implica para el diseño

1. **Es un catálogo estático, no una fuente.** Se construye una vez, offline, por lotes, igual que
   `red_vial`, `mojones_km` o `volcanes`. No entra al scheduler y no produce `events`.
2. **La mitad histórica (JRC) y la mitad viva (GFM) son dos cosas distintas** y no se mezclan.
   La primera es un catálogo; la segunda, si algún día se ingiere, sería una **medición** —capa
   `weather_samples`/`niveles_rio`, no `events`—. Este spike sólo mide la primera.
3. **Es CONTEXTO, no una señal del motor**, por el mismo criterio que `servicios_emergencia`
   (migración 110): contesta "este tramo está en zona que se inunda", que es una propiedad del
   terreno, no la probabilidad de que hoy se corte. Meterlo al motor como señal sería inventar una
   tasa base a partir de un umbral arbitrario. Su lugar natural es **modular** una señal de crecida
   ya existente, y eso exige calibrar contra `impactos` primero.
4. **`LARGO_TRAMO_KM` no se toca** — el catálogo se ancla a los 20.345 tramos que ya existen.
5. **La ambigüedad de `ruta` provincial ya muerde acá**: los tramos que salen son mayoritariamente
   `RP21`, `RP10S`, `RP26`, y `ruta` no incluye la provincia (ver CLAUDE.md y
   `docs/independencia_siname.md` §4). El catálogo se indexa por **`tramo_id`**, nunca por
   `(ruta, km_desde)`.

## 5. Esquema propuesto (sin migración todavía)

```sql
-- NO se crea en este spike. Queda escrito para que la discusión sea sobre algo
-- concreto. Es un CATALOGO derivado, reconstruible: se puede borrar y rehacer.
CREATE TABLE tramos_inundables (
    tramo_id        bigint PRIMARY KEY REFERENCES red_vial(id) ON DELETE CASCADE,
    -- Qué producto y con qué perilla. Sin esto, dos reconstrucciones con
    -- umbrales distintos son indistinguibles y el catálogo deja de significar
    -- nada.
    fuente          text NOT NULL,        -- 'jrc_gsw_v1_4_2021' | 'cems_gfm'
    umbral          integer NOT NULL,     -- % de ocurrencia usado
    radio_m         integer NOT NULL,     -- el mismo `radio_geom_m` del proyecto
    -- La magnitud. `ocurrencia_max` es el % del píxel de agua más "mojado"
    -- dentro del radio; `poligonos` es de cuántas manchas distintas se trata.
    ocurrencia_max  smallint NOT NULL CHECK (ocurrencia_max BETWEEN 0 AND 100),
    poligonos       integer NOT NULL,
    distancia_min_m double precision,     -- al agua más cercana; NULL = no medido
    -- Cuándo se reconstruyó ESTE catálogo (transaction time), distinto del
    -- período que el producto cubre (valid time). No son lo mismo y el JRC lo
    -- vuelve obvio: dato de 1984–2021, cargado en 2026.
    periodo_desde   date NOT NULL,
    periodo_hasta   date NOT NULL,
    calculado_en    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON tramos_inundables (fuente, umbral);
```

Lo que **no** lleva: ninguna probabilidad, ningún estado, ninguna FK a `events` ni a `amenazas`.
Es una propiedad del terreno.

## 6. Qué falta antes de proponer la migración

1. **Calibrar el umbral contra `impactos`.** Sin eso, `tramos_inundables` es una lista de tramos
   cerca del agua y no un catálogo de riesgo. Es la misma condición que separa los umbrales
   patagónicos del SMN del resto del país.
2. **Correr el barrido nacional completo** con `--lote` (12 teselas de 10° cubren Argentina). El
   costo escala con los polígonos, no con los bytes, y la estimación del §3 (≈15 min + 3 min) es
   extrapolación lineal de un AOI: hay que medirla, no darla por buena.
3. **Decidir si la mitad viva entra.** GFM exige credencial en EWDS y esa gestión no está hecha; la
   licencia sí está resuelta (CEMS, sin NC, con atribución).
4. **Confirmar la latencia de publicación de GFM** — no se midió acá, y es lo único que decide si la
   mitad viva sirve para operar o sólo para el histórico.

## Fuentes citadas

- Repo: `ingest/scripts/spike_sentinel1.py`, `ingest/pyproject.toml` (`[project.optional-dependencies] spike`),
  `docs/licencias_fuentes.md` (fila `inundacion`), `docs/spike-nowcasting-pysteps.md` (el molde),
  `db/migrations/110_servicios_emergencia.sql` (el precedente de "contexto, no motor").
- [JRC Global Surface Water — Data & downloads](https://global-surface-water.appspot.com/download)
  · tesela medida: `https://storage.googleapis.com/global-surface-water/downloads2021/occurrence/occurrence_70W_30Sv1_4_2021.tif`
- [Copernicus Global Flood Monitoring (GFM)](https://global-flood.emergency.copernicus.eu/)
- [CEMS Early Warning Data Store (EWDS)](https://ewds.climate.copernicus.eu/)
- [Copernicus Data Space Ecosystem — STAC](https://dataspace.copernicus.eu/) (plan B, no medido)
