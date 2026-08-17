# Fuente: Córdoba — Estado de las Rutas (Policía Caminera)

**Veredicto: IMPLEMENTAR**

Fecha de investigación: 2026-08-15. Todos los fetch con `curl -sL -A "Mozilla/5.0"`.

## URL recomendada

```
POST https://www.policiacordoba.gov.ar/caminera/estado-de-las-rutas
Content-Type: application/x-www-form-urlencoded
Body: tipo_busqueda=1&comboRutas=0
```

`comboRutas=0` = "Todas". Devuelve **sólo las rutas con novedad activa** (33 paneles en la corrida
del 2026-08-15). Es la forma de traer todo el parte en un solo request.

- GET a la misma URL (sin body): `HTTP 200`, 18.344 bytes → devuelve el formulario vacío, sin datos.
- POST con `comboRutas=0`: `HTTP 200`, 62.056 bytes → formulario + 33 paneles de estado.
- POST con un id puntual (ej. `comboRutas=19` = Autopista Córdoba–Rosario / RN9): `HTTP 200`, panel único.
- Si la ruta no tiene novedad activa (ej. `comboRutas=209` = NACIONAL - 9 SUR) devuelve **cero paneles**,
  no un panel "normal". La ausencia de panel ⇒ sin novedad, no ⇒ error.

### URLs candidatas descartadas

| URL | HTTP | Motivo del descarte |
|---|---|---|
| `https://caminosdelassierras.com.ar/rutas/` | 200 (175 KB) | Página WordPress sin ningún dato de estado; sólo slider institucional y menú. `wp-json/wp/v2/pages` confirma que `rutas` no se modifica desde 2021-09-03. |
| `https://caminosdelassierras.com.ar/wp-json/wp/v2/pages` | 200 | No existe página de transitabilidad. Sólo peaje, tarifario, obras. |
| `http://www.vialidad.gov.ar/` (link "vialidad nacional" del pie de Caminera) | — | Es Vialidad Nacional, ya cubierto por `sources/vialidad_nacional`. |

Caminos de las Sierras (concesionaria de la Red de Accesos a Córdoba, incluye RN9 Sur / Autopista
Pilar–Córdoba, relevante para `c1`) **no publica estado de rutas en la web**: sólo teléfono
0800-777-8827 y redes. La Policía Caminera sí cubre esas rutas (hay un ítem
"CAMINOS DE LAS SIERRAS - INFORMACION GENERAL - RUTA PCIAL. E-55" en el combo).

## Formato

HTML server-side renderizado (PHP), **sin JavaScript, sin iframes, sin Google Sheets, sin API JSON**.
No hay `ponchoTable`, `idSpread`, `gviz`, ArcGIS ni RSS en ningún lado del sitio.

**Encoding: ISO-8859-1 / latin-1.** El header `Content-Type` no declara charset. Hay que decodificar
con `latin-1` explícitamente o los acentos y el `¡` salen rotos.

## Estructura HTML de cada ítem

Los resultados salen después de `</form>`. Un panel por ruta:

```html
<div class='col-xs-12 col-sm-6 col-md-4 col-lg-3'>
  <div class='panel panel-primary'>
    <div class='panel-heading' id='panel-amarillo'>
      <h3 class='panel-title' id='titulo-box-normal'>NACIONAL - 36</h3>
    </div>
    <div class='panel-body' id='cuerpo-amarillo'>
      <table class='table table-hover'><tbody>
        <tr><td id='titulo-box-negro'>ESTADO</td><td id='texto-box-negro'>CIRCULAR CON PRECAUCION
        <tr><td id='titulo-box-negro'>MOTIVO</td><td id='texto-box-negro'>NIEBLA</td></tr>
        <tr><td id='titulo-box-negro'>FECHA</td><td id='texto-box-negro'>15/08/2026</td></tr>
      </tbody></table>
      <table class='table table-hover'><tbody>
        <tr><td rowspan='3' id='caja-imagen-tiempo'><img src='images/ICONOS-DE-CLIMA/...SOL_grande.png'/></td>
            <td id='titulo-box-negro-abajo'>VIENTO</td><td id='texto-box-negro-abajo'>EN CALMA</td></tr>
        <tr><td>LLUVIA</td><td>SIN PRECIPITACIONES</td></tr>
        <tr><td>NIEVE</td><td>SIN PRECIPITACIONES</td></tr>
        <tr><td colspan='3' id='titulo-box-rojo-abajo'>¡ATENCION! CIRCULAR CON PRECAUCION sobre
            RUTA NACIONAL 36 se registran BANCOS DE NIEBLA en varios tramos
            (INFORMACION ACTUALIZADA MINUTO a MINUTO)</td></tr>
      </tbody></table>
    </div>
  </div>
</div>
```

