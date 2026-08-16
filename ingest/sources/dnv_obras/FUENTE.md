# Fuente `dnv_obras` — Obras en ejecución de la DNV (SIG Vial)

**Las obras viales nacionales en curso, como evento `obra` con traza y progresivas oficiales.**

```bash
uv run cli.py run --source dnv_obras [--dry-run]     # 1 GET (~1,2 MB), cada 240 min
```

| | |
|---|---|
| Endpoint | `https://sigvial.vialidad.gob.ar/geoserver/dnv/ows` (WFS 2.0, GeoServer de la DNV) |
| Capa | `dnv:Obras_en_ejecución` — título *"Obras en ejecución 2026"*, abstract *"Obras en ejecución mapa 2026. DNV SIG VIAL"* |
| Auth | ninguna (público, mismo servidor que las anclas de `sources/red_vial/sigvial.py`) |
| Geometría | `MultiLineString` **3D** (lon, lat, altura m), EPSG:4326 |
| Campos | `id_registro` (int, PK de la capa), `distrito`, `ruta`, `id_sigo` (int), `pki`, `pkf` (decimal, km), `obra`, `areas`, `tramo`, `seccion`, `km` (decimal, largo), `tipo_obra`, `tareas_ejec` (siempre NULL), `bbox`, `color_hex` |
| Emisor | Dirección Nacional de Vialidad, SIG Vial (`sigvial@vialidad.gob.ar`) |
| Categoría | `oficial` |
| Escribe en | `observations` → `events` (hecho reportado, tipo `obra`, sin LLM) |
| Verificado | 2026-08-16: 82 features, `DescribeFeatureType` guardado en `muestras/describe_feature_type.xml` |

## Qué tapa

Hasta esta fuente el observatorio sólo se enteraba de un bloqueo cuando ya
estaba pasando (TomTom, DNV estado de rutas, medios). Una obra en ejecución es
un **bloqueo parcial de larga duración conocido de antemano**: la DNV publica
dónde está trabajando, entre qué progresivas y con qué traza. Es la primera
entrada del fenómeno `bloqueo` que no depende de que alguien reporte un corte.

Medido sobre el snapshot del 2026-08-16: 82 obras en 33 códigos de ruta y 19
distritos, con largos de 0,78 km (soterramiento en Posadas) a 295 km
(mantenimiento rutinario RN40 Santa Cruz).

## Qué campos se usan y cómo

| `observations` | Origen | Regla |
|---|---|---|
| `tipo` | fijo | `obra` |
| `ruta` | `ruta` | `'0003'` → `RN3` (mismo parser que las anclas: `sources/siname/mojones.normalizar_cod_ruta`); `'RP 0307'` → `RP307`; códigos alfanuméricos de 4 (`1V09`, `A009`, `A017`) tal cual, porque `red_vial` los guarda con ese mismo código; `'Camino Rural'` → `NULL` |
| `jurisdiccion` | de la ruta | `RN*`/`A*`/`1V*` → `nacional`; `RP*` → `provincial`; sin ruta → NULL |
| `km_desde` / `km_hasta` | `pki` / `pkf` | tal cual (si vienen invertidas se ordenan; si falta una, queda NULL) |
| `provincia` | `distrito` | el distrito de la DNV lleva el nombre de la provincia; se pasa a mayúscula/minúscula del proyecto (`RIO NEGRO` → `Río Negro`) |
| `causa` | `tipo_obra` | `Autopistas`, `Mantenimiento`, `Pavimentación`, `Puentes`, `Rehabilitación` |
| `descripcion_original` | `obra`, `tipo_obra`, `areas`, `tramo`, `seccion`, `ruta`, `pki`, `pkf`, `distrito`, `id_sigo` | texto armado sólo con campos de la capa |
| `geom` | geometría | la línea, **sin la Z** (misma decisión que `sigvial.ancla_de_feature`: `observations.geom` es 2D en toda la tabla) |
| `id_externo` | `id_registro` | ver "Identidad" |
| `naturaleza_ventana` | fijo | `observada` (ver "Ventana temporal") |
| `ocurrido_desde/hasta`, `publicado_en`, `vigencia_*` | — | **NULL**: la capa no trae ninguna fecha |
| `severidad`, `sentido`, `probabilidad_ocurrencia` | — | NULL: la capa no lo dice |
| `confianza_extraccion` | fijo | 0.95 (JSON estructurado con campos con nombre, sin heurística) |

## Ventana temporal: `observada`, con las fechas en NULL

`DescribeFeatureType` no tiene **ningún** campo de fecha (ni inicio, ni fin
previsto, ni última edición). Lo que sí afirma la capa, en su propio título y
en su nombre, es que estas obras están **en ejecución**: no son proyectos ni
licitaciones. Por eso:

* `naturaleza_ventana = observada`: es lo que la fuente afirma (la obra está en
  curso). Elegir `desconocida` diría que no sabemos si es un anuncio o un
  hecho, y sí lo sabemos; elegir `anunciada` afirmaría un futuro que la capa
  no publica.
