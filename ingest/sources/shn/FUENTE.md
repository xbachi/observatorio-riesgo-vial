# Fuente `shn` — Avisos de crecida del Servicio de Hidrografía Naval (CAP)

**La primera fuente del observatorio que cancela sus propias alertas.**

```bash
uv run cli.py run --source shn [--dry-run]      # dos GET, cada 30 min
```

| | |
|---|---|
| Endpoints | `https://www.hidro.gob.ar/cap/CapRP_xml.asp` (Río de la Plata) |
| | `https://www.hidro.gob.ar/cap/CapCosta_xml.asp` (Costa Atlántica Bonaerense) |
| Formato | **CAP 1.2** (Common Alerting Protocol, OASIS) |
| Autenticación | ninguna |
| Cuota | ninguna declarada |
| Emisor | Centro de Prevención de Crecidas, `pronomarea@hidro.gov.ar` |
| Categoría | `oficial` |
| Escribe en | `observations` → `events` (hecho reportado, **no** medición) |
| Verificado | 2026-08-16 |

## Qué corta

**La sudestada.** El viento del sudeste empuja el agua del Río de la Plata
contra la costa, el río sube sobre la tabla de marea y se anegan los accesos al
AMBA y la franja costera. El observatorio no tenía **ninguna** señal de eso:
`smn_alertas` avisa por viento y por lluvia, que son las *causas*, no por el
nivel del río, que es el mecanismo que moja la calzada. Y lo pronostica otro
organismo, con otro modelo.

Medido sobre el polígono real de cada zona, contra `red_vial`:

| Zona | Área | Tramos | Rutas | km de red | Rutas más cubiertas |
|---|---|---|---|---|---|
| Río de la Plata | 4.864 km² | **36** | 13 | 160 km | RP27 (9), RPAV1N (7), RP11, RP15, RN12 |
| Costa Atlántica | 6.056 km² | **32** | 1 | 209 km | RP11 (32) |

El evento consolidado a partir del boletín real de 2022 cae solo en el corredor
**`c3` (accesos AMBA)**: `_corredores_del_evento` lo resuelve por geometría, sin
que la fuente declare corredores.

## Y lo que la hace distinta de todo lo demás: el CESE

Todas nuestras fuentes cierran un evento **por silencio**: si nadie lo vuelve a
reportar en 6 h, `marcar_vencidos` lo da por terminado. Eso es una estimación
nuestra, y es la que produce el falso positivo más caro que tenemos —una alerta
muerta que sigue viva en el tablero justo cuando alguien decide un viaje.

El SHN emite un **CESE explícito**. Es la primera vez que el fin de un hecho
nos lo dice la autoridad que lo declaró, en vez de deducirlo de que se calló.

## Tres trampas del formato, y las tres son mudas

Ninguna da error. Las tres hacen que la fuente parezca vacía, caída o rota
mientras devuelve 200. Están las tres con test propio en `tests/test_shn.py`.

### 1. Estaba "caído" y no lo estaba: HTTPS + User-Agent de navegador

Una investigación previa dio estos endpoints por inaccesibles. No lo son:

```
curl http://www.hidro.gob.ar/cap/CapRP_xml.asp
  -> 301 a https://   (httpx no sigue redirecciones por defecto)

curl https://www.hidro.gob.ar/cap/CapRP_xml.asp        # UA de curl
  -> 403, 35.579 bytes de HTML: "Web Application Firewall ... blocked."

curl -A "Mozilla/5.0 ... Chrome/126.0 ..." https://www.hidro.gob.ar/cap/CapRP_xml.asp
  -> 200, text/xml, 1.662 bytes
```

El 403 viene con cuerpo HTML, así que un parser de XML lo rechaza y la fuente
parece no tener datos. Por eso `ENCABEZADOS` lleva UA de Chrome y
`follow_redirects=True`, y por eso hay un test que exige que las dos URLs sean
`https://`.

### 2. "No hay avisos" viene como `msgType = Cancel`

**La trampa que rompe la fuente entera si no se ve.** Cuando no hay nada
vigente, el endpoint devuelve un boletín CAP completo, bien formado, que dice:

```xml
<cap:identifier>urn:oid:SHN1899.12.30.00.00.00</cap:identifier>
<cap:sent>1899-12-30T00:00:00-03:00</cap:sent>
<cap:msgType>Cancel</cap:msgType>
<cap:event>-</cap:event>
<cap:description> NO HAY NINGUN AVISO / ALERTA o CESE VIGENTE </cap:description>
```

Un parser CAP correcto de manual lee `Cancel` y **cancela**. O sea que cada
corrida tranquila cerraría el episodio que estuviera abierto.

`1899-12-30` no es una fecha: es el **cero de `TDateTime` de Delphi/OLE**, una
variable de fecha sin inicializar que el ASP serializa igual. `es_centinela_vacio`
lo detecta por ahí (señal fuerte) **o** por el texto (respaldo, por si algún día
inicializan la variable), y corre **antes** de mirar el `msgType`.

### 3. El `identifier` no identifica el episodio

```
boletín 1:  urn:oid:SHN2022.07.11.15.00.00   (sent = 2022-07-11T15:00:00-03:00)
boletín 2:  urn:oid:SHN2022.07.11.21.00.00   (sent = 2022-07-11T21:00:00-03:00)
```

El `identifier` **deriva de `sent`**, así que cambia en cada boletín. Un
episodio de sudestada son varios boletines ("AVISO CRECIDA **NUMERO 2**", "…
NUMERO 3", …) y usar el `identifier` como identidad daría **un evento nuevo por
boletín**: el falso positivo multiplicado, y encima invisible hasta que alguien
mira la métrica de anticipación.

Peor todavía: **no hay `<cap:references>`**. Es el elemento con el que CAP
vincula una cancelación a lo que cancela, y ningún boletín observado lo trae
(hay un test que lo verifica sobre las cuatro muestras; si algún día aparece,
el test falla y conviene simplificar el código para usarlo).

Entre las dos cosas, CAP tiene dos mecanismos de identidad y **el SHN no usa
ninguno**.

## Cómo se reconstruye la identidad del episodio

Desde `raw_documents`, que es la tabla append-only e inmutable por trigger que
el proyecto ya trata como fuente de verdad:

```
último crudo de esta zona -> metadatos->>'episodio' y metadatos->>'ciclo'
  * el anterior cerró (CESE) o estaba vacío  -> este ABRE un episodio nuevo
  * el anterior venía abierto                -> este CONTINÚA el mismo
  * este dice "NUMERO 1"                     -> ABRE uno nuevo igual (control)
```

El `episodio` es el `sent` del **primer** boletín del hilo, en ISO. De ahí sale

```
Observacion.id_externo = "<zona>:<episodio>"
      -> core.dedup.clave_estable_de_observacion
      -> events.clave_estable = "shn:rp:2022-07-11T15:00:00-03:00"
```

La regla del `NUMERO 1` es el control contra un hilo que se quedó pegado (por
ejemplo, si nos perdimos el cese en una corrida fallida).

**La zona va adelante de la clave**: un aviso simultáneo para el Río de la Plata
y para la costa son **dos** hechos, no uno. Y por eso mismo las claves cortas
(`rp`, `costa`) **no se pueden cambiar** sin partir la identidad de los
episodios ya guardados.

### Por qué se resuelve en `descargar()` y no en `extraer()`

Para que **`extraer()` sea una función pura del documento**. `cli.py reprocess`
reconstruye el `DocumentoCrudo` desde la fila guardada —metadatos incluidos— así
que recalcula exactamente la misma clave y **re-vincula el mismo evento** en vez
de crear uno nuevo. Si la identidad se resolviera dentro de `extraer()` contra el
estado actual de la base, reprocesar mañana un crudo de ayer le daría otra
identidad, que es exactamente el bug que la migración 038 vino a cerrar.

## Por qué el CESE no emite observación

`ejecutar_fuente` llama `extraer()`, después `persistir_extra(cur, doc)`, y
**recién después** inserta y consolida las observaciones. Eso fija el diseño:

* el CESE devuelve `[]` en `extraer()` y cierra el evento en `persistir_extra`;
* si además emitiera una observación con la misma clave, `consolidar_observacion`
  correría **después** del cierre y `_evento_por_clave_estable` **reabriría el
  evento recién cerrado** — reabrir un `vencido` es su comportamiento
  documentado y correcto. **El cese se anularía a sí mismo.**

No se pierde evidencia: el boletín de cese se guarda entero en `raw_documents`.
Lo que no se crea es una observación que diría "hay una crecida" cuando el
boletín dice lo contrario.

El cierre respeta el veredicto humano: `WHERE estado <> 'desmentido'`, igual que
`_evento_por_clave_estable`. Un cese dice "terminó", no "era mentira".

## Mapeo a `Observacion`

| Campo | De dónde sale |
|---|---|
| `tipo` | `crecida` si el texto dice CRECIDA/SUDESTADA/INUNDAC/ANEGAM. El resto queda en `otro`. |
| `causa` | `<cap:event>` tal cual (`AVISO CRECIDA`) |
| `descripcion_original` | `<cap:headline>` + `<cap:description>` |
| `localidad` | `<cap:areaDesc>` |
| `publicado_en` | `<cap:sent>` |
| `vigencia_desde` | `<cap:sent>` |
| `vigencia_hasta` | `<cap:expires>` **si viene** (ningún boletín observado lo trae) |
| `naturaleza_ventana` | **`pronosticada`**, siempre |
| `severidad` | tabla CAP (`Extreme`→crítica … `Minor`→baja). `Unknown` → **`None`** |
| `geom_wkt` | `<cap:polygon>`, con los ejes dados vuelta (ver abajo) |
| `id_externo` | `<zona>:<episodio>` |
| `ruta`, `km_desde`, `km_hasta` | **siempre `None`** |
| `extraido_por` | `regla` (sin LLM) |
| `confianza_extraccion` | 0.95 |

### `pronosticada`, no `observada`

Un aviso de crecida dice qué altura va a alcanzar el río **dentro de unas
horas**, no qué altura tiene. El boletín de 2022 se emite a las 15:00 y anuncia
picos a las 17:00, 18:00 y a las 03:00 del día siguiente. Marcarlo `observada`
inflaría la métrica de anticipación con hechos que todavía no pasaron.

### Nunca inferir km ni horarios

El SHN **no publica ruta ni progresiva**, así que `ruta` y `km_*` van en `None`
y el evento se ubica por el polígono. Derivar una ruta del `areaDesc` sería
literalmente inferir km.

Y hay una tentación concreta con los horarios: la descripción trae
`PUERTO LA PLATA: 2.30; 15:00; 11/07/2022`, o sea horarios de pico por puerto.
**No entran en la ventana.** Son texto libre dentro de secciones CDATA, no
campos; CAP tiene `<cap:expires>` para eso y el SHN no lo usa. El fin queda en
`None` y lo cierra el CESE, o la regla de vencimiento por silencio.

### El polígono viene al revés

**CAP publica `lat,lon`; WKT quiere `lon lat`.** Es el error clásico y no se ve:
con los ejes invertidos, el área del Río de la Plata cae en el océano Índico, no
intersecta ninguna ruta, y **no da ningún error**. Por eso `polygon_a_wkt` está
en su propia función, con dos tests: uno del orden y otro de cordura sobre la
muestra real (todas las longitudes en [-60,-56] y las latitudes en [-39,-34]).

Un anillo abierto se cierra en vez de descartarse: cerrar un anillo es
determinista y no inventa información.

## El ciclo de vida: lo que está verificado y lo que no

La doctrina del SHN es **`ALERTA` → `AVISO` → `CESE`**. Hay que ser preciso
sobre qué de eso vimos, porque es fácil leer el enum `Ciclo` como evidencia:

| Valor | ¿Observado en un boletín real? |
|---|---|
| `AVISO` | **sí**, dos veces (2022-07-11 Río de la Plata, 2024-11-06 Costa) |
| `Cancel` | **sí**, pero **sólo como el centinela de "no hay nada"** |
| `ALERTA` | **no** |
| `CESE` | **no** |

Al 2026-08-16 no había ningún aviso vigente en ninguna de las dos zonas, y de
las ~15 capturas que el Wayback Machine tiene de `/cap/`, ninguna es un cese
(dos son `AVISO`, el resto es el centinela o un 503 del propio archivo).

`muestras/cese_SINTETICO.xml` **no es un boletín real**: se armó copiando la
forma del AVISO de 2022 y cambiando sólo lo que el ciclo obliga. Prueba **el
mecanismo de cierre**, no el vocabulario. Está dicho en el nombre del archivo,
en un comentario adentro, y hay un test que exige que siga estando dicho.

Por eso el clasificador acepta **los dos vocabularios**, el castellano y el
estándar, y ante ambigüedad **rompe a favor de cerrar**: un titular como
`"CESE DEL AVISO CRECIDA NUMERO 2"` contiene la palabra `AVISO`, y si ganara
`AVISO` el cese se leería como un aviso vigente y el evento no se cerraría
nunca.

### El `msgType` del SHN no es CAP

El estándar admite `Alert|Update|Cancel|Ack|Error`. Los dos boletines reales
dicen **`AVISO`**. Y no es una interpretación nuestra: **la propia hoja de
estilo del SHN** (`https://www.hidro.gob.ar/cap/CAPestilo.xsl`) hace

```xml
<xsl:choose>
  <xsl:when test=".='Alert'">Alerta</xsl:when>
  <xsl:when test=".='Update'">Actualización</xsl:when>
  <xsl:when test=".='Cancel'">Cancelación</xsl:when>
  <xsl:when test=".='Error'">Error</xsl:when>
  <xsl:otherwise><xsl:value-of select="."/></xsl:otherwise>
</xsl:choose>
```

o sea que el visualizador del mismo organismo **no reconoce lo que emite su
propio generador** y cae al `otherwise`. Es un dato del contrato, no una
curiosidad: significa que el vocabulario castellano no está garantizado por
ningún esquema y puede cambiar sin aviso.

## Volumen

Nada. **Dos GET por corrida**, 1,7 kB cada uno cuando no hay avisos y ~4 kB
cuando los hay. Cada 30 min son 96 pedidos por día y, como el runner dedupea por
`contenido_hash`, una corrida sin novedad **no escribe una sola fila**: el
centinela es byte a byte idéntico. Medido en dos corridas seguidas:

```
corrida 1: encontrados=2 nuevos=2 repetidos=0
corrida 2: encontrados=2 nuevos=0 repetidos=2
```

En un año de sudestadas normales son decenas de episodios, no miles. No hay
consideración de disco.

## Límites

- **Sólo dos zonas.** Río de la Plata y Costa Atlántica Bonaerense. El litoral
  (Paraná, Uruguay) no está: eso lo cubren `ina`, `ana` e `inundacion`.
- **`severity` es siempre `Unknown`** en los dos boletines reales, así que la
  severidad del evento queda en `None`. Derivarla de los centímetros anunciados
  en el texto sería inventarla; el umbral de "cuántos cm anegan qué ruta" no lo
  publica nadie.
- **`ALERTA` y `CESE` no están verificados contra un boletín real** (ver arriba).
  El primer episodio real que ingiramos hay que mirarlo a mano y actualizar esta
  sección.
- **La ventana no tiene fin declarado.** Sin `<cap:expires>` y sin parsear el
  texto libre, un aviso que no recibe cese se cierra por la regla de silencio de
  6 h. Para un fenómeno de marea eso es razonable, pero es una estimación
  nuestra, no un dato de la fuente.
- **La cadencia de los boletines no está documentada.** Los dos ejemplares
  reales no alcanzan para saber cada cuánto se re-emite un aviso vigente. Los
  30 min de la fuente son una elección nuestra por el lado seguro.
- **El polígono es el área de la advertencia marítima, no de la inundación.**
  Que un tramo de `red_vial` intersecte el área no significa que ese tramo se
  anegue: significa que está en la franja advertida. Convertir eso en
  probabilidad por tramo es trabajo del motor, no de la fuente.

## Muestras

| Archivo | Qué es |
|---|---|
| `aviso_crecida_rp_2022-07-11.xml` | **real**, del Wayback. AVISO CRECIDA NUMERO 2, Río de la Plata |
| `aviso_crecida_costa_2024-11-06.xml` | **real**, del Wayback. AVISO CRECIDA NUMERO 1, Costa. Trae la PI de hoja de estilo |
| `sin_avisos_rp_2026-08-16.xml` | **real**, en vivo. El centinela `Cancel` / 1899-12-30 |
| `sin_avisos_costa_2026-08-16.xml` | **real**, en vivo. Ídem |
| `cese_SINTETICO.xml` | **SINTÉTICO**. Ver arriba |

Las dos muestras del Wayback tienen las líneas en blanco colapsadas respecto del
original; el contenido de los elementos es textual.
