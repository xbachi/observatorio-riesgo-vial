# Fuente: Buenos Aires — Dirección de Vialidad (DVBA)

**Veredicto: NO IMPLEMENTAR** como fuente de estado de rutas / transitabilidad.
La DVBA **no publica parte de transitabilidad**. Lo único ingerible es un listado de noticias de obras
y restricciones de camiones por feriado — ver "Excepción parcial" al final.

Fecha de investigación: 2026-08-15. Todos los fetch con `curl -sL -A "Mozilla/5.0"`.

## Qué se buscó y qué devolvió

| URL | HTTP | Resultado |
|---|---|---|
| `https://www.vialidad.gba.gob.ar/` | 200 (102.277 b) | Home Drupal. **No existe ningún ítem "estado de rutas", "transitabilidad" ni "cortes"** en el menú. Secciones: Institucional, Áreas, Licitaciones, Prensa, Mapa, Ábaco, TMDA. |
| `https://www.vialidad.gba.gob.ar/indexprincipal.php?p=rutas_iframe` ("Rutas provinciales") | 200 (89.087 b) | Sí tiene iframe: `<iframe id="iframe1" src="./gisvialRutas/index.html" height="1300px">`. Ver abajo. |
| `https://www.vialidad.gba.gob.ar/gisvialRutas/index.html` | 200 (**1.451 b**) | SPA Angular vacía. `<title>` real: **"Sistema de Conservacion de Rutina Zonal"** — es un sistema de gestión interna de conservación, no un visor público de estado. |
| `https://www.vialidad.gba.gov.ar/apps/webscrapi/swagger/v1/swagger.json` | 200 (408.874 b, **contenido YAML**) | OpenAPI 3.0.1, `title: Scr.Servicios.WebApi`, **54 paths**. Los endpoints son `/api/Account/Login`, `/api/Account/Registrar`, `/api/EstadosMultas`, `/api/EstadosTramite`, `/api/EstadosAuto`, `/api/CondicionesFisicasEstado`, `/api/RutaJurisdicciones`. **Backoffice administrativo con login. Nada de transitabilidad ni cortes.** |
| `https://www.vialidad.gba.gob.ar/apps/webscrapi/api/` | **404** | — |
| `http://www.vialidad.gba.gov.ar/apps/webscrapi/api/` | **307** → https, luego 404 | Kestrel / ASP.NET. |
| `https://www.vialidad.gba.gob.ar:8443/geoserver/wms?...GetCapabilities` | **000 (conexión rechazada / timeout)** | El GeoServer que alimenta el visor (`servidorGeoServerwww + ":8443"`, hardcodeado en `main-es2015.*.js`) **no es accesible desde internet**. El visor está roto públicamente. |
| `https://www.vialidad.gba.gob.ar/geoserver/wms?...` (sin puerto) | **404** | — |
| `https://www.vialidad.gba.gob.ar/{rss.xml,feed,rss.php,noticias.xml}` | **404 los cuatro** | No hay RSS. |
| `https://www.gba.gob.ar/seguridadvial/` | 200 (194.004 b) | Cero coincidencias de "estado de rutas". Contenido de licencias y educación vial. |
| `https://www.vialidad.gba.gob.ar/indexprincipal.php?p=masnoticiasdvba` | 200 | Listado de noticias. **Único contenido con datos operativos.** |

Notas del bundle Angular (`gisvialRutas/main-es2015.a7f650e5c2919fc65d14.js`, 2,9 MB):
```js
this.servidorDesa   = "http://localhost:37422"
this.servidorProd   = "http://localhost/webscrapi"
this.servidorVial   = "http://www.vialidad.gba.gov.ar/apps/webscrapi"
this.servidorbase   = this.servidorVial
this.serverPort     = "8443"
this.serverGeo      = "https://www.vialidad.gba.gob.ar:8443/geoserver/..."
```
Deja claro que es una app interna publicada por error/descuido: apunta a `localhost` en prod y a un
GeoServer cerrado.

## Formato disponible

Sólo HTML de noticias (Drupal + PHP legacy `noticiadvba.php`). **Sin PDF de parte, sin Sheet, sin API
pública, sin RSS, sin ArcGIS accesible.**

- Listado: `GET https://www.vialidad.gba.gob.ar/indexprincipal.php?p=masnoticiasdvba` → `HTTP 200`.
- Detalle: `GET https://www.vialidad.gba.gob.ar/noticiadvba.php?pagina=link_noticia&id_noticia=<N>`
  → `HTTP 200` (verificado con `id_noticia=2462`; los ids más recientes rondan 2555–2557).
- **Encoding roto**: el listado mezcla UTF-8 y latin-1 en el mismo documento
  (`Ruta 31: las obras viales impulsan a la producci�n agropecuaria` junto a `Autovía 2` bien
  formado). Hay que decodificar con `errors="replace"` y asumir texto sucio.

## Frecuencia real

