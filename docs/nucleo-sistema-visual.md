# Sistema visual del Núcleo

Tokens de color, tipografía de datos y densidad para las pantallas
`/nucleo/**`. Única fuente de verdad: `web/app/(nucleo)/nucleo.css`
(overrides por vertical en `web/app/(nucleo)/verticales/logistica.css`).
No confundir con `web/app/globals.css`, que define los tokens shadcn
(`--background`, `--foreground`, `--card`, `--border`, `--ring`…) en OKLCH
para toda la app, incluidas las pantallas viejas.

## Por qué HEX y no OKLCH

`app/globals.css` define los tokens shadcn en `oklch(...)` porque eso es lo
que trae el tema base. Acá no: `web/components/nucleo/mapa/**` (otro
agente) lee estos tokens en runtime con
`getComputedStyle(elemento).getPropertyValue('--sev-critica')` para pintar
capas de MapLibre GL, y el parser de color de MapLibre (`csscolorparser`)
no entiende la sintaxis `oklch()`. Con HEX el mismo string sirve para CSS y
para MapLibre sin conversión. Es la única razón — si no fuera por el mapa,
OKLCH sería preferible por percepción uniforme.

## Cómo el mapa lee los tokens

El componente de mapa no importa estos valores desde JS/TS: los lee del
DOM ya resuelto (`getComputedStyle`), así que heredan automáticamente el
tema activo (`.dark` en `<html>`) y cualquier override de vertical
(`[data-vertical]`) sin que el código del mapa sepa que existen — sólo le
importa el nombre del token, no de dónde sale el valor.

## Regla: el color nunca va solo

Todo estado que se comunica con un token de color tiene que repetirse en
al menos otro canal:

- **Forma**: badge cuadrado vs. redondeado (evento vs. amenaza), ícono
  distinto por categoría (`--cat-*` es tinte de ícono, nunca reemplaza al
  ícono).
- **Texto**: la etiqueta ("Crítica", "Vencido", "En conflicto") siempre
  está escrita, no sólo coloreada.
- **Patrón**: `.patron-conflicto` (rayado violeta) y `.patron-rayado-error`
  para diferenciar "contradicho" de "crítico" incluso en escala de grises.

Esto es además la respuesta al daltonismo rojo/verde: `--sev-baja` (verde)
y `--sev-critica`/`--sev-alta` (rojo/naranja) se distinguen por posición en
una escala ordinal con ícono y texto propios, nunca sólo por el matiz — a
alguien con deuteranopía/protanopía el verde y el rojo de esta paleta le
pueden resultar parecidos, pero la forma y la etiqueta no dependen de
percibir el hue.

## Cómo se re-tematiza una vertical

`web/app/(nucleo)/verticales/logistica.css` redefine 2 tokens dentro de
`[data-vertical="logistica"]` (y su contraparte `.dark`). `CascaraNucleo`
pone ese atributo en el div raíz leyendo `?vertical=` de la URL
(`useParametroUrl('vertical', null)`). Ningún componente cambia: siguen
leyendo `var(--sev-critica)` / `var(--cat-transporte)` sin saber que existe
una vertical. Agregar una vertical nueva = un archivo CSS nuevo + un
`@import` en el layout, cero cambios de código.

## Tabla de tokens

Fondo de referencia para "ratio token/fondo": `--background` claro
`#FFFFFF` (oklch(1 0 0) exacto) y oscuro `#0A0A0A` (oklch(0.145 0 0)
convertido). Todos los ratios son WCAG 2.1 (fórmula de luminancia relativa
estándar), calculados con un script Node de un solo uso (no queda en el
repo).

### Severidad y estados con badge (token = fondo, con texto propio)

