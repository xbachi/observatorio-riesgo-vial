# Independencia del portal SINAME: qué falta y qué no se puede

Estado al **2026-08-17**. Todo lo de acá está medido contra la base y contra los
endpoints en vivo ese día; lo que es supuesto está marcado como tal.

**Estado de la migración: alcanzó su límite técnico, que no es lo mismo que estar
completa.** Todo lo que tenía un canal público identificable ya se migró y está
verificado; las 8 fuentes que siguen usando la credencial fueron probadas una por
una contra su candidato público, y lo que las destraba no es más ingeniería sino
una autorización de reuso (Res. 225/2023 Art. 8). Decir "completa" sería tapar esa
diferencia.

La pregunta que contesta este documento es una sola: **si mañana se corta la
credencial `SINAME_USUARIO`/`SINAME_PASSWORD`, qué se pierde y qué de eso es
irrecuperable.** No es lo mismo "deja de actualizarse" que "no se puede volver a
armar", y confundirlas es lo que hace que un plan de independencia se pierda en
las fuentes chicas mientras deja sin cubrir la única que importa.

## 1. Lo que usa la credencial hoy

**Ocho** fuentes vivas más dos cargadores — eran nueve hasta el 2026-08-18, cuando se
retiró `smn_acp` (migración 097). Ordenadas por lo que se pierde de verdad:

| Qué | Cuánto pesa | ¿Sustituto público? |
|---|---|---|
| **`smn_alertas`** | La señal `alerta_smn` es la más grande del motor, por lejos: **358.764 filas de `amenaza_evidencia` al 2026-08-17 20:00** y 372.096 dos horas después. El número crece con cada corrida — lo que no cambia es que es la mayor por un orden de magnitud | **Sí, y ya está andando**: `smn_cap`, feeds CAP de `ssl.smn.gob.ar` (44 avisos vivos al medir), `reuso_comercial = permitido` (CC BY 4.0). No es reemplazo directo: cambia la forma del dato (nivel por zona × 4 días → polígono por aviso) |
| **Traza provincial de `red_vial`** | 16.727 de 20.345 tramos (**82,2 %**) | **Sí, y medido**: `ign:vial_provincial` por el WFS público del IGN reproduce el **99,4 % de nuestros tramos a ≤ 100 m, mediana 0,0 m**; el costo son 67 tramos que el IGN no tiene (§4). Lo que falta es arreglar la identidad, no conseguir el dato |
| **Los 168 polígonos de zonas del SMN** | 21.916 pares `tramo_zona_smn`; sin ellos 20.282 tramos se quedan sin región y `umbrales_smn.yaml` deja de ser aplicable | **Resuelto para RECONSTRUIR**, que es lo que importaba: congelados en `ingest/config/zonas_smn_geom.geojson` y verificados cargando en una base limpia sin credencial. En producción la tabla la sigue pisando `smn/fuente.py:219` con el payload del portal cada 30 min; los dos coinciden (`ST_Equals`) y el test de auditoría del gate lo comprueba (§3) |
| `pasos_gna` | 59 pasos distintos, sana (17 corridas ok, 0 errores al 2026-08-18 07:14) | **NO se puede retirar, y lo medí esperando lo contrario.** `pasos_ar` (público, `argentina.gob.ar/seguridad/pasosinternacionales/listado`) ve **35** pasos y `pasos_cl` 12; **49 pasos los ve sólo `pasos_gna`**. No es un duplicado del canal público: es el que más cubre |
| `rutas_ra` (eventos) | 27 obs / 26 ev | Para rutas nacionales sí: `vialidad_nacional` (Google Sheet pública, 1 GET sin key). Para **provinciales no hay equivalente único** |
| `snmf` · `siname_eventos` | 200 obs / 44 ev · 0 obs | **No, y ahora está medido.** El sustituto candidato era `focos_viirs` (NASA/Esri, público, 1.545 focos): **sólo 5 de los 44 incendios del SNMF (11,4 %) tienen un foco de VIIRS a ≤20 km**. Son cosas distintas — VIIRS detecta anomalías térmicas desde el satélite y necesita que el fuego esté ardiendo en la pasada; el SNMF reporta el incidente. Además los dos salen del formulario que SINAME recolecta (§5) |
| `pna` | 91 filas `alturas_pna` | **Sí, y ya está andando** (2026-08-20): `pna_web`, el sitio público de Prefectura (`contenidosweb.prefecturanaval.gob.ar/alturas/`), una página por puerto con el mismo `cod_puerto`. No sólo empata: **da un año de historia** (63.464 lecturas de los 90 puertos desde 2025-08-20) donde la capa SINAME da el último valor. Y la comparación destapó algo: de los 528 pares que comparten `(puerto, instante)`, **14 discrepan y los 14 son la capa SINAME diciendo `0.000` donde la web no publica nada** — una ausencia convertida en cero |
| `orsep` | 21 filas, lote congelado desde 2025-06 | No: `argentina.gob.ar/orsep` no publica el dato |
| `aparcaderos` | playas de Mendoza y Neuquén | No identificado |
| ~~`smn_acp`~~ **RETIRADA** | 63 obs, todas `tipo='otro'` y `severidad NULL`. **No era inerte, y decirlo así estaba mal**: esas observaciones llegan al motor como `evento_otro` con `fenomeno = NULL`, y un grupo sin fenómeno SÍ se combina por noisy-OR (`probabilidad.py:599`). Son 4.250 filas de `amenaza_evidencia` con aporte de hasta **0,031** | **Ya reemplazada.** `smn_cap` baja el mismo producto del feed CAP público: verificado sobre los crudos, **10 de los 157 documentos de `smn_cap` vienen del feed de corto plazo**. Retirada con `activa = false` y motivo escrito; no se borró ninguna fila histórica |

