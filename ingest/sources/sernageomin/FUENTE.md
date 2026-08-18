# Fuente `sernageomin_alertas` — Alerta volcánica viva de SERNAGEOMIN (Chile)

## Por qué existe

`volcanes` (migración 087, `sources/segemar/carga.py`) tiene `nivel_alerta`
`NULL` en las 65 filas: SEGEMAR nunca publicó un nivel de alerta vivo, sólo
una evaluación de riesgo relativo fechada una sola vez (ver
`sources/segemar/FUENTE.md`). SINAME sí muestra un nivel vivo hoy
(`VolcanesArgSegemar2025`: 121 volcanes, 120 verdes / 1 amarillo — Nevados de
Chillán, Chile, a 27 km de un tramo de RP45 en Neuquén), pero consumir SINAME
para esto es exactamente lo que este proyecto decidió no hacer.

Spike 2026-08-18: **SERNAGEOMIN (organismo chileno) publica la misma alerta,
pública, sin token**, y coincide con lo que muestra SINAME el mismo día
(nevados_chillan → amarilla). Es la fuente pública que reemplaza al canal
protegido.

## Endpoint (verificado 2026-08-18)

```
GET https://www.sernageomin.cl/wp-json/wp/v2/pages/2645
```

Es la API REST estándar de WordPress para una página fija (id `2645`, slug
`alertas-volcanicas`). Sin API key, sin parámetros. Devuelve un objeto JSON
con, entre muchos otros campos volátiles (`_links`, metadata de Yoast, fechas
de creación, autor...), los dos que importan:

- `modified` (`"2026-07-08T16:16:52"` en la corrida del spike): cuándo se
  editó la página por última vez. Cambia sólo cuando SERNAGEOMIN actualiza el
  contenido — no en cada request.
- `content.rendered`: el HTML completo de la página (~24 kB).

## Contrato observado: la página SÓLO lista lo que NO está en verde

`content.rendered` es una página armada con Fusion Builder (tema WordPress):
tabs por volcán, imágenes de alerta, afiches, texto libre. El nivel de alerta
de cada volcán está codificado en el **nombre del archivo de imagen**, no en
ningún campo estructurado:

```
Alerta_<slug>_<color>.png
```

con `color` ∈ `{verde, amarilla, naranja, roja}` (español, minúsculas) y
`slug` el nombre del volcán en `snake_case` (`nevados_chillan`, `copahue`,
`laguna_del_maule`...). WordPress sirve además miniaturas con sufijo
`-<ancho>x<alto>` (`Alerta_nevados_chillan_amarilla-200x57.png`) dentro del
atributo `srcset` del mismo `<img>`, así que **el mismo slug aparece 2-3
veces** por cada volcán listado (miniatura + tamaño completo, a veces más de
una miniatura). El regex de `sources/sernageomin/fuente.py` (`_PATRON_ALERTA`)
tolera el sufijo y `parsear_alertas` colapsa las repeticiones a una sola
entrada por slug.

**La página verificada el 2026-08-18 sólo trae UN volcán**: Nevados de
Chillán, amarilla — ni un solo `Alerta_<algo>_verde.png` aparece en todo el
HTML. Verificado también contra la estructura de tabs (`id="fusion-tab-*"`,
uno por volcán de la RNVV) y contra los links a los REAV (reportes de
actividad volcánica, PDF, con fecha en el nombre —
`REAV_NevChillan_20260615_1700-1.pdf` — que esta fuente NO baja: es sólo el
color, no el reporte completo). **Conclusión operativa: ausencia de un slug
en la página == verde**, no "sin dato". Es la pieza más importante del
contrato y la que sostiene `persistir_extra` (ver `fuente.py`): los volcanes
que SERNAGEOMIN monitorea (cobertura RNVV) y que no aparecen hoy en la
página pasan a `'Verde'` explícitamente, no se dejan como estaban.

## Cobertura: RNVV, 43 volcanes (chilenos + binacionales)

