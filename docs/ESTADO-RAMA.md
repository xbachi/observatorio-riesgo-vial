# Estado de la rama `ui-ux` — dashboard del núcleo

Actualizado: 2026-08-19. **Las cuatro pantallas corren contra Postgres.** Los fixtures siguen ahí, detrás de un flag.

## Qué cambió el 2026-08-19

Las cuatro pantallas dejaron los fixtures y leen la base real. Los campos que el mock inventaba —`situacion`, `urgencia`, `certeza`, `categoria`, `estado_salud`, `caja`, los hitos del timeline…— se calculan ahora en SQL (`db/migrations/112_nucleo_vistas.sql`) y se sirven por `/api/nucleo/*`. El detalle de lo que se resolvió, y de las tres reservas con las que se resolvió, está en `docs/REQUERIMIENTOS-BACKEND.md` §0.

**Las rutas se mudaron a la raíz**: `/nucleo` → `/mapa`, y `/nucleo/{eventos,documentos,fuentes,carga}` → `/{eventos,documentos,fuentes,carga}`. Hay redirect permanente-no (`next.config.ts`) para los links viejos. En el camino se retiraron el mapa viejo (`app/mapa/page.tsx` + `components/mapa-cliente.tsx`) y el panel de fuentes viejo (`app/fuentes/page.tsx`), pero **no antes de portar lo que sólo ellos mostraban**: las cuotas de API y el DLQ agrupado por forma de payload.

**El mock se conserva a propósito.** Se activa con `NEXT_PUBLIC_NUCLEO_DATOS=mock` y sigue siendo la única forma de ver estados que la base real no tiene hoy: `tomtom` con la cuota al 91,5 % y el cortacircuito abierto por `AUTH`, los 500 eventos para medir la lista bajo carga, y los escenarios `vacio` y `apagon`. Con datos reales el selector de escenario y su chip desaparecen —su cartel dice "ningún dato de esta pantalla viene de una fuente real" y con la base sería mentira— y `?escenario=` se ignora.

Todo lo que sigue describe la construcción sobre fixtures y **vale igual**: la UI no cambió, cambió de dónde saca los datos. Donde diga `/nucleo…`, leer la ruta nueva.

## Cómo verlo

```bash
cd web && pnpm dev          # copia el worker de MapLibre a public/maplibre y levanta Next
# login con DASHBOARD_PASSWORD (.env), o para probar sin auth:
# DASHBOARD_PASSWORD= OBSERVATORIO_SIN_AUTH=1 pnpm exec next dev -H 127.0.0.1 -p 3001

# contra los fixtures (escenarios, cuota casi agotada, cortacircuito abierto):
# NEXT_PUBLIC_NUCLEO_DATOS=mock pnpm dev
```

Escenarios de datos — **sólo con `NEXT_PUBLIC_NUCLEO_DATOS=mock`**; con datos reales `?escenario=` se ignora y el selector no se muestra:

| Escenario | URL | Qué prueba |
|---|---|---|
| `base` (default) | `/mapa?escenario=base` | los 12 casos obligatorios (ids 1–13 + relleno 14–17), fuente caída (`tomtom`), fuente OK-sin-dato-nuevo (`smn_cap`), polígonos superpuestos en Rosario (ids 8, 9, 10) |
| `quinientos` | `/mapa?escenario=quinientos&dev=1` | 517 eventos, panel de rendimiento (primer render, FPS del pan) |
| `vacio` | `/mapa?escenario=vacio` | cero eventos con fuentes al día → estado "Sin eventos activos" |
| `apagon` | `/mapa?escenario=apagon` | cero eventos con 5 fuentes caídas/atrasadas → "Sin datos suficientes", nunca "sin amenazas" |
| `sano` | `/mapa?escenario=sano` | base con todas las fuentes sanas |

Parámetros extra: `?seleccionado=<id>` (evento seleccionado, sincronizado con la URL), `?tratamiento=a|b|c` (tratamiento de polígonos superpuestos), `?dev=1` (panel de rendimiento), `?vertical=logistica` (ejemplo de re-tematización por CSS). Tema: botón sol/luna del header (persistido en `localStorage['nucleo:tema']`; **claro por defecto**).

