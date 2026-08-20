# 2ª Mesa de Monitoreo Hidroclimático — El Niño 2026

Documentación de la Mesa del **19/08/2026** y de qué le sirve al observatorio. Todo URL
citado acá fue probado con `curl` ese mismo día; lo que no respondió está marcado.

## 1. Qué fue y qué se leyó

Mesa federal convocada por la Subsecretaría de Recursos Hídricos (Secretaría de Obras
Públicas) con SMN, INA, ORSEP, AFE, COHIFE, CONAE, COREBE y el OHMC de Córdoba. Se
recibieron 7 archivos; los dos `PRESENTACION 19-08-26*.pptx` son **byte-idénticos**, así que
son **6 documentos distintos**:

| Documento | Organismo | Expone |
|---|---|---|
| `08_19_Mesa de monitoreo hidroclimatico_SMN.pdf` | SMN (Garbarini, Godoy) | ENOS/IOD/SAM/MJO, pronóstico trimestral de consenso, S2S semanas 1–4 |
| `Presentacion_COHIFE_20260819.pdf` | INA – SIyAH (Giordano) | Cómo se arma el alerta hidrológico: niveles de abstracción, escalas de pronóstico, calendarización de la amenaza, perspectiva a 30 días |
| `CONA_PLAN FEDERAL NIÑO_…_Álvaro Soldano.pdf` | CONAE | Humedad de suelo SMAP, API diario, estatus hídrico, perfil 50 cm, SAOCOM |
| `PRESENTACION EL NIÑO_corebe.pptx` | COREBE | Asimetría andina/llanura en años Niño (1970–2023) |
| `PRESENTACION 19-08-26.pptx` | OHMC Córdoba (Pierobon, Maisonnave) | Radares, red de estaciones, WRF 4 km |
| `Resumen-Nota Técnica Conjunta Nº 4.pdf` | UFSM + UNNE + APA Chaco | Cómo un municipio lee todo lo anterior |

Lo que el conjunto enseña no es un pronóstico: es **la cascada oficial de razonamiento** que
va de un forzante oceánico a una decisión local, y qué medio público alimenta cada escalón.

## 2. La cascada, escalón por escalón

Para cada escalón: quién lo dice, qué consume, cada cuánto, cómo lo leeríamos nosotros y **en
cuál de las tres capas del modelo cae** (medición / hecho reportado / inferencia propia).

### 2.1 Forzantes de gran escala — ENOS, IOD, SAM, MJO
SMN, mensual (ENOS/IOD/SAM) y semanal (MJO), sobre índices de NOAA/CPC, BoM y ECMWF.
Estado declarado el 19/08: El Niño **moderado**, con 100 % de probabilidad de permanencia en
ASO 2026 y expectativa de **moderado a fuerte** en los trimestres siguientes; IOD en
transición a fase positiva y con permanencia esperada; SAM neutral, con tendencia a negativa;
MJO activa.
**Capa: ninguna.** Es contexto de pantalla. No es medición sobre un tramo ni un hecho
reportado, y un índice global no entra al motor (§3.2).

### 2.2 Perspectiva trimestral de consenso
SMN, mensual, a 6 meses. ASO 2026: precipitación normal a superior en Litoral, Buenos Aires,
centro del país, norte de Patagonia y Comahue; temperatura superior a la normal en centro,
Litoral y NOA. NDE 26/27: por encima de lo normal en este de Paraguay, sur de Brasil, Uruguay,
Litoral y centro; **por debajo de lo normal en el NOA**, con más incertidumbre.
Se publica como mapa/PDF. **Capa: contexto.** El horizonte trimestral no es conmensurable con
las ventanas de 6–168 h del motor.

### 2.3 S2S — semanas 1 a 4
SMN, semanal, con análogos (S1–S2), ECMWF (S3) y GEFS, incluida la **probabilidad de
precipitación acumulada > 50 mm por subcuenca** (Paraguay medio-este, Iguazú, Paraná misionero-
paraguayo, Uruguay superior). Síntesis del 19/08: señal acotada en S1–S2 sobre Paraná y
Uruguay, nieve en Atuel y ríos patagónicos; señal creciente en S3–S4 sobre el Litoral.
**Capa: medición (predicción)**, si algún día se publicara como grilla. Hoy es imagen.

