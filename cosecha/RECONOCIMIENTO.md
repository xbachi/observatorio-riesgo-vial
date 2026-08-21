# Reconocimiento — cosecha web de cortes de ruta históricos (Fase 1)

Fecha de sondeo: 2026-08-21. Cada número sale de un archivo en `recon/salidas/` (scripts en `recon/`, UA identificable, 1 req/s, `robots.txt` consultado por host vía `recon/comun.py`). Lo que no se pudo medir dice "no medido", no un número.

## Resumen en una línea

**No existe en la web abierta ninguna fuente que publique el FIN de los cortes de ruta argentinos con resolución horaria y profundidad histórica.** Wayback tiene las páginas de estado, pero con snapshots separados por semanas; DesInventar tiene duración en días pero termina en 2015 y no tiene URL por fila; Chile publica el estado de hoy, no el de ayer.

## Tabla de fuentes evaluadas

| # | Fuente | Acceso | Cobertura temporal | Geográfica | ¿Hora inicio? | **¿Hora FIN?** | Granularidad | Causa | Volumen estimado | Legal | Esfuerzo |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Wayback CDX — `argentina.gob.ar/transporte/vialidad-nacional/estado-de-rutas` | CDX + HTML archivado | 2024–2026 (59 snapshots con digest distinto: 36/18/5) | nacional | no (sólo fecha del snapshot) | **sólo por diferencia de snapshots; intervalo mediano 103 h** | el que traiga la tabla | sí (texto DNV) | 59 snapshots ⇒ decenas de cortes; resolución ±4 días | gob.ar, sin robots que lo prohíba | 4 h |
| 1b | Wayback — Google Sheet que alimenta esa página (`docs.google.com/spreadsheets/d/17Aqj…`) | CDX | **0 snapshots** | — | — | — | — | — | 0 | — | — |
| 1c | Wayback — `vialidad.gob.ar`, `vialidad.gov.ar`, `transitabilidad.vialidad.gob.ar` | CDX | 0 páginas de estado (214 URLs archivadas, todas licitaciones/noticias) | — | — | — | — | — | 0 | — | — |
| 2 | Wayback — `argentina.gob.ar/seguridad/pasosinternacionales` (home + 1 página por paso) | CDX + HTML | 2020–2026; home 81 snapshots (mediana **504 h**), Cristo Redentor 33 (mediana **831 h**); 2.246 snapshots sumando ~100 páginas de detalle | pasos fronterizos | no | **por diferencia, resolución de semanas** | paso | a veces | ~2.000 observaciones paso×fecha; cierres cortos invisibles | gob.ar | 6 h |
| 2b | Wayback — `gendarmeria.gob.ar/pasos-*` (sitio viejo) | CDX + HTML | 2011–2017, 1.065 snapshots / ~90 páginas; mediana ~1.000 h | pasos | no | diferencia, semanas | paso | no | bajo; el snapshot de `/pasos-fronterizos/` no contiene "habilitado/cerrado" (0 coincidencias) | gob.ar | 4 h, rendimiento dudoso |
| 3 | Wayback — `ruta0.com` | CDX | 30.000+ snapshots (truncado) pero son páginas de turismo; `/estado-de-rutas` tiene **1 snapshot (2026)** | nacional | — | — | — | — | ~0 histórico | ruta0 ya relevado en `ingest/sources/ruta0/FUENTE.md` | — |
| 4 | Wayback — `rutas.ar` | CDX | 1 snapshot (2006) | — | — | — | — | — | 0 | — | — |
| 5 | Wayback — viales provinciales (`vialidad.gba.gob.ar`, `vialidad.mendoza.gov.ar`, `dpvneuquen`, `cba`, `santafe`, `rionegro`) | CDX + HTML | DVBA home 19 snapshots útiles (mediana 800 h); Mendoza `id_menu=50/51` 90–102 snapshots 2007–2025 (mediana 775–921 h) con **0 coincidencias** de corte/transitabilidad en el HTML; Neuquén 22; Córdoba/Santa Fe/Río Negro 0 | provincial | no | no | — | — | ~0 | — | — |
| 6 | Unidad de Pasos Fronterizos (Chile) — `pasosfronterizos.gob.cl` | HTML vivo | sólo estado de hoy; `/alertas/pasos/` es un listado de noticias (última 2023-11-17); Wayback: home 74 snapshots desde 2013, mediana 867 h, 0 coincidencias de estado en el HTML archivado | pasos Chile–Arg | no | **no** | paso | sí (texto) | 0 histórico | `robots.txt` 404 ⇒ sin restricción declarada | — |
| 6b | MOP Chile ArcGIS `VIALIDAD/Pasos_Fronterizos` (ya usado por `ingest/sources/pasos`) | API REST | **31 filas = estado actual**; `ESTADOINFORME` ACTUAL/HISTORICO es el último informe, no una serie; `ADESDE/AHASTA` son horario de atención (08:00–18:00), no períodos de cierre | pasos | sí (`FECHA`+`HORA` del informe) | **no** | paso | sí (`ESTADOCALZADA/TIEMPO`) | 0 histórico; útil sólo prospectivo | ArcGIS público MOP | ya hecho en `ingest/` |
| 7 | DesInventar Argentina — `desinventar.net/DesInventar/download/DI_export_arg.xml` | **XML completo, 137 MB** | 1970–2015 (1 ficha 2019) | nacional, nivel departamento | no (fecha día) | **`duracion` en días: 242 de 365 fichas viales = 1 día, 69 = 0** | `lugar` texto libre; 127 fichas con km | sí (`evento`: accidente 63, neblina 58, incendio forestal 44, inundación 29, nevada 24) | 21.824 fichas; **365 con ruta/km en `lugar`**; 11.202 marcan sector transporte afectado | fuente = sigla de diario ("LN", "Cl"), **sin URL ni cita** ⇒ viola la regla 1 | 3 h |
| 8 | GDACS API | JSON | 2019–2026 | país | sí | sí (evento, no corte) | país | sí | **4 eventos** para Argentina (2 sequías, 1 incendio 2022, 1 sismo) | abierto | 1 h, no aporta |
| 9 | Copernicus EMS | HTML; endpoint JSON probado 404 | — | — | — | — | — | — | 0 activaciones "Argentina" en el listado rapid mapping | abierto | — |
| 10 | EM-DAT | requiere registro | no probado (regla: no scrapear detrás de login) | — | — | — | país | sí | desastres mayores, no cortes | licencia académica | — |
| 11 | X/Twitter (Vialidad, viales, defensas civiles) | sin API histórica gratuita; `robots.txt` de x.com sólo autoriza Googlebot/Bingbot; CDX de `twitter.com/vialidadnacion` = **0** | — | — | — | — | — | — | 0 accesible legítimamente | ToS prohíbe scraping | — |
| 12 | Prensa provincial (RSS de 12 diarios) | 7 de 12 RSS responden (El Litoral, Uno ER, Los Andes, El Chubut, La Opinión Austral 404; La Voz 530) | **sólo últimas 10–100 notas**, sin histórico | regional | a veces en el texto | casi nunca | localidad | sí | hoy: 7 notas relevantes sobre 380; histórico exige buscador por sitio o CDX por nota | RSS público; ToS por diario | 8 h+ por diario para histórico |
| 13 | NASA FIRMS | API con `MAP_KEY` gratuita, archivo desde 2000 | 2000– | global | sí | sí (detección) | 375 m–1 km | — | corroboración solamente | abierto | 2 h |
| — | alertastransito.com, WhatsApp | **no probados por regla** | | | | | | | | | |