Las mutaciones (confirmar / editar / descartar / combinar / carga manual) se persisten en `sessionStorage` por escenario y sobreviven a F5. Cambiar de escenario las mantiene por escenario.

## Pantalla A — Mapa + eventos (`/nucleo`) — **hecha, a la espera de OK**

Qué hay: lista ordenada (severidad → urgencia → certeza → confianza, el orden viene de la capa de datos) sincronizada en ambos sentidos con el mapa (hover imperativo con `setFeatureState`, selección con halo y encuadre, "sólo en vista" con `queryRenderedFeatures`); seis situaciones distinguibles sin leer (forma + patrón + color + tamaño, mismo dibujo en lista y sprite del mapa); un **rail** sobre el mapa con tres paneles a demanda: capas conceptuales (Eventos · Observaciones · Predicciones = amenazas del motor · Datos crudos) con árbol categoría → subcategoría, leyenda, y el selector de tratamiento de superposición; filtros compactos (búsqueda con contador, situación y severidad como chips con tooltip, "En vista" / "Pendientes"); tira de salud (5 métricas, tono sólo cuando hay problema); aviso de cobertura cuando hay fuentes con problema (banner de una línea + franja rayada + insignia sobre el mapa: un mapa sin eventos por falta de datos no se lee como "sin amenazas"); panel lateral por bloques (datos clave, resumen, observaciones con link al crudo, conflicto en dos columnas) y **cola de validación** al pie (confirmar / editar / descartar / combinar con eventos existentes, atajos `c/e/d/m`); estados vacío / sin datos / sin resultados / cargando (skeleton); atajos de teclado (`?` los lista); modo claro (default) y oscuro gris azulado con superficies diferenciadas.

Pasada de diseño (a pedido: "más lindo, no todo negro, no amontonado"): especificación de un agente de UI/UX aplicada casi completa (superficies por nivel, tipografía 13/11 px, filas de 44 px con barra de severidad en vez de pill, rail en lugar de paneles fijos que tapaban el mapa, banner de 32 px, contraste ≥ 5,1:1 verificado con script). Queda para después: unificar micro-etiquetas en `arbol-capas`/`leyenda`.

Verificado con el arnés headless (Chrome + CDP): `base`, `vacio`, `apagon`, `quinientos`, claro y oscuro, tratamientos a/b/c sobre Rosario, `?seleccionado=`, confirmar un pendiente (3 → 2) y F5 con la mutación persistida, navegación por teclado (↓ + Enter selecciona y escribe la URL), popover de tratamiento (escribe `?tratamiento=`); consola sin errores; `tsc` + `eslint` + `next build` en verde.

### Segunda pasada de legibilidad (2026-08-18, a pedido: "que la lista esté separada por tipo con títulos y colores, colapsable, y que se entienda mucho mejor")

La lista dejó de ser un chorro plano de filas. Ahora se agrupa en **bloques por categoría** (Ambiental, Geología, Hidrología, Incendios, Infraestructura, Meteorología, Seguridad, Transporte, y "Sin geolocalizar" siempre al final), cada uno con cabecera de color propio (`--cat-*` + fondo `--cat-*-suave`), ícono, **resumen de severidad** (una forma + conteo por severidad presente), conteo total —`visibles/total` cuando hay filtros activos— y chevron: la cabecera entera es el disparador del acordeón, así que abre y cierra con click, Enter o Espacio. El orden de los bloques es **alfabético fijo** a propósito: si se ordenaran por severidad, el mismo bloque cambiaría de lugar en cada corrida y se perdería la memoria espacial; la severidad ya se lee en el borde, en los puntos de la cabecera y en cada fila.

Lo colapsado persiste en `sessionStorage['nucleo.bloques.colapsados']`, hay "Expandir todo · Colapsar todo", los bloques vacíos no se dibujan, y al seleccionar un evento desde el mapa o desde `?seleccionado=` su bloque se expande solo y la fila hace scroll a la vista. El recorrido con ↑↓ opera sobre las filas visibles aplanadas: salta de un bloque a otro sin pasar por las cabeceras. Cada cabecera tiene además un **filtro rápido** ("Ver sólo {categoría}", visible en hover/foco) que deja un chip removible bajo la búsqueda.