### 2.4 PMA y QPE/QPF por subcuenca
INA-SIyAH, diario. La precipitación es "la principal forzante hidrológica"; se expresa como
**Precipitación Media Areal** (lámina media en mm) por subcuenca y paso de tiempo, y se
generan tantas series de PMA como QPE se consuman. Publicado en `alerta.ina.gob.ar` (webmap,
CGI y API REST). **Capa: medición.** Es el análogo areal de lo que hoy guardamos por punto en
`weather_samples`.

### 2.5 Condición antecedente del suelo
CONAE, diario y semanal: **API diario** (`API_t = k·API_{t-1} + PP_t`, con k entre 0,85 y 0,98
según suelo, cobertura y estación, sobre 25 años de IMERG/TRMM/GPM), **estatus hídrico**
(percentil del API semanal contra la serie histórica), **humedad de perfil hasta 50 cm**,
**anomalía SMAP** (promedio histórico 2015–2026 menos la imagen del día, en pasos de 1, 3, 5
días y mensual) y **mapa SAOCOM a 100 m** validado contra red telemétrica.
**Capa: medición.** Tres de estos productos ya se ingieren (§4).
Cuidado de lectura, textual de la presentación: en la anomalía **el signo está invertido
respecto de la intuición** — anomalía negativa significa humedad actual *por encima* del
promedio, porque se calcula promedio − día.

### 2.6 Condiciones iniciales H/Q en puntos de reporte
INA-SIyAH, diario/horario: niveles y caudales observados, almacenamiento y extensión de
anegamiento en las áreas de aporte. **Capa: medición** (`niveles_rio`, `alturas_pna`).

### 2.7 Pronóstico en tres escalas encadenadas
El gráfico central del INA, y la regla más aprovechable de toda la Mesa:

| Reporte | Horizonte | Granularidad | Actualización |
|---|---|---|---|
| Diario (operativo) | 0–7 d | horaria/diaria | horaria/diaria; **refina la tendencia semanal paso a paso** |
| Semanal (táctico) | 7–15 d | diaria/semanal | diaria/semanal; **recalibra la perspectiva mensual paso a paso** |
| Mensual (estratégico) | +15 a +30 d | semanal/mensual | mensual, sobre línea de base climática |

Cortes: **7 días (corte operativo)** y **15 días (corte táctico)**.
**Capa: medición (predicción).**

### 2.8 Umbrales, peligrosidad y condición categórica
El pronóstico se convierte en decisión por tres traducciones sucesivas: severidad de la
amenaza (leve/moderada/alta/extrema, estadística de extremos), **umbrales operativos**
(vigilancia, alerta, evacuación, alerta amarilla/roja) y **condición hidrológica** en 5 clases
—aguas altas, medias altas, medias, medias bajas, bajas—.
**Capa: inferencia (ajena).** Cuando la consumimos es un dato de entrada, no nuestra
inferencia: `estaciones_hidro` ya guarda `nivel_alerta_cm`, `nivel_evacuacion_cm` y
`condicion_fuente`.

### 2.9 Calendarización de la amenaza (INA)
Transcripción completa de la tabla, tal como se presentó:

| Región | Q3 (onset) | Q4 – Q1 (desarrollo) | Q2 (offset) |
|---|---|---|---|
| Cuenca del Uruguay | Atención/Vigilancia (monitoreo QPE-QPF, recarga, pulsos → tránsitos) | Vigilancia (déficit antec., persistencia/pulsos → tránsitos) | Normalización (monitoreo convencional) |
| Tramo inferior del río Paraguay | Preparación/Atención (ajuste de proc., monitoreo QPE-QPF) | Vigilancia (pulsos + tránsito) | Normalización (monitoreo convencional) |
| Paraná Sup. / Iguazú | Atención (monitoreo QPE-QPF, recarga) | Vigilancia (déficit antec., persistencia · pulsos → tránsitos) | Normalización (monitoreo convencional) |
| Paraná Medio e Inferior | Preparación (análisis y ajuste de proc.) | Atención/Vigilancia (déficit antec., persistencia/volumen) | Vigilancia (tránsito de onda Delta, crecidas locales) |
| Tributarios de Llanura | Preparación (análisis y ajuste de proc.) | Atención/Vigilancia (monitoreo QPE-QPF, pulsos repentinos) | Vigilancia (déficit antec., crecidas locales) |

