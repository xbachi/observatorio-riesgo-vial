# Fuente `pna` — Prefectura Naval Argentina, alturas de río

Capa `Hosted/DSIG_Altura_Rios/FeatureServer/0` del portal SINAME (MinSeg).
MEDICIÓN pura (como `ana`/`fwi`/`ina_pluviometros`): no genera `observations`
ni `events`, escribe en `alturas_pna`.

## Por qué

Segunda fuente de nivel de río OBSERVADO con umbral oficial embebido (hoy
sólo `ina` lo trae). Cubre puertos de la Prefectura que el a5 del INA no
necesariamente cubre, y además 4 estaciones/represas **brasileñas** aguas
arriba del Iguazú/Alto Paraná — mismo rol de anticipación que las estaciones
de `ana` en el Uruguay/Paraguay.

## Endpoint (verificado 2026-08-17, `ClienteSiname`, CON token)

```
https://gis.minseg.gob.ar/server/rest/services/Hosted/DSIG_Altura_Rios/FeatureServer/0
```

La **URL directa funcionó tal cual**, sin necesitar el proxy
`portal/sharing/servers/<id>/rest/services/…` que documenta
`docs/fuentes_portal_minseg.md` para otras capas. No paginó (90 features,
`maxRecordCount` no se alcanza).

## Contrato exacto (muestra real recortada en `muestras/dsig_altura_rios.json`)

Campos reales, bastante distintos de los supuestos en la tarea original
(`estación`/`registro`/`alerta`/`evacuacion`/`registro_precedente` como se
había anticipado no son los nombres reales salvo `registro`/`alerta`/
`evacuacion`):

| Campo real | Qué es |
|---|---|
| `cod_puerto` | Código operativo de PNA. Identidad (`id_externo`); único sobre las 90 filas |
| `puerto` | Nombre del puerto/estación |
| `rio` | Río |
| `registro` | Lectura actual |
| `anterior` | Lectura anterior (= "registro_precedente" de la tarea) |
| `variacion` | Delta publicado por PNA (`registro - anterior`, informativo) |
| `alerta` / `evacuacion` | Umbral oficial DE ESTE puerto, embebido en la fila |
| `estado` | Tendencia publicada por PNA: `CRECE` / `BAJA` / `ESTAC.` / `S/E.` |
| `tiempo` | Horas entre esta lectura y la anterior: 12 la mayoría, 24 las 4 estaciones brasileñas |
| `fecha` / `fecha_utc` | Instante del registro (epoch ms; hay versión local y UTC) |
| `fecha_anterior` / `fecha_anterior_utc` | Ídem para `anterior` |
| `fh_actualizacion` | Sello del LOTE (idéntico en las 90 filas de una misma consulta), no de la lectura individual |
| `maxima` / `minima` / `media` / `fecha_maxima` / `fecha_minima` | Estadística histórica del puerto. Queda en el crudo (`raw_documents`), no se persiste en `alturas_pna` |
| `latitud` / `longitud` | Coordenadas |
| `objectid` | Id interno de ArcGIS. NO se usa como identidad: la capa puede renumerarlo al recargar (mismo motivo que `fwi`, ver su FUENTE.md) |

`cod_puerto` y `objectid` son ambos únicos sobre las 90 filas (verificado con
Python, sin duplicados).

## Unidad de `registro`/`alerta`/`evacuacion`/`anterior`

**No está declarada por el servicio.** Por la magnitud de los valores (hasta
~208 en la represa de Itaipú, del orden de 1-4 en puertos chicos del Delta)
son **metros sobre el cero de la regla de CADA puerto**, con el mismo
matiz que `sources/ana/FUENTE.md` ya documentó para el nivel de ANA: el cero
es **local y arbitrario**. Los valores absolutos NO son comparables entre
puertos; sólo la tendencia de cada serie contra sí misma y contra SU PROPIO
umbral (que viene en la misma fila, a diferencia de ANA). Se guardan tal cual
publica PNA — no se convierte a cm como `niveles_rio.nivel_cm`, porque esta
tabla no comparte columna con ésa y no hay ninguna conversión verificada que
valga la pena inventar.

## 86 puertos argentinos + 4 estaciones/represas brasileñas

