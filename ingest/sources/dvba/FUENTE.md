# FUENTE: `dvba` — Dirección de Vialidad de la Provincia de Buenos Aires

- **Índice**: `https://www.vialidad.gba.gob.ar/indexprincipal.php?p=masnoticiasdvba` (HTTP 200)
- **Detalle**: `https://www.vialidad.gba.gob.ar/noticiadvba.php?pagina=link_noticia&id_noticia=<N>`
- **Categoría de confianza**: `oficial` (0.70 de base).
- **Frecuencia**: 720 min. Son anuncios que cambian poco.
- **Encoding**: `text/html; charset=iso-8859-1`, declarado y cumplido. Se decodifica
  explícito con el mismo criterio que `provincias/cordoba/fuente.py` (respeta el charset
  declarado y detecta una migración futura a UTF-8).

## Por qué existe si `vialidad_buenos_aires` está desactivada

Son cosas distintas y conviven a propósito:

- `vialidad_buenos_aires` se desactivó (012_fuentes_provinciales.sql) porque la DVBA **no
  publica parte de transitabilidad**: su visor GIS es interno y no hay endpoint público.
- `dvba` no ingiere transitabilidad: ingiere el **listado de noticias**, donde sí aparecen
  las **restricciones a la circulación de cargas por feriado**.

Su valor es doble:
1. Es el **emisor oficial** de las mismas restricciones que republica FADEEAC, y publica con
   fecha propia ⇒ permite medir la anticipación real (`primera_vez_visto < vigencia_desde`).
2. Cuando coincide con FADEEAC el evento queda en **0.70** (la base de la fuente oficial).

   ⚠️ **Esto cambió** (migración 067). Antes decía que el evento subía a "dos fuentes
   independientes": 0.70 + 0.15 de fuente extra, como pasó con el km 692 de la RN3. Era
   falso: FADEEAC no observa la restricción, la **republica** (`sources/fadeeac/FUENTE.md`),
   así que el `+0.15` estaba pagando corroboración donde sólo había un eco. `sources.linaje_raiz`
   de `fadeeac` apunta a `dvba` y `core/dedup.confianza_de_filas` los cuenta como un solo
   testigo. Lo que **no** cambia es el punto 1: el valor de esta fuente es publicar con fecha
   propia y permitir medir anticipación, y eso no dependía de la confianza.

## Qué índice se usa y por qué

| URL | Noticias | Uso |
|---|---|---|
| `noticiadvba.php` (portada) | 5 | descartado, muy corto |
| `indexprincipal.php?p=masnoticiasdvba` | **20** | **el que se usa** |
| `indexprincipal.php?p=noticiasAnterioresdvba` | ~2.200 (3 MB) | descartado, es el historial completo |

Cada item trae `span.date-display-single` (dd/mm/aaaa), `h4 > a` (título con el
`id_noticia`) y un `<div><p>` con la bajada.

**No se recorren ids a lo bruto.** Los ids son secuenciales (2453, 2462, 2496, 2557…) pero
barrer rangos sería descargar cientos de noticias irrelevantes. Sólo se bajan los ids que
salen del índice, ya filtrados, y con tope.

## Filtro por palabras (antes de gastar un token)

Sobre título + bajada normalizados sin tildes: `restriccion`, `restringe`, `restringir`,
`restringira`, `transito pesado`, `trafico pesado`, `circulacion de camiones`,
`circulacion de vehiculos de carga`, `camiones`.

El 2026-08-15 filtró **1 de 20**: id `2557`, *"Restricción de tránsito pesado por el Paso a
la Inmortalidad de San Martín"* (13/08/2026).

Tope configurable `DVBA_MAX_NOTICIAS` (default **8**) sobre las noticias ya filtradas. Si el
filtro devuelve más que el tope, los ids que quedan afuera se loguean con `warning`.

## Cuerpo de la noticia