## Ranking por rendimiento esperado (filas útiles ÷ horas)

1. **DesInventar** — ~365 filas viales con duración en 3 h ⇒ ~120 filas/h. **Pero no cumple la regla 1** (no hay URL ni cita; la "fuente" es "LN"/"Cl" y a veces "LN 2012-08-24 P. 19"). Sólo entra si se acepta `fuente_url` = URL del export + `cita_textual` = el `lugar` literal de la ficha, con `confianza: baja` y marcando que la fuente primaria es papel no verificable. Además termina en 2015 y la duración es en días enteros (67 % = "1").
2. **Wayback pasos internacionales (argentina.gob.ar)** — ~2.000 observaciones paso×snapshot en 6 h ⇒ cierres con `incertidumbre_inicio_h`/`fin_h` de 500–800 h. Sirve sólo para cierres invernales largos (semanas).
3. **Wayback estado-de-rutas DNV** — 59 snapshots 2024–2026, mediana 103 h. Es la única con resolución de días. Decenas de cortes largos, ninguno corto. Hay que confirmar que la tabla está en el HTML y no en el Sheet (el snapshot más reciente tiene 40 KB y sólo 2 coincidencias de "Ruta": probable que la tabla se cargue por iframe del Sheet, que **no está archivado**). Esto se verifica en la primera hora de Fase 2 y puede dejar la fuente en cero.
4. Prensa provincial histórica — alto esfuerzo, da inicio y causa, casi nunca fin.
5. Todo lo demás: 0 filas.

