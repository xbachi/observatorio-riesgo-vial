# FUENTE: `fwi` — índice de peligro de incendio del SNMF

El **rol `pronostico`** del fenómeno `fuego`. Con esta fuente, `fuego` pasa a ser el
primer fenómeno del observatorio con los **tres roles de la v3** cubiertos por fuentes
independientes:

| rol | fuente | tabla | qué afirma |
|---|---|---|---|
| `pronostico` | `fwi` (esta) | `indices_peligro_fuego` | qué tan propicias están las condiciones |
| `observacion` | `focos_viirs` | `focos_calor` | un satélite vio un píxel caliente |
| `reporte` | `snmf` | `events` | alguien cargó un incendio |

Relevamiento y decisiones: `db/migrations/052_indice_peligro_fuego.sql`.
Reglas del motor: bloque `fuego` de `ingest/config/reglas_probabilidad.yaml`.

---

## Endpoint

```
https://gis.minseg.gob.ar/server/rest/services/Hosted/indices_kriging/FeatureServer/0/query
```

**Contesta sin token.** Verificado el 2026-08-16 con `curl` anónimo y desde la fuente.
Es la **única capa del portal `minseg` que no depende del permiso institucional**, y por
eso es más robusta que `snmf` o `rutas_ra`: si mañana se cae la credencial, ésta sigue.

Se usa `ClienteSiname` igual que el resto del portal —para no tener dos clientes HTTP
para el mismo host— pero por `get_sin_token()`, y **el cliente anónimo se construye sin
leer el `.env`** (`ClienteSiname(usuario="", password="")`): si la fuente exigiera
credenciales para arrancar sería tan frágil como las otras aunque el servicio no las
pida. Si algún día el portal empieza a exigir token, se reintenta con credencial y queda
dicho en `ingestion_runs.nota`.

### Tamaño

**360 filas exactas: 90 estaciones × 4 días.** No pagina (`maxRecordCount` 2.000). Si
alguna vez devuelve `exceededTransferLimit`, la fuente falla fuerte en vez de guardar
medio dato: paginar es un cambio, no un default.

Costo medido tras la primera corrida: **296 kB** de tabla + índices para 360 filas.
Guardando todas las emisiones son ~130.000 filas/año, del orden de decenas de MB.

---

## El horizonte

`kriggin_date` dice de qué día habla cada fila:

| `kriggin_date` | `dias_antelacion` | qué es |
|---|---|---|
| `Oficial` | 0 | día calculado con la observación del SMN (`fuente = SMN_API`) |
| `pronostico+1` | 1 | pronóstico |
| `pronostico+2` | 2 | pronóstico |
| `pronostico+3` | 3 | pronóstico |

**Ojo con el desfasaje.** La corrida del servicio es de la tarde anterior: el
2026-08-16 el `fecha_calculo` de las 360 filas era del 15 a las 18:06 UTC, y la fila
`Oficial` era **del 15**, no del 16. O sea que **el índice de HOY es `pronostico+1`, no
el `Oficial`**. Por eso la antelación no se toma de `dias_antelacion` sino que el motor
la calcula contra `valido_en` (el mediodía local del día del índice, campo `fecha_` del
servicio, 15:00 UTC = 12:00 ART).

14 de las 90 filas `Oficial` traen `fuente = pronostico+1` y 5 traen `sin reportes`: son
estaciones que no reportaron y cuyo índice se arrastró. Se guarda en `origen_dato` sin
tocarlo.

13 de las 90 estaciones son `tipo = FICTICIA`: puntos que el SNMF agrega para tapar
huecos de la red. Se guarda el tipo porque una clase sostenida por un punto ficticio no
es la misma afirmación que una sostenida por una estación que mide.

---

## La capa publica DOS escalas en las mismas cuatro columnas

Esto es lo que hay que entender antes que nada, y es lo que estuvo mal leído hasta la
migración 058.

La capa publica el **FWI canadiense** (`fwi`) y sus componentes (`ffmc`, `dmc`, `dc`,
`isi`, `bui`), la **clase ya resuelta** en `indice_de_peligro` (1..5), **cuatro números**
en `umbral_0..umbral_3` y un campo `function`.

**`function` no es una variante de calibración: dice QUÉ FUNCIÓN lee esos cuatro
números.** Son dos índices distintos publicados en la misma capa.

### `fun1` — 78 estaciones, escala `fwi_estacion`

Clasifica el **FWI** contra cuatro cortes **propios de cada estación** (76 cuartetos
distintos sobre 78 estaciones en el archivo histórico):

```
LABOULAYE AERO         4,6 / 11,8 / 25,6 / 45,7
VILLA REYNOLDS AERO    4,1 / 12,4 / 25,5 / 42,6
SAN MARTIN            10,4 / 18,9 / 28,8 / 38,7
(otra estación)       23,8 / 36,0 / 53,5 / 77,5
```

