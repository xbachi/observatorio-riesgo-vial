# Fuentes provinciales de estado de rutas — relevamiento verificado

Todo lo de acá se probó **en vivo el 2026-08-21** con `curl` y UA identificable. Lo que no se pudo
verificar dice "no verificado", no un supuesto. Un relevamiento previo (hecho por otra vía) proponía cinco
fuentes; **dos se sostuvieron, dos no existen como se describían y una está caída**. Queda escrito porque
una fuente que no sirve es información igual de valiosa que una que sí.

## Implementadas

### Neuquén — DPV · `vialidad_neuquen` (migración 122)
`w2.dpvneuquen.gov.ar/ParteDiario.pdf`. PDF en URL fija, 9 páginas, **sello propio en el encabezado**
(`Información Actualizada a las 09:30hs. del 21/08/2026`), tabla estructurada y vocabulario cerrado
(`T/TCP/TP/I/S-I`). Cubre red provincial + nacionales de la provincia + 5 pasos internacionales.
Medido: 74 tramos con novedad, 3 intransitables. Ver `ingest/sources/provincias/neuquen/FUENTE.md`.

**Trampa encontrada y evitada**: en la tabla de pasos la primera columna se titula *Descripción*, no
*Ruta*, y sus códigos no son todos rutas nacionales — `N013` es Paso Icalma y **`RN13` no existe en
`red_vial`**. Cuatro de cinco coinciden con la nacional correcta, pero acertar cuatro de cinco no es un
mapeo: los pasos salen sin ruta.

### Santa Cruz — AGVP · `vialidad_santa_cruz_agvp` (migración 123)
`transitabilidad.agvp.gob.ar/api.php`. **La mejor fuente vial provincial del país**: JSON con
**LineString por tramo**, 167 tramos, 7 distritos, sello por distrito, catálogo cerrado de 6 estados.
Medido: 141 observaciones, 11 intransitables, **todas con geometría**.

**Hallazgo que contradice el relevamiento previo**: los PDF de `agvp.gob.ar/PartesDiarios/*.pdf`, que se
proponían como "fuente ideal por URL fija", servían el 2026-08-21 el parte del **09/08** — 12 días viejo —
mientras la API daba el de las 08:53 de ese mismo día. Y su tabla escribe el número de ruta **en vertical**
(`3 ° N c. a N` = R.N. N°3), que `pdfplumber` mezcla. Una URL fija que sirve un documento viejo no es una
fuente fresca. El histórico existe del lado del servidor (`api.php?cmd=admin/partes&historico=true`) pero
devuelve `401 Sesión expirada`: no se intenta rodearlo.

## Probadas y descartadas

| Fuente | Qué se afirmaba | Qué se midió |
|---|---|---|
| **Chubut — AVP** `avp.chubut.gov.ar/estado-de-rutas/` | "HTML con estado por tramo, HABILITADA CON PRECAUCIÓN / CORTADA" | La página **no contiene ningún dato de rutas**. Su contenido completo, leído por la API de WordPress (`wp-json/wp/v2/pages/2464`, 1.102 bytes), es: *"Actualizado jueves 20/08/26. Estado de rutas provinciales. Actualizado este jueves 20 de agosto de 2026."* y nada más. Se actualiza a diario **la fecha**, no el parte. |
| **Chubut — "API JSON"** `ciencia.chubut.gov.ar/api-situacion` | "posible API JSON, sería la ingesta más limpia" | Es la página institucional de la **Secretaría de Ciencia y Tecnología**, HTML de 25 KB. No es una API de rutas. |
| **Río Negro** `vialidad.rionegro.gov.ar` | "artículos numerados = histórico navegable; app AppSheet" | El sitio entero devuelve **HTTP 500** (home y `/articulo/25158`). Wayback tiene 844 capturas de `/articulo/*` (2024–2026), así que el histórico existe; **queda pendiente reintentar cuando el sitio vuelva**. |
| **Neuquén** `parteopendata/` | "endpoint hermano / dataset abierto" | HTML de **763 bytes** casi vacío. No es un dataset. |
| **rutas.ar** | "espejo que consume datos de Vialidad Nacional" | Responde 200 pero no expone su fuente de datos en el HTML; sólo enlaza a `argentina.gob.ar/vialidad-nacional`. Tercero sin contrato. |
| **La Pampa** `dpv.lapampa.gob.ar/servicios/estados.avfp` | "buscador HTML, robots.txt restrictivo" | Responde 200 (18 KB). **0 capturas en Wayback.** No se implementó: falta verificar si el buscador expone el parte completo sin interacción. |

## Sobre el histórico por Wayback (lo que el relevamiento dejó pendiente)

Consultas CDX ejecutadas (versiones de contenido distintas, `collapse=digest`, sólo `200`):