La fila pasó a 56 px con dos líneas de lectura corrida: arriba **qué pasó** (tipo en 13 px semibold) — dónde (ruta y km en monoespaciada) — hace cuánto; abajo situación, severidad con su palabra, cantidad de fuentes y sólo las banderas que apliquen (Conflicto, Pendiente). El `resumen` salió de la fila (era ruido repetido) y vive en el `title` y en el panel lateral. Cuando el tipo es `otro` —que como título no dice nada y en `quinientos` se repetía en las 36 filas del bloque Ambiental— el título pasa a ser la ubicación y la provincia queda como dato secundario.

Alrededor: los chips de filtro ahora llevan texto además del símbolo (el tooltip escondía la mitad de la interfaz), la tira de salud dejó las mayúsculas y habla en frases ("10 de 15 fuentes en línea", "3 pendientes de revisar"), los botones del rail muestran su rótulo (Capas / Leyenda / Estilo), la leyenda recuerda si estaba abierta, y el panel lateral abre con "{tipo} en {ubicación}" y un bloque **"Qué se sabe"** antes de los datos crudos, con los rótulos en castellano llano ("Cuándo ocurre", "Lo vimos por primera vez", "Tipo de ventana"). No se agregó el selector "Agrupar por": con un solo criterio de agrupación (categoría) sería una perilla sin uso.

Verificado igual que la primera pasada: `base`, `quinientos`, `vacio`, `apagon`, claro y oscuro, colapsar/expandir por click y por teclado, persistencia tras F5, `?seleccionado=10` (bloque expandido y fila a la vista), filtro rápido y chip removible; consola limpia; `tsc`, `eslint` y `next build` en verde.

### Tratamiento elegido para polígonos superpuestos: **C**

Se implementaron los tres (`?tratamiento=a|b|c`, y desde el rail del mapa):

- **A** relleno semitransparente por severidad + contorno fino. Barato, pero en la intersección los colores se mezclan (amarillo + rojo = naranja falso) y para daltonismo no dice nada.
- **B** relleno casi nulo + contorno grueso escalonado + trama por **categoría**. Se ve el cruce de tramas, pero a zoom país se ensucia y la severidad sigue viviendo sólo en el color del contorno.
- **C (elegido)** `fill-sort-key` por severidad (la más alta se dibuja arriba y nunca queda tapada), relleno tenue, trama diagonal cuya **densidad** codifica severidad (crítica densa → baja sin trama), contorno con inset escalonado para que dos bordes coincidentes no se pisen, glifo de fenómeno en el centroide. Motivo: la severidad queda legible por color **y** por trama **y** por orden de apilado, y el fenómeno por glifo; funciona en deuteranopía. Costo: una capa `fill-pattern` extra (16 imágenes de 16×16 generadas por canvas).

### Rendimiento con 500 eventos

- Headless (Chrome + SwiftShader, sin GPU, sólo sirve como cota inferior): 517 eventos, 812 rasgos en la source, ~460 renderizados a zoom país; primer render ≈ 11,7 s y pan a ~3 fps — **no representativo** (render por software).
- Chrome real con GPU: **pendiente — es un click tuyo**: abrí `/mapa?escenario=quinientos&dev=1` con la ventana visible y apretá "Medir pan" en el panel de rendimiento (el pan es un `easeTo` lineal de 3 s con contador de `requestAnimationFrame`; el panel también muestra el primer render). No pude medirlo yo porque Chrome estaba en segundo plano durante toda la sesión y con la ventana oculta el navegador congela los frames.
- La lista usa `content-visibility: auto` y filas `React.memo`; el hover no re-renderiza React (atributo `data-hover` + `setFeatureState`).

Decisión de librería: **MapLibre GL 6.3** (ya estaba en el repo). No hubo motivo para cambiar a deck.gl: 500 rasgos en capas nativas `symbol/line/fill` es carga liviana; deck.gl se justifica arriba de decenas de miles.

## Pasada "modo app" (2026-08-18) — cáscara, tarjetas y movimiento

