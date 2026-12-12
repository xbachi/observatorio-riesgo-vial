# FUENTE: `smn_cap` — Feeds CAP públicos del SMN (sin token)

## Entrega por lotes

El 12/12/2026 se detectaron 319 referencias. Puede haber más enlaces que en las muestras iniciales. La [verificación de recepción](../../../docs/auditoria-logica/entregas.md) distingue índices, documentos y observaciones. Se priorizan los avisos a corto plazo y se corta el lote cuando el servidor limita la descarga. Ver `config/politicas_http.yaml` para la cadencia y los reintentos.


| | |
|---|---|
| Feeds ingeridos | `ssl.smn.gob.ar/feeds/CAP/rss_alertaCAP_nuevo_2026.xml` (avisos, CAP)<br>`ssl.smn.gob.ar/feeds/CAP/avisocortoplazo/rss_acpCAP.xml` (corto plazo, CAP) |
| Feed relevado y NO ingerido | `ssl.smn.gob.ar/feeds/avisocorto_GeoRSS.xml` — espejo GeoRSS del anterior, ver más abajo |
| Auth | **ninguna**. Los tres feeds relevados responden 200 sin credencial |
| Formato | RSS 2.0 (índice) → CAP 1.2 XML (documento por aviso) |
| Emisor | Servicio Meteorológico Nacional (`smn@smn.gob.ar`) |
| Categoría | `oficial` |
| Escribe en | `observations` → `events` (hecho reportado, **no** medición) |
| Licencia | CC BY 4.0, declarada en el propio `<copyright>` del feed |
| Verificado | 2026-08-17 |

## Por qué esta fuente, que no es la razón obvia

El observatorio ya tiene el SMN por dos caminos: `smn_alertas` (168 zonas,
niveles a 4 días) y `smn_acp` (nowcasting 1-3 h). Esta fuente **no agrega
información nueva**: agrega **resiliencia**.

Hoy 7 fuentes (`smn_alertas`, `smn_acp`, `rutas_ra`, `pasos_ar`, `pasos_gna`,
más las que usan `ClienteSiname` indirectamente) y 2 cargadores de red
(`mojones`, parte de `red_vial`) cuelgan de UN par de credenciales del portal
GIS del Ministerio de Seguridad (`ingest/sources/siname/cliente.py`). Si esa
credencial se cae o se revoca, se pierde **todo** el SMN de una vez, no una
fuente. Los feeds CAP de `ssl.smn.gob.ar` son del SMN directamente, no del
portal del Ministerio, y no piden token: son el único camino a los avisos del
SMN que sobrevive a que `ClienteSiname` deje de funcionar.

Esa es la única razón que justifica esta fuente. Todo lo demás de este
documento es cómo se ingiere sin duplicar lo que ya se sabe.

## Los tres feeds (verificados en vivo, sin credencial)

Relevados primero en frío (11:46, sin avisos de corto plazo vigentes):

```
GET https://ssl.smn.gob.ar/feeds/CAP/rss_alertaCAP_nuevo_2026.xml   -> 200, 40.164 bytes, 58 <item>
GET https://ssl.smn.gob.ar/feeds/CAP/avisocortoplazo/rss_acpCAP.xml -> 200,  1.227 bytes, 1 <item> (centinela)
GET https://ssl.smn.gob.ar/feeds/avisocorto_GeoRSS.xml              -> 200,    972 bytes, 1 <item> (centinela)
```

El primer feed (**"alertas"**, avisos de horas a ~1 día) lista N items por
corrida y cada `<item><link>` apunta a un documento CAP propio: hace falta un
**segundo GET por item**. Los otros dos son "Avisos Meteorológicos a muy
Corto Plazo" (el mismo concepto que cubre `smn_acp`) y, en frío, estaban
vacíos: su único `<item>` es un centinela sin CAP real detrás —

```xml
<item>
  <title>Aviso Meteorologico a muy Corto Plazo</title>
  <link>https://www.smn.gob.ar/rss</link>
  <description>No se han emitido Avisos Meteorologicos a corto plazo en la REPUBLICA ARGENTINA</description>
</item>
```

— el `<link>` no es un XML de `/feeds/CAP/`, así que no hay segundo salto que
hacer. El detector (`es_enlace_cap`) filtra por la FORMA del link (contiene
`/feeds/CAP/` y termina en `.xml`) y no por el texto del centinela, para que
la detección no dependa de una frase que el SMN puede redactar distinto: es
la misma decisión de diseño que `smn_acp` toma con el nivel numérico en vez
del texto (`"Sin datos"` no decide nada, el nivel sí).

