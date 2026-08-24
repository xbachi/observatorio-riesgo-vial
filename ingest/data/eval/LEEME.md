# `cortes_gold.jsonl` — set de evaluación

**Es para EVALUAR, no para entrenar.** Contra este archivo se mide precisión y
recall del extractor de cortes en vivo. Entrenar con él destruye la vara: el
extractor pasaría a acertar por haberlo visto, no por saber leer.

Una vez validado a mano, **se congela y no se toca más**.

## Cómo se armó

1. Filtro por regex sobre el texto libre de `observaciones_historicas`:
   `ruta|RN ?\d|RP ?\d|paso fronter` **y** `cortad|corte|intransit|interrump|
   clausur|bloque|desv[ií?]o|interrupci[oó?]n|circulaci[oó?]n`.
2. Extracción a esquema con el prompt de
   `ingest/prompts/extraer_corte_historico.md`.
3. Las filas donde el LLM dice `menciona_corte: false` **no entran**: el regex
   tiene falsos positivos, y "corte de energía" o "corte de agua" no son cortes
   de ruta. Se cuentan aparte.

`uv run cli.py historicos gold [--limite N] [--dry-run]`

## ⚠ El set tiene DOS extractores, y está declarado por fila

El campo `extractor` dice quién extrajo cada fila. **No es cosmético: un set de
evaluación armado por dos modelos distintos y sin registrarlo no sirve como
vara**, porque cualquier diferencia sistemática entre las dos mitades se lee
después como una diferencia del extractor que se está midiendo.

| `extractor` | filas | cómo |
|---|---|---|
| `claude-sonnet-4-6 via core/llm.py` | 92 | por la API, con Pydantic y 1 reintento |
| `claude-opus-5 en sesión` | 188 | leídas y extraídas a mano en Claude Code |

Por qué hay dos: la corrida por API se cortó en la fila 92 de 280 porque
**se agotó el crédito de la cuenta de Anthropic** (`credit balance is too low`),
no por un error de extracción. Las 188 restantes se completaron dentro de la
sesión, que corre con la suscripción mensual.

### Qué hizo distinto cada uno (medido, 24/08/2026)

Se auditaron las 92 de Sonnet contra el texto fuente. **La regla dura la
respetaron los dos: cero kilómetros inventados en las 280 filas.** Las
diferencias aparecieron en otros dos ejes, y las dos se corrigieron.

**1. Sonnet deduce el prefijo de la ruta; Opus se abstiene.** Cuando el parte
dice "Ruta 34" sin decir si es nacional o provincial, Sonnet escribió `RN 34` o
`RP 34` deduciéndolo de conocimiento externo. Lo hizo en **24 de 64 rutas
(37,5 %)**; en la otra mitad del set eso pasó ~0 veces.

Cuatro de esas 24 deducciones son **errores demostrables**, verificados contra
`red_vial` (los 20.345 tramos con ruta y provincia del propio proyecto):

| fila | Sonnet | provincia | qué dice `red_vial` |
|---|---|---|---|
| 1064 | `RN 22` | Jujuy | RN22 sólo existe en Buenos Aires, La Pampa, Neuquén y Río Negro |
| 2158 | `RP 226` | Buenos Aires | RN226 **es nacional**, 62 tramos, todos en Buenos Aires |
| 2209 | `RP 237` | Neuquén | RN237 **es nacional**, 36 tramos en Neuquén |
| 1160 | `RP 144` | Mendoza | RN144 **es nacional**, 14 tramos en Mendoza; el tramo San Rafael–Malargüe es su traza |

Tres de los cuatro van en la misma dirección: **degradar una ruta nacional a
provincial**. Para un set que después se usa para medir un extractor, eso no es
un detalle: la jurisdicción decide qué organismo publica el estado de esa ruta.

**Corregido así**, y no por convención: el prefijo se resuelve **contra
`red_vial`**. Si la nacional de ese número existe en esa provincia, se pone `RN`
y `ruta_origen: red_vial`; si no se puede confirmar, se abstiene a `Ruta N` con
`jurisdiccion: desconocida` y `ruta_origen: abstencion`. Quedó: 262 filas con el
prefijo dicho por el texto, 4 resueltas contra la red vial, 14 en abstención.