## 2. Lo que ya NO depende, verificado sin credencial el 2026-08-17

**Estar en `gis.minseg.gob.ar` no es lo mismo que estar detrás de la credencial**, y
la primera versión de este documento los confundía. Respondieron **200 sin token**:
`kmRutaNacionales` (27.143 mojones), `Rutas_Provinciales` del IGN espejado en el portal
(12.800), y por el WFS propio del IGN `ign:vial_nacional` (2.738) e `ign:vial_provincial`
(12.928).

Dos casos concretos que no dependen aunque vivan en ese host:
`sources/siname/mojones.py` usa un `httpx.Client` pelado y **no importa
`ClienteSiname`**; `fwi` construye el cliente con usuario y password vacíos
(`sources/fwi/fuente.py:239`) y sólo reintenta con credencial si el portal deja de
contestar anónimo, dejándolo escrito en un `log.warning`.

Y todo lo que entra por upstream propio desde siempre: `vialidad_nacional`,
`pasos_ar`, `pasos_cl`, `ina`, `ina_wfs`, `ina_pluviometros`, `ina_pronostico`,
`shn`, `ana`, `conae`, `focos_viirs`, `inpres`, `tiepre`, `clima`, `inundacion`,
`smn_cap`.

### Dos cosas que se daban por ciertas y no lo son

- **`docs/catalogo_siname.md` dice que `DSIG_Altura_Rios` (PNA) responde «sin token,
  URL directa sin proxy».** Es falso: contra la URL exacta de
  `sources/pna/fuente.py:31` devuelve `{"error":{"code":499,"message":"Token Required"}}`.
- **`ws2.smn.gob.ar/{alertas,avisos_a_muy_corto_plazo,advertencias}`**, que el proyecto
  de referencia listaba como API pública del SMN, **devuelven el HTML de la web**, no
  JSON. No son una API.

## 3. Los 168 polígonos, congelados

`ingest/config/zonas_smn_geom.geojson` — 168 features, sólo `id`, `name` y `geometry`,
extraídos del payload original del portal. `sources/smn/zonas.py` los carga desde ahí por
defecto; el portal queda para contrastar (`--del-portal`, que imprime el diff antes de
escribir) y `comparar_con_congelada()` reporta altas, bajas y redibujadas.

**Por qué era urgente y no cosmético.** Un corte de credencial no borraba `zonas_smn`,
pero la volvía irreconstruible — y eso no se nota hasta que alguien necesita levantar una
base nueva. Además, el `areas.js` público del SMN
(`www.smn.gob.ar/sites/all/modules/custom/smn_alertas/js/areas.js`), que a la mañana del
2026-08-17 devolvía los 168 polígonos, a la tarde ya respondía **403 con desafío de
Cloudflare**. La disponibilidad de un endpoint público no es una propiedad de la que uno
pueda depender.