Un FWI de 12 es clase 2 en Laboulaye y clase 1 en la última: un umbral nacional
inventado habría sido un error grosero. La regla `clase = 1 + #{umbral_i : fwi >=
umbral_i}` reproduce el `indice_de_peligro` publicado en las **312 filas de `fun1`, con
cero discrepancias**.

### `fun2` — 13 estaciones patagónicas, escala `ffmc_patagonia`

Clasifica el **FFMC**, no el FWI. El cuarteto es **uno solo para las trece**
(`[0, 30, 74, 83]`) y los cuatro números no son cuatro cortes:

| columna | qué es en `fun2` |
|---|---|
| `umbral_2` = 74 | corte de **FFMC**: bajo \| medio |
| `umbral_3` = 83 | corte de **FFMC**: medio \| alto |
| `umbral_1` = 30 | corte de **VIENTO** en km/h (sube la banda media a clase 4) |
| `umbral_0` = 0 | sin uso |

Medido contra el archivo del propio organismo (capa `indices_estaciones`, 1.100.091
filas, consultada **por agregados** con `outStatistics` y `returnCountOnly` — no se bajó
una sola fila, no cuesta disco):

```
ffmc <  74           -> clase 1   :  7.404 / 7.404    (100,00 %)
74 <= ffmc < 83      -> clase 2 o 4, nunca 1 ni 5
ffmc >= 83           -> clase 5   : 51.355 / 51.369   ( 99,97 %)
ffmc <  30           -> clase 1   :    888 /   888    (100,00 %)
ffmc en [30, 74)     -> clase 1   :  6.516 / 6.516    (100,00 %)
```

Los dos últimos renglones son la prueba de que 0 y 30 **no** son cortes de FFMC.
`fun2` **no emite la clase 3 nunca** (0 filas en 67.692).

O sea: **NEUQUÉN AERO en clase 5 con FWI 5,77 es correcto.** El FFMC de esa fila es
83,66 ≥ 83. Lo mirábamos contra la variable equivocada; las "32 discrepancias" de la
migración 052 no eran un dato mal publicado sino una pregunta mal hecha.

### El problema real, que sí era nuestro

Las dos escalas se llaman igual (1..5) y **no significan lo mismo**. Mismo período
(desde 2024-02-07, cuando `fun2` tomó su forma actual):

```
clase 5 de fun1 :  49.000 / 386.452 = 12,68 % de los días
clase 5 de fun2 :  41.578 /  56.510 = 73,58 % de los días
```

La clase 5 de `fun2` se enciende **tres días de cada cuatro, todo el año**. No es
"peligro extremo": es el estado normal de la Patagonia medido con FFMC. Y
`reglas_probabilidad.yaml` le aplicaba el peso de la clase 5 de `fun1` (0,12, el techo
de la señal) porque la columna era la misma. Ése era el origen exacto del aporte de
0,108 sobre los tres tramos de la RN22 en pleno invierno patagónico, y sobre otros 524.

### La homologación

No se recalcula ninguna clase ni se inventa un corte: se traduce una escala publicada a
la otra escala publicada, por **frecuencia** de cada clase en el archivo del organismo.

```
fun1: clase >= 5 = top 12,68 %   |   fun2: clase 5 = top  0,00.. 73,58 %
      clase >= 4 = top 25,57 %   |         clase 4 = top 73,58.. 75,24 %
      clase >= 3 = top 48,01 %   |         clase 2 = top 75,24.. 88,13 %
      clase >= 2 = top 73,09 %   |         clase 1 = top 88,13..100,00 %
```

**La clase 5 de `fun2` (top 73,58 %) es la clase ≥ 2 de `fun1` (top 73,09 %)**, con
medio punto de diferencia. Adentro de esa banda única hay días que en `fun1` serían
clase 5 y días que serían clase 2, y `fun2` no permite distinguirlos. Se toma el **borde
inferior**, que es lo único que se puede afirmar de todas sus filas; el promedio
(equivalente a clase 3) le pondría a tres cuartos de los días del año la probabilidad
del cuarto superior, que es exactamente el sobre-aviso que se está corrigiendo.

```
fun2 clase 1 -> 1        fun2 clase 4 -> 2
fun2 clase 2 -> 1        fun2 clase 5 -> 2
```

Las clases 1 y 2 pesan cero en `reglas_probabilidad.yaml`, y pesan cero por el motivo
que está escrito ahí: *"una señal que se enciende en todos lados no informa nada"*. O
sea que **`fun2` deja de aportar, no porque la descartemos por sospechosa sino porque su
clase más alta equivale a una clase que ya valía cero.** Mismo criterio que el umbral de
Federación en el INA y que las antorchas de Vaca Muerta.

Las columnas quedan así:

| columna | qué guarda |
|---|---|
| `indice_publicado` | la clase del organismo, **tal cual, intocable** |
| `escala` | `fwi_estacion` \| `ffmc_patagonia` \| `NULL` (función no estudiada) |
| `indice_de_peligro` | la clase **en la escala común**, que es la que lee el motor |
| `indice_reproducible` | sólo en `fwi_estacion`; `NULL` en `ffmc_patagonia` |

