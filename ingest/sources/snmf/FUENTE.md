# FUENTE: fuego — incendios del SNMF (`snmf`) y focos de calor VIIRS (`focos_viirs`)

Dos fuentes en una carpeta porque son el mismo tema, **pero no son la misma clase de
dato** y por eso no se tratan igual.

| | `snmf` | `focos_viirs` |
|---|---|---|
| qué es | un incendio que **alguien reportó** | un píxel de 375 m que un satélite **vio caliente** |
| rol en el motor | `reporte` | `observacion` |
| dónde escribe | `observations` → `events` | `focos_calor` (y nada más) |
| credencial | sí (la misma de `rutas_ra`) | no |
| frecuencia | 360 min | 180 min |

Relevamiento y decisiones: `db/migrations/050_snmf_incendios_y_focos.sql`.
Config: `ingest/config/focos_calor.yaml`.

---

## Por qué existe esta fuente

Medido sobre el registro de eventos del sistema nacional de emergencias (6.492 filas):

```
4.947  Incendio               (76 %)
  549  Tormentas Severas
  182  Inundación
  109  Evento de Transporte
```

Tres de cada cuatro emergencias que el Estado registra son incendios y el observatorio
no tenía **ninguna** señal de fuego.

---

## La regla que no cambia

> **Un foco de calor no emite evento hasta que la visibilidad observada lo confirme.**

Por eso `focos_viirs.extraer()` devuelve siempre `[]`. Un píxel caliente a 12 km de la
RN9 no es "un corte en la RN9". La confirmación existe desde la migración 042: `tiepre`
publica el estado del tiempo de 121 estaciones de superficie y su texto trae literalmente
`humo` y `polvo en suspensión`, que es el mecanismo físico por el que un incendio corta
una ruta.

**La consulta que lo mide** (está escrita para poder correrla cuando haga falta, no como
adorno):

```sql
WITH estacion AS (
    SELECT DISTINCT ON (estacion, medido_en)
           estacion, medido_en, visibilidad_m, estado_tiempo,
           ST_SetSRID(ST_MakePoint(lon, lat), 4326)::geography AS g
      FROM weather_samples
     WHERE fuente = 'smn-tiepre'
     ORDER BY estacion, medido_en, emitido_en DESC
)
SELECT count(DISTINCT f.id)                                   AS focos_con_estacion,
       count(DISTINCT f.id) FILTER (WHERE e.estado_tiempo ILIKE '%humo%'
                                       OR e.estado_tiempo ILIKE '%polvo%')
                                                              AS confirmados
  FROM focos_calor f
  JOIN estacion e
    ON ST_DWithin(f.geom, e.g, 50000)
   AND e.medido_en BETWEEN f.medido_en - interval '3 hours'
                       AND f.medido_en + interval '3 hours';
```

**Resultado real del 2026-08-16, sobre 139 focos y 121 estaciones:**

| radio | focos con estación cerca | confirmados por humo/polvo |
|---|---|---|
| 30 km | 0 | 0 |
| 50 km | 4 | 0 |
| 100 km | 21 | 0 |
| 200 km | 42 | 0 |

Es decir: **hoy no hay ni un solo foco confirmado.** El número no es un fracaso de la
fuente, es la medida de la densidad de la red del SMN: 121 estaciones para 2,8 millones
de km². Es exactamente lo que ya había medido la migración 042 (de 124 focos, 0 tenían un
punto de visibilidad a menos de 30 km) y ahora se puede volver a medir cuando se quiera.

### Trampa: no alcanza con "visibilidad baja"

Los 4 focos que a 50 km sí tienen estación quedan emparejados con **Neuquén reportando
300 m de visibilidad con `Parcialmente nublado con niebla`**. Con una regla de
"visibilidad < 5.000 m ⇒ confirmado" esos 4 darían confirmados, y el mecanismo es
**niebla de invierno, no humo**. La regla de confirmación tiene que mirar
`estado_tiempo` (`humo`, `polvo en suspensión`) y no sólo `visibilidad_m`, o en junio y
julio va a "confirmar" todos los focos del sur del país.

---

## `focos_viirs`

### Endpoint

```
https://services9.arcgis.com/RHVPKKiFTONKtxq3/arcgis/rest/services/
Satellite_VIIRS_Thermal_Hotspots_and_Fire_Activity/FeatureServer/0/query
```

Capa pública de NASA FIRMS republicada por Esri. **Sin credencial** — es la vía que evita
depender de la MAP_KEY de FIRMS. Verificado: `maxRecordCount` 2.000, paginación con
`resultOffset`, ventana móvil de ~7 días, y filtro temporal absoluto
`acq_time > timestamp 'YYYY-MM-DD HH:MM:SS'` funcionando.

Campos que se piden: `latitude, longitude, acq_time, satellite, confidence, frp,
bright_ti4, bright_ti5, daynight, version`.

**No se piden `hours_old` ni `esritimeutc`**: son campos derivados que el servicio
recalcula en cada request. Si entraran al crudo, el `contenido_hash` cambiaría en cada
corrida aunque el dato fuera idéntico y `raw_documents` se llenaría de copias.