Pedido del cliente, textual: *"que sea más modo APP la página, con más animaciones, y más simple el diseño"*, con referencias visuales de un dashboard agro (rail de navegación vertical, tarjetas blancas grandes muy redondeadas sobre lienzo gris, mucho aire, jerarquía por sombra en vez de línea), y *"el mapa tiene que estar fixed cuando scrolleo"*.

**La navegación pasó a un rail vertical** (`cascara/rail-nucleo.tsx`, 68 px): marca arriba, los tres destinos con ícono y rótulo, la opción activa en pastilla, y abajo tema, escenario y salida al observatorio. Se borró `encabezado-nucleo.tsx`: el título de cada pantalla vive ahora dentro del lienzo, que es el patrón de la referencia. Las superficies se rehicieron como tarjetas (`.card-app`: sin borde, radio 14 px, sombra por elevación) sobre un lienzo gris, con más padding y menos líneas divisorias, en las cuatro pantallas.

**Movimiento**: `nucleo.css` define el contrato (`--curva`, `--curva-entrada`, `--tiempo-rapido/‑/‑lento` = 120/200/320 ms) y las utilidades `.animar-aparecer`, `.animar-panel`, `.animar-desplegar` y `.animar-escalonado`. Se usan para la entrada escalonada de los bloques, el acordeón con altura animada, el panel lateral que entra desde la derecha y los hovers. `prefers-reduced-motion` ya apagaba todo globalmente.

**Simplificación de la pantalla A**: la columna izquierda apilaba búsqueda + 10 chips + 2 conmutadores + "Limpiar" antes de la primera fila. Quedó la búsqueda visible y el resto en un desplegable "Filtros" con contador, con los filtros activos como pastillas removibles. La tira de salud pasó a cinco **tarjetas-métrica** (`eventos/tarjetas-salud.tsx`, reemplaza `encabezado-salud.tsx`) que además **son controles**: limpian filtros, van a `/nucleo/fuentes`, abren `/nucleo/fuentes?estado=problema` (los mismos cuatro estados que la pantalla A cuenta como problema), encienden la capa "Observaciones" o aplican el filtro de pendientes. Una métrica en cero deshabilita su tarjeta en vez de llevar a una pantalla vacía.

**Dos bugs de layout, los dos por la misma causa y los dos medidos, no estimados**:
1. El documento entero scrolleaba: con 500 eventos medía **36.055 px** de alto, así que el mapa se iba hacia arriba al buscar en la lista — exactamente lo que reportó el cliente. La lista había quedado con `flex-1` dentro de un padre que no era contenedor flex, de modo que crecía con su contenido en vez de scrollear. Ahora `[data-nucleo]` es `height:100dvh; overflow:hidden`, cada pantalla ocupa `h-full` y scrollea por dentro (verificado: `scrollHeight === innerHeight`). Ficha, Fuentes, Carga y el visor de documento tenían el mismo problema en espejo: sin scroll propio, lo que excedía el viewport quedaba **recortado**, no sólo sin barra.
2. Los bloques del acordeón no se podían recorrer hasta el final. Además de la animación de altura, que dejaba el panel con altura fija y `overflow:hidden` después de la transición, el envoltorio de cada bloque usa `overflow-hidden` (lo necesita para las esquinas redondeadas) y eso anula su tamaño mínimo automático como ítem flex: en vez de desbordar al contenedor scrolleable, los ocho bloques se comprimían para entrar en el alto visible. Con `shrink-0` y `height:auto` al abrir, la medición final con 517 filas y todo expandido da la última fila alcanzable dentro del viewport del contenedor.

**Encuadre del mapa acotado** a Argentina y limítrofes (`CAJA_LIMITE_REGION` en `mapa/tipos-mapa.ts`, `maxBounds` + `renderWorldCopies:false`): fuera de esa caja no hay red vial cargada ni fuentes que la miren, así que alejarse hasta ver el mundo sólo servía para perder el encuadre. Verificado pidiendo `setZoom(0)` por consola: se frena en z≈3,3 con la vista dentro de la caja.