Lo importante no son los colores: es que **la misma región cambia de régimen de atención según
el trimestre**, y que el Paraná Medio e Inferior y los tributarios de llanura llegan tarde al
evento (preparación en Q3, atención recién en Q4-Q1) mientras Uruguay e Iguazú ya están en
atención desde Q3.

### 2.10 Estado y perspectiva a 30 días por río
Reporte del INA emitido el **2026-08-13**, con condición hídrica por tramo al **2026-08-18**:
Iguazú "escenario húmedo / altamente reactivo", almacenamiento cercano al 81 %, disminución
gradual de amplitud a 7–10 días y probabilidad de nuevos tránsitos en aguas altas a 30 días;
Paraná tramo argentino-paraguayo en "recuperación", aguas medias bajas/medias, con
probabilidad de nuevos tránsitos hacia septiembre/octubre; Paraná Corrientes–Rosario en
"ascenso sostenido" con base estable; Uruguay en "recarga y crecida", cuenca alta con
almacenamiento óptimo oscilante en ~87 % y puntas que exceden niveles de alerta en el tramo
medio e inferior. **Capa: inferencia ajena + medición.**

El producto concreto de este escalón, con su anatomía y sus trampas de lectura, está
diseccionado aparte en [`briefing_hidrologico_ina.md`](briefing_hidrologico_ina.md)
(mensaje 10467 del 19/08/2026).

### 2.11 Decisión local
La Nota Técnica Conjunta Nº 4 (UFSM/UNNE/APA Chaco) es el ejemplo del último escalón: SMN,
NOAA/CPC, IRI, ECMWF y OMM convergen en un evento fuerte o muy fuerte con máxima expresión
hacia fines de 2026, y aun así la nota se niega a traducir eso en inundación (§3.5).

## 3. Las reglas que se rescatan

### 3.1 Nosotros vivimos en los niveles 4–5, consumiendo 1–3
El INA clasifica sus productos por **nivel de abstracción**:

1. **Mediciones / insumos consistidos** — caudales, niveles, alturas hidrométricas, precipitación observada (numérico directo).
2. **Indicadores y anomalías** — desvíos, desvíos normalizados, ratios (numérico procesado).
3. **Estado del régimen hidrológico** — aguas bajas/medias/altas (categórico físico).
4. **Evaluación de peligrosidad** — leve/moderada/alta/extrema (categórico de amenaza).
5. **Umbrales operativos de gestión** — vigilancia/alerta/evacuación, semáforo (gestión operativa).
6. **Impacto territorial y socioeconómico** — afectación de agua potable, navegación, zonas productivas (alta síntesis / decisión).

Es el mismo eje que la separación de tres capas de este repo, y sirve para poner un límite:
consumimos 1–3 como **medición**, producimos 4–5 sobre `red_vial` como **inferencia propia**,
y el 6 —el impacto— es exactamente lo que la tabla `impactos` intenta registrar como verdad de
campo. Nunca al revés: consumir un nivel 5 ajeno y publicarlo como inferencia nuestra sería
lavar la autoría de la afirmación.

### 3.2 La asimetría andina/llanura: un Niño no es "más agua" en todos lados
COREBE comparó los años Niño (1972-73, 1982-83, 1986-87, 1991-92, 1997-98, 2015-16) contra la
media de la serie 1970–2023, en aforos de Bermejo (Pozo Sarmiento, Caimancito, El Colorado),
Pilcomayo (Misión La Paz), Paraguay (Puerto Pilcomayo) y Paraná (Corrientes):

