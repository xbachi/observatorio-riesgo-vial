# FUENTE: `rutas_ra` — Estado de Rutas Nacionales y Provinciales (portal GIS del Min. de Seguridad)

- **Capa**: `https://gis.minseg.gob.ar/server/rest/services/Hosted/Rutas_RA/FeatureServer/0`
  (nombre en el portal: "Estado de Rutas Nacionales y Provinciales").
- **Auth**: token del portal, vía `ClienteSiname` (`ingest/sources/siname/cliente.py`).
  Sin token la capa contesta `499 Token Required`. Ver `sources/siname/FUENTE.md` para las
  condiciones de uso del acceso institucional.
- **Geometría**: `esriGeometryPolyline`. Es la **única fuente que hoy nos da la traza del
  tramo afectado**, no un punto.
- **Tamaño**: 15.731 tramos en total (toda la red vial). `maxRecordCount = 2000`,
  formatos `JSON, geoJSON, PBF`.
- **Frecuencia**: 30 min (misma novedad que `vialidad_nacional`, cargada por los distritos
  de la DNV y las vialidades provinciales).

## Query

Una sola query por corrida, paginada con `resultOffset`/`resultRecordCount` mientras el
servidor devuelva `exceededTransferLimit` (helper `siname.cliente.consultar_geojson`):

```
/query?where=estado IS NOT NULL&outFields=*&returnGeometry=true&outSR=4326&f=geojson
```

`estado IS NOT NULL` deja fuera los ~15.700 tramos sin novedad. El 2026-08-15 devolvió
**27 tramos** en una sola página.

## Campos

| Campo | Uso |
|---|---|
| `fid` | OID real de la capa → `id_externo` |
| `objectid` | **NO es único** (ver abajo): no se usa |
| `tipo` + `nrotext` / `nro` | `ruta` vía `core.geo.normalizar_ruta` (`Ruta Nacional 3` → `RN3`) y `jurisdiccion` |
| `estado` | `tipo` + `severidad` (tabla de abajo) |
| `observaciones` | `descripcion_original`, `causa`, y de ahí salen `km_*` y `sentido` |
| `last_edited_date` | `vigencia_desde` (epoch **ms**) |
| `fdc`, `sag`, `gid`, `rtn`, `typ`, `rst`, `hct`, `shape_leng` | metadatos del portal, no se usan |

## Mapeo de `estado`

Se normaliza a minúsculas y sin acentos antes de comparar (la capa mezcla
`Corte Parcial` y `corte parcial` en la misma corrida).

| `estado` | tipo | severidad |
|---|---|---|
| `Corte Total` | `corte_total` | alta |
| `Intransitable` | `corte_total` | alta |
| `Corte Parcial` | `corte_parcial` | media |
| `Transitable con precaución` | `otro`, o el tipo que nombre `observaciones` | baja |
| cualquier otro | `otro` + WARNING en el log | baja |

Un `estado` desconocido **nunca se descarta en silencio**: entra como `otro` y queda
avisado en el log.

Para `Transitable con precaución` el estado no dice *qué* pasa, así que se mira
`observaciones`: nieve/nevada/hielo/viento blanco → `nieve_hielo`;
niebla/visibilidad/humo → `visibilidad_reducida`; anegamiento/inundación/crecida →
`agua_sobre_calzada`; viento/zonda/ráfaga → `viento_fuerte`. El orden importa: "nieve con
viento blanco" es nieve, no viento.

## Otras decisiones

- **km y sentido sólo si el texto los dice** (`core/texto.py`). Nunca se infieren:
  la mayoría de los tramos no publica progresiva.
- **Sin filtro por corredor.** El proyecto cubre todo el país: se ingieren los 27 tramos.
  Los corredores son una etiqueta que asigna `core/dedup.py` después.
- **Sin LLM**: los campos son categóricos y el texto es corto.
  `confianza_extraccion = 0.9`.
- **`vigencia_hasta = NULL`**: la capa no dice hasta cuándo. El evento lo cierra
  `marcar_vencidos` (6 h sin reporte).
- **`localidad`/`provincia` = NULL**: la capa no los publica y no se inventan.

## Diferencias contra el diseño previo (verificadas el 2026-08-15)

1. **`objectid` no es único.** De 27 tramos salieron 25 `objectid` distintos: el 1521
   aparece dos veces (una con `estado = 'corte parcial'` y otra con
   `'Transitable con precaución'`) y el 1152 también. El diseño decía
   `id_externo = objectid`; se usa **`fid`**, que sí es el OID de la capa y es único.
   Con `objectid` dos hechos distintos hubieran colapsado en uno.
2. **Existe el estado `Intransitable`**, que el diseño no contemplaba (3 de 27 tramos,
   todos de Mendoza). Se mapea a `corte_total`/alta en vez de caer en `otro`: es un corte
   de hecho y perder eso sería perder señal.
3. **Todos los tramos con estado son `Ruta Nacional`** en esta muestra, aunque la capa se
   llama "Nacionales y Provinciales" y el mapeo de `jurisdiccion` soporta ambas.
4. **El diseño esperaba descartar ~4 de 27 por bbox de corredor**: ya no aplica, el
   proyecto pasó a cobertura nacional.
