# Santa Cruz — AGVP (parte de transitabilidad)

## Qué se ingiere y por qué NO el PDF

La AGVP publica tres cosas del mismo dato, y **no dicen lo mismo**:

| Canal | Frescura medida 2026-08-21 | Geometría | Estructura |
|---|---|---|---|
| `agvp.gob.ar/PartesDiarios/Partes{Nacionales,Provinciales}.pdf` | parte del **09/08/2026** (12 días viejo) | no | tabla con el número de ruta escrito **en vertical** (`3 ° N c. a N` = R.N. N°3), que `pdfplumber` mezcla |
| `transitabilidad.agvp.gob.ar/visor-parte.php` | — | no | HTML que se llena por JS |
| **`transitabilidad.agvp.gob.ar/api.php`** | parte de **hoy 08:53** | **LineString por tramo** | JSON |

Por eso se ingiere la **API**, no el PDF. Los PDF que el relevamiento proponía como "fuente ideal por URL
fija" estaban 12 días desactualizados en el momento de medirlo, y su tabla es la más difícil de parsear de
las tres. Una URL fija que sirve un documento viejo no es una fuente fresca: es una fuente vieja con URL fija.

## Endpoints (sin credencial, sin CSRF para lo público)

```
GET api.php?cmd=partes-publico              → [{id_parte, id_distrito, fecha, habilitado, distrito_nombre}]
GET api.php?cmd=mapa/total-geojson          → FeatureCollection, 1 feature por tramo, LineString
GET api.php?cmd=consulta-parte&id=<n>       → {parte:{...}, tramos:[...]}   (detalle por distrito)
GET api.php?cmd=listado-estados-transitabilidad → catálogo de estados
```

`admin/*` devuelve `401 Sesión expirada`: **el histórico existe del lado del servidor pero no es público.**
No se intenta rodearlo.

## Por qué la geometría cambia todo

Es la **primera fuente vial provincial que publica la traza del tramo afectado**. Todas las demás dicen
"Emp. R.P. N°43 - Emp. R.N. N°281" y hay que adivinar dónde cae eso. Acá la observación sale con
`geom_wkt` (LINESTRING) y el match contra `red_vial` lo resuelve el trigger `tr_observations_match_*`
con `ST_DWithin` sobre `geography`, sin adivinar km ni geocodificar nombres.

Consecuencia importante: **`km_desde`/`km_hasta` quedan en `NULL`**. El JSON trae `km` = **longitud** del
tramo (`"103.00"`), no su progresiva. Es la misma trampa que en Neuquén y se resuelve igual: no se inventa.

## Vocabulario de estados (catálogo del propio servicio)
`Transitable` · `Transitable con Precaución` · `Transitable con Extrema Precaución` · `Intransitable` ·
`Corte Total` · `Sin Datos`.

**`Sin Datos` es abstención, no estado del camino**: no produce observación. Medido el 2026-08-21: 25 de
167 tramos estaban en `Sin Datos`, así que tratarlo como "transitable" habría afirmado que 25 tramos
patagónicos estaban bien cuando nadie los había mirado.

## Nombres de ruta
`Nac.Nº3` ⇒ `RN3`; `Prov.Nº1` ⇒ `RP1`. El catálogo tiene **duplicados con distinta grafía de pertenencia**
(`Acc. Cuevas` figura como `Provincial` y como `Prov.`), así que la pertenencia se decide por el prefijo
del nombre, que es consistente, y no por el campo `pertenencia`.

Vale la advertencia de CLAUDE.md: `red_vial.ruta` no incluye la provincia, y `RP1` de Santa Cruz comparte
clave con la RP1 de otras 10 provincias. Acá **no importa**, porque el match va por geometría.

## Es snapshot
El servicio publica el estado completo de los 167 tramos de la red que administra. `es_snapshot = True`.

## Cadencia
Los partes por distrito se registran una o dos veces por día, en horarios distintos por distrito (se
vieron 07:50 y 08:53 el mismo día). Se consulta cada **60 min**; el `contenido_hash` descarta los repetidos.

Como el JSON se reserializa para guardarlo, pasa por `core.geoservicios.serializar_estable` ordenando por
`properties.id`: sin eso, dos descargas iguales darían hashes distintos y se repetiría el caso `rutas_ra`.

## Legal
Servicio público del gobierno de Santa Cruz, sin términos publicados y sin robots.txt que lo prohíba.
`reuso_comercial` y `redistribucion` quedan en `desconocido`.
