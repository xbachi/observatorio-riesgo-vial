# Investigación: apps externas y estándares — qué copiar, qué usar como fuente, qué ignorar

**Fecha:** 2026-08-20 · **Método:** web en vivo + contraste contra el código del repo.

Este documento responde a una crítica externa que sostiene que el observatorio "reinventa"
estándares existentes (impact-based forecasting de la OMM, CAP) y que hay un género de
productos del que conviene copiar piezas. La crítica tiene razón en dos puntos, se equivoca
en cuatro, y **el hallazgo más valioso de la investigación no estaba en su lista**: es una
corrección de licencia que desbloquea la comercialización (§9).

**Cómo leer los veredictos.** Cada referencia recibe uno de cuatro:

- **COPIAR** — hay un mecanismo concreto que hoy no tenemos y deberíamos tener.
- **FUENTE** — sirve como dato de entrada al pipeline.
- **COMERCIAL** — no aporta al código; aporta al modelo de negocio.
- **IGNORAR** — con el motivo por escrito, para no volver a evaluarlo.

Toda afirmación de terceros lleva URL. Lo que no pude verificar está marcado
**[NO VERIFICADO]** y no se usa para sostener ninguna recomendación.

---

## 1. Resumen: la tabla

| Referencia | Veredicto | En una línea |
|---|---|---|
| **CAP (OASIS 1.2)** | **COPIAR** (de salida) | Ya lo ingerimos; falta **emitirlo**. Es la pieza con mejor relación esfuerzo/retorno del lote. |
| **OMM impact-based forecasting** | Ya implementado | `probabilidad.py` ya hace P×E×V con el vocabulario de la OMM. Falta **citarlo**, no construirlo. |
| **GDACS** | **IGNORAR** | Unidad país-evento; inservible para tramos de 10 km. Su método ya está copiado sin saberlo. |
| **USGS PAGER** | **COPIAR** (a futuro) | Publicar banda de incertidumbre, no un punto. Requiere calibración que todavía no tenemos. |
| **Meteoalarm** | Ya implementado | Percentiles regionalizados: es literalmente `umbrales_smn.yaml`, y con más granularidad. |
| **Watch Duty** | **COPIAR** (encuadre) | El humano verificador es la propuesta de valor. Ya está en el código, falta exhibirlo. |
| **Everstream** | COMERCIAL | No es competencia vial: riesgo de cadena de suministro. La frase "capa superpuesta" sí es correcta. |
| **Crisis24 / TopoONE** | COMERCIAL | Modelo analistas+plataforma. Cubre Argentina pero en seguridad/geopolítica, no vial. |
| **DTN** | **IGNORAR** (como amenaza) | Sin evidencia de clientes en Argentina. No es el competidor más probable, al contrario de lo que dice la crítica. |
| **Meteomatics** | **IGNORAR** | Precio no público, sin clientes argentinos verificados; no agrega sobre Open-Meteo para este caso. |
| **Tomorrow.io** | **VIGILAR** | El competidor real, y **no estaba en la lista de la crítica**. Expansión LATAM activa. |
| **RTTV** (project44 et al.) | COMERCIAL | La categoría comercial donde caería el producto. El foso son integraciones, no el modelo. |
| **Telemática argentina** | **HIPÓTESIS NO VERIFICADA** | La tesis del "foso aburrido" es plausible pero **no la pude sostener con datos**. Ver §7. |
| **ICEYE / Floodbase / Previsico** | **IGNORAR** (por ahora) | Precio no público. Hay alternativa abierta que hace el 80 %. |
| **Sentinel-1 / Copernicus EMS** | **FUENTE** | SAR gratuito que ve agua bajo nubes. El candidato serio de esta investigación. |
| **HERE** | **IGNORAR** | Se solapa con TomTom, que ya está integrado y con cuota controlada. |
| **OSRM / Valhalla** | **IGNORAR** (scope creep) | Ya existe `consulta_ruta.py` sobre itinerarios. El ruteo O-D es otro producto. |

---

## 2. Los dos estándares

### 2.1 Impact-based forecasting (OMM) — **ya está implementado; lo que falta es citarlo**

