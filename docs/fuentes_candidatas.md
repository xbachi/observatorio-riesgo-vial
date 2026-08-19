# Fuentes candidatas — Observatorio de Riesgo Vial Argentina

Investigación del **2026-08-15**. Toda URL con código HTTP anotado fue fetcheada ese día; lo
que no pude confirmar está marcado como **no verificada**. Corredores objetivo: Rosario–Córdoba
(RN9), Rosario–Bahía Blanca (RN33/RN35), Accesos AMBA (RN9/RN8/RN7/RN3/Acceso Oeste/
Panamericana), más frontera por su relevancia para carga internacional.

---

## 1. Servicio Meteorológico Nacional (SMN)

### 1.1 Feed CAP de alertas — **la fuente más valiosa de todas**

- **Índice**: `https://ssl.smn.gob.ar/CAP/AR.php` — **HTTP 200**, ~52 KB, RSS 2.0.
- **Detalle**: `https://ssl.smn.gob.ar/feeds/CAP/xml_generados/CAP_<YYYYMMDDhhmmss>_<Evento>_<Zona>_alertas_alertas_<n>.xml`
  — **HTTP 200**. Formato **CAP 1.2** OASIS (`urn:oasis:names:tc:emergency:cap:1.2`).
- **Auth**: ninguna, sin token ni API key.
- **Licencia**: el feed declara `Copyright 2025 SMN ... Licencia CC BY 4.0` → **uso comercial
  permitido con atribución**. Es la única fuente del lote con licencia explícita.

Índice (85 `<item>` al momento del fetch): `title`, `link`, `description`, `guid`, `pubDate`,
más `pubDate`/`lastBuildDate` de canal. Eventos observados: Viento 39, Nevadas 22, Tormentas 14,
Viento Zonda 10.

Estructura del CAP individual (verificada, ejemplo real):

```
identifier: urn:oid:2.49.0.1.32.0.2026.08.15.09.13.12 | sender: smn@smn.gob.ar
sent: 2026-08-15T09:13:12-03:00 | status: Actual | msgType: Update | references: <previa>
info: language=es-AR, category=Met, event=Viento, urgency=Future, severity=Moderate,
      certainty=Likely, onset=2026-08-16T15:00:00-03:00, expires=2026-08-16T20:59:59-03:00,
      headline, description, instruction
area: areaDesc (a veces vacío) + polygon="lat,lon lat,lon ..." (WGS84)
```

- **Frecuencia real**: `lastBuildDate` se regenera continuamente; avisos actualizados varias
  veces por día (`msgType=Update` con `references` a una versión 13 h anterior). Polleo
  razonable: **cada 5–10 min** sobre `AR.php` (52 KB) y fetch del XML sólo si hay `guid` nuevo.
- **Cobertura**: polígono explícito por alerta → intersección geométrica directa contra el
  buffer de cada corredor. No depende de nombres de departamento. Excelente.
- **Campos confiables**: `event`, `severity`, `certainty`, `urgency`, `onset`, `expires`,
  `polygon`, `description`, `identifier`, `references`.
- **Fragilidad**: baja (estándar CAP 1.2, esquema fijo). Riesgos: el hostname y que el índice
  sólo trae los últimos N avisos → hay que persistir historial propio.

### 1.2 Datos abiertos horarios (observaciones)

Base: `https://ssl.smn.gob.ar/dpd/descarga_opendata.php?file=observaciones/<archivo>`

- `datohorario<YYYYMMDD>.txt` — **HTTP 200**, 192 KB para 2026-08-14. Texto de ancho fijo:
  `FECHA HORA TEMP HUM PNM DD FF NOMBRE` (DD en grados, FF en km/h). *Ojo:* el archivo del día
  en curso no existe todavía y devuelve "El archivo no existe" **con HTTP 200** → detectar por
  contenido, no por status.
- `tiepre<YYYYMMDD>.txt` — **HTTP 200**, CSV `;`, actualizado durante el día. Campos:
  `estación;fecha;hora;estado del cielo;visibilidad;temp;sens.térmica;humedad;viento;presión`.
  Real: `Azul;15-agosto-2026;08:00;Nublado con llovizna;2.0 km;10.5;No se calcula; 96;Noreste  16;1001.8`.
  **La visibilidad en km es el único dato oficial directo para `visibilidad_reducida`.**