| Token | Claro | Oscuro | Texto claro | Texto oscuro | Ratio texto/token claro | Ratio texto/token oscuro | Uso |
|---|---|---|---|---|---|---|---|
| `--sev-baja` | `#2E7D32` | `#4CAF50` | `#FFFFFF` | `#0B0B0B` | 5.13:1 | 7.08:1 | Severidad baja / `--amenaza-info` / `--salud-sana` |
| `--sev-media` | `#E6B800` | `#F2C230` | `#1A1A1A` | `#0B0B0B` | 9.30:1 | 11.75:1 | Severidad media / `--amenaza-watch` / `--salud-atencion`. **Nunca texto blanco** (blanco sobre este amarillo da 2.05:1 en claro) |
| `--sev-alta` | `#C43E00` | `#FF8A3D` | `#FFFFFF` | `#0B0B0B` | 5.20:1 | 8.39:1 | Severidad alta / `--amenaza-warning` |
| `--sev-critica` | `#B71C1C` | `#EF5350` | `#FFFFFF` | `#0B0B0B` | 6.57:1 | 5.65:1 | Severidad crítica / `--amenaza-critical` / `--salud-error` |
| `--sev-desconocida` | `#6B7280` | `#9CA3AF` | `#FFFFFF` | `#0B0B0B` | 4.83:1 | 7.75:1 | Severidad `null` / `--salud-neutra` |
| `--conflicto` | `#7C3AED` | `#A78BFA` | `#FFFFFF` | `#0B0B0B` | 5.70:1 | 7.23:1 | Evento con `contradicciones` no vacío. A propósito fuera de la escala rojo/ámbar/verde |

Los `--sev-*-suave` (`color-mix(in srgb, var(--sev-x) 14%, transparent)`
claro / `22%` oscuro) son fondos tenues para filas de lista; no llevan
texto propio encima (van con `--foreground`), así que no se les exige
4.5:1 — son una mancha de color detrás de texto normal, el 14/22 % se
eligió a ojo para que se note sin competir con el texto.

Todos los pares de severidad ya cumplían AA con los valores pedidos: no
hizo falta ajustar ningún HEX.

### Alias (sin HEX propio, resuelven a los de arriba)

`--amenaza-info/watch/warning/critical` → `--sev-baja/media/alta/critica`.
`--salud-sana/atencion/error/neutra` → `--sev-baja/media/critica/desconocida`.
Están para que el código lea `var(--amenaza-warning)` sin acoplarse a que
"amenaza" y "severidad" comparten escala — si el día de mañana dejan de
compartirla, sólo cambian los alias.

### Situación de presentación (sin texto propio: icono/borde, no fondo de badge)

| Token | Claro | Oscuro | Ratio vs. `--background` claro | Ratio vs. `--background` oscuro | Nota |
|---|---|---|---|---|---|
| `--situacion-vencido` | `#9CA3AF` | `#6B7280` | 2.54:1 | 4.10:1 | Deliberadamente bajo: un evento vencido se desvanece, no compite con la escala de severidad activa. Nunca lleva texto encima — va con ícono + la palabra "Vencido" en `--foreground` |
| `--situacion-revocado` | `#6B7280` | `#9CA3AF` | 4.83:1 | 7.80:1 | Mismo criterio; casualmente sí llega a AA como texto plano, pero no se depende de eso |

### Capas conceptuales (mapa/timeline; icono/trazo, no fondo de texto)

| Token | Claro | Oscuro | Ratio vs. fondo claro | Ratio vs. fondo oscuro | Uso |
|---|---|---|---|---|---|
| `--capa-evento` | `#111827` | `#E5E7EB` | 17.74:1 | 15.99:1 | Hecho consolidado (`events`) |
| `--capa-observacion` | `#0E7490` | `#67E8F9` | 5.36:1 | 13.66:1 | Lo que dijo una fuente (`observations`) |
| `--capa-prediccion` | `#5B21B6` | `#C4B5FD` | 8.98:1 | 10.72:1 | Inferencia propia (`amenazas`) |
| `--capa-crudo` | `#525252` | `#A3A3A3` | 7.81:1 | 7.85:1 | Documento sin procesar (`raw_documents`) |

### Categoría de amenaza (tinte de ícono, 8 tonos de baja saturación — nunca portan severidad)