Además: la columna de la lista pasó a 360 px (340 con el panel fijo) con `min-w-0` en toda la cadena de flex, porque el *min-content blowout* de las filas `nowrap` desbordaba la pista de 320 px y `overflow-hidden` lo cortaba en seco; el umbral del panel lateral fijo subió de 1280 a 1440 px (a 1280 convivían un panel vacío de 360 px y una lista apretada); y se sacó la franja rayada sobre el borde del mapa, que duplicaba al banner de cobertura.

## Pantalla B — Ficha de evento (`/nucleo/eventos/[id]`) + visor de crudo (`/nucleo/documentos/[id]`) — **hecha, a la espera de OK**

Qué hay: encabezado (símbolo, tipo · ruta/km, `#id`, situación/severidad/fenómeno, confianza, linajes independientes, naturaleza, primera vez visto / actualizado; "empieza en …" si es pronóstico); **mapa** con sólo ese evento, sus observaciones y las amenazas que lo usan (aviso explícito si no tiene geometría, ej. `#7`); **vigencia** en dos ejes sobre la misma escala ("el hecho" `ocurrido_*` + `publicado_en` vs "lo que supimos" `primera_vez_visto` → `ultima_actualizacion`, con la línea "ahora"); **evolución** (hitos: primera observación, segunda fuente, creación, confirmación, cambio de severidad/estado, extensión geográfica); **EVIDENCIA**: cada observación con fuente, hora, cómo se extrajo (`regla`/`llm` + modelo + confianza de lectura), restricciones y **link directo al documento crudo**; las **repetidoras van agrupadas bajo su originadora** por `linaje_raiz` ("Repetida por N fuentes — no cuenta como evidencia independiente", ej. `#11`); **conflicto como conflicto**: dos columnas iguales, ningún valor combinado, link al evento hermano (ej. `#4` ↔ `#13`); amenazas del motor que referencian el evento; historial de revisiones bitemporal; validación (confirmar/editar/descartar/combinar) si está pendiente. El visor de crudo muestra el `contenido_texto` tal cual, hash (copiable), URL original, metadatos y las observaciones/eventos que salieron de él. `#99999` → "no existe en el escenario actual".

Verificado (arnés headless): `/nucleo/eventos/1`, `/11`, `/4`, `/2`, `/7`, `/99999`, `/nucleo/documentos/1`, claro y oscuro; consola limpia; `tsc` + `eslint` en verde. Al navegar de la lista a la ficha el escenario se mantiene aunque la URL no lleve `?escenario=` (el proveedor recuerda el último en `sessionStorage`).

Bug encontrado y arreglado en el mapa: un evento `Point` da una `caja` de área cero y `fitBounds` sin `maxZoom` dejaba el mapa en blanco.

## Pantalla C — Fuentes (`/nucleo/fuentes`) + detalle (`/nucleo/fuentes/[id]`) — **hecha, a la espera de OK**

Qué hay: resumen por estado (chips que filtran), búsqueda, orden (estado / latencia / nombre / último dato nuevo) y la tabla: fuente (nombre, clave, "repite a X" si es repetidora, "manual"), categoría, método de ingesta, **última ingesta** (última corrida OK), **último dato nuevo** (última vez que aportó algo que no teníamos), **latencia** contra la frecuencia esperada (barra con marcas 1×/2× + "atraso / frecuencia · ratio"), estado (insignia con forma + ícono + texto + detalle), observaciones de hoy, errores de parser en 24 h. **El caso clave**: `smn_cap` corre OK cada hora (última ingesta hace minutos) pero hace 32 h que no trae nada nuevo → fila ámbar, "hace 32 h" en negrita ámbar, insignia rombo "OK · sin dato nuevo": inconfundible con `sana`. Caída (`tomtom`, AUTH, pausada por el cortacircuito), atrasada, sin cerrar, pausada y apagada tienen cada una su forma. Detalle por fuente: encabezado con licencia/reuso (`desconocido` no es permitido), **las tres fechas separadas y rotuladas** (corrió / corrió OK / dato nuevo), corridas de 24 h como tira de cuadraditos (OK con dato nuevo ≠ OK sin dato nuevo ≠ parcial ≠ error ≠ sin cerrar) + últimas 8, errores de parser (DLQ) y corridas fallidas con `clase_fallo`, observaciones de hoy con salida a evento y crudo, último documento (con salida al visor), precisión histórica (barra apilada correcto / incorrecto / no es vial, sin score único), linaje (a quién repite / quién la repite).