**Dos trampas medidas al hacerlo**, las dos anotadas en `tests/test_zonas_congeladas.py`:
la primera versión se exportó con `ST_AsGeoJSON(geom)`, que **redondea a 9 decimales**
mientras el portal manda 15. Físicamente son décimas de milímetro y no movieron ningún
tramo de zona, pero `ST_Equals` —la detección de cambios del cargador— no tiene
tolerancia: daba las 168 zonas como redibujadas en cada carga y dejaba la señal de
rezonificación permanentemente encendida. Y el test que debía atraparlo comparaba dos
`ST_AsGeoJSON`, o sea los dos lados pasaban por la función que redondeaba: se confirmaba
a sí mismo. Verificado después del arreglo: segunda carga seguida reporta
`redibujadas: 0` y no recalcula el cruce.

## 3 bis. `smn_alertas` → `smn_cap`: el número, y por qué no alcanza

`uv run cli.py smn comparar` publica la cobertura de los dos caminos. Primera
medición, **2026-08-17 20:35**, con los dos corriendo:

| Fenómeno | Tramos por el portal | Tramos por el feed público |
|---|---:|---:|
| agua_sobre_calzada | 2.497 | 1.647 |
| nieve_hielo | 1.594 | 1.237 |
| viento_fuerte | 1.139 | 859 |
| otro | 509 | 226 |
| **Total de tramos distintos** | **4.949** | **3.742** |

Y el reparto: **1.207 tramos sólo los marca el portal, 3.742 los marcan los dos,
0 sólo el feed público.** O sea que **la cobertura del feed público es un
subconjunto estricto de la del portal**: migrar hoy dejaría 1.207 tramos sin
marcar y no agregaría ninguno.

**Eso NO dice que el portal sea mejor, y confundirlo sería el error caro.**
`smn_alertas` pinta ZONAS enteras del SMN — los 168 polígonos que teselan el
país—, así que sobre-marca por construcción: si el aviso toca una punta de la
zona, quedan marcados todos los tramos de la zona. `smn_cap` trae el polígono del
aviso. Cuál de los dos acierta es una pregunta de **precisión**, y contestarla
necesita verdad de campo: hay **1 sola fila `sin_impacto`** (sobre 38.006 impactos a las
20:00 y 50.626 a las 22:20 — el total crece, el `sin_impacto` no), así que no se puede
contestar. La decisión de migrar queda abierta a propósito.

Lo que sí está resuelto: **la trampa de corroboración**. `smn_cap` declara
`linaje_raiz = 'smn_alertas'` (migración 080), así que los dos canales del mismo
aviso no se cuentan como testigos independientes. `smn_acp` sigue con linaje
propio. Y **no es inerte**, como decía la primera versión de este documento: no
alimenta ningún fenómeno —sus 63 observaciones entran con `tipo='otro'` y
`severidad NULL`— pero un aporte sin fenómeno igual se combina por noisy-OR
(`probabilidad.py:599`, motivo `sin_fenomeno`), así que empuja el número con
hasta 0,031 en 4.250 filas de evidencia. O sea: mueve la probabilidad sin poder
decir de qué fenómeno habla.

El fenómeno **sí es legible** —está en el campo `descriptio` de la capa— y no se
lee por un bug de una línea (`fuente.py:546` hace `tipo_de_titulo(titulo or
descripcion)` y `titulo` nunca está vacío). Arreglarlo sin unificar el linaje
haría que el mismo aviso del SMN se cuente como dos testigos independientes con
`smn_cap`: el bug que cerró `e315ac6`. Por eso la decisión correcta es antes —
retirar `smn_acp` o unificar su linaje— y no arreglar el parseo.

## 4. La traza provincial: de dónde salió cada tramo

`red_vial.origen` ya guarda, tramo por tramo, de qué IDE provincial la tomó `Rutas_RA`.
Ese campo es lo que hace ejecutable la reconstrucción:

| IDE / fuente | Tramos | Rutas | km |
|---|---:|---:|---:|
| OpenStreetMap | 3.431 | 256 | 29.705 |
| IDECOR (Córdoba) | 1.988 | 310 | 16.135 |
| DVP Buenos Aires | 1.612 | 79 | 12.635 |
| IDESF (Santa Fe) | 1.541 | 177 | 13.031 |
| AVP | 935 | 131 | 8.249 |
| IDELP (La Pampa) | 837 | 35 | 7.663 |
| IDESA (Salta) | 727 | 188 | 5.973 |
| AGVP Santa Cruz | 720 | 70 | 6.646 |
| IDECORR (Corrientes) | 714 | 150 | 6.141 |
| DVP Chaco | 668 | 72 | 5.973 |
| UNIDE | 656 | 242 | 4.532 |
| DPV Mendoza | 650 | 115 | 5.383 |
| DVP Neuquén | 536 | 60 | 4.715 |
| IDECAT (Catamarca) | 428 | 84 | 3.583 |
| IDEJ (Jujuy) | 401 | 85 | 3.373 |
| IDEF (Formosa) | 293 | 24 | 2.644 |
| IDETucuman | 285 | 55 | 2.281 |
| IDELaRioja | 221 | 28 | 1.979 |
| IDE-TDF (Tierra del Fuego) | 61 | 19 | 519 |
| IDECABA | 23 | 6 | 87 |

