# Canales de difusión (WhatsApp) y concesionarias de accesos AMBA

Investigación cerrada el **2026-08-15**. Todo lo marcado ✅ se verificó con `curl`/WebFetch en esta
pasada; lo que no se pudo confirmar en 2 intentos queda como **no verificado**.

## (a) Qué son y por qué importan

El usuario está suscripto a ~10 **canales de WhatsApp** (broadcast unidireccional, admin → seguidores)
de organismos viales: la serie "Rutas &lt;provincia&gt; - Vialidad Nacional" (Catamarca, Río Negro,
Santa Cruz, Neuquén, Chubut), "#Infovial Canal Oficial De Vialidad P…", "Unidad de Pasos
Fronterizos", "Rutas de Río Negro - Transitabilidad", "Municipio de Bahía Blanca" y
**"Seguridad Vial AuSol"**.

Importan por **latencia y por cobertura de c3**:

- Publican en minutos (ej. "Ramal Tigre LIBERADO"), muy por debajo de la cadencia del Google Sheet
  de Vialidad Nacional (actualizado a las 09:00) y de TomTom (cada 180 min).
- **AuSol es la única fuente que reporta el estado del Acceso Norte / Panamericana por ramal**, y
  hoy el corredor `c3` sólo tiene TomTom. Es el hueco más grande del observatorio.
- Buena parte de los partes provinciales se publican **como imagen** (placa gráfica), no como texto.

Contra: es una superficie **cerrada**. Ver §(d) y §(e).

## (b) Tabla por canal / organismo

| Canal / organismo | Contenido | Corredores | Formato | ¿Ingerible? | Riesgo ToS | Esfuerzo |
|---|---|---|---|---|---|---|
| **Seguridad Vial AuSol** | Estado por ramal del Acceso Norte (Tigre/Pilar/Campana), cortes, obras, liberaciones | **c3** (100 %) | Texto corto + imagen | ❌ vía WhatsApp. Vía X (@AuSol_AR) sí, pero con costo | Alto (Meta ToS) | Alto |
| Rutas Río Negro / Neuquén / Chubut / Santa Cruz / Catamarca – Vialidad Nacional | Transitabilidad de rutas nacionales por provincia | fuera de alcance (c1/c2/c3 no tocan esas provincias) | Mayormente **imagen** | ❌ | Alto | Alto |
| #Infovial (Vialidad Nacional) | Estado nacional de rutas, cortes, obras | c1/c2 parcial | Texto + imagen | ❌ vía WA — **pero el mismo dato ya lo ingerimos** por el Google Sheet ✅ | Alto | — |
| Rutas de Río Negro – Transitabilidad (DPV RN) | Rutas provinciales RN | fuera de alcance | Imagen | ❌ | Alto | Alto |
| Unidad de Pasos Fronterizos | Estado de pasos cordilleranos | frontera (§5) | Texto/imagen | ❌ — y **no agrega nada**: ver §(e).5 | Alto | — |
| Municipio de Bahía Blanca | Cortes urbanos, alertas meteorológicas, emergencias | punta sur de **c2** (marginal: es tramo urbano, no RN33/RN35) | Texto + imagen | ❌ vía WA. RSS propio existe pero **muerto desde 2019** ✅ | Alto | Alto |
| **GCBA API Transporte `/transito/cortes`** | Cortes y eventos en vía pública en CABA, tiempo real | **c3 parcial** (autopistas AUSA + accesos dentro de CABA) | **JSON, HTTP, API keyed** ✅ | **✅ SÍ** | Nulo (API pública oficial) | Bajo (4–6 h) |
| AUBASA (`wp-json`) | Novedades institucionales | c3 marginal (AU Bs As–La Plata) | JSON WP REST ✅ | ✅ técnicamente, **pero no hay estado de tránsito** | Nulo | — (descartar) |
| AUSOL / AuOeste (GCO) web | Sólo institucional y concientización | — | HTML Next.js | ❌ **no publican estado de tránsito** ✅ | — | — |
| AUSA web | Institucional, obras, tarifas | — | HTML Next.js | ❌ no publica estado en vivo ✅ | — | — |

## (c) Concesionarias de accesos AMBA — detalle (sección principal)

### Resultado corto

**Ninguna concesionaria de accesos AMBA publica el estado del tránsito en su sitio web, en ningún
formato ingerible.** El único endpoint oficial en tiempo real verificado para el AMBA es la **API
Transporte del GCBA** (`/transito/cortes`), y cubre CABA, no la provincia.