Los documentos existen y son los que la crítica dice: **WMO-No. 1150** (2015) y su
**Parte II, "Putting Multi-hazard IBFWS into Practice"** (2021), que agrega casos reales de
*cascading hazards* (un ciclón que dispara inundación, daño de infraestructura y afectación
sanitaria) y guía de implementación.
*([WMO-No. 1150](https://library.wmo.int/viewer/54669?medianame=wmo_1150_en_),
[Parte II](https://reliefweb.int/report/world/wmo-guidelines-multi-hazard-impact-based-forecast-and-warning-services-part-ii-putting))*

El vocabulario canónico es **hazard × exposure × vulnerability = risk**, donde *exposure* es
qué/quién está en riesgo y *vulnerability* la predisposición al daño.

**Y eso es exactamente lo que hay en el código, con el nombre de la OMM puesto en el
comentario.** `core/probabilidad.py:173` dice literalmente:

> `# RIESGO = probabilidad x exposicion x vulnerabilidad (doctrina OMM).`

- **Exposición**: TMDA por tramo (migración 056). Y `calcular_riesgo()`
  (`probabilidad.py:2806-2821`) trata `exposicion = None` como abstención, no como cero,
  con el argumento escrito: *"con exposicion cero cualquier riesgo da cero, y 'no sabemos
  cuanto transito pasa por aca' no es 'no pasa nadie'"*. Un tramo sin TMDA queda sin riesgo
  y se dice; no se rellena con un default.
- **Vulnerabilidad**: `factor_vulnerabilidad()` (`probabilidad.py:2730`) con dos motivos
  reales —puente con limitación de peso, y tasa base histórica de crecida del INA a 30
  años— arrancando en 1,00 porque *"cualquier otro numero estaria afirmando algo sobre los
  20.000 tramos de los que no tenemos ningun atributo"*. Incluso declara su propio solape
  con el aporte `prior_crecida` de la probabilidad en vez de disimularlo.

**Veredicto: ninguna acción de ingeniería.** La crítica se equivoca al decir que esto es
"una versión casera". Es la misma ecuación, con las abstenciones mejor tratadas que en la
guía. Lo que sí hay que hacer es **de comunicación**: cuando el documento se presente a
Vialidad o a un organismo, citar WMO-No. 1150 explícitamente. Es gratis y cambia cómo se lee.

**[NO VERIFICADO]** La estructura exacta de la matriz probabilidad × impacto (¿4×4?, colores)
no se pudo extraer: los PDF de la OMM no son legibles por la herramienta. Si se quiere
adoptar la matriz de comunicación tal cual, hay que abrir el PDF a mano. **No recomiendo
apurarlo**: nuestros cuatro estados (INFO/WATCH/WARNING/CRITICAL) ya cumplen esa función y
cambiarlos rompe `alertas.yaml`, el backtest y el histórico.

### 2.2 CAP — **acá la crítica tiene razón, y es lo más accionable del lote**

Estándar vigente: **OASIS CAP v1.2** (2010) ≡ **ITU-T X.1303 bis** (2014).
*([spec OASIS](https://docs.oasis-open.org/emergency/cap/v1.2/CAP-v1.2-os.html),
[ITU-T](https://www.itu.int/en/ITU-D/Emergency-Telecommunications/Documents/2020/T-REC-X.1303bis-201403-.pdf))*

Estructura: `<alert>` → uno o más `<info>` → `<area>` / `<resource>`. Obligatorios en
`alert`: `identifier`, `sender`, `sent`, `status`, `msgType`, `scope`.

Lo que importa para nosotros:

| Mecanismo CAP | Qué resuelve | Qué tenemos hoy |
|---|---|---|
| `msgType`: Alert / **Update** / **Cancel** / Ack / Error, con `references` al mensaje previo | Ciclo de vida y linaje de la alerta | `event_revisiones` (migración 053) + `clave_estable` (038). **Equivalente y más fuerte**: el nuestro es bitemporal. |
| `sent` / `effective` / `onset` / `expires` | Cuatro ejes temporales distintos | `publicado_en` / `capturado_en` / `ocurrido_desde` / `ocurrido_hasta` (migración 022). **Mapeo casi 1:1.** |
| `severity`, `certainty`, `urgency`, `responseType`, `category` | Vocabularios cerrados | `severidad`, `probabilidad_ocurrencia`, `naturaleza_ventana`, enums propios. Cercano pero **no idéntico**. |

**La crítica dice "estás por escribir a mano una máquina de estados que existe desde 2004".
Eso es falso: ya está escrita, y es mejor que la de CAP** —CAP no tiene *transaction time*,
así que no puede responder "qué sabía el sistema en el momento T", que es la pregunta que
define un backtest.

**Pero la conclusión práctica de la crítica igual se sostiene, por otro camino.** Hoy
`core/cap.py` es sólo un par de helpers de parseo (polígono lat,lon → GeoJSON y fecha ISO
8601) que comparten `smn_cap` y `shn`; cada fuente parsea su propia variante. Y sobre todo:
**no emitimos CAP**. La única salida a terceros es el webhook de alertas con formato propio
más las rutas de lectura de `web/app/api/*`.

**Veredicto: COPIAR, pero sólo la mitad de salida.** Emitir CAP 1.2 desde `core/alertas.py`
es lo que convierte al observatorio en algo con lo que un organismo puede integrarse sin
pedirnos documentación. No hace falta refactorizar el modelo interno —sería un
retroceso—: alcanza con un **serializador** de amenaza/alerta a CAP.

**Sobre la ingesta CAP, la crítica se equivoca de nuevo:** dice "andá al Registry de la OMM
y fijate qué publica Argentina; si el SMN tiene feed, tenés ingesta estandarizada sin llamar
a nadie". Verificado: el SMN **está** registrado y operativo, con feed en
`https://ssl.smn.gob.ar/CAP/AR.php`
*([WMO Register of Alerting Authorities](https://alertingauthority.wmo.int/))* — y **ya lo
ingerimos hace tiempo** (`smn_cap`, con licencia CC BY 4.0 relevada en
`docs/licencias_fuentes.md`). Del resto —INA, SHN, Defensa Civil— **no hay feed CAP
registrado verificable**; el SHN publica un CAP propio que ya ingerimos por fuera del
registro. No hay ingesta gratis esperando ahí.

El dato del **97 % de la población mundial** (90 % operativo + 7 % en desarrollo) es real y
viene de la **IFRC Alert Hub Initiative**
*([PrepareCenter](https://preparecenter.org/story/the-ifrc-alert-hub-initiative-spurs-innovation-for-effective-emergency-alerting/))*.
Es un buen argumento para emitir CAP, no para ingerirlo.
## 3. Agregadores públicos — GDACS, PAGER, Meteoalarm, Watch Duty

### 3.1 GDACS — **ignorar como fuente, nada que copiar en el score**

Qué es: sistema del JRC/UNOCHA que puntúa desastres globales. Score numérico único
aplicado con la MISMA función a todos los tipos de amenaza (terremoto, ciclón,
inundación, volcán) → verde [0,1–0,99] / naranja [≥1] / rojo. Integra magnitud física ×
población expuesta (GHSL/Copernicus) × capacidad de respuesta (índice INFORM; Argentina
tiene vulnerabilidad 2,8 y LCC 3,5). Metodología publicada, API JSON/GeoRSS, CC BY 4.0.
*(gdacs.org/documents/2025/GDACS_MHEWS_guide.pdf, gdacs.org/knowledge/models_eq.aspx,
gdacs.org/feed_reference.aspx)*

**Veredicto: ignorar.** Dos razones, y ninguna es de calidad del producto:

1. **Como fuente no sirve**: la unidad es país-evento. Un observatorio cuya unidad
   espacial es un tramo de 10 km no puede consumir un score nacional. La resolución y la
   latencia están dos órdenes de magnitud por encima de lo que se necesita.
2. **Como método ya está copiado sin saberlo**: la crítica dice que el problema #1 va a
   ser "¿cómo comparo una crecida con una nevada?". Eso ya está resuelto en
   `core/probabilidad.py`: un noisy-OR ponderado colapsa los 8 fenómenos (lluvia, viento,
   nieve, visibilidad, crecida, fuego, bloqueo, conflicto) a una probabilidad única en
   [0,1] y de ahí a cuatro estados por umbrales (`config/reglas_probabilidad.yaml:186-188`
   — watch 0,40 / warning 0,65 / critical 0,85). Es la misma jugada de GDACS: una función
   común a todas las amenazas y una escala de colores encima.

Lo único que GDACS tiene y el observatorio no es la **normalización por capacidad de
respuesta** (el LCC del INFORM). El análogo argentino existiría a nivel tramo y hoy está a
medias: `servicios_emergencia` + `tramo_servicio` (migración 110, 4.893 hospitales,
comisarías y cuarteles a 25 km) ya es exactamente ese dato, y está deliberadamente **fuera
del motor** porque es contexto operativo, no probabilidad de corte. Esa decisión es
correcta y GDACS no da ningún argumento para revertirla: GDACS mezcla los ejes porque
responde "¿a dónde mando ayuda?", no "¿se corta este tramo?".

### 3.2 USGS PAGER — **copiar una sola cosa: el rango, no el punto**

Qué produce: alerta por color + rango de víctimas y de pérdidas económicas, con la
incertidumbre comunicada como **histograma de probabilidad por banda de pérdida**, no como
un número con ±. El factor de error declarado sobre fatalidades es de 5 a 10×. Tres
modelos (empírico, semiempírico, analítico) con curvas de fatalidad calibradas por país
contra el histórico. *(earthquake.usgs.gov/data/pager/faq.php, background.php; Jaiswal &
Wald, metodología en PDF)*

**Veredicto: copiar el método de comunicación.** Es la crítica más justa de todo el lote y
apunta a un hueco real. Hoy el sistema publica `probabilidad = 0,61` — un punto sin banda.
PAGER dice: nunca publiques el punto solo.

Traducido: en vez de "0,61 de corte en 24 h", "probabilidad de corte 0,61 (banda 0,45–0,78)"
y, cuando haya histórico suficiente, "duración esperada 6–14 h". El insumo para la banda ya
está: `impactos` (migración 043) guarda magnitud medida → consecuencia observada con firma
humana, y `core/backtest.py` ya calcula Brier. Falta el paso de convertir esa calibración en
una banda publicada.

Advertencia que va con la copia: PAGER puede dar bandas porque tiene décadas de sismos
calibrados por país. El observatorio tiene meses de datos. **Publicar una banda antes de
tener con qué calibrarla es peor que publicar el punto**, porque una banda inventada parece
rigor. La forma honesta hoy es publicar el punto con la composición (que ya se hace) y
declarar que la banda llega cuando `impactos` tenga masa.

### 3.3 Meteoalarm — **nada que copiar: ya está implementado**

Cómo normaliza entre decenas de servicios nacionales con criterios distintos: **percentiles
climatológicos por región, no valores absolutos** (return period). El 99° percentil de
Noruega no es el de España, y el sistema no intenta que lo sean; cada servicio nacional fija
sus umbrales contra SU climatología y Meteoalarm agrega vía CAP. Tiene hub con API
(`api.meteoalarm.org/hub/v1`). *(ECMWF, "European meteorological warnings: EUMETNET
Meteoalarm system")*

**Veredicto: ninguna acción. Ya lo hacemos, y con la misma advertencia por escrito.**
`config/umbrales_smn.yaml` implementa exactamente eso: umbrales oficiales del SMN
regionalizados por las 8 regiones del organismo, mapeados por `zonas_smn` (168 zonas, que
distinguen cordillera de llanura DENTRO de una provincia — una granularidad que Meteoalarm
no tiene, porque su unidad es el país). Y el YAML ya dice en el comentario de la línea 41
que seis de las ocho regiones son **percentil climatológico y no calibración contra impacto**,
con un campo `base` por región justamente para que no se comparen como si fueran la misma
escala.

La analogía de la crítica ("es el mismo problema que entre las 20 vialidades provinciales")
es correcta pero apunta al lugar equivocado: el problema provincial no es de umbrales
meteorológicos —esos ya están regionalizados por el SMN— sino de **identidad de rutas**, que
es un problema abierto y documentado: `ruta` no incluye provincia, 11.235 de 20.345 tramos
comparten clave `(ruta, km_desde)`. Meteoalarm no ayuda con eso.

### 3.4 Watch Duty — **copiar el encuadre, y es la observación más valiosa del lote**

Qué es: ONG 501(c)(3) que sigue incendios en EE.UU. con scanners de radio 24/7 y feeds
oficiales, triados por bomberos, despachadores y reporteros —activos y retirados— bajo un
código de conducta estricto. Gratis, sin publicidad. Llegó a ~10 M de usuarios tras los
incendios de Los Ángeles de 2025 y se expandió a inundaciones; lo usan equipos de rescate y
organismos, no sólo el público. *(watchduty.org, watchduty.org/solutions/overview, WSLS
2026-06-22)*

**Veredicto: copiar el encuadre.** La crítica acierta: el proyecto trata la carga y
verificación humana como deuda técnica a automatizar, y Watch Duty demuestra que es la
propuesta de valor. Pero acá el proyecto está mejor parado de lo que cree, porque la pieza
ya existe y sólo está mal nombrada:

- `alerta_respuestas` ya captura la decisión del operador (despacho/demora/desvío/cancela)
  y la escribe en `impactos` con `origen` manual.
- `impactos` ya exige `verificado_por` / `verificado_en` para la verdad de campo.
- `core/backtest.py` ya cuenta cuántos aciertos son **circulares** (el pipeline coincidiendo
  consigo mismo), que es precisamente lo que distingue a un verificador humano de un
  agregador de RSS.

Lo que falta no es código sino **exhibirlo**: hoy "verificado por un analista" no aparece en
la UI como un sello. Watch Duty vende eso en la primera pantalla.

---

## 4. Comerciales de riesgo — y quién es realmente el competidor

### 4.1 Everstream Analytics — **COMERCIAL**

Inteligencia de riesgo de **cadena de suministro**: geopolítico, proveedores, clima y sus
consecuencias, integrado por API con TMS y ERP (Oracle, SAP).
*([integraciones](https://www.everstream.ai/integrations/))*

La frase de la crítica —"es una capa de inteligencia superpuesta, no un sistema de registro;
no intentes ser el TMS de tu cliente"— **es correcta y vale adoptarla como principio de
arquitectura**. Pero Everstream no es competencia: su eje es *anticipar disrupción de una
cadena de proveedores*, no *predecir el corte de un tramo de ruta*. Un cliente puede tener
los dos. **[NO VERIFICADO]** su precio (se citan USD 500–1.000/mes sin fuente oficial).

### 4.2 Crisis24 / TopoONE — **COMERCIAL**

Crisis24 (GardaWorld) son **analistas humanos** de riesgo, y TopoONE su plataforma de
orquestación de eventos. Cubre Argentina
*([alertas](https://crisis24.garda.com/alerts/argentina))* pero en **seguridad y
geopolítica**, no vial: no es un sensor meteorológico ni hidrológico.

Lo que vale es el modelo que señala la crítica: **analistas + plataforma, vendido como
servicio, permite cobrar antes de que el software esté maduro.** Eso se combina con el
punto de Watch Duty (§3.4): en los dos casos el humano no es un costo a amortizar, es el
producto. Es la observación de negocio más útil de todo el ejercicio.

### 4.3 DTN — **IGNORAR como amenaza competitiva**

Tiene Weather API y productos de road weather
*([DTN Weather API](https://www.dtn.com/resources/api-data-integrations/weather-api/))*,
precio no público. **La búsqueda no encontró evidencia de clientes ni operación en Argentina
o LATAM.** La crítica afirma que DTN "es tu competidor más probable en el ángulo
clima+logística y deberías estudiar cómo empaqueta y cobra": **esa afirmación no se sostiene
con lo que pude verificar.** Su footprint es EE.UU./Europa.

### 4.4 Meteomatics — **IGNORAR**

1.800+ parámetros, cobertura declarada de LATAM, resolución hiperlocal
*([pricing](https://www.meteomatics.com/en/pricing/))*. **Precio no público** (custom por
volumen, trial de 14 días). Sin clientes argentinos verificados. Para el caso vial argentino
no agrega nada sobre Open-Meteo que justifique un costo desconocido: nuestro cuello de
botella no es la resolución del modelo global sino **la ausencia de dato de campo sobre qué
tramos se inundan** (`fuentes_candidatas.md` §6.7.1), y eso Meteomatics no lo tiene.

### 4.5 Tomorrow.io — **VIGILAR (y no estaba en la lista)**

Satélite propio + estaciones, vertical explícita de logística y transporte, con clientes
operativos reales y expansión LATAM activa
*([logistics](https://www.tomorrow.io/solutions/logistics-transportation/))*.
**Es el competidor más plausible del lote, y la crítica no lo menciona.** No tiene footprint
argentino publicado todavía. También apareció **Xweather / RoadAI** (Vaisala), road weather
con observaciones propias, sin presencia LATAM clara
*([RoadAI](https://www.xweather.com/products/roadai))*.

**Acción: ninguna técnica. Poner a Tomorrow.io en una lista de vigilancia** y revisarlo si
anuncia Argentina.

---

## 5. La categoría comercial: RTTV — **COMERCIAL**

project44, FourKites, Shippeo, Transporeon, Descartes MacroPoint. La crítica acierta en que
es la categoría donde caería el producto y que no estaba mapeada.

**Los dos números citados son correctos**, verificados en su fuente:

- project44: **+1.400 integraciones de telemática y 80 de TMS/ERP**
  *([BusinessWire, RTTV Report 2024](https://www.businesswire.com/news/home/20241008385787/en/Real-Time-Transportation-Visibility-Platforms-Research-Report-2024-Featuring-Key-Players---Project44-FourKites-Shippeo-Transporeon-and-Descartes---ResearchAndMarkets.com))*
- Shippeo: **+1.100 sistemas integrados**
  *([Shippeo](https://www.shippeo.com/press-releases/shippeo-expands-tracking-to-62-countries-doubling-network-of-carrier-integrations))*

Gartner posiciona a project44 y Shippeo como Leaders en su MQ 2024
*([Gartner](https://www.gartner.com/en/documents/5298863))*. **Ninguno tiene presencia
documentada en Argentina.**

Que el foso sea la conectividad y no el modelo de riesgo es **plausible y consistente** con
esos números, pero es una inferencia, no un dato: no encontré un análisis que lo afirme.

---

## 6. La tesis del "foso aburrido" — **NO VERIFICADA, y es la más importante de revisar**

La crítica sostiene: *"en Argentina el universo de telemática es chico; diez o quince
proveedores cubren el 90 % de los camiones; ese trabajo project44 no lo va a hacer nunca
porque el mercado no le justifica. Es tu única barrera defendible y es aburrida."*

Es el argumento estratégico central de toda la crítica y **no lo pude sostener**:

- **Sí existe el ecosistema**: CERSAT nuclea **80+ socios** de rastreo satelital en Argentina
  (America GIS, GPSTEC, CENTERSAT, Segurcom, Rinho Telematics, Logística DCN, entre otros)
  *([CERSAT](https://cersat.ar/nuestros-socios/))*.
- **Pero 80+ socios no es "diez o quince proveedores"**, y no hay dato público de
  concentración de mercado que sostenga el 90 %. **La premisa podría estar invertida**: un
  ecosistema fragmentado en decenas de actores sin API pública documentada no es un foso
  barato, es un pantano caro.
- **No hay mandato regulatorio** de rastreo confirmado que fuerce un dataset común: la CNRT
  supervisa el transporte *([CNRT](https://www.argentina.gob.ar/transporte/cnrt))* pero no
  encontré una obligación de telemática que cree un estándar aprovechable.

**Veredicto: antes de invertir tres meses en integraciones de telemática hay que medir la
concentración real del mercado.** Si son 80 proveedores sin API, la estrategia que la
crítica presenta como "tu única barrera defendible" es la más cara del documento. Esto es
una pregunta de negocio a resolver con llamadas, no con código.

---

## 7. Inundación satelital — **el mejor candidato a fuente nueva**

Es la amenaza principal en corredores argentinos y el hueco conocido: `fuentes_candidatas.md`
§6.7.1 dice que los **tramos históricamente inundables** son "el insumo más importante y no
existe público", y §6.7.6 que saber que Rosario está a 5,10 m no dice qué tramo de la RN9 se
moja.

**Privados — IGNORAR por ahora:** ICEYE (constelación SAR propia, pronóstico de inundación a
4 días con detalle a nivel de edificio, actualización diaria)
*([ICEYE](https://www.iceye.com/solutions/insurance/flood-insights))*, Previsico (modelado
probabilístico con actualización horaria)
*([Previsico](https://previsico.com/intel-platform/api))* y Floodbase. **Ninguno publica
precio**, y los tres apuntan al mercado de seguros paramétricos, que paga órdenes de
magnitud más que un observatorio interno.

**Abierto — FUENTE, y es la recomendación:** **Sentinel-1 (SAR de la ESA, gratuito)** ve el
agua **a través de las nubes**, que es precisamente el gap que la crítica atribuye a SINAME,
y ya existen algoritmos de Global Flood Monitoring en near-real-time sobre él
*([revisión en Remote Sensing of Environment, 2025](https://www.sciencedirect.com/science/article/pii/S0034425725005127))*.
**Copernicus EMS Rapid Mapping** cubre el mundo pero **se activa por pedido de una autoridad
autorizada** *([Copernicus EMS](https://emergency.copernicus.eu/))*: no es un feed continuo
y **no sirve como fuente automática** — sí como evidencia histórica puntual.

**Lo que esto habilita, y es lo importante:** no es "otra capa de medición". Es la vía para
construir el dataset de **tramos inundables** que hoy falta — cruzando huellas de agua
históricas de Sentinel-1 contra los 20.345 tramos de `red_vial`. Eso convierte un pendiente
declarado como "no existe público" en un problema de procesamiento con dato gratuito.

**[NO VERIFICADO]** El costo de cómputo de procesar SAR sobre Argentina y la latencia real
alcanzable. Antes de comprometerlo hace falta un spike, como se hizo con
`docs/spike-nowcasting-pysteps.md`.

---

## 8. Ruteo — **IGNORAR: es scope creep, y además ya está resuelto lo que importa**

HERE ofrece ruteo de camiones con +30 parámetros; TomTom —que ya integramos, con cuota
controlada por `sources/tomtom/MAPEO.md`— cubre el tráfico. OSRM (~5–10 ms por consulta) y
Valhalla (~10–30 ms) autoalojados sobre OSM evitan el vendor lock
*([comparativa](https://stackshare.io/stackups/osrm-vs-valhalla))*, con **[NO VERIFICADO]**
la calidad de OSM en rutas argentinas.

**Pero la pregunta está mal planteada, y el repo ya la respondió.** El ruteo O-D contesta
"¿por dónde voy si esto se corta?". El observatorio contesta "¿esto se corta?". Y el puente
entre ambos —consumir un itinerario concreto— **ya existe**:

- `core/itinerarios.py` convierte un itinerario en tramos ordenados.
- `core/consulta_ruta.py` cruza esos tramos con una ventana temporal y devuelve amenazas,
  eventos **reconstruidos como se veían** (sin fuga de futuro) y un vocabulario cerrado de
  **abstenciones** (`tramo_nunca_observado`, `riesgo_no_calculable`, …).
- `cli.py ruta consultar` cierra la cadena y está comentado como *"la consulta que el
  cliente compra"*, con la decisión de que **no existe un veredicto "salir"** porque sería
  "la afirmación más fuerte posible sostenida con la evidencia más débil disponible".

Agregar un motor de ruteo no mejora ninguna de esas piezas: agrega la responsabilidad de
recomendar por dónde ir, que es otro producto y otro riesgo legal.

---
## 9. El hallazgo que no estaba en la lista: **el bloqueo de GloFAS es del canal, no del dato**

Esto no lo pidió la crítica y es lo más accionable del documento.

`docs/licencias_fuentes.md` registra hoy que `inundacion` (GloFAS vía Open-Meteo) es
**CC BY-NC 4.0** y, en el pendiente n.º 2 ("Hay que resolver antes de vender"), concluye:

> *"GloFAS es CC BY-NC aun con plan pago: o se acepta que el pronóstico de caudal no se
> vende, o se busca la fuente Copernicus directa con sus términos."*

**Verificado en las tres puntas de la cadena, esa conclusión es incorrecta:**

1. **El dato de origen no es no-comercial.** GloFAS se distribuye por el **CEMS Early Warning
   Data Store** bajo la **"CEMS-FLOODS datasets licence"**
   *([texto](https://cds.climate.copernicus.eu/licences/cems-floods),
   [dataset](https://ewds.climate.copernicus.eu/datasets/cems-glofas-forecast))*. Esa licencia
   **no tiene cláusula non-commercial**: permite reproducción, distribución, comunicación
   pública, adaptación y modificación, y sólo exige atribución —*"Generated using Copernicus
   Emergency Management Service information [Year]"*, o *"Contains modified…"* si el dato se
   modificó—. La propiedad intelectual queda en la UE, y hay datos restringidos por el
   artículo 12 del Reglamento Delegado (UE) 1159/2013 que requieren registro específico.
2. **Copernicus además liberalizó en general**: desde el **2 de julio de 2025** la "Licence to
   Use Copernicus Products" fue reemplazada por **CC-BY** en CDS, ADS y **EWDS** —donde vive
   GloFAS—
   *([anuncio ECMWF](https://forum.ecmwf.int/t/cc-by-licence-to-replace-licence-to-use-copernicus-products-on-02-july-2025/13464))*.
3. **El "NC" viene del plan gratuito de Open-Meteo, no del dato.** Sus términos declaran los
   datos bajo **CC-BY 4.0** y restringen por contrato: *"sólo puede utilizar los servicios
   gratuitos de la API para fines no comerciales"*, mientras que Standard, Professional y
   Enterprise **habilitan uso comercial** *([términos](https://open-meteo.com/en/terms),
   [pricing](https://open-meteo.com/en/pricing))*.

**Consecuencia práctica:** contratar el plan pago de Open-Meteo resuelve de una sola vez
`clima`, `reanalisis` **e `inundacion`**. No hay que elegir entre "no vender el pronóstico de
caudal" y "reimplementar el acceso directo a Copernicus". El pendiente n.º 2 de
`licencias_fuentes.md` se cierra pagando la suscripción y agregando la atribución de CEMS.

**[NO VERIFICADO] los precios exactos.** La página de pricing no expuso montos a la
herramienta; se citaron USD 29/mes (Standard, 1 M llamadas) y USD 99/mes (Professional, 5 M)
pero **no los pude confirmar** — hay que mirarlos a ojo antes de presupuestar. Lo que sí está
verificado es la **estructura**: gratuito 300 k llamadas/mes no comercial (600/min, 10 k/día),
y tres planes pagos que otorgan licencia comercial.

> Corolario que conviene anotar: este caso es la razón por la que
> `sources.reuso_comercial` distingue `desconocido` de `permitido`. El error no estuvo en
> ser conservador —lo correcto era registrar NC y seguir—, sino en que **la licencia del
> canal se copió como si fuera la del dato**. Vale revisar si el mismo error existe en otras
> filas: `focos_viirs` (dato NASA abierto, canal FeatureServer de Esri) tiene exactamente la
> misma forma.

---

## 10. Propuesta priorizada

Ordenada por relación esfuerzo/retorno. Los tres ejes se mantienen separados a propósito:
lo que entra como **fuente**, lo que cambia el **motor**, y lo que es **negocio**.

### Ahora — barato y desbloquea plata

| # | Acción | Eje | Por qué ahora |
|---|---|---|---|
| 1 | **Contratar el plan pago de Open-Meteo** y agregar la atribución de CEMS | licencia | §9. Es una tarjeta de crédito, no ingeniería, y cierra el pendiente que bloquea vender el pronóstico de caudal. |
| 2 | **Corregir `docs/licencias_fuentes.md`**: separar licencia del dato vs del canal en `inundacion`, y auditar `focos_viirs` con el mismo criterio | licencia | El documento hoy afirma algo verificablemente falso. Es media hora. |
| 3 | **Citar WMO-No. 1150 en la documentación** de `probabilidad.py` y en el material que se muestre a organismos | comunicación | Ya cumplimos la doctrina; no la estamos cobrando. Gratis. |
| 4 | **Exhibir "verificado por analista"** en la UI de eventos y alertas | producto | §3.4. El dato ya está en `impactos.verificado_por`; hoy no se ve. Es lo que nos separa de un agregador de RSS. |

### Después — vale la pena, cuesta trabajo real

| # | Acción | Eje | Por qué |
|---|---|---|---|
| 5 | **Emitir CAP 1.2** desde `core/alertas.py`: un serializador amenaza/alerta → `<alert>`+`<info>`+`<area>`, con `msgType` Alert/Update/Cancel derivado de `event_revisiones` y `expires` del vencimiento | interoperabilidad | §2.2. Es lo que permite que un organismo se integre sin pedirnos documentación. **No tocar el modelo interno**: sólo serializar. |
| 6 | **Spike de Sentinel-1** para construir el dataset de **tramos inundables** cruzando huellas históricas de agua contra `red_vial` | fuente | §7. Ataca el hueco que `fuentes_candidatas.md` §6.7.1 declara "el insumo más importante y no existe público", con dato gratuito. Spike primero, como se hizo con pysteps. |
| 7 | **Medir la concentración real del mercado de telemática argentino** (llamadas, no código) | negocio | §6. Es la premisa de la única barrera defendible que propone la crítica, y hoy la evidencia disponible (80+ socios en CERSAT) la contradice. |

### No hacer

| Acción descartada | Motivo |
|---|---|
| Adoptar el score de GDACS | Unidad país-evento. Ya tenemos el mecanismo equivalente y con resolución de tramo. |
| Rehacer el modelo interno para que "hable CAP de entrada y salida" | Nuestro modelo bitemporal es **más expresivo** que CAP. Sólo se agrega la salida. |
| Reemplazar los cuatro estados por la matriz de la OMM | Rompe `alertas.yaml`, el backtest y el histórico, a cambio de nada. |
| Publicar bandas de incertidumbre estilo PAGER **hoy** | Sin calibración, una banda inventada parece rigor. Vuelve cuando `impactos` tenga masa. |
| Contratar Meteomatics, DTN, ICEYE, Floodbase o Previsico | Precio no público y ninguno ataca nuestro cuello de botella real (dato de campo argentino). |
| Integrar HERE | Se solapa con TomTom, ya integrado y con cuota controlada. |
| Motor de ruteo (OSRM/Valhalla/HERE) | Scope creep. `consulta_ruta.py` ya cubre el consumo por itinerario, que es lo que el cliente compra. |
| Estudiar arquitecturas tres meses más | La crítica cierra con esto y tiene razón: nada de esto ganó por arquitectura. |

---

## 11. Lo que la crítica acierta y lo que no

**Acierta en tres cosas:**

1. **Emitir CAP** es la mejor decisión de interoperabilidad disponible (§2.2).
2. **El humano en el loop es la feature, no la deuda técnica** (§3.4, §4.2). Es el punto más
   valioso y el que menos cuesta adoptar.
3. **El cierre**: nadie ganó por arquitectura, y tres meses estudiando arquitecturas en vez
   de formalizar acceso a fuentes es estudiar bien y perder igual. El pendiente n.º 1 de
   `licencias_fuentes.md` —la autorización formal del portal MinSeg, de la que cuelgan siete
   fuentes— sigue siendo más importante que todo lo de este documento salvo §9.

**Se equivoca en cuatro:**

1. **"Reinventás el impact-based forecasting de la OMM"** — está implementado, con la
   ecuación citada por nombre y las abstenciones mejor tratadas que en la guía (§2.1).
2. **"Estás por escribir una máquina de estados que existe desde 2004"** — ya está escrita, y
   `event_revisiones` es más expresiva que `msgType` porque tiene *transaction time* (§2.2).
3. **"DTN es tu competidor más probable"** — sin evidencia de operación en Argentina. El
   competidor plausible es **Tomorrow.io**, que no está en su lista (§4.3, §4.5).
4. **"Diez o quince proveedores de telemática cubren el 90 % de los camiones"** — no
   verificable, y CERSAT (80+ socios) apunta en contra. Es la premisa de su recomendación
   estratégica principal (§6).

**Y omite lo más importante:** el bloqueo de licencia que impide vender el pronóstico de
caudal era falso, y se destraba pagando una suscripción (§9).