| URL | Versiones | Por año |
|---|---|---|
| `w2.dpvneuquen.gov.ar/ParteDiario.pdf` | **57** | 2018:4 · 2019:3 · 2020:10 · 2021:11 · 2022:13 · 2023:7 · 2024:6 · 2025:1 · 2026:2 |
| `agvp.gob.ar/PartesDiarios/PartesNacionales.pdf` | **2** | 2024:2 |
| `agvp.gob.ar/PartesDiarios/PartesProvinciales.pdf` | **2** | 2024:2 |
| `avp.chubut.gov.ar/estado-de-rutas/` | **22** | 2019–2026, ≤4 por año |
| `dpv.lapampa.gob.ar/servicios/estados.avfp` | **0** | — |
| `policiacordoba.gov.ar/caminera/estado-de-las-rutas` | **61** | 2018–2026, pico 22 en 2024 |
| `vialidad.rionegro.gov.ar/articulo/*` | **844** | 2024:57 · 2025:488 · 2026:299 |

**Conclusión**: salvo Río Negro, reconstruir duración de cortes desde Wayback sobre estas URLs es inviable
— 57 snapshots en 8 años son ~7 por año, y un corte dura horas o días. Esto confirma por otro camino lo
que midió `cosecha/SESGO.md` con los pasos internacionales: **la duración de cortes no se recupera de la
web abierta; se acumula hacia adelante.** Estas dos fuentes nuevas son exactamente eso — acumulación
prospectiva —, y su valor está en que empiezan a correr hoy, no en lo que puedan contar del pasado.

## Lo que queda pendiente

- **Río Negro**: reintentar cuando el sitio deje de dar 500. Sus 844 capturas de artículos son el único
  histórico provincial navegable que se encontró en todo el país.
- **La Pampa**: verificar si el buscador devuelve el parte completo en un GET.
- **Licencias**: las dos fuentes nuevas quedan en `reuso_comercial='desconocido'` y
  `redistribucion='desconocido'`. **`desconocido` no es `permitido`** (migración 085); van al relevamiento
  de `docs/licencias_fuentes.md`.

## Hallazgo colateral: 30 eventos activos subreportan la severidad de su propia evidencia

Al verificar la primera corrida de Neuquén apareció esto, que **no es de esas fuentes sino general**:
`core/dedup.py` consolida la severidad del evento con `_primero_no_nulo(filas, "severidad")`, sobre filas
ordenadas por `(categoria_confianza='oficial') DESC, creado_en DESC`. Cuando un evento junta varias
observaciones, el evento se queda con la severidad de la más reciente de fuente oficial — que **puede ser
más baja** que la que otra observación viva del mismo evento está afirmando.

Medido sobre la base el 2026-08-21:

```sql
WITH m AS (SELECT event_id, max(severidad) AS max_obs FROM observations
           WHERE event_id IS NOT NULL GROUP BY 1)
SELECT e.severidad || ' <- ' || m.max_obs, count(*) FROM events e JOIN m ON m.event_id = e.id
WHERE e.severidad < m.max_obs AND e.estado = 'activo' GROUP BY 1;
```

| Evento dice | Su evidencia dice | Casos activos |
|---|---|---|
| `media` | `alta` | 13 |
| `baja` | `media` | 12 |
| `baja` | `alta` | **5** |

30 eventos activos en total (sobre 373), más 18 ya vencidos.

**No se cambió.** Un evento nunca debería reportar menos severidad que la máxima que alguna observación
viva sostiene, pero corregirlo sube la severidad de 30 eventos activos de golpe, y una alerta es un
**cambio de estado** de una amenaza (`core/alertas.py`): el arreglo puede disparar una tanda de alertas
de una vez. Es una decisión aparte, con su propia medición previa de cuántas alertas produciría.

## Efecto en el catálogo negativo (`fuentes_viales`)

Las dos fuentes entran en `ingest/config/no_impactos.yaml → fuentes_viales` por el mismo criterio que
`vialidad_cordoba`: publican **hechos de calzada** (transitable / con precaución / intransitable) por
tramo, a diario. Sin eso, un tramo que la AGVP mira todos los días figuraba como **ciego**, y el catálogo
no podía escribir ahí un `sin_impacto` aunque hubiera quien mirara — que es justamente lo que esa lista
decide.

Medido antes y después de `cli.py impactos vigilancia`:

| Provincia | Tramos en `red_vial` | Vigilados antes | Vigilados después |
|---|---|---|---|
| Santa Cruz | 933 | **121 (13 %)** | **920 (99 %)** |
| Neuquén | 676 | 620 (92 %) | 620 (92 %) |

Total nacional: 5.211 de 20.345 tramos observables (25,6 %). Neuquén no se movió porque ya estaba cubierta
por `ruta0` y los pasos; el salto es todo de Santa Cruz, y viene de que su fuente publica geometría (1.298
pares tramo↔observación en una sola corrida).

Ojo con lo que **no** significa: 99 % de tramos *observables* no es 99 % de tramos *observados*. Quiere
decir que ahí un `sin_impacto` ya no sería falso; sigue haciendo falta que el umbral se cruce y que la
fuente no reporte nada para que se escriba el 0.
