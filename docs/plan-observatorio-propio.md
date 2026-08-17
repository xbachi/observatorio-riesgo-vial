# Plan: un observatorio propio, y recién después la capa vertical

**Fecha:** 2026-08-17 · **Commit de referencia:** `e2d7a75` · Los números salen de la
base `observatorio` medida entre las 13:00 y las 16:00 ART de ese día, y cada uno trae
la consulta o el archivo del que sale.

## La idea, y por qué es la correcta

La decisión es **no consumir los registros del portal de SINAME sino ir a los upstreams
públicos de donde SINAME mismo los saca**, construir el equivalente propio, y usar el
portal sólo como control de calidad — comparar que nuestro resultado dé lo mismo.
Después, sobre esa base ya verificada, montar la capa de producto por vertical.

Vale la pena decir por qué es mejor que las dos alternativas obvias:

* **Contra "mostrar lo de ellos"**: `docs/licencias_fuentes.md:36-40` y la Res. 225/2023
  Art. 8 lo prohíben sin autorización expresa — sin bulk-export, sin almacenamiento
  masivo, sin redistribución, sin reuso comercial. Y estratégicamente, un producto cuya
  afirmación es "lo mismo que un portal público del Estado, con su credencial" no tiene
  dónde pararse.
* **Contra "ir directo al producto de logística"**: hoy **nada de lo que el sistema
  afirma se puede falsar**. El backtest está bloqueado por dos motivos, el 98 % de la
  magnitud de los impactos sale de la misma fuente que alimenta la probabilidad, y la
  primera señal alta propia del motor resultó ser corroboración inventada (arreglada en
  `e315ac6`). Un producto encima de eso hereda el problema.

Tener un equivalente propio y una referencia contra la cual medirlo **convierte un
sistema no falsable en uno falsable, hoy**, sin esperar los 42 días de historia que pide
el backtest ni que un humano firme verdad de campo.

## Punto de partida: qué depende del portal, medido

La premisa de arranque ("7 fuentes detrás de una credencial") **estaba mal y conviene
corregirla**, porque cambia el tamaño del problema:

**No son 7, son 6.** `fwi` responde **200 sin credencial** (`curl` anónimo sobre
`Hosted/indices_kriging/FeatureServer/0` → `{"count":360}`), y el código ya lo sabe:
`sources/fwi/fuente.py:239` construye `ClienteSiname(usuario="", password="")`. Lo mismo
`kmRutaNacionales` (los mojones). Ya estaba escrito en `sources/fwi/FUENTE.md:24-33`; la
lista de `smn_cap/FUENTE.md:21-24` sobrecuenta.

**Y lo que sí depende no está en ninguna lista de "fuentes":**

| lo que cuelga de la credencial | tamaño | qué pasa si se corta |
|---|---|---|
| `red_vial` **provincial** (`red_vial/carga.py:269`) | **16.727 de 20.345 tramos (82,2 %)**, 964 rutas, 141.246 km | lo cargado no se borra, pero **deja de ser reconstruible** |
| `zonas_smn` (`smn/zonas.py:208`) | 168 zonas → **20.282 tramos con región** | sin región no hay umbral: `umbrales.clasificar` levanta `SinUmbral` |
| `smn_alertas` | 3.039 obs · **331.662 filas de evidencia / 185.791 amenazas** | ver §1 |
| `rutas_ra` | 27 obs · 3.261 filas · **140 amenazas forzadas a CRITICAL sobre 30 tramos** | ver §2 |
| `pasos_gna` | 61 obs · 291 filas · 15 CRITICAL sobre 3 tramos | ver §2 |
| `smn_acp` | 38 obs, **todas `tipo='otro'` y `severidad` NULL** | inerte hoy |
| `snmf` | 124 obs, todas `otro` · **12 filas de evidencia** | despreciable |
| `aparcaderos` | **0 observaciones**, dato de 2025-06-15 y 2024-05-30 | ninguna |

**Ningún fenómeno queda en cero si se corta.** Lo que se pierde es (a) el rol
`pronostico` oficial del SMN con horizonte de 3 días, (b) la única geometría de tramo en
un reporte de bloqueo, (c) **5.106 km de red que dejan de tener cualquier fuente vial
mirándolos** (578 tramos: 428 sólo por `rutas_ra`, 145 sólo por `pasos_gna`), y (d) la
capacidad de reconstruir la red y las zonas.

## Fase 0 — Lo que ya está hecho y hay que reconocer

**`smn_cap` cubre a `smn_acp` completamente y mejor, y a `smn_alertas` en todo el
contenido de alerta.** Dado de alta hoy, feeds CAP públicos de `ssl.smn.gob.ar`, sin
credencial, licencia **CC BY 4.0** declarada por el propio feed. Medido en la misma
ventana, tramos alcanzados vía `evento_tramo`:

```
smn_cap      3.315 tramos   56 eventos
smn_alertas  3.037 tramos   44 eventos
smn_acp        163 tramos    4 eventos
```

El mismo aviso entra idéntico por los dos canales, con el mismo `tipo` y la misma
`severidad`, y **el texto con el umbral cuantitativo —el que usa
`tests/test_umbrales_smn.py`— viaja en `<cap:description>`**: no se pierde.