- Fragilidad: media. Texto posicional / CSV artesanal, sin contrato: se rompe si cambian
  columnas. Barato de parsear igual.

### 1.3 Pronóstico numérico WRF-SMN (AWS Open Data)

Bucket público `s3://smn-ar-wrf`, sin auth. Listado verificado — **HTTP 200**:
`https://smn-ar-wrf.s3.amazonaws.com/?list-type=2&prefix=DATA/WRF/DET/2026/08/15/` → claves
`DATA/WRF/DET/2026/08/15/00/WRFDETAR_01H_20260815_00_000.nc` (~31 MB c/u). NetCDF, corridas
00/06/12/18 UTC, salida horaria. Doc: `https://odp-aws-smn.github.io/documentation_wrf_det/`.
**Uso**: precipitación acumulada prevista y ráfagas por punto de ruta → es lo que permite
*anticipar* en vez de sólo reportar. Integración cara (NetCDF, 30 MB/hora). **No es MVP.**

### 1.4 Lo que NO funciona (importante)

- `https://ws.smn.gob.ar/alerts/type/AL` → **HTTP 404** (`Cannot GET`); `/AC`, `/IE`,
  `/map_items/weather`, `/map_items/forecast/1` → **HTTP 503** vía Cloudflare. La API no
  oficial `ws.smn.gob.ar` que circula en foros y repos de GitHub **está caída o cerrada**.
  No construir sobre ella.
- `https://www.smn.gob.ar/*` y `https://alertas.smn.gob.ar/` → **HTTP 403** (Cloudflare
  challenge). Scrapear el sitio del SMN no es viable sin navegador headless.
- Feed separado de "avisos a corto plazo" en formato máquina: **no verificado**, no lo encontré.
  Aparecen mezclados en el CAP como `urgency=Immediate`.

### 1.5 Mapeo a nuestros tipos de evento

| `event` CAP | Nuestro tipo | Notas |
|---|---|---|
| Tormentas | `agua_sobre_calzada` (candidato) + `visibilidad_reducida` | requiere confirmación por INA/histórico |
| Lluvias | `agua_sobre_calzada` (candidato) | |
| Nevadas | `nieve_hielo` | |
| Viento / Viento Zonda | `viento_fuerte` | crítico para camiones de lona/alto perfil |
| Niebla (si aparece) | `visibilidad_reducida` | complementar con `tiepre` |

---

## 2. INA — Instituto Nacional del Agua

> Ampliación del 2026-08-19: el catálogo `public2` del INA, la red del OHMC de Córdoba y los
> productos de CONAE que se presentaron en la 2ª Mesa de Monitoreo Hidroclimático están
> inventariados en [`mesa_hidroclimatica_nino_2026.md`](mesa_hidroclimatica_nino_2026.md).


Sorpresa positiva: **hay una API REST moderna, pública y sin token** (la "API a5" del sistema
SIyAH), de lejos la mejor fuente hidrológica del país. Base `https://alerta.ina.gob.ar/a5/`
(**HTTP 200**), formatos JSON/CSV/XML/GeoJSON (+ raster GTIFF/PNG), **sin auth para lectura**
(escritura sí requiere token). Doc:
`https://www.argentina.gob.ar/ina/recursos/aplicacionweb-datos-hidrologicos`.

```
GET /a5/obs/puntual/estaciones?pais=Argentina        -> 200, 2219 estaciones
GET /a5/obs/puntual/series?estacion_id=34&var_id=2   -> 200
GET /a5/obs/puntual/series/{series_id}/observaciones?timestart=2026-08-10&timeend=2026-08-16 -> 200
GET /a5/sim/calibrados                               -> 200 (~362 KB, catálogo de modelos)
GET /a5/sim/calibrados/289/corridas/last?includeProno=true -> 200 (pronóstico)
GET /a5/diario/reporte_diario                        -> 200 (HTML, reporte diario Cuenca del Plata)
GET /wml/  (WaterML)                                 -> 200 (redirige a /wml/gui)
```

Payloads reales:

```json
estacion: {"id":34,"nombre":"Rosario","geom":{"type":"Point","coordinates":[-60.63082,-32.94327]},
 "rio":"PARANAINF","propietario":"PNA","nivel_alerta":5,"nivel_evacuacion":5.25,"cero_ign":...}
observacion: {"series_id":29,"timestart":"2026-08-10T03:00:00Z","valor":2.97}
pronostico:  {"timestart":"2026-08-18T03:00:00Z","valor":2.9,"qualifier":"medio"|"inferior"|"superior"}
```

→ **banda de incertidumbre inferior/medio/superior a ~4 y ~11 días**. Muy usable.
**Los umbrales oficiales ya vienen en la API** (`nivel_alerta` / `nivel_evacuacion`, metros):

| id | Estación | Río | Alerta | Evacuación |
|---|---|---|---|---|
| 29 | Paraná | Paraná Inf. | 4.70 | 5.00 |
| 30 | Santa Fe | Paraná Inf. | 5.30 | 5.70 |
| 33 | San Lorenzo (San Martín) | Paraná Inf. | 5.20 | 5.70 |
| 34 | **Rosario** | Paraná Inf. | 5.00 | 5.25 |
| 35 | Villa Constitución | Paraná Inf. | 4.00 | 4.50 |
| 36 | San Nicolás | Paraná Inf. | 4.20 | 5.00 |
| 37 | Ramallo | Paraná Inf. | 3.50 | 4.00 |
| 40 | **Zárate** | Paraná de las Palmas | 2.00 | 2.20 |

- **Frecuencia**: observaciones diarias en series de Prefectura (PNA); hay series automáticas
  con paso más fino. Pronósticos con cadencia diaria/semanal según calibrado.
- **Fragilidad**: baja para la API (JSON estable con `schema` declarado); alta si se usa el
  `reporte_diario` HTML.
- **Legal**: sin términos de uso explícitos publicados. Dato público nacional: citar fuente y,
  si el producto es comercial, mandar mail a INA para dejarlo asentado. **Pendiente legal.**
- **Mapeo**: nivel ≥ `nivel_alerta` → señal de riesgo `agua_sobre_calzada` en accesos
  ribereños / bajos; ≥ `nivel_evacuacion` → señal fuerte. **No** implica corte de ruta por sí
  solo: el Paraná desborda zonas ribereñas, no la RN9 troncal.

---

## 3. Servicio de Hidrografía Naval (SHN)

Sin auth. URLs verificadas:

```
GET  /oceanografia/alturasHorarias.asp                 -> 200 (HTML, mareógrafos observados)
GET  /oceanografia/AlturasHorarias.asp?export=csv      -> 200 (CSV, 17.5 KB)   <- usar esta
GET  /oceanografia/Tmareas/Form_Tmareas.asp            -> 200 (formulario)
POST /oceanografia/Tmareas/RE_TablasDeMarea.asp        -> 200 (HTML, predicción astronómica)
     body: FAnio=2026&FMes=08&Localidad=BSAS
```
(host `https://www.hidro.gob.ar`)

CSV real (separador `;`, latin-1, ~10 días, paso horario a los :45):

```
Fecha y hora;Martín García;San Fernando;Buenos Aires;Pilote Norden;La Plata;Atalaya;Oyarvide;San Clemente;Mar del Plata;Puerto Belgrano;Ushuaia
15/08/2026 07:45;0.99;1.21;1.30;1.17;1.26;1.10;0.87;0.35;0.50;3.41;1.40
```

La tabla de marea (predicción astronómica) devuelve por puerto y mes: nivel medio, plano de
reducción y pleamares/bajamares con hora y altura. Ej. Buenos Aires ago-2026:
`01 02:58 0,49 / 09:04 1,21 / 16:36 0,53 / 21:27 0,80`, `Nivel medio: 0,91 m`.

- **Frecuencia**: mareógrafos horaria; tablas de marea anuales/estáticas (se cachean 1 vez/año).
- **Cobertura**: 11 puertos; sirven a AMBA **San Fernando, Buenos Aires, Pilote Norden,
  La Plata, Atalaya, Martín García**. Nada en RN9-Córdoba ni RN33/RN35.