### Verificaciones (HTTP real)

| Concesionaria / corredor | URL probada | HTTP | Qué hay |
|---|---|---|---|
| **Autopistas del Sol** (Acceso Norte / Panamericana) | `https://www.ausol.com.ar/` | 200, Next.js, 77 KB | Home institucional. Rutas: `/concesion /historia /tarifas /telepase /seguridad-vial /novedades /tramites`. **Ninguna de estado de tránsito.** `/estado-de-transito` → **404** |
| Autopistas del Sol | `https://www.ausol.com.ar/seguridad-vial` | 200 | Es **contenido de concientización vial** ("las bicicletas no deben circular por autopistas"), no estado operativo. Verificado extrayendo el texto completo |
| **GCO / Autopistas del Oeste** (Acceso Oeste, RN7) | `gco.com.ar`, `www.gco.com.ar` | **DNS no resuelve** | El sitio vivo es **`www.auoeste.com.ar`** → 200, mismo template Next.js que AuSol (mismo grupo). `/estado-de-transito` → **404**. `/wp-json/...` → **403**. Sin estado de tránsito |
| **AUBASA** (Ruta 2/11/63/56, AU Bs As–La Plata) | `https://www.aubasa.com.ar/` | 200 pero es **"Blocked: Security by CleanTalk"** (anti-bot, 4,5 KB) | El HTML público está bloqueado |
| AUBASA — **hallazgo** | `https://www.aubasa.com.ar/wp-json/wp/v2/posts` | **200 JSON, 62 KB** ✅ | El WP REST API **evade el CleanTalk**. Pero el contenido son **novedades institucionales** (cat. `Novedades` id 1, 260 posts; `Noticias` id 34, 19). Últimos títulos: "AUBASA inauguró el nuevo Centro de Operaciones" (2026-08-12), "Plantación de árboles nativos…" (2026-07-20). **Cadencia mensual. Sin eventos de tránsito.** |
| **AUSA** (autopistas urbanas CABA) | `https://www.ausa.com.ar/`, `/autopistas` | 200, Next.js | Institucional + obras + tarifas. Sin estado en vivo |
| **Autopista Ezeiza–Cañuelas** | `aec.com.ar`, `corredoresviales.com.ar` | **DNS no resuelve** | No verificado — sin dominio propio localizable |

### La fuente que sí sirve: GCBA API Transporte

Verificado con `curl` en esta pasada:

```
GET https://apitransporte.buenosaires.gob.ar/transito/cortes
  → 401 {"error": "Authentication denied."}
GET .../transito/cortes?client_id=x&client_secret=y
  → 401 {"error": "Invalid Client"}          ← el path existe y el esquema de auth es este
GET https://apitransporte.buenosaires.gob.ar/noexiste
  → 404 "No listener for endpoint: /noexiste"  ← 404 vs 401 confirma que /transito/* es válido
```

- **Auth**: `?client_id=<id>&client_secret=<secret>`, registro gratuito en
  `https://api-transporte.buenosaires.gob.ar/console` (200 ✅, SPA Angular).
- **Descripción oficial** (buenosaires.gob.ar/…/apis): *"Tránsito — Información del tránsito en
  tiempo real. Incluye información de cortes en vía pública."* El dataset
  `data.buenosaires.gob.ar/dataset/api-transporte-publico` lo describe como
  *"semáforos, estacionamiento, cortes y eventos en vía pública"*.
- **Formato**: JSON (la API declara JSON/XML).
- **Sub-paths**: `/transito/cortes` es el documentado. Otros (`/transito/eventos`, `/transito/obras`)
  devuelven 401 igual que un path inexistente bajo `/transito/`, así que **no verificados**.
- **Campos y payload real**: **no verificados** — requieren la API key. Hay que registrarse y hacer
  una corrida exploratoria antes de escribir `sources/gcba_transito/FUENTE.md`.
- **Cobertura**: CABA. Sirve para la mitad urbana de `c3` (Illia, 25 de Mayo, Perito Moreno,
  Dellepiane, Lugones, Cantilo, General Paz lado CABA). **No cubre** Panamericana en provincia.

Complemento no-tiempo-real: `data.buenosaires.gob.ar/dataset/seguridad-vial-autopistas-ausa`
("eventos que requirieron atención de Seguridad Vial" en autopistas AUSA) — es **histórico CSV**,
útil para calibrar tipos de evento y estacionalidad, no para el pipeline en vivo.

