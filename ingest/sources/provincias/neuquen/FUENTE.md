# Neuquén — Dirección Provincial de Vialidad (parte diario)

## Qué publica
`https://w2.dpvneuquen.gov.ar/ParteDiario.pdf` — PDF en **URL fija** que se sobreescribe. Trae el estado
de **toda la red provincial, las rutas nacionales de la provincia (provistas por la DNV) y los 5 pasos
internacionales** en una sola tabla por página, con esta forma:

```
Ruta | Tramo | Long.(Km) | Calzada | Transitabilidad | Sección Afectada | Observaciones
P013 | Primeros Pinos - Litrán | 55 | No Pav | I | No transitar | Acumulacion de nieve y hielo.
N242 | Paso Pino Hachado | | Pavim | TCP | | Sectores con hielo. Portacion obligatoria de cadenas.
```

El encabezado de cada página dice el timestamp explícito: `Información Actualizada a las 09:30hs. del 21/08/2026`.

## Por qué esta fuente
Es la **única fuente vial provincial del país con URL fija, timestamp explícito y vocabulario de estados
cerrado** que encontramos (relevamiento en `docs/fuentes_estado_rutas.md`). Cubre la Patagonia norte, donde
nieve e hielo producen los cortes largos que hoy sólo vemos por los pasos fronterizos.

## Vocabulario de transitabilidad (leyenda del propio PDF, última página)
`T` transitable · `TCP` transitable con precaución · `TP` transitable pesado · `I` **intransitable** ·
`S/I` sin información.

**`S/I` no es un estado del camino, es una abstención**: no produce observación. Confundirla con
"transitable" o con "cortado" inventa un hecho que la fuente no afirmó.

## Prefijos de ruta
`P###` = ruta **provincial** de Neuquén ⇒ `RP###`. `N###` = ruta **nacional** ⇒ `RN###`. El código con
ceros a la izquierda (`P002`) se normaliza a `RP2`, que es como `red_vial` nombra las rutas.

⚠️ Ojo con la trampa documentada en CLAUDE.md: `red_vial.ruta` **no incluye la provincia**, así que
`RP2` de Neuquén comparte clave con la RP2 de otras provincias. Por eso toda observación de esta fuente
sale con `provincia='Neuquén'` y `jurisdiccion`, y el match geográfico serio depende de la traza, no del
nombre. Mientras esta fuente no publique coordenadas, `km_desde/km_hasta` quedan en `NULL`: el PDF trae
la **longitud del tramo**, no su progresiva, y deducir un km del largo sería inventarlo.

## Pasos internacionales
La última página lista los 5 pasos (Pino Hachado, Icalma, Hua Hum, Mamuil Malal, Cardenal Samoré). Son
los mismos que ya cubren `pasos_gna` y `pasos_ar`, así que **la dedup los va a unificar por ruta+solape**,
que es exactamente lo que queremos: una fuente independiente más sobre el mismo hecho sube la confianza
(+0,15 por fuente independiente) y habilita detectar contradicciones entre Vialidad provincial y GNA.

## Es snapshot
El parte publica el **estado completo** de la red que cubre: un tramo que estaba `I` y ya no figura con
novedad, se normalizó. Por eso `es_snapshot = True` y el runner cierra los ausentes en la misma corrida,
con las tres guardas de siempre (sólo con la corrida en `ok`, nunca con snapshot vacío, nunca cerrando lo
que otra fuente sostiene).

## Cadencia
Diaria, a veces dos veces por día (se vieron partes de 09:00 y 09:30). Se consulta cada **60 min**: el PDF
se sobreescribe sin aviso y el `contenido_hash` descarta los repetidos sin costo. Un documento idéntico
**reafirma** los eventos que sostiene (`repetido_reafirma` por defecto), que es lo correcto acá: que el
parte vuelva a decir "P013 Primeros Pinos - Litrán: I" no es silencio, es la fuente sosteniendo el corte.

## Sin LLM
La tabla es estructurada y el vocabulario cerrado. Las observaciones son texto libre pero sólo alimentan
`descripcion_original` y `causa`; el tipo sale del código de transitabilidad. Cero tokens.

## Legal
Sitio oficial de la DPV de Neuquén, sin robots.txt que lo prohíba. `reuso_comercial` y `redistribucion`
quedan en `desconocido` hasta relevarlos (y **`desconocido` no es `permitido`**).

## Limitación conocida y medida: sin km ni geometría, la dedup fusiona la ruta entera

El parte **no publica progresivas ni coordenadas**, así que sus observaciones salen con `km_desde`,
`km_hasta`, `lat`, `lon` y `geom_wkt` todos en `NULL`. En la dedup eso cae al fallback de
`core/dedup.py` — el que la propia función documenta para el caso `ruta0`/evento 63949 —, donde sin km
y sin geometría alcanza `misma_prov OR misma_loc`, y como toda observación de esta fuente lleva
`provincia='Neuquén'`, **todos los tramos de una misma ruta se consolidan en un solo evento**.

Medido en la primera corrida real (2026-08-21, 74 observaciones → 44 eventos):

| Ruta | Tramos | Severidades de las observaciones | Severidad del evento |
|---|---|---|---|
| RP13 | 4 | 3× media + **1 alta** (`Primeros Pinos - Litrán`, `I / No transitar`) | **media** |
| RP23 | 6 | 5× media + **1 alta** (`Emp. RP 13 - Pino Hachado`, `I`) | **media** |
| RP26 | 3 | 2× media + **1 alta** (`Caviahue - Copahue`, `I`) | **media** |

O sea: **las tres rutas intransitables de Neuquén figuran hoy como `media` en `events`.** No es un error
de este parser —las observaciones sí salen con `alta`, se puede comprobar en `observations`— sino de
cómo se consolidan: `dedup` toma `_primero_no_nulo(filas, "severidad")`, y el orden es
`(categoria_confianza='oficial') DESC, creado_en DESC`. Entre dos observaciones simultáneas de la MISMA
fuente oficial sobre segmentos DISTINTOS de la misma ruta, "la más reciente" es una moneda al aire, y
salió la más baja.

**Comparar con `vialidad_santa_cruz_agvp`, que sí publica geometría**: ahí la distancia decide, no se
fusiona lo que está lejos, y las severidades se conservan (6 eventos `alta` sobre 141 observaciones).
Es la confirmación práctica de por qué el comentario de `dedup` puso la geometría por delante de la
provincia.

**Qué NO se hizo y por qué**: no se inventan km a partir de la columna `Long.(Km)` (es el largo del
tramo, no la progresiva) ni se geocodifican los nombres de paraje; y no se tocó `dedup`, porque cambiar
la consolidación de severidad afecta a **30 eventos activos** de todas las fuentes (medido: 13
`media <- alta`, 5 `baja <- alta`, 12 `baja <- media`) y puede disparar alertas. Queda como decisión
aparte, anotada en `docs/fuentes_estado_rutas.md`.