| Token | Claro | Oscuro | Ratio vs. fondo claro | Ratio vs. fondo oscuro |
|---|---|---|---|---|
| `--cat-meteorologia` | `#4376A3` | `#84A8C8` | 4.82:1 | 7.93:1 |
| `--cat-hidrologia` | `#358280` | `#84C8C5` | 4.51:1 | 10.42:1 |
| `--cat-incendios` | `#A35F43` | `#C89884` | 4.91:1 | 7.81:1 |
| `--cat-transporte` | `#4346A3` | `#8486C8` | 7.94:1 | 5.87:1 |
| `--cat-infraestructura` | `#8A7138` | `#C8B384` | 4.67:1 | 9.65:1 |
| `--cat-seguridad` | `#A3438B` | `#C884B7` | 5.63:1 | 7.01:1 |
| `--cat-geologia` | `#9C6B40` | `#C8A384` | 4.57:1 | 8.51:1 |
| `--cat-ambiental` | `#35824C` | `#84C898` | 4.72:1 | 10.08:1 |

Elegidas con 8 matices espaciados ~30-45° en HSL evitando las franjas que
ya ocupa la escala de severidad (rojo/naranja/amarillo/verde puros), y con
`L` ajustada por script hasta que cada una llegara a ≥4.5:1 contra
`--background` en ambos temas — así funcionan también como color de texto
de un chip de filtro, no sólo como fill de ícono.

### Mapa

| Token | Claro | Oscuro | Ratio vs. `--mapa-fondo` propio |
|---|---|---|---|
| `--mapa-halo` | `#FFFFFF` | `#0B0B0B` | — (halo detrás de un ícono, no texto) |
| `--mapa-seleccion` | `#2563EB` | `#60A5FA` | 4.17:1 claro / 7.31:1 oscuro |
| `--mapa-hover` | `#1D4ED8` | `#93C5FD` | 5.41:1 claro / 10.30:1 oscuro |
| `--mapa-fondo` | `#E5E7EB` | `#111318` | — |

`--mapa-seleccion`/`--mapa-hover` son trazos/marcadores, no texto: el
umbral relevante de WCAG 1.4.11 (contraste no textual) es 3:1, y los
cuatro casos lo superan cómodo.

### Densidad y tipografía de datos

- `--densidad-fila: 32px` — alto de fila en tablas/listas densas.
- `--fuente-datos: ui-monospace, "SF Mono", Menlo, Consolas, monospace` —
  usada por la clase `.dato-mono` (`font-variant-numeric: tabular-nums`
  incluido) para que las columnas numéricas alineen.

## Ratios que no llegaban a 4.5:1 y qué se hizo

Ninguno de los valores de severidad pedidos en el encargo necesitó ajuste:
los cinco pares (`--sev-*`/`--sev-*-texto`) ya llegaban a AA tal como
estaban especificados, en los dos temas.

Dos tokens quedan deliberadamente por debajo de 4.5:1 y no se tocaron
porque el diseño depende de que sea así:

- `--situacion-vencido` claro vs. `--background` (2.54:1): un evento
  vencido tiene que leerse como "apagado", no como una alerta más. Forzarlo
  a AA le daría el mismo peso visual que una severidad activa. Nunca lleva
  texto encima, así que no aplica el umbral de "texto normal".
- `--sev-media` (amarillo) como texto/icono plano sobre `--background`
  claro (1.87:1): por eso `--sev-media` sólo se usa como **fondo** de un
  badge con `--sev-media-texto` (`#1A1A1A`) encima, nunca como color de
  texto o de ícono suelto sobre la página.

## Modo oscuro y aislamiento de las páginas viejas

`.dark` se define en `:root`/`.dark` (no dentro de `[data-nucleo]`) porque
los portales de `Dialog`/`Tooltip`/`Select` de `@base-ui/react` cuelgan de
`document.body`, fuera del wrapper — si los tokens vivieran sólo dentro de
`[data-nucleo]`, esos portales se quedarían sin ellos. La contrapartida
(que `.dark` en `<html>` filtre a las páginas viejas) se resuelve en
`CascaraNucleo`: aplica el tema guardado al montar y **saca `.dark` del
documento al desmontarse**, así que salir de `/nucleo` nunca deja el resto
del sitio en oscuro. `web/components/nucleo/cascara/script-tema.tsx`
resuelve el flash inicial (aplica `.dark` antes del primer paint) y sólo
lo hace si `location.pathname` empieza con `/nucleo`, por la misma razón.