- **Fragilidad**: **alta**. ASP clásico, CSV por querystring y tabla por POST HTML a parsear.
  Puede cambiar sin aviso. Encoding latin-1.
- **Utilidad real**: **sí, pero indirecta y sólo AMBA**. El indicador de sudestada es
  *altura observada − altura astronómica prevista* (sobreelevación meteorológica), calculable
  con estas dos fuentes. Sirve para Tigre-Campana, ribera La Plata-Berisso y RP11; no para la
  troncal RN9 a Córdoba.
- **No verificado**: no encontré feed/API de *aviso de sudestada* del SHN en formato máquina.
- **Legal**: sin términos explícitos hallados. El SHN vende cartas y publicaciones (`/ventas/`),
  así que **redistribuir tablas de marea completas puede tener restricción**: usarlas como
  insumo interno de cálculo, no republicarlas.

---

## 4. Cierre de pasos fronterizos

Hay **dos APIs excelentes y complementarias**, una argentina y una chilena: es lo mejor
estructurado de todo el relevamiento.

### 4.1 Argentina — Ministerio de Seguridad (argentina.gob.ar)

Endpoints reales, descubiertos en la config JS del mapa Poncho de la página pública
(base `https://www.argentina.gob.ar/seguridad/pasosinternacionales`):

```
GET /listado                    -> 200   GET /detalle_consolidado/{id} -> 200
GET /detalle_clima/{id}         -> 200 ({"temperatura":null} al momento del fetch)
```

`listado` — array JSON, **155 pasos**, países BOLIVIA/BRASIL/CHILE/PARAGUAY/URUGUAY:

```json
{"estado_prioridad":"CERRADO","latitud":-30.32783,"longitud":-69.23614,
 "nombre_paso":"Agua Negra","provincia":"SAN JUAN","pais":"CHILE","origen":2,"id":27,
 "fecha_schema":"Mo-Su open 09:00-20:00 \"...\"; Jun-Oct off",
 "fecha_hora_consulta":"2026-08-15 08:27:18",
 "fecha_schema_cancilleria":"24/7","estado_vialidad":"HABILITADA"}
```

`detalle_consolidado/{id}` — devuelve **57 pasos con estado operativo detallado** (el `{id}`
parece ignorarse y trae el set completo):

```json
{"id":88,"nombre":"Puerto Alba Posse - Porto Maua","pais":{"nombre":"BRASIL"},
 "estado":{"estado":"Cerrado","demoras":"","motivo_demora":"",
           "motivo_cierre":"Fuera de Horario de Atención al Público",
           "tiempo_entrada":"00:10","tiempo_salida":"00:10",
           "motivo_cierre_extraordinario":"","observaciones":"",
           "ultima_actualizacion":"2026-08-14T18:03:11"},
 "fecha_schema":"Mo,Tu,We,Th,Fr 08:00-12:00,14:00-20:00;Sa 10:00-12:00,16:00-18:00"}
```

Valores observados: `estado` ∈ {Abierto, Cerrado}; `demoras` ∈ {"", "5minutos", "10minutos",
"30minutos"}; `motivo_demora` ∈ {"", "Otros"}. `ultima_actualizacion` con granularidad de
minutos y refrescos a lo largo del día (06:35, 07:01, 08:38 del mismo día) → **actualización
sub-horaria, informada por personal de cada paso**. Pasos de interés presentes: *Sistema Cristo
Redentor*, *Pino Hachado*, *Cardenal Antonio Samoré*, *Jama* (+ Jama Norte/Sur).

- **Auth**: ninguna. **Formato**: JSON limpio. **Frecuencia**: continua.
- **Fragilidad**: **media-alta**. Endpoints internos de un componente de mapa, no documentados
  ni versionados; pueden cambiar de ruta sin aviso. Mitigación: monitor de esquema + fallback.
- **Legal**: dato público nacional, sin términos explícitos. Atribuir "Ministerio de Seguridad".
- **Contras**: `detalle_consolidado` cubre 57 de 155 pasos, y los `demoras` cargados que vi eran
  de pasos fluviales del Litoral, no de cordillera. Para Cristo Redentor, el estado fino
  conviene tomarlo del lado chileno (4.2).