Tres satélites publican en la misma capa: `N` (Suomi-NPP), `N20` (NOAA-20), `N21`
(NOAA-21). Por eso `satelite` está en la clave única: sin él, dos pasadas distintas del
mismo minuto se pisarían.

### El filtro de cercanía a la red vial

Se aplica **antes** de armar el crudo, en `cercanos_a_red_vial()`. Medido el 2026-08-16
sobre las últimas 24 h dentro del bbox de Argentina (804 focos):

```
<=  1 km de red_vial:  23
<=  2 km:              49
<=  5 km:              75
<= 10 km:              95
<= 20 km:             139   <-- default
<= 30 km:             172
<= 50 km:             203
```

El 83 % de lo que cae en el bbox está a más de 20 km de cualquier traza. Guardarlo sería
pagar disco por monte. El default es 20 km y no 5 porque **lo que corta la ruta no es el
fuego sino el humo**, y una pluma viaja decenas de kilómetros.

El bbox es grueso a propósito (toma pedazos de Brasil, Paraguay, Bolivia, Chile y
Uruguay): el recorte al país lo hace `red_vial`, que son rutas argentinas.

### Presupuesto de disco (medido, no estimado)

Con 139 focos: tabla 48 kB, índices 112 kB, crudo ~30 kB. A 354 B/fila de tabla y ~140
focos/día ⇒ **del orden de 20 MB/año de tabla + índices y ~10 MB/año de crudos**. La
fuente está pensada para vivir en decenas de MB. Subir `radio_red_vial_m` sube el costo
de forma casi lineal.

### QUÉ QUEDÓ FRÁGIL: las antorchas de Vaca Muerta

**52 de los 139 focos del 2026-08-16 caen en Neuquén.** Agrupados por décima de grado:

```
 lat    lon     n  noche  frp_medio
-38.6  -68.4    7    7/7      2.0
-37.7  -69.1    6    6/6      1.9
-38.3  -68.7    6    6/6      1.1
-37.4  -69.2    5    5/5      1.2
```

Cien por ciento nocturnos y con FRP de 1-3 MW, siempre en el mismo píxel. Es la firma de
**quema de gas en boca de pozo (flaring)**, no de un incendio. Contrastar con un incendio
real del mismo día: `-26.1 / -64.1`, 5 detecciones, **0 nocturnas**, FRP medio **55 MW**.

**VIIRS no distingue una antorcha de un incendio y esta fuente tampoco.** No se filtra
automáticamente porque no tenemos máscara de instalaciones petroleras y descartar
"nocturno con FRP bajo" tiraría también incendios reales que arden de noche. El
discriminador está documentado acá para que lo aplique quien consuma `focos_calor`:
**un píxel que reaparece noche tras noche en la misma coordenada con FRP < 5 MW es
infraestructura, no fuego nuevo.** Con una semana de historia se vuelve trivial de armar;
hoy no la tenemos.

---

## `snmf`

### La capa que parece la buena y no lo es

Buscando "eventos del SINAME" se llega primero a `Hosted/eventos_siname/FeatureServer/0`.
**Está congelada.** Verificado el 2026-08-16:

- `max(created_date)` = **2025-09-18**, `max(last_edited_date)` = 2026-05-15;
- sus 4.947 incendios están todos cerrados (4.785 `Extinguido`, 146 `Terminado`,
  1 `Controlado`, 15 sin estado).

Sirve para caracterizar el problema (de ahí salen los 4.947 / 76 %), no para operar.

La capa **viva** es:

```
https://gis.minseg.gob.ar/server/rest/services/Hosted/
service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer/0
```

(`Formulario_de_Eventos_SINAME_Xv2X`, 21.518 filas, 9.169 incendios). El mismo
2026-08-16 tenía `max(last_edited_date)` de ese mismo día y 13 incendios iniciados en los
últimos 7 días. Requiere token: usa `ClienteSiname`, las mismas credenciales de
`rutas_ra` (ver `sources/siname/FUENTE.md` para las reglas de uso del permiso).

### Latencia y duración (medido sobre los 149 incendios de los últimos 90 días)

| | |
|---|---|
| latencia de publicación (`created_date - fhinicio`) | mediana **19,3 h**; 97/149 dentro de 24 h; 144/149 dentro de 72 h |
| duración (`fhfin - fhinicio`) | mediana **72 h** |
| con geometría | **149 / 149** |

O sea: el incendio se publica ~19 h después de empezar y su duración mediana es de 3 días,
así que cuando aparece **todavía está prendido**. La fuente no anticipa nada, y eso tiene
que verse en la métrica de anticipación en vez de quedar escondido: por eso
`publicado_en = created_date`.

### Cercanía a la red vial: acá no se filtra

De los 149 incendios de 90 días: **139 a ≤5 km** de un tramo de `red_vial`, 144 a ≤10 km,
148 a ≤20 km. El filtro que en `focos_viirs` descarta el 83 % acá descartaría 1 de 149.
No compra disco y sí perdería el caso raro. El SNMF reporta incendios donde hay gente e
infraestructura, que es justamente donde están las rutas.