**A los pocos minutos apareció un aviso real** (una corrida de prueba con
`--dry-run` lo agarró): tormentas fuertes con lluvias intensas sobre el
noreste de Entre Ríos, emitido a las 14:49 ART. Eso cambió el diseño en un
punto importante — ver la sección siguiente.

### El feed GeoRSS es un espejo, y se decidió NO ingerirlo

Con el aviso real arriba, se pudo comparar el mismo aviso en los dos
dialectos de "corto plazo":

- `rss_acpCAP.xml` (CAP): el `<item><link>` pasó a apuntar a
  `.../avisocortoplazo/2026_08_17_1449_cap_es.xml`, un documento CAP 1.2
  completo (`status`, `msgType=Alert`, `severity=Severe`, `expires`,
  `areaDesc` CON texto esta vez, polígono).
- `avisocorto_GeoRSS.xml`: su `<item><link>` siguió siendo
  `https://www.smn.gob.ar/rss` (el mismo texto "vacío" de antes) **aunque el
  aviso ya existía**: este feed NO enlaza a un CAP, lleva el polígono y la
  fecha SUELTOS adentro del propio `<item>` (`<georss:polygon>`,
  `<dc:date>`), sin envoltorio CAP (nada de `status`/`msgType`/`severity`/
  `expires`). Mismo `dc:date` (`2026-08-17T11:49:00-03:00`, la hora de
  emisión — el CAP usa `14:49` en `sent`, que es la hora en que se
  **redistribuyó** por ese canal; **3 horas de diferencia entre los dos
  relojes del mismo aviso**, otra razón para no mezclarlos) y la misma
  descripción textual ("Entre Ríos: Concordia - Federación - Federal - La
  Paz...").

Es el mismo aviso, con menos estructura y una fecha que no coincide con la
del CAP. Absorberlo exigiría un parser GeoRSS aparte (otro vocabulario XML,
sin `status`/`severity` que mapear) para **cero cobertura nueva** — el costo
que esta fuente existe justamente para evitar. Se decidió no ingerirlo;
`es_enlace_cap` sigue clasificando su `<item>` como centinela (por diseño: no
apunta a un `.xml` bajo `/feeds/CAP/`), así que el runner nunca intenta
tratarlo como un aviso. Queda como candidato a *fallback* si algún día
`rss_acpCAP.xml` deja de servir el CAP real y el GeoRSS sigue andando — no
implementado hoy, ver "Qué quedó frágil".

### Fragilidad anotada: el año en la URL

`rss_alertaCAP_nuevo_2026.xml` lleva el año adentro. No se encontró una forma
sin año (`rss_alertaCAP_nuevo.xml` no fue probada por el propio SMN en su
documentación pública disponible) ni un patrón de rotación documentado. Si el
SMN no publica la URL de 2027 con anticipación, la fuente se queda muda el
1° de enero sin ningún error explícito (el feed simplemente empieza a dar
404, que ya cae en el manejo de "feed caído" de `descargar()` y queda en la
nota de la corrida, así que no rompe la corrida — pero deja de traer nada).
**Queda anotado para revisar en diciembre de 2026.**

## La identidad del aviso: la URL del CAP, no el `identifier`

Se bajaron y parsearon los 58 CAP reales del feed grande. Resultado que
cambió el diseño: **el `identifier` de CAP no es 1:1 con "un aviso"**. Los 58
documentos comparten sólo **3 valores de `identifier`** (uno por corrida de
generación del SMN, cada ~1 segundo de diferencia entre sí):

| `identifier` | documentos | `event` | `severity` |
|---|---|---|---|
| `...2026.08.17.09.09.43` | 18 | Tormentas (14) + Viento Zonda (4) | Moderate |
| `...2026.08.17.09.09.29` | 18 | Nevadas | Moderate (15) / Severe (3) |
| `...2026.08.17.09.09.28` | 22 | Viento | Moderate |

O sea que `identifier` agrupa un **lote de generación** (varios fenómenos,
varias regiones, un polígono por región), no una alerta individual. Usarlo
como `id_externo` habría fusionado 18-22 avisos geográficamente distintos en
un solo evento — el error que `smn_acp` ya advirtió para otro campo (`Nota
Técnica SMN 2022-134` sobre el solapamiento de polígonos).

En cambio **la URL de cada documento CAP es única y estable por avisos**: el
propio SMN la genera con timestamp a nivel de segundo + tipo de fenómeno +
región + número de secuencia (`CAP_20260817090948_Tormenta_Llanura_alertas_alertas_1.xml`).
Es un identificador que la fuente publica (no que nosotros inventamos), así
que:

```
id_externo    = la URL del documento CAP (`<item><link>`, igual al `<guid>` en la muestra)
clave_estable = smn_cap:<esa URL>
```

Es la llave más fuerte de `core.dedup.clave_estable_de_observacion`
(`<fuente>:<id_externo>` publicado por la fuente), y no necesita el
centroide/título que `smn_acp` tuvo que inventar porque su capa no tenía URL
por aviso.

**Costo aceptado, documentado a propósito**: el SMN reemite el mismo tipo de
aviso regional cada ~12 h con `msgType=Update` y una URL nueva (el timestamp
cambia). Con la URL como identidad, cada reemisión es un evento nuevo en vez
de una continuación del mismo hilo — al revés de `shn`, que sí reconstruye el
episodio. No se implementó esa continuidad acá: el rol de esta fuente es
resiliencia, no es la fuente primaria de continuidad (eso ya lo cubre
`smn_alertas`, con `id` estable por zona). Construir el hilo requeriría seguir
`<references>` hasta el `identifier` anterior y no hay tiempo/evidencia
suficiente para hacerlo bien. Costo medido: infla el conteo de `events`
respecto de `smn_alertas`, mismo trade-off que `smn_acp` documenta para su
propio caso ("un ACP por evento").

## La decisión de `linaje_raiz` (migración 067, migración 080 la aplica)

**`smn_cap.linaje_raiz = 'smn_alertas'`.**

Los dos son el SMN describiendo el mismo tipo de aviso (ventanas de horas a
un día; `severity` CAP Moderate/Severe/Extreme del lado de este feed,
Amarillo/Naranja/Rojo del lado del portal GIS): no son dos testigos que
miraron el mundo por separado, son el mismo juicio meteorológico servido por
dos canales. Si algún día una amenaza llega a tener observaciones de las dos
fuentes sobre el mismo tramo, `core/confianza.calcular_confianza` (vía
`core/dedup.confianza_de_filas`, que agrupa por `linaje_raiz`) tiene que
contarlas como **un** testigo, no sumar `bonus_fuente_extra` por eco.

Esto **no contradice** la decisión de la migración 067 de NO linkear
`smn_alertas` con `smn_acp` (organismo igual, producto distinto: 24 h contra
nowcasting). Acá el criterio es otro: `smn_cap` no es un producto nuevo, es
un **canal alternativo** del mismo producto de 24 h que ya publica
`smn_alertas`. Mismo organismo + mismo producto = un testigo. Mismo organismo
+ producto distinto = testigos separados (sigue intacto).

**Aproximación admitida, no resuelta**: `linaje_raiz` vive en `sources`
(una fila por FUENTE), no por observación. Uno de los dos feeds ingeridos
(`FEED_ACP_CAP`, `rss_acpCAP.xml`) es estructuralmente el producto de
`smn_acp` (corto plazo), no el de `smn_alertas` — y a diferencia de la
primera versión de esta sección, **ya hay un caso real**: el aviso de
tormentas fuertes de Entre Ríos del 2026-08-17 entró por ese feed y quedó con
`linaje_raiz = 'smn_alertas'` en vez de `'smn_acp'`, que sería lo correcto.
Es una sola observación, no volumen suficiente para justificar partir el
linaje por feed dentro de la misma fuente (agregaría una columna o una tabla
nueva para un caso). **Eso no se corrige solo** — revisar esta sección si el
volumen de `FEED_ACP_CAP` crece.

En la práctica, hoy esto no tiene efecto de runtime: ninguna de las dos otras
fuentes SMN publica `ruta`/`km` (son polígonos sobre zona/área), y
`core.dedup.son_mismo_evento` exige `ruta` en las dos observaciones para el
camino de fallback — así que un evento de `smn_cap` y uno de `smn_alertas`
nunca se fusionan hoy en el mismo `events.id` (cada fuente tiene su propia
`clave_estable`, con prefijo distinto). El campo queda escrito y correcto
para el día en que la dedup geométrica de polígonos exista, o para una
consulta manual que agrupe por `linaje_raiz` fuera del pipeline.

## Mapeo a `Observacion`

| Campo | De dónde sale |
|---|---|
| `tipo` | de `<event>`, por impacto vial (ver abajo) |
| `severidad` | mapeo directo de `<severity>` CAP (ver abajo). `Unknown` → `None` |
| `causa` | `<event>` (o `<headline>` si falta) |
| `descripcion_original` | cabecera + `<description>` + `<instruction>` si viene |
| `publicado_en` | `<sent>` |
| `ocurrido_desde` / `vigencia_desde` | `<onset>` (si falta, `<sent>`) |
| `ocurrido_hasta` / `vigencia_hasta` | `<expires>` — **CAP sí lo publica**, a diferencia de `smn_acp` |
| `naturaleza_ventana` | de `<certainty>` (ver abajo): `Observed`→`observada`, `Likely/Possible/Unlikely`→`pronosticada`, si no `desconocida` |
| `geom_wkt` | `<polygon>` de `<area>`, `lat,lon` → WKT con swap a `lon lat` |
| `localidad` | `<areaDesc>` si viene no vacío. En el feed de alertas de 24 h vino vacío en el 100% de la muestra (58/58); en el feed de corto plazo el único aviso real visto **sí** lo trajo con texto ("ENTRE RIOS: CONCORDIA - FEDERACION - ...") |
| `ruta`, `km_desde`, `km_hasta`, `provincia` | **siempre `None`**: CAP no publica nada de eso, el cruce con `red_vial` lo hace el motor por geometría |
| `probabilidad_ocurrencia` | **`None`** (sólo TomTom informa una probabilidad real) |
| `extraido_por` | `regla` (parser de XML estructurado, sin LLM) |
| `confianza_extraccion` | **0,95** — mismo criterio que `shn`: campos con nombre, sin heurística de texto salvo el `tipo` (que sigue el mismo criterio ya probado en `sources/smn`) |

### `tipo`: mismo criterio que `sources/smn` y `sources/smn_acp`

`<event>` observado en la muestra real: `Tormentas`, `Nevadas`, `Viento`,
`Viento Zonda`.

1. `viento` (cubre "Viento" y "Viento Zonda" por substring) → `viento_fuerte`.
2. `nieve` / `nevada` → `nieve_hielo`.
3. `niebla` / `visibilidad` / `neblina` → `visibilidad_reducida` (no se vio en
   la muestra, pero es el mismo vocabulario que las otras dos fuentes SMN).
4. `lluvia` / `tormenta` / `precipitac` → `agua_sobre_calzada` **sólo si**
   `<description>` menciona acumulado/anegamiento (`PALABRAS_AGUA`, importada
   tal cual de `sources/smn/fuente.py` para no tener dos vocabularios
   distintos del mismo organismo). Si no, `otro` con la causa cargada.
   Probado con un aviso real: `TORMENTAS FUERTES` con descripción
   `"TORMENTAS FUERTES CON LLUVIAS INTENSAS"` (sin cifra de acumulado) quedó
   en `otro` — el criterio funcionó exactamente como está escrito, no como
   "debería dar `agua_sobre_calzada` porque suena a eso".
5. el resto → `otro`.

### `naturaleza_ventana`: sale de `<certainty>`, no es siempre `pronosticada`

El diseño original asumía `pronosticada` fijo (como `smn_acp`, que es
nowcasting puro). El aviso real de Entre Ríos lo corrigió: vino con
`certainty=Observed` — el SMN afirmando que la tormenta **ya estaba
ocurriendo**, no anticipándola. CAP define `certainty` justo para esto
(`Observed|Likely|Possible|Unlikely|Unknown`), así que se usa:

```
Observed             -> observada
Likely/Possible/Unlikely -> pronosticada
Unknown / ausente     -> desconocida
```

### `severidad`: la escala de CAP ya es casi la nuestra

CAP 1.2 define `severity` en 5 valores con semántica publicada (amenaza a
vida/propiedad): `Extreme` > `Severe` > `Moderate` > `Minor` > `Unknown`.
Nuestro enum (`db/migrations/002_enums.sql`) es `baja|media|alta|critica`, un
ordinal de 4 niveles + ausencia. El mapeo es la identidad ordinal directa:

```
Extreme -> critica
Severe  -> alta
Moderate -> media
Minor   -> baja
Unknown / cualquier otra cosa -> None
```

**No se usa** la tabla de LOGISTICA-APP (`EXTREME→BLOCKING, SEVERE→ATTENTION,
MODERATE→WARNING, MINOR→INFO`): esa es una escala de **impacto en la
circulación** (equivalente más o menos a nuestro modelo de amenazas, no a
`severidad`), y forzarla contra `severidad` inventaría una lectura vial que
CAP no afirma. `severidad` mide qué tan grave dice el organismo que es el
fenómeno, no qué tan cortada queda la ruta — eso lo decide el motor
(`core/probabilidad.py`), no esta fuente.

Medido sobre las 58 alertas reales: 55 `Moderate` / 3 `Severe` (0 `Extreme`,
0 `Minor`, 0 `Unknown`).

### `status` y `msgType`: qué se descarta

- `status` != `Actual` (`Exercise`, `System`, `Test`, `Draft`) → se descarta,
  no genera `Observacion`. No se vio ninguno en la muestra (58/58 `Actual`),
  pero CAP los define y no hay motivo para tratarlos como un aviso real.
- `msgType = Cancel` → se descarta, no genera `Observacion`. Tampoco se vio
  en la muestra (58/58 `Update`). **No cierra el evento que abrió el aviso
  original**: para eso habría que seguir `<references>` hasta el
  `identifier` cancelado, encontrar la observación que generó, y de ahí su
  evento — trabajo de continuidad que esta fuente no hace (ver la sección de
  identidad, arriba). El evento original sigue las reglas generales de
  vencimiento (`vigencia_hasta` / silencio), igual que cualquier otra fuente
  sin hook de cierre propio.

## Cómo se evitan 59 requests por corrida

El feed grande lista 58 items y cada uno exige un segundo GET. El SMN
republica el estado vigente completo en cada refresco del feed (no es un
`since=`), así que bajar los 58 en cada corrida —y de nuevo en la corrida
siguiente, porque siguen ahí— sería exactamente el problema que ya resolvió
`smn_acp` (con `contenido_hash`) y que `medios` acepta pagar (RSS de
volumen bajo, no aplica acá).

La solución usa lo que el proyecto ya tiene: `raw_documents.url` es la URL
del CAP (ver la sección de identidad) y ya está indexado por
`(source_id, capturado_en DESC)` desde la migración 006. `descargar()` abre
su propia conexión (mismo patrón que `sources/shn/fuente.py:_ultimo_metadato`)
y trae las URLs vistas en los últimos 3 días **antes** de pedir nada al CAP;
sólo se baja el segundo salto para las URLs que no están en esa lista.

No hace falta tabla ni estado propio. El costo (2 feeds ingeridos, ver la
sección del GeoRSS más arriba):

- **primera corrida**: 2 GET (índices) + hasta 58-60 GET (todo nuevo).
- **régimen** (nada cambió): 2 GET, 0 al CAP — medido.
- **con novedad**: 2 GET + 1 GET por aviso nuevo (nunca 58 de nuevo, salvo
  que el SMN reemita el lote entero con URLs nuevas, que es exactamente lo
  que corresponde bajar: son documentos nuevos).

Se prefirió esto a filtrar por `pubDate` del RSS: el `identifier` vive
DENTRO del CAP (no se puede usar para dedupear sin bajar el documento,
al revés de lo que parecía posible a primera vista — ver la sección de
identidad) y un cursor por fecha máxima vista es más frágil ante un ítem
que el SMN reordene o reemita con fecha vieja. Comparar contra
`raw_documents.url`, que ya es la fuente de verdad de "qué bajamos", se
auto-repara solo después de cualquier corte del scheduler.

## Frecuencia: 15 minutos

Mismo argumento que `smn_acp`: uno de los dos feeds ingeridos
(`FEED_ACP_CAP`) es el producto de corto plazo (1-3 h), y a 15 minutos
ningún aviso de esa escala se pierde entero. El costo en régimen es
2 GET/corrida (ver arriba), así que la frecuencia no la fija el volumen de
requests, la fija no perderse un aviso corto.

## No crea tabla, no cierra por ausencia

Pipeline estándar (`observations` → `events`), sin `persistir_extra`: a
diferencia de `smn_acp`/`shn`, esta fuente no mantiene un snapshot de "todo
lo vigente" (cada documento CAP es autocontenido, no una foto completa de la
capa), así que no hay "ausencia del snapshot" que cerrar. Un aviso que deja
de aparecer en el feed simplemente deja de generar observaciones nuevas y su
evento vence por las reglas generales de `marcar_vencidos`
(`vigencia_hasta` pasada, o silencio). `msgType=Cancel` tampoco cierra nada
(ver arriba).