Fixture corregido por coherencia: las tres alertas CAP de `smn_cap` (eventos 2, 8, 14) entraron hace 32–34 h y el SMN viene re-emitiendo lo mismo desde entonces; TomTom está caída desde hace 26 h (9×401), su observación del evento 1 es de justo antes de caerse y el evento 1 se ve por primera vez hace 27 h (actualizado por DNV hace minutos).

Verificado (arnés headless): `/nucleo/fuentes` en `base`, `apagon`, `vacio`, claro y oscuro; detalle de `smn_cap`, `tomtom`, `dnv`; click y Enter navegan a la fila; consola limpia; `tsc` + `eslint` en verde.

## Pantalla D — Carga manual (`/nucleo/carga`) — **hecha, a la espera de OK**

Qué hay: no es "título y descripción": arma un `CargaManual` con la **misma forma que las observaciones automáticas** y lo entrega al repositorio (que crea `raw_document` + `observation` + `event` según la clase, como haría `POST /cargas`). Selector de **clase** (○ Observación · ○ Evento confirmado · ○ Predicción · ○ Reporte sin verificar) con la situación resultante a la vista; **qué** (tipo de amenaza → categoría/subcategoría/fenómeno de sólo lectura desde la taxonomía del sistema, severidad opcional, descripción original, causa); **dónde** (Pin · Coordenadas · Línea · Polígono · Ruta + km · Localidad, dibujando sobre un `MapaNucleo` embebido con contexto de los eventos actuales; click agrega vértice, doble click/Enter cierra, Backspace deshace, Esc limpia; rutas conocidas se geolocalizan, otras quedan sin geometría hasta que el backend las resuelva); **cuándo** (inicio/fin declarados; para predicción el inicio es futuro); **evidencia adjunta** (archivos PDF/imagen/video, URLs, notas de texto — sin subir a ningún lado, fixtures); **fuente/origen** (organismo · medio · operador interno · conductor · sensor + nombre + URL + "cargado por"); **así va a quedar** (resumen previo + qué falta) y tarjeta de resultado con salida al mapa, la ficha y el crudo. Validación nativa con mensajes propios y foco al primer error.

Verificado (arnés headless): flujo completo → "Creado: observación #24 · evento #18 Sin confirmar · documento #24"; en `/nucleo` el contador PENDIENTES pasa de 3 a 4, el evento aparece en la lista como pendiente y sobrevive a F5; claro y oscuro; consola limpia; `tsc` + `eslint` + `next build` en verde.

## Definición de terminado (las cuatro pantallas)

- Funciona con todos los fixtures: 12 casos (`base`), 517 eventos (`quinientos`), cero eventos (`vacio`), fuentes caídas (`apagon`); modo claro y oscuro; datos faltantes (`null`) sin romper; **cero lógica de negocio en el front** (todo lo derivado viene del fixture y está pedido en `docs/REQUERIMIENTOS-BACKEND.md`); ninguna dependencia nueva; componentes re-tematizables por tokens CSS (`[data-vertical]`).
- Pendiente de tu lado: FPS reales con GPU (`/mapa?escenario=quinientos&dev=1` → "Medir pan").

## E (futuro, pedido el 2026-08-18): ingesta desde grupos de WhatsApp (texto, fotos, audios)

