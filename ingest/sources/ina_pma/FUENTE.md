# Fuente `ina_pma` — Precipitación media areal por subcuenca (INA)

`GET https://alerta.ina.gob.ar/geoserver/public2/ows` · WFS **1.0.0** ·
capa `public2:timeseries_areal` · sin credencial · cadencia 720 min.

## Qué es, y qué no es

Es **MEDICIÓN**, como `weather_samples` y `niveles_rio`: `extraer()` devuelve
`[]`, no produce `observations` ni `events`, y **no enciende ninguna señal del
motor**.

No es una versión peor de la lluvia puntual: es **otra cantidad**. Un
pluviómetro dice cuánto llovió *sobre el pluviómetro*; la lámina areal dice
cuánta agua **entró a la cuenca**, que es lo que después baja por el río y llega
a la ruta. Es el forzante de la crecida, no el del agua sobre la calzada. Por
eso convive con `sources/ina/pluviometros.py` en vez de reemplazarlo.

## La lluvia no es argentina; el polígono sí

La vista publica hoy **una sola** variable —`precip_diaria_met`, rotulada
"precipitación diaria 12Z"— y su `fuentes_nombre` es **`cpc`**: el análisis
global de precipitación de la NOAA
(`ftp://ftp.cdc.noaa.gov/Datasets/cpc_global_precip`), que el INA reagrega sobre
**sus** polígonos de subcuenca.

Lo que no se puede replicar desde afuera es la división en cuencas operativas de
la autoridad nacional: qué cuenta como "Salado – cuenca media y alta" lo decide
el INA, no un satélite. **La lluvia, no.** Presentar esto como "dato local que
los satélites globales no tienen" sería falso, y conviene que quede escrito acá
antes de que alguien lo repita en una lámina de venta.

## Llega con dos días de atraso

Medido el 2026-08-21: la ventana disponible era 2026-08-15 → **2026-08-19**, con
`n_obs = 5`. Un dato de anteayer **no anticipa nada a 6-72 h**. El rol es
**condición antecedente** — cuánta agua venía entrando a la cuenca antes del
hecho —, que es un rol real y distinto del de anticipar.

La cadencia es de 720 min por eso: el dato es diario y además viejo, así que
pedirlo más seguido reescribe lo mismo.

## Por qué no enciende una señal

Haría falta un **umbral de lámina areal por cuenca** y no lo publica nadie:
habría que inventarlo. Es la misma razón por la que el caudal observado del INA
entra como serie y no como señal (ver `sources/ina/FUENTE.md`). Queda guardada
para calibrar contra `impactos` el día que haya corpus.

## Cobertura medida (2026-08-21)

| | |
|---|---|
| subcuencas en la capa | 274 |
| con al menos un tramo de `red_vial` | **118** |
| tramos cubiertos | **9.063** de 20.345 (44,5 %) |
| pares en `tramo_subcuenca` | 11.464 |
| láminas por corrida | 1.370 (274 × 5 días) |

Las 156 subcuencas sin ruta argentina adentro son cabeceras de Brasil y Paraguay
(`cuenca rio paranaiba`, 169.242 km²; `cuenca rio Grande`, 145.645; `cuenca rio
Tiete`, 72.446). **No son basura**: son el mismo rol de aguas arriba que
`niveles_rio` (ANA), así que se guardan igual.

## La geometría no viene por acá

La vista trae los 274 polígonos embebidos, pero:

* pedida **con** geometría **no termina** (>300 s, medido 2026-08-21);
* **no acepta `startIndex`** (HTTP 400), así que tampoco se puede paginar.

Por eso se piden los campos **sin `geom`** y el catálogo se carga aparte con
`cli.py subcuencas cargar`, desde `public2:areas_pluvio`: los mismos 274
polígonos, 17,7 MB, **3,2 s**.

El pegamento es `areas_pluvio.sitecode` = `timeseries_areal.area_id`, verificado
el 2026-08-21: cruzan **274 de 274**. **No** es `id_anterior`, que cruza en 4.

Ese mismo rechazo de `startIndex` obliga a WFS **1.0.0** y no 2.0.0: el dialecto
2.0.0 de `core.geoservicios.wfs_getfeature` manda `startIndex` **siempre**,
también en la primera página, y la capa devuelve 400. El 1.0.0 pide
`typeName`/`maxFeatures` de una sola vez, que es lo que este GeoServer acepta.

## La hora que no cierra, dicha en voz alta

La capa rotula la variable "precipitación diaria **12Z**" pero estampa las claves
de `valor` a las **21:00**, y las dos cosas no cierran: 12Z serían las 09:00 ART.

Se interpretan como **hora ART**, que es la convención **verificada** de este
mismo GeoServer para los dicts `valor` (ver `sources/ina/pluviometros.py`, donde
se comprobó contra la API `a5`), y `medido_en` es el **cierre** del día
(`inicio + 24 h`), igual que en los pluviómetros.

Pero la ventana exacta de acumulación quedó **sin resolver**. Para condición
antecedente alcanza; para cualquier cosa que dependa de la hora, no. No se
inventó una corrección: se dejó escrito el desacuerdo.

## `tramo_subcuenca` no tiene fallback por cercanía

Al revés que `tramo_zona_smn` (migración 041), que sí le asigna la zona más
cercana a un tramo que no cae en ninguna. Acá no: un tramo fuera de toda
subcuenca **está** fuera, y darle la más cercana afirmaría que la lluvia de la
cuenca vecina le llega, que es exactamente lo que una divisoria de aguas niega.

## Qué NO afirma

* No afirma lluvia sobre la calzada. Afirma lámina promedio sobre miles de km².
* No afirma que llovió eso en ningún punto: 40 mm de lámina sobre 118.694 km²
  pueden ser 200 mm en un cuarto de la cuenca y 0 en el resto.
* No afirma nada sobre hoy: el último día disponible es de anteayer.
* No es evidencia de ningún evento y no entra al motor.

## Comandos

```bash
cd ingest
uv run cli.py subcuencas cargar [--dry-run]   # el catálogo de polígonos (estático)
uv run cli.py run --source ina_pma [--dry-run]
```