Noticias, no parte. Fechas observadas en el listado (fetch 2026-08-15):
`13/08/2026, 11/08/2026, 10/08/2026, 07/08/2026, 04/08/2026 (x2), 31/07/2026, 29/07/2026,
28/07/2026, 27/07/2026, 24/07/2026, 23/07/2026, 22/07/2026, 20/07/2026, 16/07/2026 (x3)...`

≈ 2–3 publicaciones por semana. **Es cadencia de prensa institucional, no de transitabilidad.**
Un corte de ruta por inundación no aparece acá.

## Campos extraíbles

De las noticias de **restricción de tránsito pesado** (las únicas con datos duros):

| Campo | Confiabilidad |
|---|---|
| `ruta` | **Alta** — se listan explícitamente. |
| `tramo` | **Alta** — con extremos nombrados. |
| `km` | **Media** — a veces sí ("Desde km 40,5 ... hasta el Km. 400 (Camet)"). |
| `sentido` | **Alta** — "Sentido a CABA". |
| `vigencia_desde`/`hasta` | **Alta** — con hora. |
| `estado` real de calzada | **Nulo** — no se publica nunca. |

De las demás noticias (obras, inauguraciones, actos): valor ≈ 0 para el observatorio.

### Ejemplo real (id_noticia=2462, publicada 27/02/2026)

> **Restricción de tránsito pesado por recambio turístico**
> La Dirección de Vialidad de la Provincia de Buenos Aires [...] comunica que —debido al recambio
> turístico— los días sábado 28 de febrero y domingo 1 de marzo de 2026— se restringirá la
> circulación de camiones con carga de más de 7 (siete) toneladas de porte bruto en la Autovía 2,
> las Rutas Provinciales Nº11, Nº36, Nº56, Nº63, Nº74, y la Autopista Buenos Aires–La Plata [...]
>
> **Sentido a CABA**
> Sábado 28 de febrero de 2026 de 14:00 a 23:59 hs
> Domingo 1 de marzo de 2026 de 10:00 a 20:00 hs
>
> **Autopista Buenos Aires – La Plata**: Desde Ciudad Autónoma de Buenos Aires hasta la ciudad de La Plata.
> **Ruta Provincial Nº 2 (AUTOVÍA 2)**: Desde km 40,5 del Ramal Buenos Aires – Mar del Plata de la
> Autopista Buenos Aires – La Plata hasta el Km. 400 (Camet).
> **Ruta Provincial Nº11**: Desde intersección con RP Nº 36 (Pipinas) hasta el Km. 537 (Chapadmalal)
> **Ruta Provincial Nº63**: Desde Distribuidor de Transito con RP Nº 2 (Dolores) hasta Intersección
> con RP Nº 11 (Esquina de Crotto).

Otros títulos del listado (13/08/2026, 10/08/2026, 04/08/2026): "obras viales en la Ruta Provincial
Nº 215", "finalizó la obra de repavimentación de la Ruta Provincial Nº 4", "Katopodis recorrió
trabajos en la Ruta Provincial Nº11" — prensa pura, sin estado de calzada.

## Canal real de tiempo real (no ingerible)

La DVBA comunica cortes y estado por **X `@VialidadBA`** e **Instagram `@vialidad_ba`**
(ambos linkeados desde el home; también `https://linktr.ee/Vialidad`). Scraping de X requiere API
paga; Instagram requiere login. **Fuera de alcance.**

## Fragilidad

**Alta.** Un scraper de `masnoticiasdvba` sería:
- ruido ~90 % (obras/actos) contra señal ~10 % (restricciones de camiones, y sólo en feriados);
- sobre HTML legacy con encoding mixto e ids de noticia opacos;
- sin ninguna garantía de cubrir el evento que importa (un corte por lluvia en la RN33/RP no se publica);
- el sitio convive en dos dominios (`vialidad.gba.gob.ar` y `vialidad.gba.gov.ar`) con rutas cruzadas.

## Cobertura vs. corredores

- `c3` Accesos AMBA: la DVBA **no** administra los accesos concesionados (AUBASA, AUSA, GCO,
  Autopistas del Sol). Para `c3` la fuente útil es TomTom y/o las concesionarias, no DVBA.
- `c2` Rosario–Bahía Blanca RN33/RN35: tramo bonaerense sin cobertura de estado.
- Las noticias de restricción de camiones tocan Autovía 2 / RP11 / RP36 / RP56 / RP63 / RP74 /
  AU BA–La Plata: relevante para `c3` sólo tangencialmente.

## Excepción parcial (opcional, baja prioridad)

Si se quiere igualmente capturar las restricciones de tránsito pesado por feriado:

```
GET https://www.vialidad.gba.gob.ar/indexprincipal.php?p=masnoticiasdvba   # listado, 200
GET https://www.vialidad.gba.gob.ar/noticiadvba.php?pagina=link_noticia&id_noticia=<N>  # detalle, 200
```
Filtrar por título que contenga "Restricción de tránsito pesado" y extraer con LLM. Frecuencia:
puñado de veces al año (feriados largos y recambio turístico). **No justifica el trabajo para el MVP.**
