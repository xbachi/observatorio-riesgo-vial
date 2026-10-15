# Fuente `medios` — notas de medios locales por RSS

Qué es: 51 feeds RSS/Atom de medios de las 24 jurisdicciones. Cada nota entra por
un embudo de lo barato a lo caro y sale como 0..N `observations`.

```
feed -> nota -> filtro de palabras (gratis) -> Haiku (clasifica) -> Sonnet (extrae)
```

- Un `DocumentoCrudo` **por nota**, no por feed: así el `contenido_hash` del
  runner dedupea nota a nota y una corrida repetida no vuelve a pagar LLM.
- Config en `ingest/config/medios.yaml` (feeds + listas del filtro). Código en
  `fuente.py` (descarga y LLM) y `filtro.py` (filtro barato).
- `itera_corredores = False`: el scheduler la corre **una vez por ciclo** con
  `corredor=None`, o sea que baja todos los feeds activos. `--corredor cN`
  existe para pruebas y sólo baja los feeds que declaran ese corredor.

## Cobertura por provincia (verificada el 2026-08-15)

Criterio de verificación, feed por feed: HTTP 200 + parseable por `feedparser` +
item más nuevo dentro de los 7 días + contenido de noticias generales.

| Provincia | Medio | Feed | Items | Último item |
|---|---|---|---|---|
| CABA | Clarín | `clarin.com/rss` | 10 | 2026-08-15 |
| CABA | Página\|12 (Buenos Aires) | `pagina12.com.ar/arc/outboundfeeds/rss/?outputType=xml` | 25 | 2026-08-15 |
| Buenos Aires | La Nueva (Bahía Blanca) | `lanueva.com/news/rss/index` | 20 | 2026-08-15 |
| Buenos Aires | El Día (La Plata) | `eldia.com/feed` | 25 | 2026-08-15 |
| Buenos Aires | El Civismo (Luján) | `elcivismo.com.ar/rss.xml` | 32 | 2026-08-14 |
| Buenos Aires | Infocielo | `infocielo.com/feed` | 10 | 2026-08-15 |
| Buenos Aires | 0223 (Mar del Plata) | `0223.com.ar/rss/portada.xml` | 25 | 2026-08-15 |
| Buenos Aires | El Eco de Tandil | `articapiv3.eleco.com.ar/feed-notes` | 20 | 2026-08-15 |
| Buenos Aires | Frente a Cano (Trenque Lauquen) | `frenteacano.com.ar/feed` | 10 | 2026-08-15 |
| Catamarca | El Ancasti | `elancasti.com.ar/rss/pages/home.xml` | 20 | 2026-08-15 |
| Chaco | Diario Norte | `diarionorte.com/rss` | 30 | 2026-08-15 |
| Chaco | Chaco Día por Día | `chacodiapordia.com/feed` | 20 | 2026-08-15 |
| Chubut | El Chubut (Trelew) | `elchubut.com.ar/rss/portada.xml` | 25 | 2026-08-15 |
| Chubut | ADNSur (Comodoro) | `adnsur.com.ar/rss` | 20 | 2026-08-15 |
| Córdoba | El Doce | `eldoce.tv/arc/outboundfeeds/rss/?outputType=xml` | 100 | 2026-08-15 |
| Córdoba | Puntal (Río Cuarto) | `puntal.com.ar/rss/rio-cuarto.xml` | 90 | 2026-08-15 |
| Córdoba | Villa María Vivo | `villamariavivo.com/feed` | 12 | 2026-08-15 |
| Corrientes | Diario Época | `diarioepoca.com/rss` | 20 | 2026-08-15 |
| Corrientes | Norte Corrientes | `nortecorrientes.com/rss` | 20 | 2026-08-15 |
| Entre Ríos | UNO Entre Ríos | `unoentrerios.com.ar/rss/pages/home.xml` | 20 | 2026-08-15 |
| Entre Ríos | Diario Junio (Paraná) | `diariojunio.com.ar/feed` | 30 | 2026-08-15 |
| Formosa | El Comercial | `elcomercial.com.ar/rss` | 20 | 2026-08-15 |
| Jujuy | Todo Jujuy | `todojujuy.com/rss/pages/home.xml` | 20 | 2026-08-15 |
| Jujuy | El Tribuno Jujuy | `eltribuno.com/jujuy/rss/portada.xml` | 25 | 2026-08-15 |
| La Pampa | La Arena (Santa Rosa) | `laarena.com.ar/rss/portada.xml` | 25 | 2026-08-15 |
| La Pampa | InfoPico (General Pico) | `infopico.com/feed` | 10 | 2026-08-15 |
| La Rioja | Rioja Virtual | `riojavirtual.com.ar/feed/` | 10 | 2026-08-14 |
| Mendoza | Los Andes | `losandes.com.ar/rss/pages/home.xml` | 20 | 2026-08-15 |
| Mendoza | MDZ Online | `mdzol.com/rss/pages/home.xml` | 20 | 2026-08-15 |
| Misiones | Misiones Online | `misionesonline.net/feed` | 10 | 2026-08-15 |
| Misiones | Primera Edición | `primeraedicion.com.ar/feed` | 20 | 2026-08-15 |
| Neuquén | LM Neuquén | `lmneuquen.com/rss/pages/home.xml` | 20 | 2026-08-15 |
| Neuquén | Mejor Informado | `mejorinformado.com/rss/portada.xml` | 25 | 2026-08-15 |
| Río Negro | Diario Río Negro | `rionegro.com.ar/feed` | 20 | 2026-08-15 |
| Río Negro | ADN Río Negro (Viedma) | `adnrionegro.com.ar/feed` | 15 | 2026-08-15 |
| Salta | El Tribuno Salta | `eltribuno.com/salta/rss/portada.xml` | 25 | 2026-08-15 |
| Salta | InformateSalta | `informatesalta.com.ar/rss` | 20 | 2026-08-15 |
| San Juan | Diario de Cuyo | `diariodecuyo.com.ar/rss/pages/home.xml` | 20 | 2026-08-15 |
| San Juan | Tiempo de San Juan | `tiempodesanjuan.com/feed` | 25 | 2026-08-15 |
| San Luis | El Diario de la República | `eldiariodelarepublica.com/rss/portada.xml` | 25 | 2026-08-15 |
| San Luis | Agencia de Noticias San Luis | `agenciasanluis.com/feed` | 50 | 2026-08-15 |
| Santa Cruz | TiempoSur (Río Gallegos) | `tiemposur.com.ar/feed` | 100 | 2026-08-15 |
| Santa Cruz | Voces y Apuntes (Caleta Olivia) | `vocesyapuntes.com/feed` | 10 | 2026-08-15 |
| Santa Fe | La Capital (Rosario) | `lacapital.com.ar/rss/ultimas-noticias.xml` | 100 | 2026-08-15 |
| Santa Fe | Aire de Santa Fe | `airedesantafe.com.ar/rss/ultimas-noticias.xml` | 60 | 2026-08-15 |
| Santa Fe | El Ciudadano (Rosario) | `elciudadanoweb.com/feed` | 10 | 2026-08-15 |
| Santa Fe | Sur24 (Venado Tuerto) | `sur24apiv3.eleco.com.ar/feed-notes` | 20 | 2026-08-15 |
| Santiago del Estero | Diario Panorama | `diariopanorama.com/rss` | 88 | canal 2026-08-15, **items sin fecha** |
| Tierra del Fuego | Actualidad TDF (Ushuaia) | `actualidadtdf.com.ar/feed` | 10 | 2026-08-15 |
| Tierra del Fuego | El Sureño (Río Grande) | `surenio.com.ar/feed/` | 9 | 2026-08-15 |
| Tucumán | La Gaceta | `lagaceta.com.ar/rss` | 62 | 2026-08-15 |

