# OHMC — Observatorio Hidro-Meteorológico de Córdoba

Red de estaciones, radares y WRF del OHMC (UNC · FAMAF/FCEFyN, con Provincia de Córdoba).
Apareció en la **2ª Mesa de Monitoreo Hidroclimático del 19/08/2026**; el contexto y por qué
es la primera fuente que se abre está en `docs/mesa_hidroclimatica_nino_2026.md`.

Implementada el **2026-08-20**: `fuente.py`, migración `113_fuente_ohmc.sql` y fila en
`sources` (`clave = 'ohmc'`, cada 30 min). El relevamiento de abajo se verificó con `curl` el
**2026-08-19** y se reconfirmó contra la API al escribir el scraper.

## Por qué existe

De los seis organismos que expusieron en la Mesa, el OHMC es **el único con cero presencia en
el repo**: INA (`sources/ina`, `sources/ina_pronostico`), CONAE (`sources/conae`), SMN
(`sources/smn*`, `sources/tiepre`), ORSEP (`sources/orsep`) y GloFAS (`sources/inundacion`) ya
están cubiertos. Y no es una red marginal: **467 de sus 471 estaciones están a menos de 25 km
de un tramo de `red_vial`, y 454 a menos de 10 km** (medido con `ST_DWithin` sobre
`geography`). El corredor `c1` (Rosario–Córdoba, RN9) cruza su área de cobertura.

Es **medición**, no hecho reportado: no produce `events`.

## Endpoints verificados

### 1. Estaciones — `estaciones-fe.ohmc.ar` (el que importa)

La web es una SPA; la API está detrás, es **pública, sin token y sin credencial**, bajo
`/api/v1/public`. No hay OpenAPI publicado (`/openapi.json` y `/docs` devuelven el HTML de la
SPA); las rutas se leyeron del bundle JS y se probaron una por una:

| Ruta | Qué devuelve |
|---|---|
| `GET /api/v1/public/mapa?page_size=2000` | catálogo completo + última medición por variable |
| `GET /api/v1/public/estaciones` | el catálogo sin las mediciones |
| `GET /api/v1/public/estaciones/{id}/resumen` | ficha de una estación |
| `GET /api/v1/public/mediciones?station_id=&start=&end=&limit=&variable_ids=` | **serie histórica**, paginada por cursor |
| `GET /api/v1/public/mediciones/estadisticas?station_id=&start=&end=&stats=&bucket=` | agregados por bucket |
| `GET /api/v1/public/cuencas?with_stations=true` | 6 cuencas de Córdoba |
| `GET /api/v1/public/tipo-variables/resolver?texts=` | id de tipo de variable por nombre |

Forma de la respuesta de `/mapa` (recortada):

```
{"updated_at":"2026-08-19T21:40:00Z","count":471,"data":[
  {"station_id":2,"uid":"3905d862-…","id_origen":"30485",
   "nombre":"APRHI - La Lagunilla - Cca. La Cañada",
   "geom":{"type":"Point","coordinates":[-64.405785,-31.538892,603.0]},
   "owner_nombre":"APRHi","network_nombre":"OMIXOM","cuenca_id":1,
   "operativa":true,"presenta_huecos_actualizacion":true,
   "ultima_actualizacion_en":"2026-08-19T21:30:00Z","publica":true,"visible":true,
   "provincia_nombre":"Córdoba","clase_estacion_nombre":"Meteorológica",
   "latest_measurements":[{"variable_id":1,"variable_nombre":"Temperatura @2m",
     "unidades":"ºC","valida_en":"2026-08-19T21:40:00Z","referencia_en":"…",
     "plazo_horas":0,"tipo_valor":"escalar","valor":15.537174948113787}, …]}]}
```

`/mediciones` trae además un `meta` con `has_more` y `next_cursor` (un timestamp, hacia
atrás), y un bloque `filters` que declara `{"publica":true,"visible":true,"forecast":"obs",
"tipo_valor":"escalar"}`. Ese `forecast:"obs"` **no es un parámetro**: mandar `forecast=fcst`
no cambia nada, la respuesta sigue diciendo `obs`. Sólo hay observación, no pronóstico.

**Histórico**: sí. Una consulta al 2026-02-01 devolvió dato con la misma estructura, sin
error. Cuánto más atrás llega no está medido.

### 2. Radares — `radares.ohmc.ar`

`GET /api/v1/radars` (200, JSON) lista los radares con código, título, centro, radio de
imagen y extent — AR7 Paraná, AR8 Anguil, RMA1 Córdoba y otros. Los productos se sirven como
**imagen** (`/api/v1/frames/{id}/image.png`), no como campo consultable: sirve para mirar, no
para derivar una amenaza por tramo. Modo vigilancia a 480 km y tracking de tormentas fueron
anunciados en la Mesa como próximos, no operativos.