* `ocurrido_desde = NULL`, `ocurrido_hasta = NULL`, `publicado_en = NULL`:
  no hay campo del que sacarlos y **no se inventan**. Para el motor un evento
  sin `ocurrido_hasta` cubre toda la ventana (`eventos.piso_solape`), que es
  correcto para una obra en curso.

Consecuencia honesta: esta capa **no llena la celda bloqueo × pronóstico** del
tablero fenómeno×rol. Aporta bloqueos conocidos con anticipación respecto de
un corte puntual, pero como hecho `observada` con rol `reporte`. Para tener
obras *anunciadas* haría falta otra capa (proyectadas / licitadas) con fecha
de inicio, y en este GeoServer no la hay (19 capas, ninguna de obras futuras).

## Identidad

`id_externo = id_registro` ⇒ `clave_estable = dnv_obras:<id_registro>`.

`id_registro` es la clave primaria de la capa (el `gml:id` es
`Obras_en_ejecución.<id_registro>` y es el único campo con el que GeoServer
acepta paginar). `id_sigo` (el id de la obra en el SIGO de la DNV) es más
"oficial" pero **no es único**: 44 valores para 82 features, porque una obra
SIGO se publica partida en tramos/secciones (la RN40 de Santa Cruz es una sola
obra 5237 en 7 secciones). Se guarda igual en la descripción.

Riesgo asumido: si la DNV regenera la capa y renumera `id_registro`, las 82
obras se cierran y se vuelven a crear una vez. Es visible en `event_revisiones`
y no rompe nada.

Efecto de la dedup del proyecto (`ruta` + solape km ±15): dos secciones
contiguas de la misma ruta (p. ej. RN34 Jujuy km 1149–1176 y 1176–1197) se
consolidan en UN evento. Es la regla general del observatorio y acá describe
bien la realidad: para el camión es un solo frente de obra.

## Ciclo de vida: snapshot + latido

El runner dedupea documentos por `contenido_hash`, y esta capa cambia poco:
un snapshot idéntico no genera observaciones, y sin observaciones nuevas
`marcar_vencidos` cierra el evento a las 6 h (`vigencia_hasta` NULL y sin
reporte). Una obra que dura meses no puede depender de que la capa cambie.
Por eso la fuente emite **dos documentos por corrida**:

1. **Snapshot** (`…/ows?…typeNames=dnv:Obras_en_ejecución`, ~1,2 MB): la
   `FeatureCollection` con los features ordenados por `id_registro` y **sin
   los campos volátiles de GeoServer** (`timeStamp`, `numberMatched`…), así
   el hash sólo cambia cuando cambia una obra. De acá salen las observaciones.
2. **Latido** (`…#latido`, ~3 KB): `{"fecha_hora": "<AAAA-MM-DDTHH ART>",
   "claves": [...]}`. Nunca genera observaciones. En `persistir_extra`:
   * refresca `ultima_actualizacion` de los eventos activos cuya clave sigue
     en la capa (la DNV los volvió a publicar hoy: eso ES una mención);
   * **reabre** los `vencido` que siguen en la capa (pasa si el scheduler
     estuvo caído más de 6 h);
   * **cierra** (`vencido`, `vigencia_hasta = now()`) los activos que
     desaparecieron de la capa, salvo que la capa venga vacía (0 features:
     se asume falla del servidor y no se cierra nada).
   El snapshot hace lo mismo cuando es nuevo. Como el latido lleva la hora, cada
   corrida deja un documento chico distinto: es el registro de "qué obras
   publicaba la DNV en ese momento", que un backtest puede reconstruir.

Frecuencia **240 min** y no diaria: la regla de vencimiento por silencio es de
6 h y no se toca por una fuente. Con 4 h de cadencia hay una corrida fallida
de margen (a las 8 h se cierra y el siguiente latido reabre el mismo evento).
Son 6 GET de 1,2 MB por día.

## Qué NO afirma el dato

* No dice si la obra corta la calzada, deja un carril o trabaja en banquina.
  Por eso `tipo = obra` (peso 0,10 en `reglas_probabilidad.yaml`, el más bajo
  de los bloqueos) y `severidad` NULL.
* No dice desde cuándo ni hasta cuándo.
* No dice si la obra está activa hoy o parada (una obra "en ejecución" puede
  estar neutralizada).
* `tareas_ejec` está en NULL en las 82 filas.

## Licencia y atribución

Servicio público de la DNV sin términos de uso publicados en el propio
GeoServer. Atribuir como "Dirección Nacional de Vialidad — SIG Vial
(sigvial.vialidad.gob.ar)". Mismo criterio que `SIGVIAL.md`.

## Muestras

* `muestras/obras_count3.json` — `GetFeature&count=3&sortBy=id_registro`
  (registros 1-3, RN3).
* `muestras/obras_bordes.json` — `startIndex=79&count=3` (registros 80-82:
  `A017`, `RP 0307` sin progresivas, `Camino Rural` sin progresivas).
* `muestras/describe_feature_type.xml` — el esquema completo.