## Qué quedó frágil

- **El año en la URL del feed grande** (ver arriba). Revisar en diciembre
  de 2026.
- **El feed GeoRSS es un espejo sin ingerir, y sus fechas no coinciden con
  las del CAP equivalente.** Medido sobre el único aviso real comparado: el
  GeoRSS trae `dc:date=11:49` (la emisión) y el CAP `sent=14:49` (la
  redistribución por ese canal, 3 h después) para EL MISMO aviso. Si algún
  día se decide absorber el GeoRSS como *fallback*, esa discrepancia de reloj
  hay que resolverla antes de usar su fecha para algo.
- **La continuidad entre reemisiones no está resuelta** (ver la sección de
  identidad): cada reemisión de un aviso regional (`msgType=Update`, ~cada
  12 h) es un evento nuevo, no una actualización del mismo. Costo aceptado
  a propósito, documentado, mismo trade-off que `smn_acp`.
- **`msgType=Cancel` no cierra el evento original.** Documentado arriba.
- **`linaje_raiz` fijo en `smn_alertas` para toda la fuente**, aunque el feed
  de corto plazo (`FEED_ACP_CAP`) es conceptualmente el producto de
  `smn_acp`. Aproximación admitida y medida contra un solo aviso real; no
  hay volumen todavía para decidir si ese feed necesita su propio linaje
  (ver la sección de `linaje_raiz`).