### Insumo disponible que todavía no se usó: la traza oficial de Vialidad Córdoba

Anotado el 2026-08-20 para que no se vuelva a buscar. En el Google Earth del usuario
hay dos capas —`red_vial_nacional.kml` y `red_vial_provincial.kml`— que **no son la
red nacional**: son **sólo Córdoba** (bbox −65,8/−61,8 × −35/−29,4), con los códigos de
Vialidad Provincial (`S336`), las 19 regionales, el estado pavimentada/no pavimentada y
los consorcios camineros. Es la **primera traza provincial oficial** de las 20 que faltan,
y hoy esos 1.988 tramos vienen de IDECOR vía `Rutas_RA`.

**No se cargó, y es a propósito.** Tocar `red_vial` obliga a arreglar antes la identidad
`(ruta, km_desde)` —11.235 de 20.345 tramos comparten clave con otro, ver CLAUDE.md— y
eso no se hace de paso mientras se ingiere otra cosa. Queda como insumo listo para esa
pasada.

### Medido: el IGN reproduce nuestra traza casi exactamente

`uv run cli.py red-vial ign-sombra --cargar --comparar` (migración 094) baja las 12.928
líneas de `ign:vial_provincial` a `red_vial_ign_sombra` y calcula, para cada tramo nuestro,
la línea del IGN más cercana. Resultado del **2026-08-17**:

| Distancia a la línea del IGN más cercana | Tramos | |
|---|---:|---:|
| ≤ 100 m | 16.628 | **99,4 %** |
| ≤ 250 m | 16.633 | 99,4 % |
| ≤ 500 m | 16.638 | 99,5 % |
| ≤ 2.000 m (tope de búsqueda) | 16.660 | 99,6 % |
| **El IGN no lo tiene** | **67** | **0,4 %** |

**Mediana: 0,0 m.** No es "parecido": para la mayoría de los tramos es literalmente la
misma línea. Y en la dirección inversa, **144 de las 12.928 líneas del IGN (1,1 %) no
tienen ningún tramo nuestro a ≤ 250 m**.

Por IDE de origen nada baja del 94 %: los peores son IDEJ (94,3 %), IDECAT (96,3 %) e
IDELaRioja (96,4 %); nueve están en 100,0 %.

**Esto contradice lo que suponía `docs/plan-observatorio-propio.md`** («es otra
compilación, no la misma»). Son la misma compilación vista dos veces: `Rutas_RA` armó su
capa de las mismas IDEs provinciales que el IGN, y por eso el `sag` de una y el `fdc` del
otro nombran las mismas vialidades. La diferencia de nombres entre las dos listas
—el IGN dice «Dirección de Vialidad Rionegrina» y nosotros no; nosotros decimos «IDELP» y
el IGN no— **es de etiqueta, no de cobertura**: 250 de las 255 líneas rionegrinas del IGN
tienen tramo nuestro cerca, y el 98,8 % de nuestros tramos IDELP tienen línea del IGN.

**Conclusión: el reemplazo de la traza provincial es viable, y el costo son 67 tramos.**
Lo que falta no es el dato sino la identidad (abajo).

**Y un defecto de identidad que la reconstrucción tiene que arreglar, porque después no
se puede.** `red_vial.ruta` no incluye la provincia:

- 964 nombres de ruta provincial distintos; `provincia` es NULL en 10.268 de los 16.727.
- `RP6` va de lon −71,5 a −55,1 y de lat −23,8 a −54,6, con `km` de 0 a 1.403: no es una
  ruta, es la unión de la RP6 de cada provincia. **301 nombres tienen tramos de más de un
  IDE**, y cada IDE arranca su propio km 0.
- **11.235 de 20.345 tramos (55,2 %) comparten clave `(ruta, km_desde)` con otro.** Peor
  caso: 17 tramos distintos para «RP2 km 0».