**Dónde `smn_cap` pierde, y hay que decirlo:** el horizonte (portal llega a hoy+3, CAP a
`expires`; antelación media medida de `smn_cap`: 11,1 h, máx 47,8 h) y **la teselación de
168 zonas**, que no es dato de alerta sino geografía.

## Fase 1 — Salir del portal donde ya se puede (bajo riesgo)

Ordenado por relación valor/riesgo. Ninguna de estas toca el eje espacial.

1. **Resolver el solape `smn_acp` / `smn_cap`.** Hoy `smn_acp` es inerte
   (`tipo='otro'`, `severidad` NULL en las 38). La causa está identificada y **no es la
   que supone su propio `FUENTE.md`**: el `title` de la capa es una cabecera genérica y
   el fenómeno está en `descriptio`; `fuente.py:546` hace
   `tipo_de_titulo(titulo or descripcion)` y `titulo` nunca está vacío.
   **Arreglarlo sin decidir antes sería un error**: empezaría a reportar los mismos
   avisos que `smn_cap` con `linaje_raiz` distinto, y el mismo aviso del SMN volvería a
   contarse como dos testigos independientes — el bug que se cerró en `e315ac6`.
   *La decisión es retirar `smn_acp`, no arreglarlo.* 1-2 h.
2. **Sacar `fwi` y `mojones` de la lista de dependencias.** No dependen de la
   credencial. Es documentación, 1 h, y cambia cómo se lee el riesgo entero.
3. **Retirar `snmf` y `aparcaderos`.** 12 y 0 filas de evidencia; `aparcaderos` tiene
   dato de hace 14 y 27 meses y `sum(capacidad)=0`. No hay upstream (el reporte diario
   del SNMF da **404 verificado**; el parte de playas circula por WhatsApp). Perderlos no
   cuesta nada operativo, y por eso mismo tampoco vale gastar en reponerlos. 2 h.
4. **Retirar `pasos_gna` con una salvedad.** Su parte más nuevo es del **2026-08-05** y
   declara 59 pasos cerrados contra 32 de `pasos_ar`, con sólo 3 en común — pero los 56
   propios son cierres **estructurales/estacionales** (Vuriloche, Pascua Lama, Pircas
   Negras), no novedad operativa. Antes de retirarlo hay que **catalogarlos a mano**,
   como ya se hizo con `paso_continuidad_vial`. 4-6 h.

**Al terminar la fase 1 la credencial sostiene sólo `smn_alertas` y `rutas_ra`** — y las
dos por lo que aportan de geografía, no de estado.

## Fase 2 — Las dos piezas duras

Éstas son el proyecto de verdad, y conviene no subestimarlas.

### 2a · La teselación de zonas del SMN — **el bloqueante sin salida conocida**

`zonas_smn` (168 polígonos) es lo que hace aplicable `config/umbrales_smn.yaml`, y sale
de `persistir_extra` de `smn_alertas`. **Ninguna capa pública identificada la publica.**
Sin ella, 20.282 tramos se quedan sin región, y por diseño (`smn/FUENTE.md:113-116`) eso
**no** devuelve "verde": levanta `SinUmbral`.

Tres caminos, en orden de preferencia:

* **Derivarla del CAP.** Cada aviso trae su polígono y su `areaDesc`. Acumulando avisos
  se puede reconstruir la teselación por observación — lento pero propio. *Sin verificar
  que converja.*
* **Pedirla.** Es geografía administrativa del SMN, no un registro protegido: es lo más
  razonable de gestionar.
* **Reemplazar el eje de regionalización** por uno propio (provincia, cuenca, altura).
  Es el más caro: cambia el significado de todos los umbrales.

**Hasta que esto se resuelva, `smn_alertas` no se puede retirar.**

### 2b · La traza provincial de `red_vial` — **hacerlo mal reinicia el histórico**

`Rutas_RA` aporta **16.727 tramos (82,2 %)**. Su campo `sag` deja escrito de dónde los
sacó SINAME, y eso **es** el mapa del upstream: OpenStreetMap (3.431), IDECOR (1.988),
DVP Buenos Aires (1.612), IDESF (1.541), AVP (935), IDELP (837), IDESA (727), AGVP Santa
Cruz (720), IDECORR (714), DVP Chaco (668) y diez IDEs más. **Son 20 IDEs provinciales
públicas + OSM: reconstruible, pero no es un scraper, son veinte.**

El atajo es **`ign:vial_provincial`** (`wms.ign.gob.ar/geoserver/ows`, **12.928 features
verificadas hoy, públicas**). Pero **es otra compilación, no la misma**, y su cobertura
contra los 16.727 tramos **no está medida**.

⚠️ **La advertencia que hay que leer dos veces.** Cambiar la traza reasigna
`evento_tramo`, `tramo_zona_smn`, `tramo_celda_clima`, `tramo_vigilancia` y `amenazas`.
No es una migración: **es un reinicio del eje espacial en el 82 % de la red**, con la
misma consecuencia que `CLAUDE.md` advierte para `LARGO_TRAMO_KM` — se destruye todo el
histórico acumulado por tramo. Si se hace, se hace **una vez, medido antes, y con el
histórico viejo preservado**.