- **Cuencas andinas (Bermejo, Pilcomayo)** — *paradoja*: derrame anual **menor** a la media
  histórica en el **60 % al 83 %** de los casos Niño, con **adelantamiento estacional crítico
  del pico de crecida (diciembre a marzo)**.
- **Cuencas de llanura (Paraguay, Paraná)** — *exceso*: superan sistemáticamente la media en el
  **83 % al 100 %** de los casos, con crecidas extraordinarias de **alta y prolongada
  persistencia**.

La regla explícita que dejaron: **no modelar `ONI = f(x)`**. Basar la operación en un índice
oceánico global ignora el filtro de la topografía local; la práctica correcta es un enfoque
multivariable en tiempo real que integre la dinámica atmosférica local (SALLJ) y los
desfasajes temporales entre picos. Para nosotros: **ningún índice estacional entra al motor
como variable**, y una señal de "año Niño" jamás debe propagarse pareja sobre `red_vial`.

### 3.3 Actualización en cascada y cadencia por fuente
El mensual se recalibra con el semanal y el semanal con el diario (§2.7). Y la Nota Técnica
agrega el disparador operativo: cuando se prevén precipitaciones importantes aguas arriba o se
observan ascensos rápidos, hay que pasar **de frecuencia semanal a diaria o subdiaria**.
Correlato directo en este repo: la cadencia de una fuente no es una constante de configuración
inocente. `marcar_vencidos` ya cuenta ciclos de la fuente más lenta contando sólo minutos
hábiles (migración 073); una fuente que sube su frecuencia porque hay evento y otra que no lo
hace **no sostienen un evento con la misma fuerza**, y esa asimetría ya está modelada. Lo que
esto agrega es que la frecuencia declarada puede ser *condicional al estado del mundo*, algo
que hoy no representamos.

### 3.4 La rapidez de respuesta es una propiedad de la cuenca
El Iguazú se declara "altamente reactivo" y por eso exige subir la frecuencia; el Paraná medio
llega por tránsito de onda con días de retraso. `estaciones_hidro.propagacion_dias_min/max` es
el campo donde esto vive hoy, y la Mesa confirma que es una propiedad de primer orden, no un
detalle.

### 3.5 Escenario probabilístico ≠ inundación
Textual de la Nota Técnica: el escenario "no implica automáticamente inundaciones ni impactos
récord", las señales de precipitación son espacialmente heterogéneas y las diferencias entre
ECMWF-SEAS5 y NOAA/NCEP-CFSv2 **desaconsejan trasladar una señal regional directamente a toda
la provincia o a toda la Cuenca del Plata**. Sobre GloFAS: la mediana del ensamble supera los
niveles de alerta y evacuación publicados para Corrientes desde noviembre de 2026, y aun así
"**no constituye un pronóstico operativo**" ni se puede trasladar a Barranqueras u otras
localidades. Es exactamente la disciplina del Brier de `core/backtest.py`: un valor central no
es un pronóstico, un umbral superado en una localidad no es un umbral superado en la vecina, y
la ausencia de una fila de impacto no es un cero. Ver `docs/glofas.md`.

## 4. Inventario de medios

Verificado el **2026-08-19**. "Ya lo tenemos" apunta a una ruta real del repo.