En el código: `dedup.son_mismo_evento` exige misma `ruta` + solape de km y **sólo mira
provincia cuando falta el km** (`core/dedup.py:232-241`); `clave_estable` de un hecho de
ruta es `<tipo>:<ruta>:<decena_km>:<día>`, sin provincia. Dos cortes en la RP2 km 5 de
Salta y de Buenos Aires el mismo día son el mismo evento para el sistema.

**Hoy no pasó, y hay que decirlo así**: sólo 15 eventos tienen ruta provincial con km y
ninguno mezcla provincias. Es un agujero **latente**. Pero traer datos de 20 viales
provinciales es exactamente lo que hace que empiecen a llegar hechos con km provincial,
así que la Fase 3 lo despierta.

## 4 bis. Las 24 provincias, del IGN y sin credencial (migración 095)

`red_vial.provincia` estaba en NULL en 13.886 de 20.345 tramos. Salía de
`PROVINCIA_POR_FDC`, un diccionario a mano que traduce el acrónimo del organismo
que publicó la traza (`IDECOR` → Córdoba) y cubría **10 de los 20 acrónimos**; los
que faltaban eran los ilegibles —`AVP`, `UNIDE`, `DPV`— y adivinarlos habría sido
inventar.

`ign:provincia` del WFS del IGN devuelve las 24 entidades **sin credencial**
(verificado el 2026-08-18: 200, 24 features, con `nam`, `fna` e `in1` INDEC), así
que ahora la provincia sale de la **geometría**. Resultado: **`sin_provincia` = 0**
sobre los 20.282 tramos con geometría. Es además el puente que necesitaba la
guarda de identidad de `dedup.son_mismo_evento` (§4).

**El contraste encontró dos cosas distintas, y separarlas era el punto.**
`cli.py provincias cargar` compara lo que dice el acrónimo contra lo que dice el
polígono:

- **84 tramos: la misma provincia con otra grafía.** `CABA` (23) contra `Ciudad
  Autónoma de Buenos Aires`, y `Tierra del Fuego` (61) contra `Tierra del Fuego,
  Antártida e Islas del Atlántico Sur`. No es un desacuerdo: es que quedaron dos
  escrituras de la misma provincia en la misma columna, y cualquier
  `GROUP BY provincia` las contaría como dos. El diccionario se normalizó a la
  grafía del IGN y hay un test de auditoría que lo fija.
- **14 tramos: desacuerdo real, y los dos tienen razón sobre cosas distintas.**
  5 tramos publicados por la vialidad de Jujuy caen geográficamente en Salta,
  7 de Córdoba en Santa Fe / Santiago del Estero, 1 de La Rioja en Catamarca,
  1 de Salta en Jujuy. Son tramos de borde: el acrónimo dice **quién publica** y
  la geometría dice **dónde está**. Sobre la ubicación manda la geometría.

Por eso la columna quedó con **un solo método**: `provincia_origen = 'geom'` para
todos los tramos con geometría, y el diccionario degradado a chequeo. Ese chequeo
deriva su opinión de `red_vial.origen` (`rutas_ra:<fdc>`) y **no** del valor
guardado — si se comparara contra lo guardado, se apagaría solo en cuanto
cumpliera su función.

Lo que esto **no** hace: reemplazar `zonas_smn`. Una provincia no es una región de
umbrales — el SMN distingue cordillera de llanura dentro de la misma provincia, y
por eso existen las 168 zonas.

## 5. El piso irreducible

Hay dependencia que **no se puede eliminar**, y conviene decirlo en vez de dejar creer que
se llega a cero:

- **`snmf` y `siname_eventos`** salen del *Formulario de Eventos SINAME v2*: es dato que
  SINAME **recolecta**, no que redistribuye. No hay upstream porque el upstream son ellos.
- ~~**`pna`**~~ **YA NO**: `pna_web` cubre lo mismo sin credencial y con más historia
  (§1). Se retiró de esta lista el 2026-08-20; `pna` sigue activa y las dos series
  conviven a propósito, porque cuál de las dos estaba mirando es dato (migración 117).
- **`orsep`** y **`aparcaderos`**: sin canal público identificado.
- **`pasos_gna`**: el estado operativo lo publica Gendarmería por el portal; `pasos_ar` y
  `pasos_cl` dan la geografía y el estado del otro lado, no el suyo.

Contra eso la respuesta no es técnica sino la decisión **D1** de `FALTANTES.md`:
autorización de reuso. Mientras tanto esas fuentes están marcadas
`reuso_comercial = 'requiere_autorizacion'`, que es lo correcto.

## 6. Enlaces