**24/24 jurisdicciones con al menos un feed activo.** Para recontarlo:

```bash
uv run python -c "from sources.medios.fuente import cobertura_por_provincia as c; \
    print(len(c()), 'provincias'); print(c())"
```

### Provincias frágiles (un solo feed)

Catamarca, Formosa, La Rioja, Santiago del Estero y Tucumán quedan con un único
medio. Si ese feed se cae, la provincia queda sin cobertura. Lo probado y
descartado está en las `notas` de cada entrada del YAML.

### Huecos y limitaciones conocidas

- **Santiago del Estero**: `diariopanorama.com/rss` es la única opción viva y sus
  `<item>` no traen `<pubDate>` (sólo el canal tiene `lastBuildDate`). Las notas
  entran con «Fecha de publicación: desconocida», lo que le saca al extractor la
  referencia para resolver «mañana» o «el lunes», y quedan últimas en el recorte
  de `MEDIOS_MAX_NOTAS`. Descartados: `elliberal.com.ar` (403 en todas las rutas
  RSS), `nuevodiarioweb.com.ar` (404), `radiopanorama.com.ar` (congelado en
  2025-04). `eltucumano.com` tiene el mismo defecto y quedó `activo: false`
  porque La Gaceta ya cubre Tucumán con fechas.