### 4.2 Chile — Dirección de Vialidad MOP (ArcGIS REST) — **la mejor fuente para cordillera**

```
GET https://rest-sit.mop.gob.cl/arcgis/rest/services/VIALIDAD/Pasos_Fronterizos/MapServer/0/query
    ?where=1%3D1&outFields=*&returnGeometry=true&outSR=4326&f=json      -> 200, 31 features
```

Campos: `PASO`, `DESCRIPTION`, `REGION`, `PROVINCIA`, `COMUNA`, `ESTADOINFORME`,
`TRANSITABILIDAD`, `HABILITADO`, `RESTRICCIONES`, `CADENAS`, `ESTADOTIEMPO`, `ESTADOCALZADA`,
`FECHA`/`ACTUAL`/`HORA` (epoch ms), `ADESDE`/`AHASTA` (horario), `HABILITACION`, geometría
punto lat/lon.

Filas reales del día del relevamiento:

```
Cristo Redentor | ACTUAL | TRÁNSITO INTERRUMPIDO | SUSPENDIDO | NEVANDO | OBSTRUCCIÓN POR NIEVE
Pino Hachado    | ACTUAL | TRÁNSITO CON RESTRICCIÓN | HABILITADO=VEHÍCULOS PESADOS | CUBIERTO
Cardenal Samoré | ACTUAL | TRÁNSITO SIN RESTRICCIÓN | ESTADOCALZADA=CON HIELO
Jama            | ACTUAL | TRÁNSITO INTERRUMPIDO | SUSPENDIDO | OBSTRUCCIÓN POR NIEVE
```

Dominios observados: `TRANSITABILIDAD` ∈ {SIN RESTRICCIÓN, CON RESTRICCIÓN, INTERRUMPIDO};
`RESTRICCIONES` ∈ {SUSPENDIDO, TRÁNSITO CON PRECAUCIÓN, null}; `HABILITADO` ∈ {VEHÍCULOS
LIVIANOS Y BUSES, VEHÍCULOS PESADOS, null}; `ESTADOCALZADA` ∈ {CON HIELO, OBSTRUCCIÓN POR
NIEVE, null}; `ESTADOTIEMPO` ∈ {DESPEJADO, PARCIAL NUBLADO, CUBIERTO, NEVANDO}; `CADENAS` ∈
{PORTE OBLIGADO DE CADENAS, null}; `HABILITACION` ∈ {Permanente, Estival, Sin Informacion}.

- **Frecuencia**: la metadata dice "se actualiza diariamente", pero los `FECHA` observados
  cambiaban minuto a minuto → en la práctica **casi tiempo real**. Ojo con
  `ESTADOINFORME=HISTORICO`: el dato quedó viejo (vi pasos con FECHA de hasta 8 días atrás).
  **Filtrar por `ESTADOINFORME=ACTUAL` y por antigüedad de `FECHA`.**
- **Auth**: ninguna. ArcGIS REST estándar → **muy estable**, soporta `where`, paginación y
  `f=geojson`. **Legal**: atribuir "Dirección de Vialidad, MOP Chile".

### 4.3 Fuentes descartadas o no verificadas

- `https://www.pasosfronterizos.gov.cl/` (= `.gob.cl`) → **HTTP 200** pero es un WordPress sin
  API: revisé `/assets/js/main.js` (sólo Google Maps) y `/wp-json/` → 404. **No hay JSON propio.**
  El "JSON de la Unidad de Pasos Fronterizos" que se menciona informalmente es, en la práctica,
  el ArcGIS de Vialidad (4.2).
- `https://transito.vialidad.gob.ar/`, `https://www.vialidad.gob.ar/estado-rutas`,
  `https://mapa.vialidad.gob.ar/` → **no resuelven**. Vialidad Nacional Argentina **no tiene
  feed de estado de rutas verificable** desde acá.
- `meteochile.cl/PortalDMC-web/otros_pronosticos/pasos_fronterizos.xhtml` (pronóstico DMC por
  paso) — **no verificada**. Cancillería / DNM: sin endpoints de estado. **No verificadas.**

### 4.4 Mapeo a tipos de evento

