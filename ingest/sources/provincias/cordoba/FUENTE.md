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
| `ruta` | **Alta** | `h3.panel-title`. Formato `NACIONAL - 36`, `PROVINCIAL - E-34`, `AUTOPISTA CORDOBA- ROSARIO - RUTA NACIONAL 9`. A veces trae `<FONT>/<U>/<I>` embebidos que hay que limpiar. Normalizar a RN/RP + número. |
| `estado` | **Alta** | Fila `ESTADO`. Vocabulario cerrado observado: `CIRCULAR CON PRECAUCION`, `CORTE TOTAL`. Mapea limpio a `severidad`. |
| `motivo`/`tipo_evento` | **Alta** | Fila `MOTIVO`. Ej. `NIEBLA`. |
| `fecha` | **Media-alta** | Fila `FECHA`, `DD/MM/AAAA`. **Sólo fecha, sin hora**, aunque el texto diga "minuto a minuto". Sirve para `vigencia_desde` a nivel día, no para timestamp. |
| `observaciones` | **Alta** | `td#titulo-box-rojo-abajo` (texto libre). Es de donde el LLM puede sacar tramo/localidad. |
| clima (viento/lluvia/nieve) | Alta | 3 filas. Útil para contexto, **no son eventos** (ver regla de `weather_samples`). |
| `tramo` | **Baja** | No hay campo. Casi siempre dice "en varios tramos". Sólo a veces aparece en observaciones. |
| `km` | **Nula** | No se publica. **No inferir.** |
| `sentido` | Nula | No se publica. |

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