`docs/catalogo_siname.md` (las 628 capas del portal, capa por capa) ·
`docs/plan-observatorio-propio.md` · `docs/licencias_fuentes.md` ·
`ingest/sources/siname/FUENTE.md` · `ingest/sources/smn/zonas.py` ·
`ingest/tests/test_zonas_congeladas.py`

## 7. Auditoría del 2026-08-17 (22:30): qué de lo que afirmé no era cierto

Cada número que puse en un commit de hoy, re-medido contra la base. **Ninguna
conclusión se cayó, pero cuatro afirmaciones estaban mal dichas** y una era
directamente falsa. Se listan porque el próximo que lea esto merece saber cuáles
de mis frases resistieron una segunda mirada y cuáles no.

| Afirmación | Re-medición | Veredicto |
|---|---|---|
| 11.235 de 20.345 tramos con clave `(ruta, km_desde)` duplicada | 11.235 / 20.345 | ✅ exacto |
| 15 eventos con ruta provincial y km, ninguno mezcla provincias | 15 | ✅ exacto |
| 21.916 pares `tramo_zona_smn`, 20.282 tramos con región | 21.916 / 20.282 | ✅ exacto |
| 67 tramos que el IGN no tiene, sobre 16.727 provinciales | 67 / 16.727 | ✅ exacto |
| 823 tramos con bloqueo activo, **cero** con dos roles | 1.408 tramos, **cero** con dos roles | ⚠️ el total era una foto; **lo que sostenía el cambio (cero) se confirma**, y ahora también desde `amenaza_evidencia`: todo `bloqueo`/`conflicto` tiene rol `reporte` y ninguno `pronostico` |
| `alerta_smn` = 358.764 filas de evidencia | 372.096 dos horas después | ⚠️ foto escrita como propiedad |
| 38.006 impactos, 1 `sin_impacto` | 50.626 impactos, 1 `sin_impacto` | ⚠️ ídem; lo que importaba (**uno**) no se movió |
| 303 de 308 CRITICAL forzados por cierre | **303 de 303**, y `amenazas calcular` da `CRITICAL=29, forzadas=29` | ⚠️ los 5 "propios" eran filas rancias de las 12:44, anteriores al arreglo de corroboración: **el motor no produce ninguna señal alta propia** |
| `smn_acp` "hoy es inerte" | **Falso.** 4.250 filas de evidencia, `evento_otro`, `fenomeno = NULL`, aporte ≤ 0,031 | ❌ corregido en §1 y §3 bis |
| Las 168 zonas "ya no dependen" | Cierto **para reconstruir**; en producción `smn/fuente.py:219` sigue escribiéndolas desde el portal cada 30 min | ⚠️ precisado en §1 |
| El inventario de dependencias | Confundía **estar en el host del portal** con **usar la credencial**: `mojones` está en `gis.minseg.gob.ar` y no importa `ClienteSiname` | ⚠️ precisado en §2 |

**Dos riesgos de regresión, verificados y descartados:**

- El tope de reintentos del DLQ **no afecta a `reprocess`**: `reprocesar_raw_document`
  no pasa por `_procesar_documento`, así que `cli.py reprocess --raw-document N` sigue
  siendo la salida manual cuando el tope se agota. Queda dicho en el propio log.
- El archivo congelado de zonas **sigue coincidiendo** con lo que escribe el portal:
  después de la corrida de `smn_alertas` de las 22:17, el test de auditoría
  (`ST_Equals`, polígono por polígono) pasa.

### El caso más caro de la auditoría: una guarda que casi rompe tres eventos

Al cerrar el agujero de identidad —dos cortes en la RP2 km 5 de provincias
distintas se consolidaban en uno— escribí la guarda para **todas** las rutas y
afirmé, sin medirlo, que "0 eventos tienen observaciones de dos provincias".
Al medirlo aparecieron **tres**, y los tres eran correctos:

| Evento | Ruta | Provincias | Observaciones |
|---|---|---|---:|
| 53715 | RN11 | Chaco \| Santa Fe | 11 |
| 53719 | RN34 | Jujuy \| Salta | 12 |
| 118459 | RN14 | Corrientes \| Misiones | 6 |

Una obra en la RN34 entre Jujuy y Salta **es una sola obra**: la ruta nacional
cruza provincias y su número es único en el país. Mi guarda la habría partido en
dos eventos. La ruta PROVINCIAL es lo contrario: por definición no sale de su
provincia, y ahí el número se repite. La guarda quedó acotada a `RP*`
(`dedup.es_ruta_provincial`), y con ese alcance separa **cero** de lo ya
consolidado.

