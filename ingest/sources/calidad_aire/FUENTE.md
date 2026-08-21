# Fuente `calidad_aire` — Aerosoles de CAMS (Open-Meteo)

`GET https://air-quality-api.open-meteo.com/v1/air-quality` · sin credencial ·
cadencia 360 min · cuota `open_meteo`.

## El hueco que cubre

El motor tiene señal de **fuego** (`foco_calor` de VIIRS a ≤20 km, `indice_fuego`
del FWI) y señal de **visibilidad** (estaciones de superficie contra el umbral de
niebla de la OMM, 1.000 m). Lo que **no** tiene es nada que diga si el humo de
ese fuego está llegando a la ruta.

No es un detalle: las quemas del Delta del Paraná cortaron la RN168 y la RN174
**por humo**, no por fuego. El foco estaba a kilómetros; lo que cortó la ruta fue
la pluma.

Y el pronóstico de visibilidad que ya tenemos es ciego a eso: `clima_visibilidad`
sale del campo `visibility` del modelo meteorológico, que diagnostica niebla y
nube. El humo de incendio es un aerosol que transporta **otro** modelo (CAMS) y
no entra en ese diagnóstico.

## Qué ve, medido en la primera corrida (2026-08-21)

206 celdas con foco a ≤50 km, 14.832 lecturas horarias.

| | pico | dónde |
|---|---|---|
| PM2,5 | **54,1** µg/m³ | Chaco (−24,33 / −60,38), donde están los focos |
| polvo | **260,0** µg/m³ | Mendoza (−32,73 / −69,13) |
| AQI europeo | 87 | — |

El pico de polvo en Cuyo es **otro mecanismo** —zonda, no humo— con el mismo
efecto sobre la visibilidad. Que aparezcan los dos por separado es señal de que
la fuente está viendo lo que tiene que ver.

## Por qué NO enciende ninguna señal

Por dos caminos, y los dos se cierran:

1. **Los índices AQI son oficiales pero de SALUD.** `european_aqi` es de la EEA y
   `us_aqi` de la EPA. Un AQI 150 dice que el aire hace mal a la gente, **no** que
   un camión no vea la banquina. Usarlo como umbral vial sería el mismo error de
   categoría que este proyecto evita capa por capa.
2. **Convertir PM2,5 a metros de visibilidad** —que es la unidad en la que el
   motor ya razona, y donde sí hay umbral oficial (OMM, 1.000 m)— se puede con la
   ecuación de Koschmieder, pero necesita una **eficiencia de extinción másica**
   que varía con la humedad y el tipo de aerosol (~3 a 5 m²/g). Elegir un valor
   de ese rango es elegir un número nuestro, y ahí el umbral dejaría de ser
   oficial aunque siguiera diciendo "1.000 m".

Así que entra como **medición**, igual que el caudal del INA y la PMA areal: no
produce `observations` ni `events` y no toca `amenazas`.

## Pero es la única de las tres que tiene cómo encenderse

Las estaciones de superficie que ya ingerimos miden visibilidad **en metros**. El
día que haya suficientes horas con humo sobre una estación, se puede **medir** la
relación PM → visibilidad observada contra nuestros propios datos, y el
coeficiente deja de ser elegido y pasa a ser medido. Ahí el umbral de la OMM
vuelve a ser aplicable sin que pongamos nada.

Eso es trabajo futuro y necesita corpus, igual que todo lo demás.

## Dónde corre, y por qué no en todos lados

Sólo sobre las celdas de `celdas_clima` con un foco de calor a **≤50 km** en las
últimas 24 h. Donde no hay fuego, el aerosol no dice nada que el pronóstico de
visibilidad no diga ya, y pedirlo sería guardar crudo por nada (`raw_documents`
no se borra). Medido: 206 de 2.163 celdas.

El radio es de 50 km y no de los 20 km de `foco_calor` a propósito: esos 20 km
son *"hasta dónde puede llegar la pluma"*, y acá lo que se quiere medir es
justamente si llegó. Pedirlo sólo donde el foco ya dispara la señal dejaría
afuera el caso interesante, que es el humo que viaja.

**Un día sin incendios no es un fallo**: no se pide nada, la corrida queda en `ok`
y la nota lo explica. Un error ahí haría que el cortacircuito pausara la fuente
por buen tiempo.

## Dos cosas del crudo que costaron un bug

El `contenido_snapshot` **no cambia la forma** de la respuesta. El primer intento
la envolvía en un `FeatureCollection` (el patrón de las fuentes WFS) y `parsear`
recibía una estructura que no era la de la API: los 100 puntos se leían como un
solo bloque sin coordenadas y no salía ni una lectura.

Y **no reordena los bloques**. La API los devuelve en el orden en que se
pidieron, y ese orden es el único vínculo con las celdas que viajan en
`metadatos.celdas` — porque la respuesta trae el punto de la grilla del modelo y
no el pedido, igual que en las migraciones 126 y 128. Ordenar por coordenada
daría un hash más estable y rompería la correspondencia.

## Licencia

El dato de CAMS es abierto (Copernicus, sin cláusula NC), pero el **canal** es el
plan gratuito de Open-Meteo, que es de uso no comercial por contrato. En
`sources`, `reuso_comercial = 'prohibido'` describe el canal. Atribución de CAMS
obligatoria. Ver `docs/licencias_fuentes.md`.

## Comandos

```bash
cd ingest
uv run cli.py run --source calidad_aire [--dry-run]
```