### 3. WRF — `wrf.ohmc.ar`

WRF a 4 km, 2 corridas diarias (06Z y 18Z), condiciones de borde de GFS y 4 parametrizaciones;
anunciaron el pase a ICON (13 km) como condiciones iniciales "en las próximas semanas". La
página de localidad expone descargas por variable
(`/pronosticos/CBA/cordoba-capital/A/2026081906/{ppn|ppnaccum|t2|rh2|max_dbz|hail|snow|
riesgos_vientos|mcape|…}/download/`), pero el `HEAD` de esas rutas devuelve **405**: hay que
resolver el método/parámetros antes de suponer que se puede bajar la serie. Por ahora es
material de imagen, no serie por punto.

## Qué trae la red (medido sobre las 471 filas de `/mapa`)

- **471 estaciones, 421 operativas.** 403 en Córdoba y 68 fuera (Buenos Aires 11, Santa Cruz
  10, San Luis 10, Misiones 6, Santa Fe 5, Río Negro 5, Tierra del Fuego 4, y una a tres en
  Chubut, Neuquén, Santiago del Estero, Formosa, Chaco, Corrientes, San Juan); 7 sin provincia.
  Bbox real: lat −54,8 a −22,0 / lon −72,3 a −47,4.
- **Redes de origen**: OMIXOM 334, RHN 59, SINARAME 50, Municipalidad de Córdoba 19, otras
  municipalidades 8, CIRSA 1. **Propietarios**: APRHi 168, MAyG 121, RHN 55, **SMN 40**, UK 34,
  Municipalidad de Córdoba 19, SINARAME 14, EPEC 8.
- **Clases**: meteorológica 205, combinada 99, hidrológica 69, UK 69, ET 19, DSD 10.
- **40 variables distintas**. Las que nos sirven, con cuántas estaciones las publican:
  precipitación 328, ráfaga máxima @2m 262, temperatura @2m 289, humedad relativa 337,
  velocidad y dirección de viento 315, **nivel del agua 94**, **nivel de napa freática 59**,
  **niveles de embalses y diques 42**, **caudal de río 34**. También publican FWI y sus
  subíndices (Drought Code, ISI, DMC, BUI, FFMC) en ~200 estaciones — cruzarlo con
  `sources/fwi` antes de tocar nada.
  **No hay visibilidad**, que es la variable que más falta nos hace para `visibilidad_reducida`.
- **Cadencia**: 10 minutos, confirmada por los timestamps (`21:30`, `21:40`). Pero 334 de las
  471 vienen con `presenta_huecos_actualizacion: true`, o sea que la propia API declara que la
  serie no es continua. **Eso hay que respetarlo, no promediarlo.**

## Mapeo a tablas

**Alcance de la fase 1 (lo implementado): SÓLO variables meteorológicas.** Decidido con el
usuario el 19/08/2026.

Las **variables meteorológicas** van a `weather_samples` con `fuente = 'ohmc'`, clave
`(fuente, lat_r, lon_r, medido_en, emitido_en)`, `es_pronostico = false`, `estacion` con el
`uid` (estable; el `station_id` no lo es entre despliegues), `medido_en = valida_en`. Sólo
entran las cuatro que la tabla ya modela:

| `variable_nombre` | columna | estaciones |
|---|---|---|
| `Precipitacion` | `precipitacion_mm` | 289 |
| `Temperatura @2m` | `temperatura_c` | 289 |
| `Velocidad del Viento Media @2m` | `viento_kmh` | 290 |
| `Velocidad del Viento Máxima (ráfagas) @2m` | `rafaga_kmh` | 262 |

El mapeo es **por nombre y no por `variable_id`**: ese id es por estación (la temperatura de
la estación 2 es la variable 1 y la de la estación 3 es la 2), no un id de tipo de variable.
El punto entra solo a `puntos_clima` por el trigger `tr_weather_samples_punto`.

`Precipitacion` es el **incremento del intervalo**, no un acumulador corrido: verificado
contra `/mediciones` (estación 2, 01→06/08/2026), donde los únicos valores no nulos son tres
tildes de 0,2 mm sueltos. Importa porque `core/probabilidad.py` hace `sum(precipitacion_mm)`
sobre la ventana: un acumulador diario se sumaría 144 veces por día. La variable
`Precipitación 0-23:59 ARG` (19 estaciones) **sí** es un acumulado, y por eso queda afuera.

### `emitido_en = medido_en + 10 min`

