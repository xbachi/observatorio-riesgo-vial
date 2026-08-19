# Hidrología del NOA: por qué no hay señal de crecida

> Investigado el 2026-08-19. Todo lo que dice "verificado" se probó contra la
> base real o contra el endpoint en vivo. Lo supuesto está marcado como tal.

## 1. El hueco medido

| dato | valor |
|---|---|
| `estaciones_hidro` en el bbox del NOA (lon −68..−62 / lat −29..−21) | **49**, todas `operador='ina'` |
| de esas, con `nivel_alerta_cm` | **0** |
| origen de las 49 | todas `tabla_origen='sat2'` — ninguna vino por `a5` |
| lecturas vivas de esas 49 | 5.425 filas en `niveles_rio`, 48 estaciones, última de hoy |
| WFS público `public2:estaciones_view` | 1.953 estaciones, **179 en el bbox** |
| a5 `/obs/puntual/estaciones` | 4.672 estaciones, **258 en el bbox**, **0 con `nivel_alerta`** |

La señal `rio_umbral` (`core/probabilidad.py::_leer_niveles_sobre_umbral`) exige
`nivel_alerta_cm IS NOT NULL`. Con 0 umbrales **no puede dispararse en toda la
región**.

## 2. ¿Las filtramos, o el umbral no existe? — resuelto

**No las filtramos: el umbral no existe en la fuente.** Tres verificaciones
independientes, todas sobre endpoints públicos sin token:

1. a5 `/obs/puntual/estaciones`: **0 de 258** del bbox tienen `nivel_alerta`. A
   nivel país sólo 108 de 4.672, y su reparto es geográfico, no técnico: Buenos
   Aires 21, Entre Ríos 23, Corrientes 18, Misiones 10, Santa Fe 13, Formosa 4,
   Chaco 1, Paraguay 8. **Cero en Salta, Jujuy, Tucumán, Santiago del Estero o
   Catamarca.**
2. a5 `/obs/puntual/series?var_id=2`: 109 estaciones con serie de altura en el
   bbox, **0 con umbral**. A nivel país 96 — que es **exactamente lo que ya
   tenemos cargado**. `sources/ina/catalogo.py::series_con_umbral` no pierde
   ninguna.
3. Detalle por serie (Bermejo–Aguas Blancas, Dulce–Río Hondo, Mojotoro–Güemes,
   Pilcomayo–Misión La Paz): `nivel_alerta`, `nivel_evacuacion`,
   `nivel_aguas_bajas` y `cero_ign` en `null`, y `percentiles_ref` vacío.

Y el WFS es peor, no mejor: `estaciones_view` **no tiene ningún campo de
umbral**, así que cargar las 1.953 no podría dar uno ni en principio.

**La causa es estructural, no un bug.** El reporte diario del INA se titula
*"Reporte hidrometeorológico diario de la Cuenca del Plata"*: el mandato de
alerta del organismo **es la Cuenca del Plata**. Las estaciones `sat2` del NOA
son de la red RHN-SAT — telemetría, no servicio de alerta.

## 3. Otros organismos

| organismo | ¿umbral numérico por estación? |
|---|---|
| SSRH / SNIH | **No**, y lo dice explícito: *"Esta NO es una red de alerta contra inundaciones… es una red estadística"*. Sus 28 estaciones del bbox tienen `has_obs = false` |
| DGHyOS (`hidraulica.gob.ar`) | Sí, pero sólo Cuenca del Plata; ninguna del NOA, y el dato es del propio INA |
| Comisión Trinacional del Pilcomayo | **Opera** un SAT con colores, pero **no publica** la tabla de umbrales. Sin CSV ni API |
| COREBE / COBINABE (Bermejo) | Parte diario en PDF no parseable. **No verificado** |
| Provincias (Salta, Tucumán) | No: monitoreo cualitativo; el SAT de Tucumán está propuesto, no vigente |

## 4. Cuánta ruta está expuesta

- Red vial dentro del bbox: **3.623 tramos, 30.997 km, 399 rutas** (18 % de la red).
- A ≤15 km de una de las 49 estaciones: **506 tramos, 4.096 km, 160 rutas**, 11 nacionales.
- Las troncales adentro: **RN9** (185 km, TMDA 7.627) y **RN34** (168 km, TMDA 5.418), más RN66, RN50, RN68, RN38, RN157, RN16, RN40, RN60, RN65.
- 12 estaciones están **sobre la traza** (distancia 0,0 km): Bermejo–Aguas Blancas, Mojotoro–Güemes, Gastona–Atahona RN157, Salí–RP323, Urueña–7 de Abril RN34, San Pedro–Ledesma RN34, entre otras.

## 5. Veredicto: no hay umbral publicado, y el problema real es otro

Buscando el umbral apareció algo más grande. **Las 49 estaciones del NOA no
alimentan NINGUNA señal, ni siquiera la relativa.** `_leer_subidas_rio`
(`core/probabilidad.py` L4500) arranca con `cargar_estaciones_hidro()`, que lee
**el YAML** `config/estaciones_hidro.yaml` — o sea las **8 estaciones de ANA
(Brasil)**. La tabla `estaciones_hidro` no entra a esa señal.

Medido a nivel país, no sólo NOA:

| | |
|---|---|
| estaciones del INA cargadas | **367** |
| con umbral (alimentan `rio_umbral`) | **96** |
| **sin umbral: no alimentan nada** | **271** |
| lecturas de los últimos 30 días | 46.138, de 363 estaciones |

O sea: **271 estaciones midiendo en vivo cuyo dato no llega al motor por ningún
camino.** No es un hueco del NOA: es un hueco de diseño que en el NOA se ve
entero porque ahí el 100 % de las estaciones cae de ese lado.

### Lo que conviene hacer, y no inventa ningún umbral

1. **Enganchar las estaciones sin umbral a una señal relativa** (subida contra
   su propio pasado), que es el mismo mecanismo que ya se usa para ANA. Tienen
   series de 16k–31k registros con frecuencia sub-diaria, y 12 están **sobre la
   ruta** — sin el tiempo de propagación que obliga a estimar en el caso de
   Brasil. Es el arreglo de mayor relación valor/riesgo.
2. Sumar las ~12 estaciones vivas del bbox que hoy no cargamos (visibles sólo
   por a5, no por el WFS).

### Lo que NO hay que hacer

**Derivar un umbral de percentiles y guardarlo en `nivel_alerta_cm`.** Un
percentil no es un umbral oficial: no está referido al cero de la regla y no lo
firmó ningún organismo. Contaminaría la única señal absoluta del motor, que hoy
vale precisamente porque sus dos extremos son números publicados. El precedente
está medido en `sources/ina/catalogo.py` (`SQL_UMBRAL_SOSPECHOSO`): Federación,
con un umbral mal referido, daba **94,8 % de los días "en alerta"**.

### Para cerrarlo de verdad

Pedir formalmente las tablas de umbral a la **Comisión Trinacional del
Pilcomayo** y a **COREBE** (Bermejo): son los dos únicos organismos con un SAT
operativo sobre ríos del bbox. **Supuesto, no verificado**: que esos umbrales
existan escritos por estación — la evidencia es indirecta (partes de prensa que
citan colores sobre alturas concretas), no una publicación.