No se construye en esta rama; queda anotado para que lo que se hace hoy no lo cierre. Lo que ya lo contempla: `MetodoIngesta` incluye `social` (`web/data/tipos-front.ts`), `EvidenciaAdjunta` admite `imagen`/`video`/`texto`, `TipoOrigenCarga` incluye `conductor` (hoy la carga manual ya permite subir una foto que mandó un chofer). Lo que va a necesitar del backend (para `docs/REQUERIMIENTOS-BACKEND.md` cuando se decida): una `source` por grupo (`tipo_fuente` nuevo `social` — el enum hoy es `api|scraper|rss|pdf`), `raw_documents` con adjuntos (`contenido_binario_path` para fotos/audios, `metadatos` con remitente anonimizado, grupo, reenvío/original), extracción multimodal (foto → tipo/ubicación/hora, con `confianza_extraccion` y `extraido_por='llm'`), `linaje_raiz` para reenvíos de partes oficiales (un grupo que reenvía el parte de Vialidad no es evidencia independiente), y una decisión de licencia/consentimiento por grupo (`reuso_comercial`). En el front, E sería una vista de "bandeja social" (mensajes crudos → observación propuesta → validar/combinar) que reutiliza la cola de validación de la pantalla A y el visor de crudo de la B.

## Decisiones tomadas por el camino

- **Todo el estado derivado de negocio viene del fixture** (`situacion`, `urgencia`/`certeza` CAP, `estado_salud`, categoría/subcategoría/fenómeno, `pendiente_validacion`, hitos): el front no lo calcula. Cada campo está en `docs/REQUERIMIENTOS-BACKEND.md` con propuesta de derivación.
- Polígonos superpuestos = **eventos** con geometría `Polygon` (como persiste `smn_cap`), no un campo inventado en amenazas; las amenazas se dibujan por tramo (línea), fiel a la DB.
- Sin `text-field` en el mapa (el estilo raster no tiene `glyphs`): rótulos en tooltip HTML y en la lista.
- Los tokens de color del núcleo están en **hex** (no oklch) porque MapLibre los lee con `getComputedStyle`; una vertical se re-tematiza con `[data-vertical="…"]` (ejemplo `verticales/logistica.css`).
- El cascarón viejo (header/footer del root layout) se oculta desde `nucleo.css` con `body:has([data-nucleo])`; único toque al root layout: `suppressHydrationWarning` en `<html>` por la clase `.dark` que pone el script anti-destello.
- Fuente de UI del núcleo: `--fuente-ui` en `nucleo.css`, porque `globals.css` declara `--font-sans: var(--font-sans)` (autorreferencia) y el body cae en Times.
- Chrome no pinta MapLibre con la ventana oculta/minimizada (rAF congelado): para verificar sin depender de la ventana hay un arnés headless por CDP (`scratchpad/captura.js`, no forma parte del repo).

## Bugs vistos, no arreglados (fuera de mi alcance)

1. **`/mapa` (mapa viejo) tiene el worker de MapLibre muerto**: MapLibre ≥ 6 bajo webpack resuelve la URL del worker desde `import.meta.url` (no es `http`), crea un *module worker* desde la URL de la página y el servidor responde HTML (`Failed to load module script: MIME "text/html"`). Ninguna fuente GeoJSON llega a dibujarse: el mapa muestra tiles pero ni eventos ni amenazas ni corredores. El núcleo lo resuelve con `components/nucleo/mapa/worker-maplibre.ts` (`setWorkerUrl('/maplibre/maplibre-gl-worker.mjs')`, archivos copiados por `scripts/copiar-worker-maplibre.mjs` en `dev`/`build`). Arreglar el viejo es una línea: llamar `configurarWorkerMapLibre()` antes de `new maplibregl.Map(...)` en `components/mapa-cliente.tsx`.
2. **Tipografía global**: `globals.css` define `--font-sans: var(--font-sans)` (autorreferencia) y nada carga una fuente, así que todo el dashboard viejo se renderiza en Times/serif. Fix de una línea en `:root` de `globals.css` (p. ej. `--font-sans: ui-sans-serif, system-ui, …`); no lo toqué por ser compartido con la otra rama.
3. Enum `tipo_fuente` no tiene `manual|sensor|social` (la carga manual no se puede distinguir en `sources`); ver `docs/REQUERIMIENTOS-BACKEND.md`.

## Cómo conectar la API real

Reemplazar **sólo** `web/data/repositorio-mock.ts` por una implementación de `Repositorio` (`web/data/repositorio.ts`) con `fetch`; los hooks de `web/data/hooks.ts` pueden pasar a `useEffect + fetch` sin tocar componentes. Contrato de campos y endpoints: `docs/REQUERIMIENTOS-BACKEND.md`.