`referencia_en` viene **siempre igual a `valida_en`** (6.348 de 6.348 mediciones,
`plazo_horas: 0`; medido el 20/08/2026), así que usarlo como `emitido_en` marcaría como
PRONÓSTICO el 100 % de las filas: `weather_samples.es_pronostico` es una columna GENERADA,
`medido_en >= emitido_en`. Es la misma trampa que documenta `sources/tiepre/fuente.py`, y se
resuelve igual: la medición válida a la hora H se considera emitida a H + la cadencia de la
red (10 min, la real de OHMC, no el +1 h heredado de tiepre). Así `es_pronostico` es `false`
siempre y la clave queda determinada por el DATO, no por el momento en que se bajó.

### Fase 2 (anotado, no implementado)

- Las **estaciones de nivel, caudal y embalse** no van a `weather_samples`. La tabla que les
  corresponde es `niveles_rio` (que ya tiene `nivel_cm`, `caudal_m3s`, `lluvia_mm`,
  `codigo_estacion`, `geom`), con catálogo en `estaciones_hidro` como el resto. **Queda sin
  decidir** si además llevan fila en `estaciones_hidro` con umbrales: el OHMC no publica
  niveles de alerta/evacuación, así que sin umbral no hay categoría, y **una estación de nivel
  sin umbral publicado es una estación muda**. Se decide cuando toque, no antes.
- El **FWI y sus subíndices** (~200 estaciones) no entran: ya existe `sources/fwi` sobre
  `indices_peligro_fuego`, y cruzarlos es una fase aparte.
- La **napa freática** no tiene tabla y no la necesita todavía. Anotarla, no ingerirla.

Toda variable publicada que el scraper no mapea queda contada y sale en la `nota()` de la
corrida: es cómo nos enteramos de que el OHMC sumó una variable, en vez de descartarla en
silencio para siempre.

## Cadencia propuesta

30 minutos. La fuente actualiza cada 10, pero el dato es medición con hueco declarado y el
motor trabaja en ventanas de 6 h; pedir cada 10 minutos triplicaría las llamadas sin cambiar
ninguna inferencia. Cliente por `core/http.cliente('ohmc')` con su política en
`config/politicas_http.yaml`, como cualquier fuente nueva.

## Licencia

**`reuso_comercial = desconocido`, `redistribucion = desconocido`.** El sitio no publica
términos de uso ni licencia (`ohmc.ar` sólo menciona "Licencia" en el sentido de la
Licenciatura en Hidrometeorología de la UNC), y ni la API ni sus cabeceras declaran nada. Por
la regla del repo, **`desconocido` no es `permitido`**: no se anota nada en
`docs/licencias_fuentes.md` hasta confirmarlo con el organismo.

## Qué NO hacer

1. **No duplicar al SMN.** 40 estaciones tienen `owner_nombre = "SMN"`, y **32 de las 471
   están a menos de 5 km de una posición de la que ya guardamos `smn-tiepre`** (medido contra
   `weather_samples`). Ingerirlas sin filtrar sería contar dos veces el mismo sensor y darle a
   un tramo una "corroboración entre fuentes independientes" que no existe — exactamente lo que
   `core/confianza.py` premia con +0,15.

   **Regla decidida (19/08/2026): se excluyen por `owner_nombre == "SMN"` y gana
   `smn-tiepre`.** El criterio es el DUEÑO del sensor, no la distancia: una estación de otro
   dueño a 200 m de una del SMN es un instrumento distinto, y dos instrumentos distintos que
   coinciden **sí** son corroboración legítima. Tras el filtro quedan 22 posiciones OHMC a
   menos de 5 km de una `smn-tiepre`, todas de la Municipalidad de Córdoba, APRHi, EPEC,
   SINARAME, MAyG y UK: entran a propósito.
2. **No tratar la red como nacional.** 403 de 471 están en Córdoba. Las 68 restantes son
   dispersas y no hacen cobertura de nada; si entran, entran como puntos sueltos.
3. **No rellenar los huecos.** `presenta_huecos_actualizacion` es información, no ruido: una
   estación con huecos que "no reportó" no es una estación que midió cero. El scraper la
   ingiere igual y no interpola nada; un `valor: null` no se escribe. Por la misma razón
   tampoco se exige `operativa`: una estación marcada fuera de servicio que igual publicó una
   medición con hora propia sigue siendo una medición. Lo que sí se respeta es lo que la
   fuente declara público (`publica`/`visible`, el mismo filtro que anuncia su bloque
   `filters`).

   Consecuencia visible: `latest_measurements` trae la ÚLTIMA medición aunque sea de hace
   años (la más vieja ingerida es de 2019-03-08). No es un error: cada fila va a la clave de
   SU propia hora, el upsert es idempotente y el motor sólo lee ventanas recientes.
4. **No usar `radares` ni `wrf` como señal** mientras sigan siendo imagen. Contexto de
   pantalla, si acaso.
5. **No inventar umbrales** para las estaciones de nivel. Sin `nivel_alerta_cm` publicado no
   hay condición categórica, y deducirla de la serie propia sería inferencia nuestra
   disfrazada de dato del organismo.