Nota: el primer `<tr>` de ESTADO **no cierra el `<td>`** (HTML mal formado). Usar un parser tolerante
(`selectolax` o `bs4`), no regex estricto ni `lxml.etree`.

## Campos extraíbles

| Campo del modelo | Confiabilidad | Origen |
|---|---|---|
| `ruta` | **Alta** | `h3.panel-title`. Formato `NACIONAL - 36`, `PROVINCIAL - E-34`, `AUTOPISTA CORDOBA- ROSARIO - RUTA NACIONAL 9`. A veces trae `<FONT>/<U>/<I>` embebidos que hay que limpiar. Normalizar a RN/RP + número — ojo con la red letrada, ver "Nomenclatura letrada" abajo. |
| `estado` | **Alta** | Fila `ESTADO`. Vocabulario cerrado observado: `CIRCULAR CON PRECAUCION`, `CORTE TOTAL`. Mapea limpio a `severidad`. |
| `motivo`/`tipo_evento` | **Alta** | Fila `MOTIVO`. Ej. `NIEBLA`. |
| `fecha` | **Media-alta** | Fila `FECHA`, `DD/MM/AAAA`. **Sólo fecha, sin hora**, aunque el texto diga "minuto a minuto". Sirve para `vigencia_desde` a nivel día, no para timestamp. |
| `observaciones` | **Alta** | `td#titulo-box-rojo-abajo` (texto libre). Es de donde el LLM puede sacar tramo/localidad. |
| clima (viento/lluvia/nieve) | Alta | 3 filas. Útil para contexto, **no son eventos** (ver regla de `weather_samples`). |
| `tramo` | **Baja** | No hay campo. Casi siempre dice "en varios tramos". Sólo a veces aparece en observaciones. |
| `km` | **Nula** | No se publica. **No inferir.** |
| `sentido` | Nula | No se publica. |

## Nomenclatura letrada (E-nn, S-nn, C-nn, A-nn)

Córdoba nombra su **red secundaria con letra + número** — `E-34`, `E-55`, `S-271`, `C-45` — y es una
nomenclatura real de la provincia, no una errata de la Caminera. El problema es que cada capa la
escribe distinto, y el nombre es el **único** puente entre esta fuente y `red_vial`: el parte no
publica coordenadas ni progresivas, así que si el nombre no coincide **exacto** el evento no tiene
por dónde llegar a un tramo.

| Quién | Cómo escribe la E-55 | Sirve para el join |
|---|---|---|
| `h3.panel-title` de la Caminera | `PROVINCIAL - E-55` | crudo |
| **`red_vial`** (canónico; lo arma `sources/red_vial/carga.ruta_provincial` = `RP` + código sin puntuación) | **`RPE55`** | ✅ es el objetivo |
| este scraper, antes del arreglo | `RP E-55` → `core.geo.normalizar_ruta` → `RPE-55` | ❌ ese guion no existe en ningún nombre de `red_vial` |
| `ruta0` (otra fuente, misma ruta) | `RP-E55` | ❌ tercer formato, tampoco cruza |

El guion se colaba en dos pasos: el scraper devolvía `RP E-55`, y `normalizar_ruta` —cuyo regex exige
dígitos pegados al prefijo— no lo reconocía y caía a su fallback "sacar espacios y pasar a
mayúsculas". Resultado en `events.ruta`: `RPE-55`. Se normaliza **en esta fuente** (`normalizar_ruta_letrada`),
no en `core.geo`: el guion es un formato de la Caminera, no del proyecto.

Alcance de lo que estaba inalcanzable: `red_vial` tiene cargadas, en la provincia de Córdoba,
**29 rutas `RPE*`, 216 `RPS*` y `RPC45`** (310 nombres de ruta en total) y ninguna era alcanzable
desde esta fuente.

### Tabla de mapeo