### Lo que queda sin cubrir

Panamericana / Acceso Norte fuera de CABA. Sus únicos canales en tiempo real son el canal de
WhatsApp y **X (@AuSol_AR)** (link presente en el footer de ausol.com.ar). La API de X es de pago
(tier Basic ~USD 200/mes según la documentación de X, **no verificado en esta pasada**), y su
scraping también viola ToS. Sin alternativa gratuita verificada.

## (d) Alternativas accesibles verificadas

### WhatsApp: vista web pública

Probado `https://whatsapp.com/channel/0029Va4K0PZ5a245NkngBBhV` (canal oficial de WhatsApp) con
UA de Chrome:

- **HTTP 200**, redirige a `www.whatsapp.com/channel/...`, 199 KB de HTML.
- `og:title` = `"WhatsApp Channel"` (genérico, no el nombre del canal).
- `og:description` = `"Follow this WhatsApp Channel for the latest updates directly on WhatsApp."`
- El texto del `<body>` es **el landing de marketing de WhatsApp** + `"Invite link is not valid"` +
  `"Looks like you don't have WhatsApp installed!"`.
- **Cero mensajes en el HTML.** Un `GET` no devuelve contenido del canal, ni siquiera el nombre.

No encontramos por búsqueda ninguna URL `whatsapp.com/channel/<id>` pública de los organismos
listados (2 intentos) → **no verificado** si esos canales concretos exponen algo distinto; dado el
comportamiento genérico anterior, es improbable.

### WhatsApp: API oficial para *leer* canales

**No existe.** La WhatsApp Business Platform (Cloud API) permite enviar/recibir mensajes con el
número de la propia empresa y administrar la cuenta; **no expone lectura de Channels de terceros**.
Los proveedores que ofrecen "WhatsApp Channels API" (ej. whapi.cloud) operan por automatización no
oficial de WhatsApp Web → violación de ToS + riesgo de baneo del número. **No verificado por
nosotros** (sólo documentación del proveedor).

### ToS de Meta

WhatsApp Terms of Service, sección **"Acceptable Use Of Our Services"** (vigentes desde
**4 de enero de 2021**), textual:

> "you must not directly or through automated means: … (c) gain or attempt to gain unauthorized
> access to our Services or systems; … **(f) collect information of or about our users in any
> impermissible or unauthorized manner**; … (i) create software or APIs that function substantially
> the same as our Services and offer them for use by third parties in an unauthorized manner"

El inciso (f), leído junto con (c) e (i), **prohíbe la recolección automatizada**. Cualquier scraper
de canales — vía WhatsApp Web headless, cliente no oficial o proveedor tercero — cae ahí.

### Telegram

`t.me/s/<canal>` **sí** devuelve HTML con los mensajes (mecanismo válido y sin login). Probamos 5
nombres candidatos: `vialidadnacional`, `VialidadNacionalArg`, `infovial`, `rutasrionegro`,
`vialidadneuquen` → los 5 devuelven 200 pero con ~9,7 KB y **0 bloques
`tgme_widget_message_text`** (página de "canal no encontrado"). **No hay equivalentes en Telegram
localizados.** Si en algún momento aparece uno, `t.me/s/<canal>` es un scraper de 2 h de esfuerzo.

### Web / RSS propios

- **Vialidad Nacional**: `argentina.gob.ar/transporte/vialidad-nacional/estado-de-rutas` → 200. Y el
  Google Sheet que **ya ingerimos** sigue vivo ✅: 684 filas, `Actualizado 14/8/2026 09:00`, con
  columnas `Provincia|Ruta|Tramo|Estado|Calzada|Km|…`; 164 filas mencionan provincias de los canales
  suscriptos. **Cubre el mismo contenido que #Infovial y la serie "Rutas &lt;provincia&gt;".**
- **Municipio de Bahía Blanca**: `bahia.gob.ar/feed/` → 200 `application/rss+xml`, 59 KB, 20 ítems…
  **el más nuevo es del 2019-06-28** ("Excursiones embarcadas por el Estuario"). Categorías:
  Novedades, Gobierno, Seguridad, Disfrutá, Prensa. **Feed abandonado, inservible.**

## (e) Veredicto y recomendación

### Sumar ahora

1. **GCBA API Transporte `/transito/cortes`** — la única ganancia real de esta investigación para
   `c3`. Oficial, JSON, tiempo real, gratis, riesgo ToS nulo, ~4–6 h. Primer paso: registrar la app
   en `api-transporte.buenosaires.gob.ar/console`, hacer una corrida exploratoria para mapear campos
   y recién ahí escribir `sources/gcba_transito/FUENTE.md`.