| Señal | Tipo |
|---|---|
| AR `estado="Cerrado"` con `motivo_cierre` ≠ "Fuera de Horario de Atención al Público" | `frontera_cerrada` |
| CL `TRANSITABILIDAD="TRÁNSITO INTERRUMPIDO"` o `RESTRICCIONES="SUSPENDIDO"` | `frontera_cerrada` |
| AR `demoras` ≠ "" | `frontera_demora` |
| CL `TRANSITABILIDAD="TRÁNSITO CON RESTRICCIÓN"` / `HABILITADO` excluye pesados | `restriccion_vehicular` |
| CL `ESTADOCALZADA` ∈ {CON HIELO, OBSTRUCCIÓN POR NIEVE} | `nieve_hielo` |

---

## 5. Estacionamiento / colas de camiones en pasos fronterizos

**Veredicto honesto: no existe dato público utilizable.**

- Busqué sistema de turnos de Mendoza, playas de Uspallata / Los Horcones / Punta de Vacas,
  ACI (Área de Control Integrado) y ARCA/Aduana "Sistema de Control de Camiones". **No encontré
  ningún endpoint, CSV, panel público ni API con ocupación de playas, camiones en espera o
  tiempo estimado de cruce.**
- La única información pública es **periodística** (partes de prensa de Mendoza y Gendarmería
  replicados por Infobae, MendoVoz, Mendoza Post, agosto 2026): "1.500 camiones varados",
  "5 km de cola entre Polvaredas y km 1170", "límite de 2.700 vehículos en territorio
  provincial", "5 playas entre Eloy Guerrero y La Paz, capacidad ~930 camiones", protocolo que
  se activa automáticamente si el cierre supera 72 h. **No estructurado, no usable como feed.**
- `.../pasosinternacionales/detalle/ruta/29/Sistema-Cristo-Redentor` tiene ficha del paso
  (horario 09–21) pero **no** cantidad de camiones. APROCAM (`aprocam.org.ar`) publica
  novedades — **no verificada** como feed.

**Proxy viable**: estimar la cola acumulada a partir de la duración del cierre (§6.6),
comunicándola explícitamente como estimación propia.

---

## 6. Lógica de predicción propuesta (reglas explícitas, sin ML)

Convención: cada corredor se modela como **polilínea con buffer de 5 km** partida en **tramos
de ~20 km**. Toda regla produce un evento con `tipo`, `confianza` ∈ {baja, media, alta},
`ventana` (onset/expires) y `fuentes[]`.

### 6.1 Agua sobre calzada / inundación

```
S1 = alerta SMN CAP con event ∈ {Lluvias, Tormentas} cuyo polygon intersecta el tramo
S2 = severity CAP ∈ {Severe, Extreme}
S3 = precipitación acumulada 24 h observada (datohorario) en estación < 40 km del tramo
S4 = nivel INA en estación asociada >= nivel_alerta
S5 = nivel INA >= nivel_evacuacion  (o pronóstico "superior" >= nivel_evacuacion en 96 h)
S6 = (solo AMBA) sobreelevación SHN = altura_observada - altura_astronómica >= 0.80 m
S7 = tramo marcado como propenso a anegamiento en nuestra tabla histórica

agua_sobre_calzada:
  confianza alta   si (S2 y S7) o (S5 y S7) o (S6 y S7)
  confianza media  si (S1 y S7) o (S2) o (S4 y S7) o (S6)
  confianza baja   si S1 o S4
```

Umbrales sugeridos (a calibrar): S3 ≥ 50 mm/24 h → media; ≥ 90 mm/24 h → alta.
Sobreelevación SHN ≥ 1.20 m → sudestada severa, alta.

### 6.2 Nieve / hielo

```
N1 = alerta SMN CAP event="Nevadas" intersecta tramo
N2 = temperatura observada <= 2 °C (datohorario) en estación cercana
N3 = paso CL con ESTADOCALZADA ∈ {CON HIELO, OBSTRUCCIÓN POR NIEVE}
N4 = paso CL con CADENAS="PORTE OBLIGADO DE CADENAS" y ESTADOTIEMPO="NEVANDO"

nieve_hielo:  alta si N3;  media si (N1 y N2) o N4;  baja si N1
```