| Medio | Organismo | URL | Formato | Frecuencia | Licencia | ¿Ya lo tenemos? | Qué falta | Capa |
|---|---|---|---|---|---|---|---|---|
| Página y boletines de alerta | INA | `ina.gob.ar/alerta` (200) | HTML + PDF | diario / semanal / mensual | no declarada | no | los boletines PDF (perspectiva a 30 días) no se ingieren | contexto |
| Geoserver `public2` | INA | `alerta.ina.gob.ar/geoserver/public2/ows` (200, 56 capas) | WFS/GeoJSON | diario | no declarada | sí — `sources/ina/wfs.py` usa `ultimas_alturas_con_timeseries` y `tramos_condicion_params` | 52 capas sin usar; ver abajo | medición |
| Series temporales a5 | INA | `alerta.ina.gob.ar/a5/…` (200) | JSON | diario/horario | no declarada | sí — `sources/ina` | — | medición |
| Pronósticos `datosProno` | INA | `alerta.ina.gob.ar/pub/datos/datosProno` | JSON | diario | no declarada | sí — `sources/ina_pronostico` (tabla `pronostico_nivel`; señal `rio_pronostico` apagada en YAML) | validar contra corridas reales | medición |
| Repositorio https | INA | `alerta.ina.gob.ar/ina/` (200) | archivos | — | no declarada | no | inventariar qué hay | — |
| Perspectiva trimestral y S2S | SMN | `smn.gob.ar` (la ruta `/pronostico-trimestral` devolvió **403** con UA propio) | imagen/PDF | mensual / semanal | CC BY 4.0 sólo declarada en el feed CAP | parcial — `sources/smn`, `smn_cap`, `smn_acp` ingieren alertas y observación, no perspectiva | no hay dato estructurado | contexto |
| Estatus hídrico (API, percentil, CN) | CONAE | `geoservicios2.conae.gov.ar/geoserver/EstatusHidrico/wms` (200) | WMS | diario / semanal | no declarada | sí — `sources/conae` familias `api`, `percentil`, `cn` | — | medición |
| Humedad de suelos | CONAE | `geoservicios3.conae.gov.ar/geoserver/HumedadDeSuelos/wms` (200, 31 capas) | WMS | diario | no declarada | sí — familias `msm`, `msm_kr`, `psm`, `psm_kr` | — | medición |
| Estaciones (+400 EMAs) | OHMC | `estaciones-fe.ohmc.ar/api/v1/public` (200, JSON) | JSON REST | 10 min | **no declarada** | **no** | fuente entera | medición |
| Radares | OHMC | `radares.ohmc.ar/api/v1/radars` (200) | JSON + PNG | ~10 min | no declarada | no | ráster, sin dato vectorial | contexto |
| WRF 4 km | OHMC | `wrf.ohmc.ar` (200) | imágenes + descargas por variable | 2 corridas/día (06Z, 18Z) | no declarada | no | salidas por imagen, no serie | contexto |
| GloFAS | Copernicus vía Open-Meteo | `flood-api.open-meteo.com/v1/flood` | JSON | diario | Open-Meteo (CC BY 4.0) | sí — `sources/inundacion`, tabla `pronostico_caudal` (filtrar `NOT sospechoso`) | — | medición |
| ONI / SOI | NOAA CPC, BoM | — | — | mensual | dominio público | no | — | contexto |
| SEAS5 / CFSv2 | ECMWF, NOAA/NCEP | — | GRIB | mensual | restringida / registro | no | **fuera de alcance**: horizonte estacional | — |
| Niveles de embalse | ORSEP vía SINAME | — | — | por lote | `requiere_autorizacion` | sí — `sources/orsep`, `niveles_presa` | — | medición |
| Alturas | Prefectura vía SINAME | — | — | diario | `requiere_autorizacion` | sí — `sources/pna`, `alturas_pna` | — | medición |
| Niveles aguas arriba | ANA Brasil | `telemetriaws1.ana.gov.br` | SOAP/XML | horario | no declarada | sí — `sources/ana`, `niveles_rio` | — | medición |

### 4.1 Lo que apareció en `public2` y no estábamos mirando

El catálogo WFS del INA publica **56 capas**; usamos 2. Las que importan a la luz de la Mesa:

- **`hmfs_s2sep_flow_month_1..4` y `hmfs_s2sep_asmt_month_1..4`** — es la perspectiva S2S de
  caudal por mes, o sea el escalón §2.7 como **dato estructurado**, justo lo que se quería
  verificar. Están publicadas en el `GetCapabilities`, **pero hoy no responden**: tanto
  `GetFeature` como `DescribeFeatureType` fallan del lado del INA con
  `Unable to obtain connection: … password authentication failed for user "actualiza"`
  (HTTP 500, verificado 2026-08-19; `tramos_condicion_params` responde bien en la misma
  llamada, así que es específico de ese store, no del servidor). **Hay que reintentar**: si
  vuelve, es la mejor fuente de perspectiva hidrológica estructurada del país.