## Recomendación: por dónde empezar

1. **Wayback `estado-de-rutas` de DNV** (2024–2026), con verificación previa de que el contenido está en el HTML. Es la única candidata a duración con resolución de días.
2. **Wayback `pasosinternacionales`** (home + detalle por paso), aceptando que sólo reconstruye cierres de semanas.
3. **DesInventar** únicamente como **frecuencia y causa 1970–2015**, no como duración fina, y sólo si aceptás la excepción de proveniencia descrita arriba. Si no la aceptás, queda afuera y la tercera es la prensa provincial vía CDX de notas, que es cara.

Lo que conviene decir de entrada: el dataset resultante va a tener **fin_utc en casi ninguna fila** y, donde lo tenga, con incertidumbre de días a semanas. Para duración horaria la única vía real es **prospectiva**: el observatorio ya la está acumulando (`events` + `event_revisiones`, snapshots de `pasos_gna`/`rutas_ra`/MOP cada pocos minutos), y en seis meses va a tener más cortes con fin medido que todo lo que la web abierta permite reconstruir hacia atrás.

## Fuentes probadas que NO sirven y por qué

- **Sheet de DNV, `vialidad.gob.ar`, `transitabilidad.vialidad.gob.ar`**: 0 snapshots de estado en Wayback. La historia de DNV previa a 2024 no está archivada en ningún lado que hayamos encontrado.
- **ruta0.com**: 30.000+ snapshots pero de páginas de turismo; la página de estado tiene 1 snapshot.
- **rutas.ar**: 1 snapshot de 2006. Muerto.
- **Viales provinciales**: Córdoba, Santa Fe y Río Negro sin archivo; Mendoza archivado pero sin estado de rutas en el HTML; DVBA sólo licitaciones y noticias (ver `ingest/sources/dvba/FUENTE.md`).
- **Chile (Unidad de Pasos y MOP ArcGIS)**: sólo estado actual; `ADESDE/AHASTA` es horario de atención, no cierre. Wayback mensual y sin estado en el HTML archivado.
- **GDACS**: 4 eventos país. **Copernicus EMS**: 0 activaciones Argentina en rapid mapping; la API probada devuelve 404.
- **X**: sin acceso legítimo; CDX vacío.
- **RSS de prensa**: sin profundidad; 5 de 12 feeds caídos.
- **EM-DAT, alertastransito, WhatsApp**: no probados por regla.

## Apéndice — reproducir

```bash
cd cosecha/recon
uv run --project .. python cdx.py            # salidas/cdx.json (patrones amplios)
uv run --project .. python cdx_exactas.py    # salidas/cdx_exactas.json (URLs exactas + muestra de HTML)
uv run --project .. python prensa.py         # salidas/prensa.json
# DesInventar: curl -A "$UA" https://www.desinventar.net/DesInventar/download/DI_export_arg.xml  → salidas/desinventar.txt
# MOP Chile: rest-sit.mop.gob.cl/arcgis/rest/services/VIALIDAD/Pasos_Fronterizos/MapServer/0/query?where=1%3D1&returnCountOnly=true&f=json  → 31
# GDACS: gdacs.org/gdacsapi/api/events/geteventlist/SEARCH?country=Argentina&fromDate=2015-01-01&toDate=2026-08-21&eventlist=FL,WF,VO,EQ,DR → 4
```