### Después / evaluar

2. **@AuSol_AR en X** — es la única vía legal para el Acceso Norte fuera de CABA, pero cuesta plata
   (tier Basic de la API de X, monto **no verificado**). Antes de gastar: contactar a AuSol por
   `ausol.com.ar/consultas` y preguntar si tienen feed/API institucional. Es la opción más barata y
   nadie la probó.
3. **CSV histórico `seguridad-vial-autopistas-ausa`** — sólo para calibrar tipología de eventos en
   `c3`, no para el pipeline en vivo.

### Descartar

4. **Scrapear canales de WhatsApp: no.** Sin vueltas, hay dos bloqueos independientes y cada uno
   alcanza para descartarlo:
   - **Viola los ToS de Meta** (cláusula (f) de "Acceptable Use", citada arriba), no hay API oficial
     de lectura, y la única vía técnica es automatizar WhatsApp Web con un cliente no oficial →
     riesgo de baneo del número personal del usuario.
   - **Aunque fuera legal, el contenido de varios canales es imagen**, así que habría que sumar
     visión encima del scraping ilegal.

   **Camino legal**: (i) API oficial del GCBA para c3-CABA; (ii) el Google Sheet de Vialidad que ya
   ingerimos cubre el mismo contenido que #Infovial y la serie provincial; (iii) pedirle a AuSol un
   feed institucional; (iv) si el usuario quiere el contenido de un canal, que **reenvíe
   manualmente** los partes a un buzón propio — eso es uso normal de la app, no scraping, y ahí sí
   entra la visión.
5. **AUBASA / AUSOL / AuOeste / AUSA como fuentes de tránsito**: descartar. Ninguna publica estado
   operativo en la web. El `wp-json` de AUBASA queda anotado como curiosidad (evade el CleanTalk)
   pero sólo trae prensa institucional mensual.
6. **RSS de Bahía Blanca**: descartar, muerto desde 2019.
7. **Canales provinciales (Catamarca, Neuquén, Chubut, Santa Cruz, Río Negro)**: fuera del alcance de
   `c1`/`c2`/`c3`. Aunque fueran ingeribles, no aportan a los corredores del MVP.

### Punto 4 — partes como imagen: costo/beneficio (NO implementar)

Si en el camino legal (reenvío manual) apareciera contenido útil sólo en foto, pasarlo por
`claude-haiku-4-5` (acepta imágenes) sale **prácticamente gratis**:

- Precio Haiku 4.5: **USD 1,00 / MTok input, USD 5,00 / MTok output**.
- Tokens de imagen ≈ `(ancho × alto) / 750`. Una placa típica 1080×1350 ⇒ **~1.944 tokens**.
- Por parte: ~1.944 (imagen) + ~400 (prompt) input, ~250 output
  ⇒ `2.344/1e6 × 1 + 250/1e6 × 5` = **~USD 0,0036 por imagen**.
- Con **10 partes/día ⇒ 300/mes ⇒ ~USD 1,10/mes**. Con 30/día, ~USD 3,3/mes.

**El costo es despreciable; el bloqueo es legal, no económico.** No tiene sentido construir el
pipeline de visión hasta que exista una vía legítima de ingreso de esas imágenes.

### Punto 5 — "Unidad de Pasos Fronterizos" vs `fuentes_candidatas.md`

**No agrega nada sobre las APIs de pasos que ya tenemos.** `docs/fuentes_candidatas.md` §4 ya
documenta y recomienda para Etapa 1 las dos mejores fuentes:

- **4a** Chile MOP ArcGIS `Pasos_Fronterizos` (31 pasos, calzada, cadenas, clima, habilitación) —
  "la mejor API del lote".
- **4b** AR `argentina.gob.ar/seguridad/pasosinternacionales` (155 pasos + `detalle_consolidado` con
  57 pasos con estado operativo, `demoras` y `ultima_actualizacion`).

Y ya deja constancia (línea 274) de que `pasosfronterizos.gov.cl` / `.gob.cl` es **un WordPress sin
API**, y que "el JSON de la Unidad de Pasos Fronterizos que se menciona informalmente" no existe como
tal. El canal de WhatsApp es la vitrina humana de ese mismo organismo: mismo dato, formato peor,
riesgo ToS alto. **Confirma la conclusión previa; no la cambia.**