La Red Nacional de Vigilancia Volcánica (RNVV) de SERNAGEOMIN monitorea 43
volcanes en Chile, varios binacionales con Argentina (Copahue, Lanín,
Planchón-Peteroa, Laguna del Maule...). **No dice nada de los volcanes
puramente argentinos** del catálogo `volcanes` (los 65 de SEGEMAR menos los
binacionales): esta fuente nunca los toca, ni para ponerlos en alerta ni para
ponerlos en verde. `persistir_extra` filtra la cobertura por
`propiedades->>'pais'` (SEGEMAR, ej. `"Argentina, Chile"`) o
`propiedades->>'Country'` (GVP, ej. `"Chile"`) conteniendo `"Chile"`.

## TLS: verificación desactivada, sólo para este host

Verificado 2026-08-18: `www.sernageomin.cl` falla la verificación de
certificado con el stack estándar de httpx/Python
(`SSLCertVerificationError: unable to get local issuer certificate`) — la
cadena intermedia que sirve el servidor está incompleta, no es un problema
de configuración de este lado (probado también con `curl --insecure`, que sí
conecta). `rnvv.sernageomin.cl` (el subdominio que en teoría tiene el dato
"oficial" en tiempo real de la RNVV) directamente no negocia TLS con este
stack y no se usa. `fuente.py` arma un `ssl.SSLContext` con
`verify_mode = CERT_NONE` **sólo para el cliente de esta fuente**, que sólo
habla con `www.sernageomin.cl`. Es deuda: si SERNAGEOMIN arregla su cadena de
certificados, esto se puede sacar (probarlo primero con
`httpx.Client().get(URL_PAGINA)` sin el contexto).

Un detalle no obvio: pasarle `verify=` directo a `core.http.cliente(clave,
verify=...)` **no alcanza** — `cliente()` siempre arma su propio
`TransporteConReintentos` envolviendo un `httpx.HTTPTransport()` por
default y se lo pasa a `httpx.Client(transport=...)`, y httpx ignora
`verify=` en `Client()` en cuanto recibe un `transport` propio (se
comprobó con un 400/`SSLCertVerificationError` real antes de encontrar
esto). La forma que sí funciona es construir el **transporte subyacente**
con el contexto ya aplicado (`httpx.HTTPTransport(verify=contexto)`) y
pasarlo como `transport=` a `cliente()`, que lo envuelve en reintentos
igual que el default (`_transporte_sin_verificar()` en `fuente.py`).

## Qué NO es

- No es un reporte de erupción ni un parte técnico: es un color. El REAV
  (PDF con el detalle, sismicidad, deformación, etc.) no se baja.
- No genera `observations` ni `events`: `extraer()` devuelve siempre `[]`.
  El nivel se escribe EN SU LUGAR en `volcanes.nivel_alerta` (no hay serie
  histórica de esta columna: a diferencia de `event_revisiones`, un cambio
  de color no deja rastro de "qué decía antes").
- No cubre los volcanes puramente argentinos de SEGEMAR (ver "Cobertura"
  arriba).

## Frecuencia

`frecuencia_minutos = 720` (12 h): la página `modified` cambia rara vez (no
es un feed de datos, es contenido editorial de un organismo) y una alerta
volcánica que sube de nivel no es un fenómeno de minutos como un corte de
ruta. Ver migración 099.

## Licencia ⚑

Sin relevar: no se encontró mención de licencia ni términos de reuso en
`sernageomin.cl` (footer de la home ni de la página de alertas, verificado
2026-08-18) ni en la respuesta del endpoint. Por prudencia, `licencia = NULL`
(no `permitido`) y `reuso_comercial`/`redistribucion = 'desconocido'` (default
de la migración 085), con `requiere_atribucion = true` ("SERNAGEOMIN,
República de Chile" como atribución mínima, siguiendo el mismo criterio que
`inpres`/`ana`).

## Muestras

`muestras/alertas_volcanicas.html` — fragmento REAL de `content.rendered`
(bajado 2026-08-18), recortado alrededor del único `<img>` de la corrida real
(trae los tres casos "amarillo liso", "sufijo `-200x57`" y "repetido" en una
sola tag, tal cual los sirve WordPress). `muestras/alertas_volcanicas_dos_volcanes.html`
es SINTÉTICA (no bajada): ejercita dos volcanes distintos con colores
distintos en la misma página, caso que no se dio en la muestra real del
2026-08-18 pero que el parser tiene que soportar igual.