- **`naturaleza_ventana` depende de `<certainty>`, un campo de texto libre
  documentado por CAP pero no por el SMN puntualmente**: si el SMN emite un
  valor fuera de los cinco de la especificación, cae en `desconocida` (no en
  un default equivocado), pero es una superficie angosta (un solo aviso real
  visto con `certainty=Observed`).
- **Sin credencial también significa sin SLA.** Nada garantiza que
  `ssl.smn.gob.ar` tenga la disponibilidad del portal GIS institucional; es
  el mismo trade-off que `fwi`/`indices_kriging` aceptan por ser anónimas.

## Muestras

| Archivo | Qué es |
|---|---|
| `rss_alertas_2026-08-17.xml` | **real**, 58 items, feed grande completo |
| `cap_tormentas_2026-08-17.xml` | **real**, un CAP del feed grande (`Tormentas`, `Moderate`, `certainty=Likely`, `areaDesc` vacío) |
| `rss_acp_sin_avisos_2026-08-17.xml` | **real**, feed de corto plazo (CAP), centinela vacío (relevado en frío) |
| `rss_acp_con_aviso_2026-08-17.xml` | **real**, el mismo feed ~1 h después, con un aviso real vigente |
| `cap_acp_avisocortoplazo_2026-08-17.xml` | **real**, el CAP de ese aviso (`TORMENTAS FUERTES`, `Severe`, `msgType=Alert`, `certainty=Observed`, `areaDesc` CON texto, sin `<onset>`) |
| `georss_sin_avisos_2026-08-17.xml` / `georss_con_aviso_2026-08-17.xml` | **real**, el feed GeoRSS NO ingerido, en frío y con el mismo aviso (para ver la discrepancia de fecha documentada arriba) |
| `cap_cancel_SINTETICO.xml` | **SINTÉTICO**, `msgType=Cancel` sobre la estructura real, para probar que no genera observación |
| `cap_poligono_invalido_SINTETICO.xml` | **SINTÉTICO**, polígono con 2 puntos, para probar el fail-closed |

## Fuentes

- Feeds CAP del SMN: `https://ssl.smn.gob.ar/feeds/CAP/` (sin documentación
  pública del esquema; estructura relevada contra los documentos reales).
  Copyright declarado en el propio feed: "Copyright 2025 SMN | Derechos de
  autor, Servicio Meteorologico Nacional (SMN). Licencia CC BY 4.0."
- OASIS CAP 1.2: `https://docs.oasis-open.org/emergency/cap/v1.2/CAP-v1.2-os.html`
  (semántica de `status`, `msgType`, `severity`, `urgency`, `certainty`).
- Puerto parcial de `LOGISTICA-APP/app/connectors/smn_cap.py` (sólo
  `polygon_geometry`, `parse_smn_datetime` y los helpers de namespace; el
  resto de ese conector usa un contrato ajeno a este proyecto).