Nota realista: en los 3 corredores del MVP la nieve es casi irrelevante; esta regla sirve para
la extensión a cordillera.

### 6.3 Viento fuerte

```
V1 = alerta SMN CAP event ∈ {Viento, Viento Zonda} intersecta tramo
V2 = severity >= Moderate
V3 = FF observado (datohorario) >= 60 km/h en estación < 40 km
V4 = description CAP menciona ráfagas > 90 km/h  (regex)

viento_fuerte: alta si (V1 y V4) o V3>=80;  media si (V1 y V2) o V3>=60;  baja si V1
```

Para camión de lona / semirremolque alto el umbral operativo es **ráfagas ≥ 80 km/h**;
≥ 100 km/h → recomendar detener marcha. RN33/RN35 y accesos a Bahía Blanca son lo sensible.

### 6.4 Visibilidad reducida (niebla)

```
B1 = tiepre reporta visibilidad <= 1 km en estación < 40 km del tramo
B2 = visibilidad <= 0.2 km
B3 = humedad >= 95 % y viento <= 8 km/h y hora entre 02:00 y 09:00 (riesgo de formación)
B4 = alerta SMN CAP relacionada a niebla (si existe)

visibilidad_reducida: alta si B2;  media si B1 o B4;  baja si B3
```

Mejor relación valor/esfuerzo para RN9 y RN33 (bancos de niebla de otoño-invierno en zona
núcleo). El dato de visibilidad ya viene en km, listo para umbral.

### 6.5 Cierre de paso fronterizo

```
F1 = AR estado="Cerrado" y motivo_cierre != "Fuera de Horario de Atención al Público"
F2 = CL TRANSITABILIDAD="TRÁNSITO INTERRUMPIDO" o RESTRICCIONES="SUSPENDIDO"
F3 = fecha_schema (opening_hours) dice que debería estar abierto ahora
F4 = ESTADOINFORME="ACTUAL" y (now - FECHA) <= 6 h

frontera_cerrada: alta si (F1 y F3) o (F2 y F4);  media si F1 o F2;  baja si sólo uno viejo
```

Anti-falso-positivo: **nunca** emitir `frontera_cerrada` si el único motivo es el horario
nocturno normal del paso — se resuelve con `fecha_schema` (formato OSM `opening_hours`, la
página oficial ya usa `opening_hours.js`, así que es parseable directo).

### 6.6 Demora en frontera

```
D1 = AR demoras != ""  → minutos = parse("30minutos") = 30
D2 = CL TRANSITABILIDAD="TRÁNSITO CON RESTRICCIÓN"
D3 = horas_cerrado_acumuladas (calculado por nosotros: tiempo desde que F1/F2 se activó)
D4 = reapertura detectada (F1/F2 pasan a falso) tras D3 >= 24 h

frontera_demora:
  alta   si D1 con minutos >= 60, o D4 con D3 >= 72 h  (aviso: cola masiva al reabrir)
  media  si D1 con minutos >= 15, o D2, o D4 con D3 >= 24 h
  baja   si D1
```

`D4` es la señal más valiosa comercialmente: **el mayor riesgo para una flota no es el cierre,
es la reapertura** tras un cierre largo. `D3` se calcula con nuestro propio historial de estado,
sin ningún dato externo nuevo.

### 6.7 Datos que hoy NO tenemos y hacen falta

1. **Tramos de ruta históricamente inundables** (geometría + umbral asociado). El insumo más
   importante y no existe público. Construirlo con archivo de prensa, reportes de choferes y
   capas de Vialidad pedidas formalmente.
2. **Estado de rutas de Vialidad Nacional en formato máquina** — no verificado que exista. Sin
   esto, `corte_total`/`corte_parcial`/`obra` no tienen fuente oficial.
3. **Mapeo estación meteorológica → tramo** (distancia mínima). Trivial con lo ya relevado.
4. **Precipitación acumulada por punto**: `datohorario` trae temp/hum/presión/viento pero **no**
   precipitación. Falta WRF-SMN (§1.3) o red pluviométrica INA/INTA (la API a5 tiene estaciones
   INTA: Zavalla/UNRosario, Oliveros, Paraná).