`CAXIA (BRASIL)`, `REPRESA ITAIPU (BRASIL)`, `REPRESA CAPANEMA (BRASIL)`,
`GUAYRA (BRASIL)`: verificado por la marca `(BRASIL)` en `puerto` (no hay
campo `pais` separado en la capa). Las 4 no traen `alerta`/`evacuacion`
(son estaciones de monitoreo de la cuenca alta, no puertos con umbral
operativo) y reportan cada 24 h en vez de 12 h.

## Decisión de tabla: `alturas_pna` propia, no `niveles_rio`/`estaciones_hidro`

`niveles_rio` (verificado con `\d niveles_rio` el 2026-08-17) **no tiene
columna `fuente`**: distingue ANA por `pais` (default `'BR'`) y guarda
`nivel_cm` con `codigo_estacion` como identidad. PNA no calza ahí sin
inventar una columna. Además la capa trae su propio umbral por fila, que es
justo lo que `estaciones_hidro` separa en un catálogo aparte con `operador`
propio: forzarlo ahí hubiera significado partir cada consulta en dos
escrituras (catálogo + medición) para un caso que no lo necesita. Se optó por
tabla propia, `alturas_pna` (migración 089).

## Umbral y tendencia: `sources/pna/umbrales.py`

Puras, sin red ni base:

- `clasificar_nivel(registro, alerta, evacuacion)` → `"evacuacion"` /
  `"alerta"` / `"normal"` / `"contradicha"` (si `alerta > evacuacion`, el
  propio umbral del puerto es inconsistente y no se elige uno: se avisa).
  `None` si falta `registro`.
- `tendencia(registro, registro_precedente)` → signo de la diferencia
  (`"crece"` / `"baja"` / `"permanece"`), **calculada aparte** del `estado`
  que ya publica PNA (que se guarda tal cual en `alturas_pna.estado_pna`,
  de auditoría). Ninguna de las dos funciones está cableada todavía en
  `core/probabilidad.py`: quedan documentadas para cuando el motor sume la
  señal.

En el snapshot verificado (2026-08-17) ningún puerto está sobre su umbral de
alerta: los casos `"alerta"`/`"evacuacion"`/`"contradicha"` de
`clasificar_nivel` están cubiertos con datos sintéticos en los tests, no con
la muestra real.

## Frecuencia: 60 min

Mismo orden de magnitud que `ana` (otra medición hidrológica de baja
frecuencia real) y con margen sobre la cadencia observada de la propia capa
(12-24 h entre lecturas por puerto): sondear cada hora no pierde ninguna
lectura nueva y el upsert por `(id_externo, medido_en)` hace que un poll de
más no escriba nada de más.

## Limitaciones

- **Credencial única compartida del portal** (`SINAME_USUARIO`/
  `SINAME_PASSWORD`, `.env` raíz): si otra fuente del portal agota la sesión
  o el usuario cambia, ésta se cae con las demás (mismo riesgo que
  `smn_alertas`/`rutas_ra`/`fwi`/`snmf`/`aparcaderos`).
- **Licencia SINAME**: acceso institucional para el fin por el que se
  otorgó (Res. 225/2023 Art. 8), **no** licencia pública. `reuso_comercial` y
  `redistribucion` quedan `requiere_autorizacion` ⚑ (mismo criterio que el
  resto del canal protegido, migración 085).
- Unidad de `registro` no confirmada oficialmente (ver arriba): es una
  inferencia por magnitud, no una declaración del servicio.
- Sin backfill: la capa expone el estado actual, no una serie histórica
  descargable por rango de fechas.

## Muestras

`muestras/dsig_altura_rios.json`: 12 puertos reales recortados de la
consulta del 2026-08-17 (6 argentinos con umbral, 4 brasileños sin umbral,
2 adicionales de control). Formato: lista de `attributes` tal cual la
devuelve `descargar_alturas()` (consulta con `f=json`, no GeoJSON — esta
fuente no pasa por `consultar_geojson`/`arcgis_geojson` porque no necesita
geometría de polígono, sólo lat/lon planos).

## Licencia

SINAME / MinSeg, acceso institucional (Res. 225/2023 Art. 8). Sin licencia
pública declarada por capa (ver `docs/catalogo_siname.md` §6). ⚑ requiere
autorización explícita para reuso comercial y redistribución.