### Mapeo

| campo | de dónde sale |
|---|---|
| `tipo` | **siempre `otro`** (ver abajo) |
| `causa` | `nivel2` ("Incendio Forestal", "Incendio de Interfase", …) |
| `provincia` / `localidad` | `provincia` / `notalugar` → `departamento` |
| `ruta`, `km_desde`, `km_hasta` | **siempre `None`** |
| `ocurrido_desde` / `ocurrido_hasta` | `fhinicio` / `fhfin`, `naturaleza_ventana = observada` |
| `publicado_en` | `created_date` |
| `severidad` | `alta` si `danio_transporte` declara interrupción del sistema vial; si no, `baja` |
| `id_externo` | `globalid` ⇒ `events.clave_estable = 'snmf:<globalid>'` |
| `geom` | geometría del punto; si falta, columnas `latitud`/`longitud` |
| `confianza_extraccion` | 0.9 |

**`tipo = otro` y no un enum nuevo.** `ALTER TYPE tipo_evento ADD VALUE 'incendio'` es
aditivo y seguro, pero el enum también lo leen `web/` (etiquetas y colores) y las tablas
de incompatibilidad de `ingest/config/confianza.yaml`. Un valor que nadie más conoce se
dibuja como un hueco en el dashboard y no participa de ninguna regla de contradicción.
Además `tipo_evento` describe el **efecto vial** y la capa no publica ninguno: sabemos que
hubo fuego cerca de la red, no sabemos qué le hizo a la calzada.

**Nunca se infieren km ni horarios.** `ubicacionsnmf` a veces dice cosas como
`"RUTA 154 Y RUTA 30"`, pero eso es un cruce, no una progresiva. Y `fhinicio`/`fhfin`
vienen con **granularidad de día** (todas a las 15:00 UTC = 12:00 ART): se guardan tal
cual, sin inventar la hora real de inicio.

**`severidad` no se deduce de la superficie quemada.** 100 ha en el monte no le hacen
nada a una ruta y 2 ha al costado de la RN9 la cierran. Sólo la propia fuente puede decir
que hubo daño vial, y lo dice en `danio_transporte` (valor observado:
`daño_interrupcióndelsistemavial`, hoy en 2 de 9.169 incendios).

### QUÉ QUEDÓ FRÁGIL

- **`status` casi no se usa como estado en vivo.** De 21.518 filas hay 4 en `Activo`, y
  ninguna es un incendio (son nevadas y una crecida). Los incendios entran y salen
  directo a `Extinguido`/`Terminado`. Lo que marca que el incendio sigue prendido es
  `fhfin IS NULL`, no `status`.
- **Un `globalid` sin geometría y sin `latitud`/`longitud`** entraría con `geom` en NULL.
  No pasó en los 149 relevados, pero la capa tiene filas históricas mucho peores.
- **La ventana es por `fhinicio`, no por `last_edited_date`.** Un incendio de hace 20 días
  que se reactiva y se edita hoy queda fuera con `ventana_dias: 15`. Es deliberado
  (mantiene el crudo chico) pero es una pérdida real.

---

## Lo que se relevó y NO se implementó

- **`argentina.gob.ar` / SNMF público**: el reporte diario de incendios existe pero es
  **PDF por día** (`/reporte-diario-de-incendios/<mes>-de-<año>`), y la página que los
  lista contesta **HTTP 403** a cualquier cliente que no sea un navegador. Sin datos
  estructurados. `datos.gob.ar` sólo tiene agregados anuales/mensuales históricos
  (`ciam.ambiente.gob.ar/dt_csv.php?dt_id=...`): estadística, no operación.
- **`Hosted/indices_kriging/FeatureServer/0`** (portal minseg, sin token): **360 filas
  con el índice de peligro de incendio (FWI canadiense) para hoy + 3 días** — el
  2026-08-16 traía `fecha` de 2026-08-15 a 2026-08-18. Es exactamente el rol `pronostico`
  que le falta al fuego, es diminuto (360 filas/día) y está vivo. **Es el mejor candidato
  para el próximo paso** y no se hizo acá para no meter una señal nueva en
  `reglas_probabilidad.yaml`, que está fuera de alcance.
- **`Hosted/indices_estaciones/FeatureServer/0`**: el mismo índice por estación, pero son
  **1.100.091 filas** de archivo histórico. Útil para calibrar un umbral, prohibitivo
  para ingerir con el disco de hoy.
- **`Hosted/AreasAfectadasIncendios2025V1`**: 25 polígonos de área quemada. Es
  post-mortem (superficie afectada), no sirve para riesgo en curso.
- **`Hosted/Medios_aéreos_SNMF_Enero2025`**: brigadas y medios aéreos. Es un inventario
  de recursos, no un hecho del mundo.
- **`services1.arcgis.com/sBRzgvqVcK5UfjMF/.../Afectación_Incendios`**, que aparece
  primero al buscar: es **chileno** (Región del Biobío, EPSG:32718). Nada que ver.