| Título de la Caminera | Ruta que emite la fuente | En `red_vial` |
|---|---|---|
| `PROVINCIAL - E-55`, `... RUTA PCIAL. E-55` | `RPE55` | 7 tramos, Córdoba |
| `PROVINCIAL - S-271` | `RPS271` | 9 tramos, Córdoba |
| `PROVINCIAL - C-45` | `RPC45` | 12 tramos, Córdoba |
| `NACIONAL - A019` | `A019` (**sin** prefijo `RN`) | no cargada — hueco de red, ver abajo |

### Los accesos nacionales tampoco llevan `RN` (2026-08-17)

Hermano del caso letrado y encontrado por el mismo camino. La rama `NACIONAL` de este scraper armaba
`f"RNA0{n}"` y producía `RNA019`, que no existe en `red_vial`: **DNV numera los accesos, variantes y
complementarias SIN prefijo** (`A002`…`A015`, `1V09`, `V143`, `1S40`, `24CA`…, tal cual en
`mojones_km`). Se corrigió acá, en el scraper, por el mismo motivo que el guion: es esta fuente la que
inventaba el prefijo, no `core.geo.normalizar_ruta` —que ya devuelve `A019` intacto—. El caso completo,
con las 22 rutas y lo que se dejó afuera a propósito, está en
`sources/vialidad_nacional/FUENTE.md`, que tenía el mismo defecto.

`A019` en particular **no está cargada en `mojones_km`**, así que el evento sigue sin matchear: eso es
hueco de `red_vial`, no de nombre, y no se alias a ninguna ruta vecina.
| `PROVINCIAL . ALTAS CUMBRES - E-34`, `ALTAS CUMBRES - OBRAS E-34` | **`RP34`** (alias, ver abajo) | 12 tramos, Córdoba, 114,5 km |
| `PROVINCIAL. CAMINO DEL CUADRADO - E-98` | `RPE98` | **no existe** (ver abajo) |

### El caso `E-34`: el Camino de las Altas Cumbres está, pero se llama `RP34`

`RPE34` **no existe en `red_vial`** (la familia E cargada va de E-50 a E-96). El camino sí está, con
otro nombre: **`RP34`**, provincia Córdoba, 12 tramos, km 0–114,5, `origen = rutas_ra:IDECOR` — o sea
que la propia IDE de Córdoba lo numera `34` pelado, sin la letra.

Verificado **contra la geometría, no contra el nombre**: la traza de ese `RP34` pasa a 129 m de
El Cóndor/Pampa de Achala, a 186 m del extremo de Cuesta Blanca y a 677 m de Mina Clavero, y es la
**única** ruta de `red_vial` a menos de 800 m en cinco puntos repartidos por todo el corredor
Mina Clavero – Cuesta Blanca. Los 114,5 km coinciden con el largo real del camino. Dentro de Córdoba
no hay otra ruta numerada 34, así que el alias no colapsa dos caminos distintos.

**Lo que el alias no consigue, y conviene no confundir:** el evento sigue **sin caer en ningún tramo**.
`RP34` es un nombre que comparten Chaco, La Rioja, Neuquén y Salta, y —lo decisivo— **cero de los
1.988 tramos de Córdoba tienen `km_oficial`** (cero de los 1.483 tramos letrados del país). El
refuerzo por progresiva sólo corre sobre tramos con `km_oficial` (contención deliberada, ver
`probabilidad.matchear_eventos_tramos`) y la vía geométrica no aplica porque el parte no publica
coordenadas. Lo que cambia es la **causa**: deja de ser `ruta_desconocida` —una afirmación falsa,
porque el camino sí está cargado— y pasa a `ruta_sin_km_oficial`, el mismo grupo que las otras 9
provinciales ya documentadas.

### Pendiente: `E-98` (Camino del Cuadrado)

`RPE98` no existe en `red_vial` y **no se le puso alias a propósito**. Geométricamente el Camino del
Cuadrado cae sobre `RPE57` (104 m en Río Ceballos; los km 0–30 de `RPE57` son el cruce
Valle Hermoso – Río Ceballos), pero `RPE57` es una ruta de 117 km que **contiene** al Cuadrado y
sigue hacia Villa Allende, y hay fuentes que publican `E-57` por separado (`ruta0` emite `RP-E57`).
Aliasar `E-98 → RPE57` colapsaría dos rutas que las fuentes nombran distinto, que es exactamente lo
que se descartó para el E-34. Queda como hueco de nombre de `red_vial`, no del scraper.