Y una precisión sobre el mismo agujero: dije que dos cortes en provincias
distintas "dan la misma `clave_estable`". Medido, **ninguno de los 777 eventos
con clave usa la forma de ruta** — todos usan `fuente:id_externo`, porque toda
fuente viva publica un id propio y ese camino corta primero. El riesgo por esa
vía era teórico; el real estaba en `son_mismo_evento`, que es la dedup entre
fuentes distintas, y es el que quedó cerrado.

**La lección metodológica**, porque es la que se repite: un número medido contra una
base viva es una **foto con hora**, no una propiedad del sistema. Los que sostienen una
decisión —«cero tramos con dos roles», «una sola fila `sin_impacto`», «cero CRITICAL no
forzados»— hay que elegirlos para que sean invariantes, no totales que crecen solos.


## 8. Dos correcciones del 2026-08-18 (tarde)

**`focos_viirs` no está roto.** Vi que ingiere 4.426 ítems y produce cero
`events`, y estuve por reportarlo como un defecto. No lo es: es una capa de
**medición**, escribe en `focos_calor` (1.545 filas) y su `extraer()` devuelve
`[]` por contrato, igual que `sismos` o `alturas_pna`. Cero eventos es la
conducta correcta.

**Y la comparación `snmf` vs VIIRS que hice primero no medía nada.** Comparé los
incendios del SNMF contra `events` de `focos_viirs` — un conjunto vacío por lo de
arriba— y dio 0, que leí como "VIIRS no los cubre". Contra la tabla correcta
(`focos_calor`) el número real es **5 de 44 (11,4 %) con un foco a ≤20 km**. La
conclusión no cambia —`snmf` no es reemplazable por VIIRS— pero el primer número
no la sostenía.

Es la misma clase de error que aparece tres veces en este documento: **medir
contra el conjunto equivocado y leer el cero como una respuesta.**

## 9. Auditoría del 2026-08-18 vs SINAME en vivo: la paridad de hechos es buena, los errores eran nuestros

Comparé cada sector que publica SINAME contra lo que producimos desde los mismos
datos, en vivo, el mismo día. Lo que SINAME muestra en 30 días son **102 hechos**
en tres categorías: 77 incendios, 15 hidrometeorológicos, 10 inundaciones. Cero
sismos, cero remoción en masa, cero antrópicos, cero ecológicos.

| Sector | Qué se comparó | Resultado |
|---|---|---|
| Cortes viales | `Rutas_RA` (27 tramos con estado) vs `events` | ✅ tras el arreglo de abajo: 25 eventos reabiertos, 144 tramos CRITICAL forzados por cierre, 11 alertas |
| Incendios | 37 del formulario en 15 días vs `snmf` | ✅ cubiertos — con el flapping de abajo |
| Nevadas / viento / zonda | las 168 zonas de `Alertas_SMN` | ✅ 17 zonas en amarillo, 0 naranja/rojo, coincide zona por zona |
| Crecida (Misiones) | punto del formulario vs `niveles_rio` | ✅ medimos el mismo pico (INA Pepirí Miní, 2,7 km, 678→573 cm). Sin amenaza porque el INA no publica `nivel_alerta_cm` para esa estación: abstención correcta, no hueco |
| Focos de calor | `Focos_VIIRS/2` del portal vs `focos_calor` | ✅ la capa del portal está **congelada en 2024-07-19** (526 filas); nosotros 657 focos vivos en 36 h desde FIRMS |
| Avisos a corto plazo | `SMN_aviso_corto_plazo` vs `smn_cap` | ✅ 0 vigentes en el portal, 0 nuestros |
| Remoción en masa | `Peligro_RemocionenMasa` | ✅ es un inventario histórico 1999-2006 (467 filas, 164 sin fecha): no existe "activo" en ningún lado |
| Sismo · Antrópico · Ecológico | formulario, 30 días | ✅ 0 hechos en SINAME; nada que perder hoy. Sismo sigue siendo medición sin fenómeno en el motor (deuda conocida) |
| **Volcán** | `VolcanesArgSegemar2025` (121, incluye Chile) | ⚠️ **Nevados de Chillán en Amarillo** (Chile, a 27 km de un tramo de RP45, Neuquén). No estaba en `volcanes`: el WFS de SEGEMAR trae 65 volcanes de Argentina y ninguna alerta viva |

### Los tres errores que la comparación destapó no eran de datos: eran de mecanismo

