# Fuente `ina_pronostico` — INA, pronóstico oficial de nivel de río

**Pronóstico de NIVEL (no de caudal), en las mismas unidades que el umbral
oficial.** `https://alerta.ina.gob.ar/pub/datos` — sin credencial, sin
registro, sin cuota declarada.

```bash
uv run cli.py run --source ina_pronostico [--dry-run]   # en vivo, cada 360 min
```

## Por qué esta fuente y no le alcanza con lo que ya hay

El observatorio tenía dos mitades de la crecida y les faltaba la tercera:

| | Qué mide | Unidad | Umbral |
|---|---|---|---|
| `ina` (observado) | Nivel MEDIDO en el punto | cm, contra el cero de la regla | **Oficial** (`nivel_alerta`/`nivel_evacuacion`) |
| `inundacion` (GloFAS) | Caudal PRONOSTICADO | m³/s | Ninguno: la API no lo publica |
| `ina_pronostico` (esta) | Nivel PRONOSTICADO | cm, mismo cero que `ina` | **Oficial**, el mismo umbral |

GloFAS pronostica pero no puede compararse contra un umbral porque no hay
curva caudal→nivel del cruce; el INA observado tiene umbral pero no anticipa.
El pronóstico del propio INA es el único que junta las dos cosas: **estima el
futuro en la misma vara con la que el organismo define la alerta**. Es la
señal `pronostico OFICIAL ARGENTINO` que `reglas_probabilidad.yaml` dejó
anotada como pendiente en el bloque `rio_umbral` ("Cuando llegue el
pronóstico del INA es un bloque nuevo con su propio peso").

## Qué NO es

- **No es la observación.** `sources/ina/FUENTE.md` (`/a5/obs/puntual/...`)
  sigue siendo la fuente del nivel YA MEDIDO. Esta fuente habla de
  `/pub/datos/seriesProno` y `/pub/datos/datosProno`, un catálogo y un
  servicio **distintos** dentro del mismo dominio `alerta.ina.gob.ar`, sin
  relación de ids con el de `a5` (ver más abajo).
- **No es GloFAS.** `sources/inundacion` sigue siendo el pronóstico de
  *caudal*. Las dos series conviven sin mezclarse: distinta tabla, distinta
  unidad, distinto rol.
- **No genera `observations` ni `events`.** Es medición (capa predicha),
  mismo criterio que `weather_samples`/`niveles_rio`/`pronostico_caudal`.

## Contrato verificado en vivo el 2026-08-17

```
GET  https://alerta.ina.gob.ar/pub/datos/seriesProno?format=json
     -> {"requestHeader", "responseHeader", "data": [...]}   82 filas, 31 KB

POST https://alerta.ina.gob.ar/pub/datos/datosProno
     form-encoded: request=datosProno&timeStart=YYYY-MM-DD&timeEnd=YYYY-MM-DD
                   &seriesId=<id>&format=json&calId=<id>
     -> {"requestHeader", "responseHeader", "data": [...]}
```

Los dos envelopes observados son siempre `data` (no `series`/`results`/
`forecast`/`values`, que era la hipótesis de partida de esta tarea). El
parser (`_lista_de`, en `fuente.py`) prueba esas cinco claves en orden de
todos modos, defensivo y sin costo: otros productos del mismo GeoServer INA sí
cambian de forma entre sí (`sources/ina/wfs.py` usa `features`).

### `seriesProno`: catálogo de series pronosticadas

Una fila por `(estación, variable, calibración)`. Campos relevantes:
`seriesid`, `sitecode` (= id de estación), `estacion_nombre`, `varid`,
`var_nombre`, `calid`, `cal_name`, `forecastdate` (última corrida del
modelo). **No trae `lat`/`lon`**: eso sale del `responseHeader` de
`datosProno`.

### `datosProno`: la serie de una calibración concreta

`responseHeader` trae `estacion_id`, `estacion_nombre`, `lat`, `lon`,
`unit_abrev` (`"m"` en todo lo verificado), `calid`, `forecastdate`. `data`
es una lista de `{prono_id, timestart, timeend, valor}`, con
**`timestart == timeend` siempre**: son puntos, no acumulados de un período.

### Zona horaria

`forecastdate`/`timestart`/`timeend` NO traen offset. `creationTime` (mismo
payload) SÍ lo trae y coincide en el reloj con `responseTimestamp` (sin
offset): verificado que `responseTimestamp = "2026-08-17T14:55:44"` y
`creationTime = "2026-08-17T14:55:44-03:00"` describen el mismo instante. Se
interpretan como ART (`UTC-3`, sin horario de verano desde 2009) y se guardan
en UTC — mismo criterio que `sources/ana` y que los pluviómetros del INA.

## La corrección al plan original: el join NO es por `serie_id`

La tarea asumía que el pronóstico se podía unir a `estaciones_hidro` por
`estaciones_hidro.serie_id` (el id de la serie OBSERVADA de altura
instantánea, catálogo `a5`, migración 047). **Es falso, verificado en vivo**:
son dos espacios de ids distintos del mismo organismo.

```
Estación 19 (Corrientes):
  estaciones_hidro.serie_id  = 19     (catálogo a5, observado)
  seriesProno.seriesid       = 1540   (catálogo /pub/gui, pronóstico)
```

Lo que SÍ coincide, verificado con dos endpoints cruzados (`seriesProno.
sitecode` y `datosProno.responseHeader.estacion_id`, ambos = 19 para
Corrientes): **el código de ESTACIÓN**, que es literalmente
`estaciones_hidro.codigo`. Por eso `pronostico_nivel.estacion` guarda el
`sitecode`/`estacion_id` COMO TEXTO, y el join estación↔tramo que necesita la
señal `rio_pronostico` es:

```sql
JOIN estaciones_hidro e ON e.operador = 'ina' AND e.codigo = pronostico_nivel.estacion
```

el mismo criterio geométrico (`ST_DWithin` contra `red_vial`, radio 15 km)
que ya usa `rio_umbral` — ver `core/probabilidad._leer_pronostico_nivel_por_tramo`.

## Por qué `var_id = 2` y no las otras

El catálogo de pronóstico publica, para el litoral, hasta cinco variables por
estación: `2` altura hidrométrica (puntual), `36` marea meteorológica, `39`
media diaria, `40` caudal medio diario, `67` media semanal. **Sólo la 2 es
comparable directo contra `estaciones_hidro.nivel_alerta_cm`**, que sale de
la misma variable en su versión OBSERVADA (`sources/ina/catalogo.py:
VAR_ALTURA = 2`). Promediar (39, 67) subestima sistemáticamente el pico que
cruza el umbral; la marea (36) y el caudal (40) son otra magnitud. Se
descartan sin inventar una conversión.

Consecuencia medida: de las 96 estaciones con umbral oficial, sólo **18**
publican pronóstico de altura puntual (`var_id=2`) el día de la verificación
— **23 combinaciones `(sitecode, calId)`**, porque San Nicolás, Ramallo,
Paraná-Rosario, Paraná-Villa Constitución y Paraná Las Palmas-Zárate publican
**dos calibraciones** cada una. Presupuesto de la corrida: **1 GET + 23
POST**. Estaciones cubiertas: Corrientes, Barranqueras, Goya, Reconquista,
La Paz, Paraná, Santa Fe, Rosario, San Nicolás, Ramallo, Campana, Escobar,
San Fernando, Puerto Pilcomayo, Puerto Formosa, Paraná-Rosario,
Paraná-Villa Constitución, Paraná Las Palmas-Zárate. Es el litoral del
Paraná/Paraguay medio y bajo; el Uruguay y el NOA no tienen pronóstico
oficial de altura puntual publicado hoy en este servicio.

## El ensamble: más de un valor por instante

`datosProno` puede traer varios `valor` para el mismo `timestart`
(verificado: Corrientes/calId=289 trae 3 valores por cada semana
pronosticada — no son horas distintas, son calibraciones/miembros del mismo
instante). El schema de `pronostico_nivel` guarda un solo `valor` por
`(serie_id, emitido_en, valido_en)`: se colapsa al **MÁXIMO**, mismo criterio
conservador que usa `core/probabilidad._leer_crecidas_pronosticadas` con el
pico de GloFAS dentro de la ventana. Para una señal que compara contra un
umbral, importa el peor escenario del ensamble, no el promedio.

## Dos calibraciones, una limitación conocida

San Nicolás y Ramallo (y las tres estaciones del delta de arriba) publican
**dos** `calId` para la misma `seriesid`: uno reciente (`regre_delta_
vcons_snico`/similares, corre cada pocas horas) y uno visto **desactualizado**
en la verificación (`288_ajuste_salidas`, última corrida 2026-06-26, casi dos
meses antes de la verificación). La `UNIQUE (serie_id, emitido_en, valido_en)`
de la migración 088 **no incluye `cal_id`**: si dos calibraciones de la misma
`seriesid` emitieran en el mismo instante un valor para el mismo `valido_en`,
la segunda pisaría a la primera. No se vio en la verificación (las
calibraciones múltiples observadas emiten en momentos distintos), pero el
hueco es real y queda anotado en vez de escondido.

## Presupuesto y frecuencia

`frecuencia_minutos = 360` (6 h, migración 088): el modelo semanal
(`tabprono_central`) no cambia más rápido que eso, y las calibraciones
horarias igual se releen enteras en cada corrida (upsert idempotente, no hay
forma de pedir "sólo lo nuevo"). 1 GET + 23 POST por corrida, ~4 corridas/día
= ~96 requests/día contra un servicio sin cuota declarada.

## Muestras

`muestras/seriesProno.json` — recorte real del 2026-08-17: las 23 filas
`var_id=2` que matchean con una estación con umbral, más 6 filas de otras
variables/estaciones para mostrar lo que el filtro descarta.

`muestras/datosProno_1540.json` — Corrientes, calId=289 (`tabprono_central`),
real, resolución semanal, ensamble de 3 valores por semana.

`muestras/datosProno_3414_442.json` — San Nicolás, calId=442
(`regre_delta_vcons_snico`), real, recortado a 2 instantes (6 filas) de una
serie horaria con ensamble de 3 miembros por hora.

`muestras/datosProno_sintetico_envelope_series.json` — **SINTÉTICO**, no
bajado en vivo. Existe sólo para probar que el parser no se rompe si el envelope
llegara algún día bajo la clave `series` en vez de `data` (el contrato
verificado usa siempre `data`, pero otro producto del mismo GeoServer INA
—`sources/ina/wfs.py`— publica bajo `features`, así que no es una hipótesis
gratuita). No se referencia desde ningún comando real.

## Limitaciones

- **Cobertura chica.** 18 de 96 estaciones con umbral tienen pronóstico
  oficial de altura puntual hoy. Las demás (todo el Uruguay, el NOA, la
  mayoría de Corrientes/Misiones) siguen sin anticipación propia del INA; ahí
  la única anticipación hidrológica sigue siendo GloFAS (`inundacion`,
  caudal sin umbral) o `ana` (Brasil, aguas arriba).
- **El horizonte real lo decide el modelo, no el pedido.** Se pide 30 días;
  `tabprono_central` responde con 2 puntos semanales dentro de esa ventana,
  las calibraciones horarias con unos pocos días. No es un error de la
  fuente: cada calibración tiene su propio alcance.
- **Sin período de retorno ni intervalo de confianza declarado del
  ensamble.** A diferencia de GloFAS (que sí publica p25/p75 con nombre), acá
  los 2-3 valores por instante no vienen etiquetados como percentil/miembro/
  mínimo-máximo: se tratan como "un ensamble sin metadatos de dispersión" y
  se colapsan al máximo. Si el INA documenta algún día qué es cada valor,
  esto se puede refinar.
- **`ina_pronostico` no reemplaza a `ina`.** Es una fuente hermana: la
  observación sigue siendo la única fuente de verdad de "qué está pasando
  ahora"; esta fuente es sólo "qué dice el modelo que va a pasar".

## Licencia

Sin licencia declarada por el INA para este servicio, mismo criterio que
`sources/ina/FUENTE.md`: sin credencial, sin registro, se usa razonablemente
y sin redistribuir el crudo.