El detalle repite navegación y pie. El cuerpo es el **`.field-item` más largo** de la página
(en la 2557: 221 / 56 / **3.694** caracteres). Fallback a `.col-md-8` si el sitio dejara de
usar esa clase.

El `DocumentoCrudo` guarda `Fecha de publicación` + `Título` + bajada + cuerpo. La `url`
incluye el `id_noticia`, así que cada noticia es un crudo propio y una edición del texto
genera un crudo nuevo.

## Extracción: reglas + Sonnet

Las reglas sacan la fecha de publicación y el título. El resto (rutas, tramos, fechas,
horarios, sentidos) lo arma **`claude-sonnet-4-6`**.

**Prompt propio: `ingest/prompts/extraer_restriccion.md`.** No se reusa `extraer_evento`
porque ése manda a `conflicto_anunciado` todo lo anunciado a futuro, y acá el tipo correcto
es `restriccion_vehicular` aunque falten días — que es justamente la métrica del proyecto.
El prompt además fija la regla de dominio del sentido: en estas rutas la progresiva crece
alejándose de Buenos Aires, así que *a la Costa Atlántica / salida* ⇒ `ascendente` y
*sentido CABA / regreso* ⇒ `descendente`.

`max_tokens = 8000`: una noticia produce hasta ~18 observaciones (6 rutas × 3 ventanas) y
con los 4000 del default el JSON se truncaba y caía en `extraction_failures`.

### Presupuesto en dólares

`DVBA_PRESUPUESTO_LLM_USD`, default **0.30**. Mismo patrón que `VN_PRESUPUESTO_LLM_USD`
(env → float; vacío o ilegible ⇒ default; negativo ⇒ 0, sin LLM).

Justificación del default: una noticia de restricción son ~1.200 tokens de entrada del
cuerpo + ~1.200 del prompt y hasta ~8.000 de salida ⇒ **≈ US$ 0,13 por noticia** con
`claude-sonnet-4-6` (3 / 15 por millón). 0,30 cubre **dos** noticias grandes por corrida,
que es el máximo realista: la DVBA publica como mucho una o dos restricciones por feriado.

Al agotarse el presupuesto **no se corta la corrida**: la noticia queda sin observaciones,
el crudo se guarda igual (se puede `cli.py reprocess`) y el faltante se reporta en
`ingestion_runs.nota`. Lo mismo si el LLM no está disponible (ver `LLM_MOTOR` en `core/llm.py`) o
si falla. La excepción es el **tope de uso de la suscripción** (`LimiteSuscripcion`): ese sí sube al
runner, la noticia queda en el DLQ y la corrida siguiente la reintenta.

## Post-proceso de lo que devuelve el LLM

Sólo se fuerza lo que ya sabemos por la fuente, nunca se le agrega información:
`ruta` pasa por `normalizar_ruta`, `provincia` → `Buenos Aires` y `jurisdiccion` →
`provincial` si vinieron nulos, `extraido_por = llm`, `modelo_llm`,
`confianza_extraccion = 0.75`, `id_externo = {id_noticia}|{ruta}|{vigencia_desde}`,
`lat`/`lon` a `None` (la geometría la deriva el dedup de `mojones_km`).

## Si el LLM no devuelve JSON válido

Tras el reintento que hace `ClienteLLM`, `llamar_json` lanza `ExtraccionFallida` y la fuente
escribe una fila en **`extraction_failures`** (`paso='extraer'`, el texto crudo que devolvió el
modelo y el id de la noticia dentro del mensaje de error) antes de devolver `[]`. Antes sólo
quedaba un `log.warning`: la llamada a Sonnet se pagaba, el parte se perdía y la corrida
cerraba en `ok` sin dejar rastro (regla explícita de `CLAUDE.md`).

`raw_document_id` va en `NULL` a propósito: el runner inserta el crudo **después** de
`extraer`, así que todavía no tiene id; el crudo igual queda guardado y se puede reprocesar con
`cli.py reprocess --raw-document <id>`. En `--dry-run` no se escribe nada.