- `pma_gfs_3h`, `precip_diarias_view`, `precip_3horario_view`, `precip_horario_view`,
  `timeseries_areal`, `areas_pluvio` — PMA y QPE/QPF areal (§2.4).
- `ultimos_caudales_con_timeseries`, `ultimas_alturas_cume_dist` — caudal (hoy sólo leemos
  alturas) y la distribución acumulada, que es el percentil del §2.8 ya calculado.
- `last_prono_*`, `alturas_sim_view`, `caudales_sim_view`, `tabprono_parana` — corridas de
  modelo por punto de reporte.

### 4.2 Productos de la Mesa que **no** están publicados
La **anomalía SMAP** (promedio − día) que muestra CONAE no figura como capa: el workspace
`HumedadDeSuelos` publica humedad de perfil 50 cm (`DSS_MSM*`) y rango de percentiles
(`DSS_PSM*`), ambos ya ingeridos, pero no la anomalía ni el mapa SAOCOM a 100 m. Si se quiere,
hay que calcular la anomalía nosotros contra nuestra propia serie, y decir que es nuestra.

### 4.3 Puntos de reporte de la Mesa contra `estaciones_hidro`
De los 17 puntos citados, **15 tienen al menos una estación** en nuestro catálogo (375 filas,
361 activas): Andresito, Barranqueras, Concordia, Corrientes, Formosa, Goya, La Paz, Paraná,
Paso de los Libres, Puerto Pilcomayo, Reconquista, Rosario, San Fernando, Santa Fe y Santo
Tomé. **Faltan dos**: *Confluencia* no aparece con ningún nombre parecido, y *Yacyretá* sólo
figura por su localidad, **Ituzaingó** (operador `ina`, río `PARANAMED`) — que es la misma
sección, pero nadie que busque "Yacyretá" la encuentra. Vale un alias, no una fila nueva.

## 5. Qué haríamos con esto

Prioridad, sin implementar nada de esto todavía:

1. **OHMC como fuente de medición.** Es la única red de la Mesa con cero presencia en el
   repo, y `c1` (Rosario–Córdoba) cruza su área. Ver `ingest/sources/ohmc/FUENTE.md`.
2. **Reintentar las capas `hmfs_s2sep_*` del INA** (§4.1) hasta que el store vuelva. Es
   perspectiva de caudal estructurada; entraría como **medición (predicción)**, nunca como
   evento.
3. **Caudal del INA** (`ultimos_caudales_con_timeseries`): hoy leemos altura y no caudal,
   siendo que el pronóstico oficial razona en Q.
4. **Alias `Yacyretá → Ituzaingó`** en `estaciones_hidro`, y decidir si `Confluencia` merece
   alta.
5. **Contexto del dashboard, no señal**: estado ENOS/IOD/SAM, perspectiva trimestral y
   calendarización por región. Se muestran como marco de lectura, con la fecha de emisión
   visible, y sin tocar `amenazas`.

**Lo que NO entra al motor**, y conviene dejarlo escrito antes de que alguien lo intente:
ningún índice estacional (ONI, SOI, IOD, SAM) como variable de amenaza; ninguna perspectiva
trimestral o a 30 días como probabilidad sobre una ventana de 6–168 h; ningún GloFAS
estacional como umbral operativo. Las razones son las de §3.2 y §3.5, y son de los propios
organismos que producen esos datos.

**Verificaciones en vivo pendientes:**
- Si `hmfs_s2sep_*` vuelve a responder: esquema, cobertura y cadencia real.
- Si el OHMC declara términos de uso en algún lado (hoy no los publica).
- Cuánto histórico sirve `/mediciones` del OHMC hacia atrás (probado hasta febrero 2026, con
  dato).
- Si los boletines PDF del INA tienen una URL estable por fecha (para el escalón §2.10).
