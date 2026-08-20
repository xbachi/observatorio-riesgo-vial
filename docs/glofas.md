# GloFAS (Copernicus) — investigación y veredicto

**Fecha:** 2026-08-15
**Pregunta:** ¿podemos usar GloFAS (pronóstico de inundación hasta 15 días) para
anticipar crecidas sobre el Paraná, el Uruguay y el Paraguay?

**Veredicto: NO VIABLE AHORA por la vía de Copernicus.** No se escribió la
migración `027_*`. Hay un reemplazo liviano que sirve el mismo dato (Open-Meteo
Flood), documentado abajo como recomendación — **tampoco implementado**, porque
sería una fuente nueva y hay dos condiciones que resolver antes.

---

## Qué se verificó

### 1. Dónde vive GloFAS hoy

**Ya no está en el CDS.** Migró al *CEMS Early Warning Data Store* (EWDS).
Comprobado con llamadas reales:

| Endpoint | Resultado |
|---|---|
| `cds.climate.copernicus.eu/api/retrieve/v1/processes/cems-glofas-forecast` | **404** — ya no existe ahí |
| `cds.climate.copernicus.eu/api/v2/...` (legacy) | **404** — stack viejo muerto |
| `ewds.climate.copernicus.eu/api/retrieve/v1/processes` | **200** — acá vive |

Datasets en EWDS: `cems-glofas-forecast`, `-historical`, `-reforecast`,
`-seasonal`, `-seasonal-reforecast`. Las credenciales viejas del CDS **no**
sirven en EWDS.

El visor `globalfloods.eu` redirige a `global-flood.emergency.copernicus.eu`;
sus endpoints JSON/OWS dan 404 y 502. **No hay API pública del visor.**

### 2. Credenciales

Cuenta ECMWF + personal access token en `~/.cdsapirc` + **aceptación manual de
la licencia por dataset desde la web**. No es alta autoservicio pura.
No hay endpoint sin credencial: un `execute` sin auth devuelve

```json
{"type":"permission denied","status":401,"detail":"authentication required"}
```

### 3. Formato — el punto que lo mata

Del formulario real del dataset (`form.json` de `cems-glofas-forecast`):

```
data_format     -> ["grib2", "netcdf"]        # no hay CSV ni JSON
variable        -> ["river_discharge_in_the_last_24_hours", "runoff_water_equivalent", ...]
leadtime_hour   -> ["24", "48", ..., "720"]   # hasta 30 días
area            -> bbox N/W/S/E               # NO acepta un punto
```

- **Solo GRIB2 o NetCDF.** Obliga a `cfgrib` + `eccodes` (librería binaria del
  sistema) o `xarray`/`netCDF4`. Es exactamente el stack científico que el
  proyecto no tiene y que requeriría pedir permiso; `eccodes` en macOS bajo `uv`
  es además un problema real de instalación.
- **No se puede pedir una serie para un lat/lon.** El subsetting es por bbox:
  siempre baja una grilla y hay que interpolar a mano.

### 4. Modo de ejecución

Asíncrona y sin alternativa. La metadata del proceso declara
`"jobControlOptions": ["async-execute"]`: encolar, pollear estado, descargar por
URL. Encaja mal con el modelo sincrónico de `cli.py run --source ...`.

*No verificado:* tiempos típicos de cola y peso real de una descarga acotada por
bbox (no se pudo ejecutar sin credencial).

---

## Por qué NO va, en cinco puntos

1. **Formato bloqueante.** GRIB2/NetCDF obliga a dependencias binarias que el
   proyecto excluye explícitamente.
2. **Sin extracción por punto.** Solo bbox: habría que bajar grilla e interpolar.
   Plomería pura, sin valor para el observatorio.
3. **Fricción de credenciales.** Token ECMWF + licencia aceptada a mano por
   dataset. No automatizable limpio.
4. **API asíncrona.** Encolar/pollear/descargar no encaja con el runner actual.
5. **No aporta nada que no se consiga más barato** para este caso de uso.

---

## Recomendación: Open-Meteo Flood (no implementado)

`https://flood-api.open-meteo.com/v1/flood` sirve **el mismo GloFAS v4**,
reempaquetado en JSON. Verificado con llamada real a Posadas
(`lat=-27.36 lon=-55.90`, 15 días): **HTTP 200, 587 bytes, ~1 s, sin auth**.