Para `fun1` las dos clases son idénticas: **312 de 360 filas no cambian ni un valor.**

**Reversible:** si el SNMF alguna vez parte la banda `ffmc >= 83` en tres, la tabla
`HOMOLOGACION` de `fuente.py` cambia y la señal vuelve sola. Nada de esto toca el motor.

### El detector genérico

No hay ninguna lista de estaciones escrita a mano. La vista `escalas_indice_fuego`
contesta con datos y sin ninguna constante elegida a dedo:

```
 funcion |     escala     | estaciones | cuartetos_por_estacion | pct_clase_maxima
---------+----------------+------------+------------------------+------------------
 fun1    | fwi_estacion   |         78 |                   0.87 |             2.24
 fun2    | ffmc_patagonia |         12 |                   0.08 |            41.67
```

Si una función calibra por estación hay ~1 cuarteto por estación; si no calibra hay uno
solo para todas y los cuatro números son otra cosa. La separación entre 0,87 y 0,08 es
de un orden de magnitud, así que no hace falta elegir un umbral. (Un
`cuarteto_compartido` a secas no alcanzaba: entre las 78 estaciones de `fun1` hay pares
que coinciden por redondeo.)

### QUÉ QUEDÓ SIN EXPLICAR

**Qué condición secundaria decide la clase 4.** La banda media (`74 <= ffmc < 83`) sube
a clase 4 cuando `viento >= 30` km/h —el mínimo de viento de las 940 filas de clase 4 es
exactamente 30,00— pero sólo **940 de las 2.130** filas que cumplen esa condición suben;
las otras 1.335 quedan en clase 2. Probado y descartado: `fuente` (SMN_API /
pronóstico+N), `isi` (los mínimos de las dos clases son 3,34 y 3,39), fecha de corte
(la clase 4 aparece recién el 2024-02-07 pero las dos conviven desde entonces).

**No afecta a nada de lo anterior**: la clase 4 es el 1,4 % de `fun2` y su homologación
(2) es la misma que la de la clase 5.

---

## El radio estación → tramo

**60 km**, y el número sale de la propia red, no del gusto: la mediana de distancia entre
una estación y su vecina más cercana es de **120 km** (90 estaciones, medido). 60 km es
"hasta la mitad del camino a la estación de al lado": nunca se afirma peligro más cerca
de otra estación que de la que lo sostiene.

Cobertura medida sobre `red_vial` (20.345 tramos):

```
 25 km ->  3.210 (16 %)      75 km -> 12.156 (60 %)
 50 km ->  7.332 (36 %)     100 km -> 15.865 (78 %)
 60 km ->  9.333 (46 %)     150 km -> 18.955 (93 %)
```

Se elige 46 % de cobertura antes que extrapolar. El 54 % restante **no es "tramo sin
peligro de incendio"**: es tramo sobre el que la red del SNMF no permite afirmar nada,
igual que un tramo sin región no recibe umbral de clima.

La capa se llama `kriging` porque el organismo **sí** interpola entre estaciones, pero lo
que publica son los puntos. Interpolar nosotros sería rehacer su modelo a ojo.

---

## Lo que se relevó y NO se implementó

- **`Hosted/indices_estaciones/FeatureServer/0`**: el mismo índice por estación con
  **1.100.091 filas** de archivo histórico. Bajarla sigue prohibido por disco, y **no
  hizo falta**: la capa soporta `outStatistics`, `groupByFieldsForStatistics` y
  `returnCountOnly`, así que toda la evidencia de la migración 058 (tasas base por
  clase, rangos de cada variable por clase, verificación de la regla de `fun2` sobre
  67.692 filas) se sacó **por agregados, sin traer una sola fila**. Es la forma de
  mirarla también el día que haya que calibrar `peso_por_clase` contra impacto vial
  observado. **No se bajó.**
- **`Hosted/AreasAfectadasIncendios2025V1`**: 25 polígonos de área quemada. Post-mortem.
- **`Hosted/eventos_siname`**: congelada desde 2025-09-18 (ver `sources/snmf/FUENTE.md`).

---

## Qué NO afirma esta fuente

Un índice de peligro alto **no es una ruta cortada**. La cadena es larga y no medimos
ninguno de sus eslabones:

> peligro alto → puede haber ignición → puede haber incendio → puede haber pluma de humo
> → la pluma puede cruzar la traza → la visibilidad puede bajar lo suficiente como para
> cortar

Por eso el techo de la señal es 0,12 (clase 5) y **nunca alcanza WATCH sola**, ni
siquiera corroborada por los otros dos roles (0,12 × 1,40 = 0,168). Las clases 1 y 2
valen cero: son la mitad del país en cualquier día normal y una señal que se enciende en
todos lados no informa nada.

**Ninguno de esos pesos está calibrado**, como el resto de `reglas_probabilidad.yaml`.
