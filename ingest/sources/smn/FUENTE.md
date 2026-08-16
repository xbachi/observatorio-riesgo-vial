# FUENTE: `smn_alertas` — Alertas y avisos del SMN (portal GIS del Min. de Seguridad)

- **Capa**: `https://gis.minseg.gob.ar/server/rest/services/Hosted/Alertas_SMN/FeatureServer/0`
- **Auth**: token del portal, vía `ClienteSiname` (`ingest/sources/siname/cliente.py`).
  La capa es `access: org`: sin token no responde. Ver `sources/siname/FUENTE.md`.
- **Geometría**: `esriGeometryPolygon`, **168 zonas** meteorológicas del SMN.
  `maxRecordCount = 2000`, formatos `JSON, geoJSON, PBF`.
- **Frecuencia**: 30 min. `updated` se mueve cada pocos minutos, pero lo que cambia de
  verdad (los niveles) sigue el ritmo de emisión del SMN, varias veces por día.

## Query

Una sola query por corrida (helper `siname.cliente.consultar_geojson`):

```
/query?where=1=1&outFields=*&returnGeometry=true&outSR=4326&f=geojson
```

## Campos

Semántica **verificada contra la simbología del propio portal** (items "Alerta Lluvias
24 hs", "Alerta Viento 24 hs", …, cada uno con su `definitionExpression` y sus
`uniqueValueInfos`), no inferida.

| Campo | Fenómeno | Escala |
|---|---|---|
| `max_level<N>_37` | Lluvias | 1 sin alerta · 3 Amarillo · 4 Naranja · 5 Rojo |
| `max_level<N>_39` | Viento | ídem |
| `max_level<N>_40` | Advertencias (aviso genérico) | ídem |
| `max_level<N>_41` | Tormentas | ídem |
| `max_level<N>_42` | Nevadas | ídem |
| `max_level<N>_47` | Viento Zonda | ídem |
| `heatlevel` | Altas temperaturas | 1 sin alerta · 2 Amarillo · 3 Naranja · 4 Rojo |
| `cold_level` | Bajas temperaturas | ídem `heatlevel` |

- `N` = 1..4 y se corresponde con `date1`..`date4` (hoy + 3 días, `YYYY-MM-DD`).
- `desc<N>_<cod>` = texto del aviso para esa ventana. `"Sin datos"` = no hay texto.
- `heatlevel`/`cold_level` **no tienen ventanas**: un solo nivel, con su propio
  `heatupdate`/`cold_update`. Se les asigna la ventana de `date1`.
- `updated` es ISO (`2026-08-15T16:47:41`), no epoch; `last_edited_date` sí es epoch ms.
- `event_id` trae los códigos activos (`"42"`, `"39 - 42"`, `""`). Es informativo:
  el código lee los niveles, no este campo.
- `id` es único por zona (168/168) y estable: es la base de `id_externo`.

## Mapeo

- Una `Observacion` por **(zona, fenómeno, ventana)** con nivel distinto de 1.
- Tipo: viento (39) y Zonda (47) → `viento_fuerte`; nevadas (42) → `nieve_hielo`;
  si el texto habla de niebla/visibilidad → `visibilidad_reducida`; lluvias (37) y
  tormentas (41) → `agua_sobre_calzada` **sólo** si el texto menciona acumulados o
  anegamientos, si no `otro` con la causa cargada; advertencias (40) y temperaturas →
  `otro` con causa.
- Severidad: Amarillo → `media`, Naranja → `alta`, Rojo → `critica`.
- `vigencia_desde`/`hasta` = 00:00 y 24:00 ART del `date<N>` correspondiente.
- `geom` = el polígono de la zona.
- `id_externo = "<id>:<cod>:<ventana>"` (`cod` es `heat`/`cold` para temperaturas).
- `extraido_por = regla`, `confianza_extraccion = 0.95`. Sin LLM.

## Limitaciones (importante)

- **La alerta es por zona, no por ruta.** `ruta`, `km_desde` y `km_hasta` son siempre
  `NULL`: no se infiere qué ruta cruza el polígono. Es una fuente de **contexto** y de
  **anticipación** (`primera_vez_visto < vigencia_desde`), no de localización de cortes.
- Como no hay ruta, `son_mismo_evento` nunca la une con un corte de Vialidad. La
  continuidad entre corridas la da `id_externo` (ver `core/dedup.py`,
  `_evento_por_id_externo`).