- **La Rioja**: sólo `riojavirtual.com.ar`. `elindependiente.com.ar` y
  `nuevarioja.com.ar` dan 404 en toda ruta RSS, `datarioja.com.ar` devuelve 522 y
  `fenixmultiplataforma.com.ar` tiene el certificado TLS vencido.
- **Formosa**: sólo `elcomercial.com.ar`. `formosahoy.com.ar` está congelado
  desde 2026-05-05 y `opinionciudadana.com.ar` / `formosaenlanoticia.com` no
  resuelven DNS.
- **Catamarca**: sólo El Ancasti. `elesquiu.com` responde 403 y
  `catamarcactual.com.ar` 404 en todas las rutas RSS probadas.
- **Sin feed encontrado** (documentados en el YAML con `activo: false`):
  La Voz del Interior (Cloudflare), Diario Democracia de Junín (no publica RSS),
  Diario El Norte de San Nicolás (feed de 1 item, el resto tras Cloudflare).
  También sin RSS utilizable: `elonce.com`, `analisisdigital.com.ar`,
  `elterritorio.com.ar`, `lacapitalmdp.com`, `diariojornada.com.ar`,
  `laopinionaustral.com.ar`, `infofueguina.com`, `eldiariodelfindelmundo.com`,
  `cadena3.com`.
- **Nacionales apagados a propósito**: Infobae y La Nación tienen feeds válidos y
  frescos de ~100 items, pero repiten lo que ya cubre el medio provincial y
  duplicarían el gasto de LLM. Quedan `activo: false` para prenderlos si hace
  falta cobertura de una ruta sin medio local.

## Filtro barato y costo

La regla está en `filtro.py`: **pasa si hay ≥1 palabra clave Y (≥1 término de
ruta O ≥2 palabras clave)**. Los términos de ruta salen de `alias_rutas` del YAML
más los derivados de `corredores.yaml` (`RN9 -> rn9 / rn 9 / ruta 9 / ...`), o
sea que **sólo conocen las rutas del MVP**. Fuera de los corredores lo que hace
pasar las notas es la rama de las 2 palabras clave: una nota salteña sobre la
RN34 pasa por «corte» + «ruta» (`ruta` es palabra clave).

Medición sobre el set completo el 2026-08-15 (1.448 items bajados en una sola
pasada, sin llamar a ningún LLM):

| | 13 feeds (antes) | 51 feeds (ahora) |
|---|---|---|
| items por pasada | 484 | 1.448 |
| pasan el filtro | 19 (3,9 %) | 33 (2,3 %) |
| notas nuevas/día estimadas | ~1.300 | ~3.055 |
| notas/día que pasan el filtro | ~21 | ~43 |

El costo no se multiplica por 4 como los feeds: los medios nuevos son menos
densos en rutas y el filtro los recorta más. Con los precios de
`config/precios_llm.yaml` y una clasificación medida en **US$0,00188** (Haiku,
prompt + nota) y una extracción estimada en **US$0,0095** (Sonnet, asumiendo que
la mitad de las clasificaciones dan positivo):

| | antes | ahora |
|---|---|---|
| USD/día | ~0,14 | ~0,29 |
| USD/mes | ~4,2 | ~8,6 |

Palancas si hiciera falta bajarlo:

1. `MEDIOS_MAX_NOTAS` recorta por corrida quedándose con lo más fresco.
2. Apagar los feeds largos (`tiemposur` 100, `eldoce` 100, `la_capital` 100,
   `puntal` 90, `diario_panorama` 88, `la_gaceta` 62).