**2. Sonnet "limpia" la cita; tiene que ser textual.** 9 de sus 92 citas no eran
substring del texto fuente: colapsó espacios dobles, sacó los separadores `|`,
borró cláusulas intermedias y hasta corrigió una errata de la fuente
(`Bloqueode` → `Bloqueo de`). Una cita corregida **no se puede grepear contra el
crudo**, que es justamente para lo que existe el campo.

Corregido: las 9 se reemplazaron por el fragmento contiguo real del texto, con
`cita_recortada: true` donde hubo que acortar. **Verificado: las 280 citas son
ahora substring exacto de su fuente.**

(De paso aparecieron 12 citas mías con el mismo defecto por otro motivo —había
pegado tramos no contiguos con `|`— y se arreglaron igual.)

Consecuencias que hay que tener presentes al usarlo:

- Las 92 de Sonnet son mayoritariamente de la fuente A y del tramo moderno; las
  188 de Opus son casi todas de la fuente B y del tramo 1970-1989. **El corte
  entre extractores está correlacionado con el corte entre épocas**, así que no
  se pueden comparar las dos mitades entre sí para medir nada.
- Para volver a extraer todo con un solo extractor:
  `uv run cli.py historicos gold --rehacer`. **Ojo**: eso llama a la API y la
  regla del proyecto es hacer el trabajo de LLM por lotes en sesión, no por API.
- Si se rehace, el prompt tiene que decir explícitamente **que no se deduzca el
  prefijo de la ruta** y **que la cita sea textual con sus erratas**: son las
  dos cosas que Sonnet hizo de más.
- La validación humana pendiente vale igual para las dos mitades. **Hasta que no
  esté hecha, esto es un borrador de gold, no un gold.**

## Una limitación del esquema

El esquema tiene **un solo** campo `ruta`, y muchos partes mencionan varias
("Rutas cortadas: Nº51, Nº63, Nº205 y Nº3"). Se cargó la primera mencionada;
las demás quedan en `cita_literal`, que se conserva textual justamente para
esto. Si el extractor en vivo devuelve varias rutas por parte, esta vara lo va a
penalizar sin que sea su culpa.

## Alcance: sólo fuentes A y B

280 candidatos (B=247, A=33), contra los 255+28 que estimaba el relevamiento
original. B da 247 y no 255 porque antes se colapsaron 1.147 filas duplicadas.

**La fuente C queda afuera a propósito**, aunque aporta otras 284 filas que
pasan el mismo filtro: C y B comparten 10.570 claves de evento
(`docs/dedupe_fuentes.md` §3). Meterlas pondría el **mismo hecho dos veces** en
un set de evaluación, y lo contaría dos veces en precisión y recall.

## Advertencias para usarlo como vara

- **El vocabulario es viejo.** 184 de los ~255 casos de la fuente B son de
  1970-1989. Abreviaturas de época: `aneg.` (anegamiento), `viv.` (viviendas),
  `desb.` (desborde), `Vol. techos` (voladura de techos), `Rta.`, `Nac.`,
  `Prov.`. Un extractor afinado para el castellano de 2026 va a fallar acá por
  motivos que no tienen nada que ver con su calidad.
- **Es un set semilla, no un dataset.** Sobre ~16.500 eventos hay 283 cortes
  explícitos, y están concentrados en 1970-1989 (184 de 255), con apenas 15 en
  toda la década de 2010.
- **La ausencia de un corte en el texto NO significa que no hubo corte.** Mide
  si el redactor escribió la palabra. Estas filas nunca cuentan como negativo
  observado (`docs/ingesta_eventos_historicos.md` §0.2).
- **`referencia_km` y los horarios nunca se infieren.** Si el texto no dice un
  kilómetro explícito, el campo va `null`. Lo mismo con `ruta`: "la ruta" sin
  número es `null`.
- **`cita_literal` es literal**, con sus abreviaturas y sus `?` de acento
  perdido. No está corregida ni parafraseada.

## Mojibake

La fuente C tiene los acentos reemplazados por un `?` literal (32,3 % de
`Efdanos`). El texto **no se repara** —es campo abierto y repararlo agrega
invención— sino que el regex va con comodín.

Medido: el filtro tolerante capta 560 filas y el ingenuo 558. **La ganancia es
de sólo 2 filas**, y el motivo es que las palabras que discriminan (`cortad`,
`corte`, `interrump`, `bloque`) no llevan acento; la única que lo lleva es
`desvío`. Se deja la tolerancia igual porque no cuesta nada, pero no hay que
venderla como si hubiera rescatado un tercio del corpus.