5. **Manifestaciones / cortes anunciados**: sin fuente estructurada. `conflicto_anunciado` y
   `manifestacion_en_curso` requieren monitoreo de prensa/redes, fuera de este relevamiento.
6. **Curva altura-de-río → tramo afectado**: saber que Rosario está en 5.10 m no dice qué tramo
   de RN9 se moja. Depende del punto 1.
7. **Colas de camiones en frontera** (§5): inexistente, sólo estimable.
8. **Accidentes en tiempo real**: sin fuente oficial. No cubierto.

---

## 7. Veredicto

| # | Fuente | ¿MVP? | Esfuerzo | Valor | Etapa |
|---|---|---|---|---|---|
| 1a | **SMN — feed CAP `ssl.smn.gob.ar/CAP/AR.php`** | **Sí** | 6–10 h | **Alto** | Etapa 1 — primer conector. Licencia CC BY 4.0, polígonos, estándar estable. |
| 1b | SMN — open data `tiepre` (visibilidad/viento/temp) | **Sí** | 3–5 h | Alto | Etapa 1 — habilita `visibilidad_reducida`, que ninguna otra fuente da. |
| 1c | SMN — open data `datohorario` | Después | 3–4 h | Medio | Etapa 2 — refuerzo de umbrales de viento/temperatura. |
| 1d | SMN — WRF-SMN en AWS (NetCDF) | **No** | 30–50 h | Alto (a futuro) | Etapa 4 — es lo que da predicción real de lluvia; caro (30 MB/archivo). |
| 1e | SMN — API `ws.smn.gob.ar` | **No** | — | Nulo | **Descartar: 404/503.** No construir sobre ella. |
| 2 | **INA — API a5 (`alerta.ina.gob.ar/a5`)** | **Sí** | 8–12 h | Medio-Alto | Etapa 1–2. JSON limpio, sin token, trae `nivel_alerta`/`nivel_evacuacion` y pronósticos con banda. Su valor real depende del punto 6.7.1. |
| 3 | SHN — alturas horarias CSV + tablas de marea | Después | 10–14 h | Medio (sólo AMBA) | Etapa 3. Único camino para sudestada, pero HTML/ASP frágil, latin-1, y sin cobertura fuera del Río de la Plata. Revisar términos antes de republicar. |
| 4a | **Chile MOP ArcGIS `Pasos_Fronterizos`** | **Sí** | 4–6 h | **Alto** | Etapa 1. La mejor API del lote: estándar ArcGIS, 31 pasos, estado de calzada, cadenas, clima, habilitación por tipo de vehículo. |
| 4b | **AR `argentina.gob.ar/.../pasosinternacionales`** | **Sí** | 5–8 h | **Alto** | Etapa 1. 155 pasos + estado operativo con `demoras` y `ultima_actualizacion`. Endpoint no documentado → poner monitor de esquema. |
| 4c | pasosfronterizos.gov.cl / Vialidad AR / Cancillería / DNM | **No** | — | Nulo | Descartar: sin API. **Corrección 2026-08-15**: el apex no resuelve pero `www.pasosfronterizos.gov.cl` sí (HTTP 200); su sección de alertas tiene un único post de nov-2023 que deriva a WhatsApp. La conclusión no cambia. |
| 5 | Colas / playas de camiones en frontera | **No** | — | Alto si existiera | Etapa 4, y sólo como **estimación propia** derivada de la duración del cierre (§6.6). **No hay dato público.** |

**Plan mínimo recomendado (Etapa 1, ~25–35 h):** conectores 1a + 1b + 4a + 4b. Con eso ya se
emiten `viento_fuerte`, `nieve_hielo`, `visibilidad_reducida`, `frontera_cerrada`,
`frontera_demora` y `restriccion_vehicular` con fuentes oficiales verificadas. `agua_sobre_calzada`
queda en confianza baja/media hasta tener INA (Etapa 2) y la tabla de tramos inundables.
`corte_total`, `corte_parcial`, `obra`, `accidente`, `conflicto_anunciado` y
`manifestacion_en_curso` **no tienen fuente en este relevamiento** y necesitan otro tipo de
ingesta (prensa/redes/aportes de choferes).