El combo mezcla rutas reales con pseudo-rutas informativas (`SERVICIO METEOROLOGICO NACIONAL - ALERTA
POR VIENTOS`, `INFORME DEL OBSERVATORIO HIDRO-METEOROLOGICO - ...`, `INFORMACION GENERAL - RESTRICCION
DE CAMIONES`, `EVENTOS - EVENTOS`). Hay que **filtrarlas o clasificarlas aparte**: no son eventos de
transitabilidad de una ruta.

## Frecuencia de actualización

El propio sitio declara, en un `div.alert.alert-danger`:

> Tenga en cuenta que la actualización del estado de las rutas se realiza cada 2 horas.

Verificado: en la corrida del 2026-08-15 los 33 paneles traían `FECHA 15/08/2026` (mismo día).
El texto de las observaciones dice "INFORMACION ACTUALIZADA MINUTO a MINUTO", pero el campo FECHA
es sólo diario. **Polling sugerido: cada 60–120 min.**

## Ejemplo real (fetch 2026-08-15, POST `comboRutas=0`)

1. `NACIONAL - 36` — ESTADO: CIRCULAR CON PRECAUCION — MOTIVO: NIEBLA — FECHA: 15/08/2026 —
   viento EN CALMA / lluvia SIN PRECIPITACIONES —
   "¡ATENCION! CIRCULAR CON PRECAUCION sobre RUTA NACIONAL 36 se registran BANCOS DE NIEBLA en varios tramos"
2. `AUTOPISTA CORDOBA- ROSARIO - RUTA NACIONAL 9` — CIRCULAR CON PRECAUCION — NIEBLA — 15/08/2026 —
   lluvia LLOVIZNA —
   "¡ATENCION! CIRCULAR CON PRECAUCION sobre AUTOPISTA CORDOBA- ROSARIO se registran BANCOS de NIEBLA y LLOVIZNAS en varios tramos"  ← **corredor `c1`**
3. `NACIONAL - 9 NORTE` — CIRCULAR CON PRECAUCION — NIEBLA — 15/08/2026 — lluvia LLOVIZNA —
   "...sobre RUTA NACIONAL 9 (N) se registran LLOVIZNAS y BANCOS de NIEBLA en varios tramos"
4. `PROVINCIAL . ALTAS CUMBRES - E-34` — CIRCULAR CON PRECAUCION — NIEBLA — 15/08/2026 —
   "...sobre RUTA PROVINCIAL E34 CAMINOS de las ALTAS CUMBRES se registran BANCOS DE NIEBLA en varios tramos"
5. `NACIONAL - 19` — CIRCULAR CON PRECAUCION — NIEBLA — 15/08/2026 — lluvia LLOVIZNA —
   "...sobre RUTA NACIONAL 19 se registran LLOVIZNAS y BANCOS DE NEBLINA en varios tramos"

## Fragilidad

**Media-baja.** Es un PHP viejo y estable (Bootstrap 3, GA con UA- legacy), lo que juega a favor:
no cambia hace años.

Riesgos concretos:
- **Encoding latin-1 sin declarar**: si algún día lo migran a UTF-8, el decode explota. Detectar por
  bytes inválidos y hacer fallback.
- **HTML mal formado** (`<td>` sin cerrar en ESTADO). Parser tolerante obligatorio.
- Los selectores usan `id=` repetidos (`id='titulo-box-negro'` aparece N veces) — HTML inválido pero
  parseable; usar posición dentro de la `<table>`, no `getElementById`.
- El sitio es `.gov.ar` con certificado propio; verificar TLS antes de descartar errores de red.
- **Los ids del combo (`comboRutas`) no son estables** — son ids de base y cambian cuando cargan una
  novedad nueva. Nunca hardcodear ids: usar siempre `comboRutas=0`.
- Es **Policía Caminera**, no Vialidad Provincial de Córdoba. La DPV de Córdoba no publica parte de
  transitabilidad. Clasificar como fuente `oficial` igual.

## Cobertura vs. corredores

- `c1` Rosario–Córdoba RN9: **cubierta** (`AUTOPISTA CORDOBA- ROSARIO - RUTA NACIONAL 9`,
  `NACIONAL - 9 SUR`, `NACIONAL - 9 NORTE`).
- `c2` Rosario–Bahía Blanca RN33/RN35: parcial (existen `NACIONAL - 35`, `NACIONAL - 8` en el combo,
  pero sólo el tramo cordobés).
- `c3` AMBA: no cubierta.
