# Independencia del portal SINAME: qué falta y qué no se puede

Estado al **2026-08-17**. Todo lo de acá está medido contra la base y contra los
endpoints en vivo ese día; lo que es supuesto está marcado como tal.

La pregunta que contesta este documento es una sola: **si mañana se corta la
credencial `SINAME_USUARIO`/`SINAME_PASSWORD`, qué se pierde y qué de eso es
irrecuperable.** No es lo mismo "deja de actualizarse" que "no se puede volver a
armar", y confundirlas es lo que hace que un plan de independencia se pierda en
las fuentes chicas mientras deja sin cubrir la única que importa.

## 1. Lo que usa la credencial hoy

Nueve fuentes vivas más dos cargadores. Ordenadas por lo que se pierde de verdad:

| Qué | Cuánto pesa | ¿Sustituto público? |
|---|---|---|
| **`smn_alertas`** | La señal `alerta_smn` son **358.764 filas de `amenaza_evidencia`** sobre ~205.000 amenazas: la más grande del motor, por lejos. Además 3.291 observaciones / 149 eventos | **Sí, y ya está andando**: `smn_cap`, feeds CAP de `ssl.smn.gob.ar` (44 avisos vivos al medir), `reuso_comercial = permitido` (CC BY 4.0). No es reemplazo directo: cambia la forma del dato (nivel por zona × 4 días → polígono por aviso) |
| **Traza provincial de `red_vial`** | 16.727 de 20.345 tramos (**82,2 %**) | **Sí, y medido**: `ign:vial_provincial` por el WFS público del IGN reproduce el **99,4 % de nuestros tramos a ≤ 100 m, mediana 0,0 m**; el costo son 67 tramos que el IGN no tiene (§4). Lo que falta es arreglar la identidad, no conseguir el dato |
| **Los 168 polígonos de zonas del SMN** | 21.916 pares `tramo_zona_smn`; sin ellos 20.282 tramos se quedan sin región y `umbrales_smn.yaml` deja de ser aplicable | **Resuelto: ya no dependen.** Congelados en `ingest/config/zonas_smn_geom.geojson` (§3) |
| `pasos_gna` | 61 obs / 59 ev — estado operativo de 99 pasos | Parcial: `pasos_ar` y `pasos_cl` ya se consumen y son públicos, pero aportan la geografía, no el estado que publica Gendarmería |
| `rutas_ra` (eventos) | 27 obs / 26 ev | Para rutas nacionales sí: `vialidad_nacional` (Google Sheet pública, 1 GET sin key). Para **provinciales no hay equivalente único** |
| `snmf` · `siname_eventos` | 124 obs / 44 ev · 0 obs | **No, y no puede haberlo** (§5) |
| `pna` | 91 filas `alturas_pna` | No identificado |
| `orsep` | 21 filas, lote congelado desde 2025-06 | No: `argentina.gob.ar/orsep` no publica el dato |
| `aparcaderos` | playas de Mendoza y Neuquén | No identificado |
| `smn_acp` | 51 obs / 9 ev, **hoy inerte** (`tipo='otro'`, `severidad NULL`) | Sí: `smn_cap` consume el mismo feed de aviso a corto plazo |

## 2. Lo que ya NO depende, verificado sin credencial el 2026-08-17

Respondieron **200 sin token**: `kmRutaNacionales` (27.143 mojones),
`Rutas_Provinciales` del IGN espejado en el portal (12.800), y por el WFS propio del
IGN `ign:vial_nacional` (2.738) e `ign:vial_provincial` (12.928). `fwi` ya construye
su cliente con usuario y password vacíos (`sources/fwi/fuente.py:239`).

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
necesita verdad de campo: hoy hay **1 fila `sin_impacto` sobre 38.006 impactos**,
así que no se puede contestar. La decisión de migrar queda abierta a propósito.

Lo que sí está resuelto: **la trampa de corroboración**. `smn_cap` declara
`linaje_raiz = 'smn_alertas'` (migración 080), así que los dos canales del mismo
aviso no se cuentan como testigos independientes. `smn_acp` sigue con linaje
propio y hoy es inerte; arreglarlo sin unificar su linaje recrearía el bug que
cerró `e315ac6`.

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

## 5. El piso irreducible

Hay dependencia que **no se puede eliminar**, y conviene decirlo en vez de dejar creer que
se llega a cero:

- **`snmf` y `siname_eventos`** salen del *Formulario de Eventos SINAME v2*: es dato que
  SINAME **recolecta**, no que redistribuye. No hay upstream porque el upstream son ellos.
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