- `localidad` guarda el `name` de la zona del SMN ("CORDILLERA NEUQUEN NORTE",
  "MAR DEL PLATA"), que **no** es una localidad ni una provincia. `provincia` queda en
  `NULL` porque la capa no la publica.

## La capa además publica GEOGRAFÍA, no sólo alertas

Los mismos 168 features traen los **polígonos de las zonas meteorológicas del
SMN**, que teselan el país. Eso resuelve un problema que no tenía otra fuente:
los umbrales del SMN son **regionalizados** y para aplicarlos hay que saber en
qué región cae cada tramo de `red_vial`, pero `red_vial.provincia` es `NULL` en
toda la red nacional (los mojones de DNV traen `distrito`, que no es la
provincia) y aunque estuviera no alcanzaría, porque el umbral distingue
**cordillera de llanura dentro de la misma provincia** — y los nombres de las
zonas ya lo distinguen ("CORDILLERA MENDOZA SUR" contra "MENDOZA").

- Se persisten desde `persistir_extra(cur, doc)`, **no** desde `extraer`: un
  polígono de zona no es un hecho reportado (no vence, no se contradice, no se
  deduplica), es geografía de referencia. Es el mismo camino por el que `clima`
  escribe `weather_samples`. Ver `zonas.py` y `db/migrations/041_zonas_smn.sql`.
- Tablas: `zonas_smn` (polígono + región + altitud + zonda) y `tramo_zona_smn`
  (cruce materializado tramo → zona, cuasi-estático como `tramo_celda_clima`).
- El cruce **sólo se recalcula cuando la geografía cambia** (zona nueva,
  borrada o redibujada) o cuando está vacío. Cruzar 20.345 tramos contra 168
  polígonos en cada corrida de una fuente de 30 min sería pagar lo mismo 48
  veces por día.
- Bootstrap manual: `uv run python -m sources.smn.zonas [--forzar]
  [--desde-crudo <id>]`.
- Cobertura medida el 2026-08-16: **19.834 de 19.834** tramos con geometría
  quedaron con zona; 13 de ellos por cercanía (borde costero o de frontera, el
  más lejano a 1.066 m). Los 511 tramos restantes de `red_vial` no tienen
  `geom` y por eso no pueden tener zona: es un hueco de `red_vial`, no de acá.
  La vista `v_cobertura_zonas_smn` lo responde en una consulta.

## Umbrales oficiales

`ingest/config/umbrales_smn.yaml` codifica los umbrales publicados por el SMN
(8 regiones × fenómeno × 3 niveles) y `ingest/config/zonas_smn.yaml` mapea las
168 zonas a esas regiones. La función pura de clasificación está en
`umbrales.py` y **no** en `core/probabilidad.py`: la importa quien la necesite.

```python
from sources.smn.umbrales import clasificar, clasificar_viento, clasificar_nieve
clasificar("lluvia", 45, "nea", horas=12)          # -> "amarillo"
clasificar_nieve("cuyo", "cordillera", cm_24h=30)  # -> "verde"
clasificar_nieve("cuyo", "llanura",    cm_24h=30)  # -> "rojo"
```

Sin región **no** devuelve `verde`: levanta `SinUmbral`. Un tramo sin región es
un tramo sin umbral, y decir "verde" sería afirmar que no hay riesgo cuando lo
que pasa es que no lo sabemos medir.

Verificación contra doctrina publicada (`tests/test_umbrales_smn.py`): el SMN
declara que el amarillo es >90 % de sus alertas, el naranja <10 % y el rojo ~1 %
o menos. Corriendo esta codificación sobre las alertas **reales** del SMN —
extrayendo la magnitud del texto que el propio SMN escribió, sin mirar el color
que le puso — sale **97,1 % amarillo / 2,9 % naranja**, y coincide alerta por
alerta en **133 de 136**. Las 3 que no, están documentadas: son zonas mendocinas
que contienen cordillera y llanura a la vez y el SMN clasifica cada sub-área por
separado.

## Diferencias contra el diseño previo (verificadas el 2026-08-15)

1. **El diseño descartaba `"Sin datos"` como ausencia de alerta.** En la capa real hay
   casos con `max_level<N>_42 = '3'` y `desc<N>_42 = 'Sin datos'`: hay alerta y falta el
   texto. Manda **el nivel**, no el texto; `causa` queda en `NULL`.
2. **El diseño filtraba por bboxes de `corredores.yaml`**: ya no aplica, el proyecto pasó
   a cobertura nacional. Se ingieren las 168 zonas.
3. `heatlevel`/`cold_level` no tienen ventana propia: se documenta arriba cómo se resuelve.
