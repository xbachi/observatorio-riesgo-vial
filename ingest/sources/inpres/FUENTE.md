# Fuente `inpres` — Últimos sismos determinados por el INPRES

## Endpoint (verificado 2026-08-17)

La tarea original suponía `http://contenidos.inpres.gob.ar/rss/ultimos50.xml`
(alternativa `https://www.inpres.gob.ar/sismologia/xultimos`). **Ninguno de
los dos sirve el dato**, verificado con `curl`:

```
curl -sI http://contenidos.inpres.gob.ar/rss/ultimos50.xml   -> 404
curl -sI https://www.inpres.gob.ar/rss/ultimos50.xml         -> 404
curl -sI https://contenidos.inpres.gob.ar/rss/ultimos50.xml  -> no conecta (timeout)
curl -sI https://www.inpres.gob.ar/sismologia/xultimos       -> 200, pero es HTML
                                                                  con una tabla VACÍA
```

`xultimos` es una página HTML cuya tabla la llena un script de cliente con
`cargarXMLDoc('../mapa/sismos.xml')`. El dato real está ahí:

```
GET https://www.inpres.gob.ar/mapa/sismos.xml
  -> 200, Content-Type: application/xml, ~9 kB
```

Sin API key, sin registro, sin parámetros. Es el endpoint que usa esta fuente.

## Contrato exacto observado (muestra real en `muestras/ultimos50.xml`)

```xml
<lista>
  <item>
    <idSismo>20260817141121</idSismo>   <!-- AAAAMMDDHHMMSS, UTC -->
    <fecha>17/08</fecha>                <!-- dd/mm, SIN año, hora LOCAL -->
    <hora>11:11</hora>                  <!-- HH:MM, hora LOCAL (ART, UTC-3) -->
    <latitud>-31.300</latitud>
    <longitud>-68.350</longitud>
    <prof>106</prof>                    <!-- km -->
    <mg>3.1</mg>
    <prov>SAN JUAN</prov>               <!-- única referencia de lugar; NO trae
                                              "25 km al NE de X" como se esperaba -->
    <link>"../mapa/20260817141121"</link>
    <color_link>000</color_link>        <!-- "f00" = sentido en Arg.; "000" = no -->
  </item>
  ...
</lista>
```

Es **mucho mejor** que lo previsto en la tarea: campos estructurados
(`latitud`/`longitud`/`mg`/`prof` numéricos), no texto libre en `title`/
`description` que hubiera hecho falta parsear con regex.

### `idSismo` es la fuente de tiempo, no `fecha`/`hora`

`fecha`/`hora` no traen año y están en hora **local** (ART). `idSismo` sí trae
año y está en **UTC**: verificado cruzando la misma muestra —
`idSismo=20260817141121` (14:11 UTC) empareja con `fecha=17/08 hora=11:11`
(11:11 ART + 3 h = 14:11 UTC) en decenas de ítems, con un desfasaje de
redondeo de hasta 2-3 min en algunos (el registro de `idSismo` parece tomarse
en un instante levemente distinto al de `fecha`/`hora`). Por eso
`ocurrido_en` se parsea **siempre** de `idSismo`; `fecha`/`hora` se ignoran
como fuente de tiempo (ver `sources/inpres/fuente.py:_ocurrido_en`) — usarlos
hubiera significado inventar el año a partir de "hoy", que es exactamente lo
que CLAUDE.md prohíbe.

### `color_link` -> `sentido`

La leyenda de la página `xultimos` distingue cuatro colores; sólo dos
aparecen en el feed real: `000` (default, "calculado automáticamente") y
`f00`/`#FF0000` ("sismo sentido en territorio argentino"). `sentido` mapea
`color_link ∈ {f00, ff0000}`. El cuarto color de la leyenda (`#2A0000`,
"revisado por un sismólogo") no se vio en la muestra y no lo pide el esquema
de esta migración.

### Cantidad real vs. el nombre "últimos 50"