**E1 — El hash de la descarga dependía del orden de claves que ArcGIS decidiera devolver.**
`rutas_ra` llevaba 68 h "sin novedad" con 25 cortes reales activos en el portal.
El crudo del 15/08 y una bajada en vivo tenían las mismas 27 filas, mismo orden,
mismas propiedades, misma geometría, y **distinto** `contenido_hash`: la única
diferencia posible es el orden de las claves de cada objeto JSON, que el servidor
no garantiza. `json.dumps` sin `sort_keys` hasheaba esa permutación. Ocho fuentes
tenían el patrón (`rutas_ra`, `smn_alertas`, `pasos_gna`, `aparcaderos`, `pasos_cl`,
`pasos_ar`, `orsep`, `ina_wfs`); `snmf` y `siname_eventos` ya lo hacían bien. La
consecuencia no era cosmética: 48 h sin "novedad" ⇒ regla 3 de `marcar_vencidos` ⇒
**los 25 cortes figuraron cerrados en nuestro dashboard mientras el portal los
mostraba activos.** Es la divergencia exacta que la comparación buscaba.
Ahora hay un solo `core.geoservicios.serializar_estable` y un test de regresión.

**E2 — Flapping: ~1.150 revisiones "cambio" de estado que nunca pasaron, en 48 h.**
`snmf` 42 eventos / 382 cambios (los 42 oscilan ≥4 veces), `vialidad_nacional`
34/146, `ruta0` 85/209, `pasos_gna` 12 → **12 alertas CRITICAL falsas** a las
12:55. Dos malentendidos, los dos ya reconocidos en docstrings del propio código:
(a) `_evento_por_clave_estable` reabría un `vencido` sin condición en ingesta
normal —"la llegada del documento SÍ es la novedad"—, falso para fuentes de
ventana rodante: `snmf` republica cada 6 h quince días de incendios ya extinguidos
con `fhfin` pasado, y `marcar_vencidos` los volvía a cerrar minutos después;
(b) el runner no tocaba `ultima_actualizacion` en un documento repetido, así que
la regla 2 (sin fin declarado + 6 h) cerraba cortes que la fuente seguía
publicando idénticos, y cuando cambiaba cualquier celda, todo se reabría —los 12
pasos de GNA cerrados figuraron abiertos ~19 h. Arreglo: (a) la guarda
`evidencia_sostiene_el_evento` vale también en ingesta normal; (b) un documento
repetido **reafirma** los eventos que sostiene (`ultima_actualizacion = now()`,
que el trigger de revisiones excluye a propósito), salvo en `medios`, donde que el
RSS siga listando una nota vieja no reafirma nada.
**El histórico no se reescribe** (es lo que el sistema creyó en ese momento):
un backtest sobre 16-18/08 está contaminado por esto y hay que saberlo.

**E3 — Nada avisaba de "corre ok pero no trae nada nuevo".** Fue lo que escondió
E1 durante 68 h. Ahora `cli.py sources list` y `/fuentes` marcan `estancada`
cuando una fuente activa con frecuencia < 24 h corrió bien y lleva más de 3 ciclos
sin un crudo nuevo.

### Volcán: fuente pública encontrada, la credencial no hacía falta

SERNAGEOMIN (Chile) publica la alerta viva en una página WordPress con endpoint
JSON público (`wp-json/wp/v2/pages/2645`, `modified` con fecha): lista **sólo los
volcanes que no están en verde**, con el color en el nombre de la imagen. Hoy
lista uno, Nevados de Chillán en amarilla, que es exactamente lo que muestra
SINAME (120 verdes, 1 amarillo). Y el Smithsonian GVP publica un WFS público con
los 97 volcanes holocenos de los Andes del sur con coordenadas: de ahí entran al
catálogo los chilenos a ≤100 km de `red_vial` (Chillán incluido) sin duplicar los
de SEGEMAR. Lo que no sirvió: el OAVV (SEGEMAR) publica la alerta como imagen PNG
sin texto; `rnvv.sernageomin.cl` no negocia TLS con nuestro stack; la plataforma
de datos chilena pide sesión.

### La lección de hoy, en una línea

Ayer fue "medir contra el conjunto equivocado y leer el cero como respuesta". Hoy
fue **leer un "repetido" como "nada cambió"**: en tres lugares distintos el sistema
trataba la ausencia de novedad como información positiva —el hash igual, el
documento repetido, el estado vencido— y en los tres la ausencia era un artefacto
nuestro.
