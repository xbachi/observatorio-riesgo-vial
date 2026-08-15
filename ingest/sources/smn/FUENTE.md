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

## Diferencias contra el diseño previo (verificadas el 2026-08-15)

1. **El diseño descartaba `"Sin datos"` como ausencia de alerta.** En la capa real hay
   casos con `max_level<N>_42 = '3'` y `desc<N>_42 = 'Sin datos'`: hay alerta y falta el
   texto. Manda **el nivel**, no el texto; `causa` queda en `NULL`.
2. **El diseño filtraba por bboxes de `corredores.yaml`**: ya no aplica, el proyecto pasó
   a cobertura nacional. Se ingieren las 168 zonas.
3. `heatlevel`/`cold_level` no tienen ventana propia: se documenta arriba cómo se resuelve.