```json
{"latitude":-27.374996,"longitude":-55.924995,
 "daily_units":{"river_discharge":"m³/s"},
 "daily":{"time":["2026-08-15","2026-08-16","…","2026-08-29"],
 "river_discharge":[8809.49,8589.14,8648.68,8973.29,9161.20,9035.50,8769.01,
                    8549.67,8412.95,8221.43,8015.78,7797.30,7602.26,7463.49,7378.04]}}
```

- **Gratis, sin API key, JSON puro.** Cero dependencias nuevas: alcanza `httpx`.
- Variables: `river_discharge` y `_mean/_median/_max/_min/_p25/_p75`; con
  `ensemble=true` devuelve los 50 miembros. **No hay períodos de retorno ni
  umbrales de inundación**: eso habría que derivarlo del histórico.
- `forecast_days` 0–210 (los 15 que necesitamos sobran); `past_days` también.
- Multi-punto en una sola llamada (listas separadas por coma): los tres ríos
  entran en un request.
- Resolución 0,05° (~5 km). Límites free: 10.000 llamadas/día.

### Trampa crítica encontrada

**No se pueden usar las coordenadas de la ciudad.** A 0,05°, la celda vecina
puede ser planicie de inundación en vez del cauce, y devuelve basura *sin
error*. Barrido real:

```
Paraná, cerca de Santa Fe:   -31.65 -60.45 ->     19.46   (no es el río)
                             -31.65 -60.55 -> 12 646.37   (cauce ✓)
Paraguay, cerca de Asunción: -25.25 -57.60 ->      0.14   (no es el río)
                             -25.25 -57.65 ->  1 388.95   (cauce ✓)
Uruguay, cerca de Concordia: -31.35 -57.95 ->      0.05   (no es el río)
                             -31.35 -58.00 ->  7 193.49   (cauce ✓)
```

Las coordenadas nominales de Santa Fe y Asunción daban **0,06 y 0,14 m³/s**.

### Condiciones antes de implementarla

1. **Calibrar y fijar en `config/` el lat/lon exacto de cada punto de aforo**
   (barrido ±0,1° quedándose con el caudal máximo), más un chequeo de sanidad
   que avise si el caudal cae por debajo de un piso esperado.
2. **Licencia**: el dato es "CEMS-FLOODS datasets licence" (sin cláusula
   non-commercial; CC-BY en EWDS desde el 2025-07-02) con atribución obligatoria
   *"Generated using Copernicus Emergency Management Service information [Year]"*.
   Lo no comercial es el plan gratuito de Open-Meteo: para un observatorio interno
   está bien, y si se comercializa alcanza con pasar a plan pago.

Encajaría como `sources/openmeteo_flood/` con su `FUENTE.md`, escribiendo en una
tabla de mediciones (es una muestra ambiental, **no un evento**, igual que
`clima` y que `ana` → `niveles_rio`).

---

## Otras alternativas evaluadas

| Fuente | Estado |
|---|---|
| **Google Flood Hub API** | JSON, gratis, 7 días, ~150 países. Acceso por **lista de espera / pilotos**: puede tardar meses. No viable ahora. |
| **OpenEPI Flood API** | También sirve GloFAS. **Caído**: `Cloudflare Origin DNS error 1016`. Descartada. |
| **INA Argentina** (`alerta.ina.gob.ar`) y **SNIH** | Ambos responden 200. Son la autoridad nacional de alturas del Paraná/Uruguay/Paraguay y el complemento natural (observado vs pronosticado). **Sus endpoints no se auditaron**: queda pendiente. |

---

## Relación con la fuente `ana`

Son complementarias, no sustitutas:

- **`ana`** (implementada, ver `ingest/sources/ana/FUENTE.md`) da nivel
  **medido** aguas arriba, en Brasil. Es dato duro, ya ocurrido.
- **GloFAS / Open-Meteo Flood** daría caudal **pronosticado** a 15 días.

Además, Open-Meteo Flood taparía el agujero que `ana` no puede tapar: el Alto
Paraná cerca de la frontera no tiene ninguna estación con telemetría en ANA
(están todas operadas por ITAIPU/IAT-PR, que no publican), así que hoy **no hay
anticipación útil sobre la RN12**. Un pronóstico de caudal en Posadas sí la
daría.