Y el **estado** provincial en vivo no tiene upstream: son ~20 vialidades provinciales.
`vialidad_santa_fe` y `vialidad_buenos_aires` ya están `activa=false`, que es la medida
de la dificultad.

## Fase 3 — Que el mapa muestre lo que ya sabemos

Independiente de todo lo anterior y probablemente lo más visible.

Hoy `/mapa` tiene **dos capas**: `corredores` y `eventos`. **No dibuja ni amenazas ni red
vial** — o sea que la inferencia, que es el corazón del sistema, no se ve.

1. **Capa de amenazas por tramo**, con el estado y la distinción `forzada_por_cierre`
   (autoridad) vs. cálculo del modelo. Ya está en la base y en `consulta_ruta`.
2. **Capa de red vial** con la cobertura encima: qué tramos no mira nadie. Medido, es el
   dato más honesto que tenemos — **15 de los 49 tramos del corredor c1, el 30,6 %**.
3. **La consulta ruta × fecha en pantalla.** Hoy `cli.py ruta consultar` corre la cadena
   entera y sólo existe en la terminal.

*Corrección a un dato que circuló*: **no hay marcadores en el océano.** Las 175
geometrías de eventos vivos caen dentro de Argentina (lon −73,6 a −54,2; lat −54,8 a
−21,8). Que el mapa arranque mostrando el país entero **no es un bug**: los polígonos del
SMN cubren zonas enormes, así que la caja de todos los eventos *es* el país. Encuadrar
mejor es una decisión de producto.

## Fase 4 — El número de acuerdo, que es el objetivo real

Con las fases 1-3 hechas: para cada momento, **cuánto de lo que el portal declara aparece
en nuestro conjunto consolidado**, por fuente. Desagregado en: cuánto llega a un tramo,
cuánto se pierde y por qué causa. Es QA interno —no redistribución— y es **la métrica que
hoy no existe y que no depende del tiempo**, a diferencia del backtest.

Ese número es el que permite decir "nuestro observatorio da lo mismo que el oficial" con
un respaldo, que es exactamente lo que se busca.

## Fase 5 — Recién ahí, la capa vertical

Y acá hay que decir algo que no es cómodo: **de los cuatro verticales, tres tienen
cobertura y uno no existe.**

| vertical | fuentes propias | del portal |
|---|---|---|
| **Inundaciones** | `ina`, `ina_wfs`, `ina_pronostico`, `ana`, `inundacion`, `conae`, `shn` | **ninguna** |
| **Lluvias** | `clima`, `tiepre`, `ina_pluviometros`, `smn_cap` | `smn_alertas`, `smn_acp` |
| **Vial** | `vialidad_nacional`, `vialidad_cordoba`, `dnv_obras`, `ruta0`, `tomtom`, `fadeeac`, `pasos_ar`, `pasos_cl` | `rutas_ra`, `pasos_gna`, `aparcaderos` |
| **Minería** | **ninguna** | ninguna |

**Inundaciones ya es 100 % propio**: siete fuentes, cero dependencia. Ese vertical ya
está donde se quiere llevar a los otros.

**Minería no existe, y tampoco en SINAME.** Barriendo los 628 servicios del portal con
`miner|relave|dique de cola|cianur|yacimient|cantera` aparece **una sola capa**,
`pertenencias_mineras`, que es un polígono catastral: no corta rutas ni genera eventos.
No hay transporte de mineral, ni diques de cola, ni rutas mineras. **Servirían como capa
de exposición** (qué carga viaja por qué tramo), que hoy no es un eje del modelo. Sumar
el vertical minero no es "ponerle una capa de producto a datos que ya están": es
conseguir los datos desde cero.

## Lo que hay que resolver antes de comprometer una fecha

1. **Las zonas del SMN** (2a). Es el único bloqueante sin salida conocida, y bloquea
   retirar la fuente más grande del portal.
2. **Si se cambia o no la traza provincial** (2b). Es la decisión más cara y la más
   difícil de revertir.
3. **De dónde salen los datos de minería**, si ese vertical se va a prometer.

## Lo que quedó sin verificar, para que no se lea como resuelto

* Si el feed CAP publica avisos de **calor/frío**. Es agosto y no aparecieron.
* Si el feed ACP lista **todos** los avisos simultáneos siempre. Se vieron 2 a la vez, lo
  que refuta "sólo el último", pero no prueba exhaustividad. Riesgo medido: los avisos
  33263 y 33264 se emitieron con **4 minutos de diferencia**, y la fuente corre cada 15.
* La **cobertura real de `ign:vial_provincial`** contra los 16.727 tramos de `Rutas_RA`.
* Que **no exista** upstream público para Prefectura (`DSIG_Altura_Rios`), el NOA
  (`EstacionesHidroNOAV5`), ORSEP y aparcaderos. Lo verificado es que el proyecto ya los
  buscó y no los encontró.
* El `services?f=pjson` de la raíz del portal: sin él, los 628 servicios son *lo
  visible*, no *lo que hay*.