3. **Endurecer el filtro**: hoy la rama de «2 palabras clave» deja pasar ruido de
   sucesos urbanos («choque» + «accidente» en una esquina de Mar del Plata: no es
   un evento de ruta y se paga Haiku igual). Fue ~1 de cada 3 de las que pasaron
   en la medición. La forma limpia de arreglarlo no es sacar palabras sino
   ampliar `alias_rutas` con las rutas nacionales de todo el país (RN12, RN14,
   RN22, RN34, RN38, RN40, RN226, RN237...) y exigir siempre un término de ruta.
   **No se hizo acá** porque toca el criterio de cobertura del MVP (hoy los
   corredores son 3) y conviene decidirlo junto con `corredores.yaml`.

## `--dry-run`

`--dry-run` **no** llama a Sonnet (`ClienteLLM._es_modelo_caro`) pero **sí** llama
a Haiku, y no escribe fila en `ingestion_runs`, así que ese gasto no queda
registrado en ningún lado. Con 51 feeds una corrida «gratuita» puede pasar de las
30 clasificaciones (~US$0,06). Por eso la fuente tiene un tope propio:
`MEDIOS_TOPE_CLASIFICACION_DRY_RUN` (default 20; `0` = sin tope), que sólo aplica
en dry-run y se reporta en el log de `finalizar()`.

Para una corrida realmente gratis (sólo descarga + filtro):

```bash
DRY_RUN_TOPE_LLM_USD=0 uv run cli.py run --source medios --dry-run
```

(`DRY_RUN_TOPE_LLM_USD=0` apaga el LLM en dry-run con cualquier motor; vaciar `ANTHROPIC_API_KEY` ya no
alcanza, porque el motor por defecto es la suscripción por la CLI `claude`.)

## Decisiones del contrato

- **`id_externo` identifica el hecho, no el documento.**
  `core.dedup._evento_por_id_externo` fusiona toda observación de la misma fuente
  que comparta `id_externo` y `tipo`, **antes** de mirar ruta y km. Con la URL de
  la nota como `id_externo`, una nota que cuenta un corte en la RN9 y otro en la
  RN33 terminaba en un único evento «RN9 del km 20 al 380» (reproducido). Ahora
  la llave es `URL#ruta:km_desde:km_hasta:sentido:localidad`, con la ruta
  normalizada para que «Ruta 9» y «RN9» den la misma llave y una nota corregida
  siga fusionando con su versión anterior. Si el hecho no trae ninguno de esos
  campos, la llave queda en la URL sola.
- **Ejes temporales (migración 022).** El prompt de extracción todavía puede
  devolver sólo los `vigencia_*` deprecados. La fuente completa lo que falta con
  el mismo criterio que fijó la migración para `medios`: `vigencia_* ->
  ocurrido_*` con `naturaleza_ventana` `desconocida`, más `publicado_en` tomado
  del `pubDate` del RSS —dato que la fuente conoce y el modelo no tiene por qué
  adivinar—. Nunca pisa lo que el modelo sí informó. Sin esto `medios` aportaba
  cero a la métrica de anticipación.
- **Provincia.** Cada entrada del YAML declara `provincia`; es el fallback de
  `observations.provincia` cuando el modelo no la infiere, y lo que mide la
  cobertura jurisdiccional (`cobertura_por_provincia()`).
- **`corredores: []`** significa medio fuera de c1/c2/c3: lo baja la corrida sin
  `--corredor` (la del scheduler) y lo saltea `--corredor cN`.
- **Feeds caídos.** Un feed que falla o vuelve vacío no tira la corrida: se
  loguea y se lista en `finalizar()`. Revisar ese listado es la forma de detectar
  que una provincia se quedó sin cobertura.
- **Sin LLM disponible** (`core/llm.py::llm_disponible`: sin la CLI `claude` con
  `LLM_MOTOR=suscripcion`, o sin `ANTHROPIC_API_KEY` con `LLM_MOTOR=api`) la
  corrida termina `ok` sin observaciones: los
  crudos se guardan igual y se pueden reprocesar con
  `cli.py reprocess --raw-document <id>`.