El feed y la página se llaman "Últimos 50 sismos", pero la muestra real del
2026-08-17 trae **30 ítems**, no 50. Es una ventana móvil del organismo, no
un conteo fijo que este cliente controle: el parser no asume ningún número
mínimo salvo el de sanidad del test (≥ 25, con margen sobre lo observado).

## Por qué esta fuente

Un sismo cerca de la traza de una ruta cordillerana (San Juan, Mendoza,
Salta/Jujuy son las provincias con más actividad en la muestra) puede
justificar un desprendimiento o corte no reportado por ninguna otra fuente.
Es la primera señal de origen geológico del observatorio.

## Qué NO es

**Medición, no hecho reportado ni inferencia.** `extraer()` devuelve siempre
`[]`: esta fuente no genera `observations` ni `events`. Las filas van a la
tabla `sismos` (migración 086). La señal "sismo cerca de un tramo de
`red_vial`" para el motor de probabilidad (`core/probabilidad.py`) es trabajo
posterior, no de esta fuente — hoy no hay `tramo_sismo` ni umbral de
magnitud/distancia definido.

## Mapeo

| Campo `sismos` | De dónde sale |
|---|---|
| `fuente` | `'inpres'` (constante) |
| `id_externo` | `idSismo` tal cual (ya es único: PK natural del feed) |
| `ocurrido_en` | `idSismo` parseado como `AAAAMMDDHHMMSS` UTC (ver arriba) |
| `lat`, `lon` | `latitud`/`longitud`, validados contra una caja gruesa de Sudamérica (`-90..0` / `-180..-30`); fuera de rango se descartan a `NULL`, no se corrige |
| `geom` | `ST_MakePoint(lon, lat)` si las dos coordenadas son válidas, si no `NULL` |
| `magnitud` | `mg` |
| `profundidad_km` | `prof` |
| `lugar` | `prov` tal cual (sólo provincia; no hay descripción más fina) |
| `sentido` | `color_link ∈ {f00, ff0000}` |

## Frecuencia y presupuesto

Cada **15 min** (fila `sources`, `frecuencia_minutos = 15`). Un solo `GET` de
~9 kB por corrida: sin costo apreciable. El upsert es idempotente por
`(fuente, id_externo)` y sólo reescribe si cambió `magnitud`/`profundidad_km`
(un sismo puede revisarse después de calculado automáticamente), así que una
corrida sin novedad no genera escritura.

## Limitaciones

- No hay `<cap:expires>` ni ningún campo de "revisado": no se puede
  distinguir un cálculo automático preliminar de uno revisado por un
  sismólogo salvo por el color `#2A0000`, que no apareció en la muestra.
- `lugar` es sólo el nombre de provincia, no una referencia más fina ("25 km
  al NE de X" que suponía la tarea original no existe en este feed).
- Es una ventana móvil de tamaño no garantizado (30 en la muestra, no 50):
  no hay backfill posible más allá de lo que el feed tenga en el momento de
  la corrida.
- No hay forma de correlacionar el nivel de INPRES con impacto vial: eso es
  trabajo de calibración posterior, con datos que hoy no existen
  (`impactos`, `amenazas`).

## Muestras

`muestras/ultimos50.xml` — real, 30 ítems, bajada el 2026-08-17. El nombre del
archivo sigue la convención pedida (`ultimos50.xml`) aunque el conteo real
observado sea menor; ver arriba.

## Licencia ⚑

INPRES no publica términos de uso ni licencia de datos en el sitio (revisado
`inpres.gob.ar`, pie de página y sección de sismología: sin mención). **No
relevado.** Por prudencia se carga `licencia = NULL` (que en este proyecto
significa "no documentado", no "libre") y `requiere_atribucion = true`, con
atribución "INPRES" en cualquier pantalla que muestre estos datos — todavía no
implementada en `web/`, queda para cuando el dashboard consuma `sismos`.
