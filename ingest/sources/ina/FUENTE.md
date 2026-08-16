# Fuente `ina` — Alerta hidrológico del INA (a5)

**Nivel de río observado en Argentina, con el UMBRAL OFICIAL al lado.**
`https://alerta.ina.gob.ar/a5` — sin credencial, sin registro, sin cuota
declarada.

```bash
uv run cli.py ina catalogo [--radio-km 15] [--dry-run]      # barrido único
uv run cli.py run --source ina [--dry-run]                  # en vivo, cada 180 min
uv run cli.py ina cargar --desde 1996-01-01 --hasta 2026-08-09 [--nativa] [--dry-run]
```

## Por qué esta fuente y no una más de nivel de río

`reglas_probabilidad.yaml` declara en voz alta la carencia que esto tapa: la
señal de crecida hoy es **relativa** (la serie de una estación de ANA subiendo
contra sí misma) porque *"la API no publica umbral de inundación ni período de
retorno, y un umbral absoluto sería un número inventado"*. Y es cierto: el cero
de cada regla limnimétrica es local y arbitrario, así que "700 cm" no significa
nada por sí solo.

El INA es **el único lugar de Argentina que publica, junto al dato, el umbral
contra el cual medirlo**: `nivel_alerta`, `nivel_evacuacion`,
`nivel_aguas_bajas`, el `cero_ign` (cota IGN del cero de la regla, lo único que
hace comparables dos estaciones) y, en 21 de las 92 elegidas, los percentiles de
referencia de la serie histórica. La señal pasa de "subió" a **"está 40 cm por
encima del nivel de alerta oficial de Paraná"**.

Y como el umbral es estable, la serie histórica contesta una pregunta que el
observatorio hoy no puede contestar de ninguna forma: **¿cada cuánto el río
supera, en este punto, el nivel de alerta oficial?** Eso es una *tasa base* de
inundación por punto de la red.

## Contrato de la API (verificado el 2026-08-16)

| | |
|---|---|
| Base | `https://alerta.ina.gob.ar/a5` |
| Autenticación | **ninguna** para observado |
| Catálogo | `GET /obs/puntual/series` → `{rows, total, is_last_page}` |
| Metadata de una serie | `GET /obs/puntual/series/{id}` |
| Serie de una estación | `GET /obs/puntual/series/{id}/observaciones?timestart=&timeend=` |
| **Varias series de una** | `GET /obs/puntual/observaciones?series_id=A&series_id=B&…` |
| Formato | JSON por defecto, `format=csv` (mismo contenido, ~4x más liviano) |
| Zona horaria | ISO 8601 con offset explícito (`…Z`). No hay que adivinarla. |
| Unidades | **metros** para altura (`unidades.abrev = "m"`). Se guardan en cm. |
| Tope de filas | ninguno hasta 1.000.000 (probado: 127.579 filas / 16,8 MB en una respuesta) |
| Documentación | **no hay**: `/a5/doc` y `/a5/obs/puntual/redes` dan 404 |

### Seis cosas del catálogo que no son obvias (y una que estaba mal)

1. **`nivel_alerta` cuelga de la ESTACIÓN, no de la serie.** Contar *series* con
   umbral (1.319 sobre el catálogo entero, 174 filtrando por altura
   instantánea) sobreestima el universo por un factor de casi 14: son
   **96 estaciones**. Una estación publica muchas series de la misma variable
   —altura instantánea, media diaria, media mensual, máxima, mínima, caudal— y
   además, en 47 casos, **más de una serie de altura instantánea** (distinto
   `procedimiento` o `fuente`, alguna sin un solo dato). Se elige una y se fija
   en `estaciones_hidro.serie_id`: alternar partiría la serie temporal bajo el
   mismo `codigo_estacion`.

2. **La paginación por `offset` no es estable.** No hay `ORDER BY`
   determinista, así que dos páginas consecutivas repiten filas y se saltean
   otras. Medido: 3 páginas de 4.000 devolvieron 10.699 filas —el total
   declarado, así que la cuenta "cierra"— pero sólo **8.423 ids distintos**;
   2.276 duplicados y otros tantos que nunca aparecieron. No se puede arreglar
   desde el cliente: lo que se puede es deduplicar por id y **no creerle a la
   cuenta de filas**. Por eso el barrido filtra por `var_id=2` (altura
   hidrométrica), que baja el catálogo a 1.131 series y entra en **una sola
   página**, sin paginar.

3. **`limit` tiene un techo abrupto.** `limit=4000` responde bien;
   `limit=12000` devuelve **HTTP 500**. El barrido usa 2.000.

4. **`total` viene como `int` sin filtro y como `string` con `var_id`.** Sale de
   un `count(*)` bigint que sólo una de las dos ramas del servidor castea.

5. **Los filtros del catálogo son casi todos decorativos.** `var_id` y
   `estacion_id` funcionan; `bbox`, `rio` y `has_obs` se ignoran en silencio
   (devuelven el total completo). Validar lo que llega, no confiar en el filtro.

6. **`"public": false` no significa nada.** La red *RHN - SAT* lo declara en su
   metadato y sus 14 series se leen igual sin token. Es una inconsistencia del
   servidor, no un permiso: **no depender de ese campo** (confirmado; estaba en
   el diagnóstico original y se sostiene).

**Lo que estaba mal en el diagnóstico previo:** "1.319 series con `nivel_alerta`
oficial" leído como 1.319 puntos de medición. Son 1.319 *filas del catálogo*
sobre **96 estaciones**, y el catálogo además repite filas al paginar. El número
útil es 96, y después del filtro por red vial, **92**.

**Lo que no estaba y cambia el diseño:** el endpoint
`/obs/puntual/observaciones` acepta `series_id` repetido y devuelve **las 92
series en una sola respuesta** (1.020 observaciones, 136 kB, URL de 1,2 kB). La
fuente en vivo hace **un GET por corrida**, no 92.

**Lo que sigue cerrado:** los modelos calibrados (`/a5/sim/calibrados/{id}/corridas`
devuelve `[]` sin token) y el visor `a6`. Tenemos **observado + umbral**, no
pronosticado. La mitad pronosticada del problema de crecida la sigue cubriendo
`sources/inundacion` (GloFAS), que da caudal pronosticado sin umbral.

### Y una de las observaciones: hay valores centinela sin marcar

La serie **70** (*La Cruz*, río Uruguay) trae el **2017-12-17** un valor de
**1.000.000.000.000 m**. El siguiente máximo de esa misma serie es 13,62 m. No
viene marcado de ninguna forma —es un `valor` más del CSV, con su `timestart`
normal— y el catálogo lo cuenta como una observación válida. En la carga de las
92 estaciones aparecieron **9 valores así**, todos entre el 2017-11-26 y el
2017-12-24 y todos de 10¹¹ o 10¹² m: parece un incidente de carga del propio INA
en esas semanas, no ruido del sensor.

Sin filtro rompe el `INSERT` (`nivel_cm` es `numeric(10,2)` y desborda a partir
de 10⁸) y, si la columna fuera más ancha, entraría como el máximo histórico de
la estación y contaminaría el pico diario, el percentil y la tasa base. Se filtra
con una **banda de plausibilidad de −50 m a +150 m** sobre el cero de la regla:
el umbral de alerta más alto de las 92 estaciones es 35,5 m y el mínimo
observado −0,74 m, así que la banda deja un factor 4 de aire sobre lo que la
propia fuente declara posible y no puede recortar un dato real. Los descartes se
loguean como `WARNING`.

### El INTA viene gratis, pero no por esta variable

El catálogo agrega redes que no son hidrológicas (INTA con precipitación,
viento, temperatura y humedad horarias, ACUMAR, Salto Grande, provinciales).
Ninguna estación del INTA tiene `nivel_alerta` —no lo tendría sentido: no mide
un río— así que **no entra por el filtro de esta fuente**. Está a un `var_id`
distinto de distancia y sería una fuente de clima, no de crecida; la decisión de
si conviene sumarla al lado de `sources/clima` y `sources/tiepre` es aparte y no
se toma acá.

## Los dos filtros que dejan 92 de 10.699

| Paso | Quedan |
|---|---|
| Catálogo entero | 10.699 filas / 8.423 series distintas |
| Sólo altura hidrométrica instantánea (`var_id=2`) | 1.131 series |
| Una serie por estación, con **nivel de alerta oficial** y coordenadas | **96 estaciones** |
| A menos de **15 km** de un tramo de `red_vial` | **92 estaciones** |

### Por qué 15 km

Es la **misma tolerancia con la que el observatorio ya decide que dos reportes
hablan del mismo hecho** (`core/dedup.py`, solape de km ±15). Otro número
significaría que la estación "cubre" un tramo que el dedup considera otro lugar.
Además es mayor que el largo de un tramo de `red_vial` (10 km), así que una
estación nunca cae entre dos tramos sin tocar ninguno.

Medido, el corte descarta exactamente cuatro estaciones y son las cuatro
correctas: **Guazucito** (39,9 km), **Martín García** (38,5 km), **Chaná Miní**
(23,2 km) y **Canal Nuevo** (19,7 km) — escalas de delta e islas del Paraná,
donde no hay ruta que se pueda cortar. Bajar el radio a 5 km tiraría 19
estaciones más, entre ellas Bouvier (Paraguay, 12,8 km) y Campichuelo (Uruguay,
12,7 km), que sí miran cuencas que cortan la RN11 y la RN14.

### Qué queda cubierto

92 estaciones, **761 tramos** de `red_vial` (7.610 km de red) y **155 rutas**
distintas, de las cuales **25 son nacionales**. Las más cubiertas: RN12 (61
tramos), RN11 (35), RN14 (32), RN9 (25).

Por red: 70 escalas de Prefectura Nacional, 14 de RHN-SAT, 8 de la Red
Hidrológica Nacional (SSRH). Por provincia: Entre Ríos 22, Corrientes 18,
Buenos Aires 15, Santa Fe 13, Misiones 10, Formosa 4, Chaco 1, Chubut 1, y 8
que el INA no informa.

## `estaciones_hidro` deja de ser un YAML

Migración **047**. Hasta hoy era `ingest/config/estaciones_hidro.yaml`, ocho
filas escritas a mano para la fuente `ana`. Ocho filas se escriben a mano;
noventa y dos que salen de un catálogo remoto y traen umbral, provincia, red,
rango de la serie y distancia a la ruta más cercana, no.

**El YAML no se borra.** Queda como semilla y como override: es donde viven los
campos que ningún catálogo publica (`propagacion_dias_min/max`,
`rutas_afectadas`, las notas de por qué una estación está apagada) y es lo que
se edita a mano. `cli.py ina catalogo` sincroniza las dos mitades — ANA desde el
YAML, INA desde la API — y el upsert **no pisa `activa` ni `notas`**: un barrido
del catálogo no puede reactivar sola una estación que alguien apagó.

`niveles_rio` **no cambia de forma**: las filas argentinas entran por las mismas
columnas con `pais = 'AR'` y `codigo_estacion = 'ina:<id>'` (prefijado porque la
tabla es de todos los operadores y hoy no chocarían, pero depender de eso es una
bomba de tiempo).

## La marca anti-fuga

Mismo problema que resolvió la migración 045 con el reanálisis, con **una
diferencia que hay que decir en voz alta porque el reflejo intuitivo es el
equivocado**: acá el valor de 1996 *sí* era sabible en 1996. La fuga es otra:

1. **No es *este* valor.** Los `timeupdate` de la API lo muestran: la serie de
   San Fernando de 2015 viene con `timeupdate = 2022-11-14`. Lo que bajamos hoy
   es la serie **validada y corregida a posteriori** (outliers sacados, huecos
   rellenados), no lo que estaba en el cable ese día.
2. **El umbral es de hoy.** `nivel_alerta` es el vigente en 2026 y el INA lo
   revisa. Comparar una lectura de 1996 contra el umbral de 2026 es un juicio
   retrospectivo: válido para una **tasa base**, inválido para medir
   anticipación.
3. **El observatorio no tenía la fila.** Un backtest de anticipación mide la
   capacidad del sistema, y el sistema no tenía esta serie hasta hoy.

Se resuelve estructuralmente, con dos mecanismos que se refuerzan:

- **`carga`** (`'vivo'` \| `'historico'`) y **`es_historico`**, columna
  **GENERADA** — el código no la escribe, así que no puede desincronizarla.
  Filtro explícito: `WHERE NOT es_historico`.
- **`emitido_en`** = "desde cuándo este número estuvo disponible **para
  nosotros**". En vivo es la hora de la corrida; en la carga histórica es la
  hora de la carga. Es más fuerte que la columna, porque la protección cae sola
  de una semántica que todo backtest honesto ya usa (`emitido_en <= momento de
  la decisión`) y no depende de que alguien se acuerde de `es_historico`.
- Un **`CHECK`** (`niveles_rio_historico_sin_fuga`) impide aflojar la
  convención: una fila histórica no puede declarar que estuvo disponible dentro
  de los **7 días** de haber sido medida. Eso obliga a que la carga histórica
  termine 7 días antes de hoy, que además es lo correcto — esa última semana la
  trae la fuente en vivo, con su `emitido_en` de verdad.
- El upsert histórico lleva `WHERE niveles_rio.es_historico` en el `DO UPDATE`:
  un backfill **nunca** pisa una fila que llegó en vivo.

## El pico diario: la decisión que acota el disco

La carga histórica guarda por defecto **una observación por estación y por día**
(hora local ART): la de **mayor nivel** de ese día.

- **No es un promedio ni un resumen inventado.** Cada fila guardada es una
  lectura real con su instante real; la serie guardada es una *subsecuencia* de
  la original.
- **Para la pregunta que motiva la carga es exacto.** Un día cruzó el umbral si
  y sólo si su máximo lo cruzó: ninguna excedencia se pierde.
- **Lo que se pierde** es la forma intradiaria de la onda (cuántas horas estuvo
  arriba, con qué pendiente subió). Para eso está la serie en vivo, que se
  guarda a resolución nativa de acá en adelante, y `--nativa` para rescatar una
  estación puntual.
- **Cuesta menos de la mitad del disco**: 741.724 filas en vez de 1.619.148
  sobre la ventana cargada, 2,2 veces menos.

### Volumen (medido, no estimado)

`presupuestar()` corre **antes** de bajar nada y el CLI lo imprime siempre.
Medido sobre lo ya cargado, `niveles_rio` pesa **276 bytes por fila** con sus
cinco índices; el presupuesto usa 340 a propósito, porque tiene que ser cota
superior.

Lo cargado: **1996-01-01 → 2026-08-09**, 92 estaciones, pico diario.

| | |
|---|---|
| Observaciones nativas leídas | 1.677.783 |
| Filas escritas | **711.583** (91 estaciones; una no tiene serie en la ventana) |
| `pg_total_relation_size('niveles_rio')` | **189 MB** / 714.950 filas |
| Crecimiento de la base | 256 MB → **445 MB** |
| Presupuestado de antemano | 741.724 filas (error del 4 %) |

Alternativas descartadas, con su costo estimado:

| Alcance | Filas nativas | Filas (pico diario) | Disco |
|---|---|---|---|
| 92 estaciones, rango completo (1884→) | 2.745.889 | 1.845.054 | ~630 MB |
| 92 estaciones, **1996→2026** (lo cargado) | 1.619.148 | 741.724 | **~250 MB** |
| 92 estaciones, 2006→2026 | 1.427.701 | 566.413 | ~190 MB |

30 años es el período climatológico estándar de la OMM y es la ventana donde
casi todas las 92 estaciones tienen serie. El rango completo llega a 1884
(Rosario, río Paraná) pero cuesta 2,5 veces más para agregar décadas con una
lectura cada tantos días y con una red de medición que no es la de hoy.

El cuello de botella es el **disco**, no la API: no declara cuota y respondió
495 pedidos seguidos sin degradarse.

## El umbral también puede estar mal, y hay una forma de verlo

Es el único error de esta fuente que **no se ve mirando el dato**: la serie está
bien, el umbral está bien, y compararlos da basura.

Caso real: **Federación** (código 76, río Uruguay, 1,27 km de la RPA04) declara
`nivel_alerta = 3,90 m` y `nivel_evacuacion = 4,20 m`, pero la mediana de su
serie 2006-2026 es **34,20 m**. La estación quedó dentro del embalse de Salto
Grande y el umbral que el catálogo publica es el del río anterior a la represa.
Resultado: **94,8 % de los días "en alerta"**, que como tasa base es veneno.

No se puede corregir —el INA no publica la fecha de vigencia del umbral ni el
valor anterior— pero sí se puede **detectar**, y de una forma que sirve para
cualquier estación futura: *si la mediana histórica de la serie ya está por
encima del umbral, el umbral no es un umbral*. `cli.py ina catalogo` corre esa
comprobación después de cada barrido y lo imprime como bloque
`UMBRAL SOSPECHOSO`. Hoy dispara en **1 de las 91** estaciones con historia.

Quien cablee `aporte_rio` tiene que excluir a las que aparecen ahí, o su prior
por punto va a decir que el río Uruguay está desbordado nueve de cada diez días.

## Límites

- **No hay pronóstico.** Los 242 modelos calibrados del INA requieren token. Lo
  que hay es observado + umbral.
- **El umbral no tiene fecha de vigencia.** El catálogo publica el
  `nivel_alerta` actual y no dice desde cuándo rige ni cuál era antes. La tasa
  base se calcula contra el umbral de hoy; si el INA lo revisa, la tasa cambia
  retroactivamente y no hay forma de detectarlo salvo guardando el catálogo
  entre barridos (`estaciones_hidro.actualizado_en` deja la marca, no el
  historial).
- **13 de las 92 estaciones no publicaron nada en la ventana de 3 días** de la
  primera corrida en vivo. No es un error: son escalas de lectura manual con
  cadencia irregular. `nota()` de la corrida lo cuenta.
- **La provincia del catálogo no es confiable, y no hay con qué corregirla.**
  8 de las 92 no la informan, y de las que sí, la estación 174 (*San Justo -
  Ruta Provincial nº 2*, río Salado santafesino, −30,744 / −60,624) figura en
  **Chubut**. La geometría está bien —el tramo de `red_vial` más cercano es la
  RP2 de Santa Fe— pero **`red_vial.provincia` es NULL en 78 de los 92 tramos
  apuntados** (sólo los orígenes `rutas_ra:*` la traen), así que no sirve de
  respaldo. Se guarda lo que dice la fuente y se usa como indicativo; para un
  desglose provincial confiable haría falta una capa de límites provinciales,
  que el proyecto no tiene.
- **Cobertura geográfica sesgada al litoral.** Paraná, Uruguay, Paraguay y sus
  afluentes; una sola estación en Chubut y ninguna en Cuyo ni en el NOA. Es la
  red que existe, no un recorte nuestro.
- **`percentiles_ref` sólo en 21 de 92.** Es la alternativa cuando no hay
  umbral, pero acá todas tienen umbral, así que es información redundante y
  bienvenida, no un sustituto.

## Qué falta para que el motor use el umbral

Fuera del alcance de esta fuente (`core/probabilidad.py` y
`config/reglas_probabilidad.yaml` no se tocaron). Queda escrito con precisión
para que otro lo aplique sin volver a investigar: ver la sección
**"Qué falta para `aporte_rio`"** al final del informe de esta entrega y la
consulta de referencia abajo.

```sql
-- Nivel actual de cada estación contra su umbral oficial, y el tramo al que
-- le habla. Es la consulta que le falta a `aporte_rio`.
SELECT e.codigo, e.nombre, e.rio, e.tramo_id, e.dist_ruta_km,
       n.nivel_cm, e.nivel_alerta_cm, e.nivel_evacuacion_cm,
       n.nivel_cm - e.nivel_alerta_cm AS sobre_alerta_cm,
       n.medido_en
FROM estaciones_hidro e
JOIN LATERAL (
    SELECT nivel_cm, medido_en
    FROM niveles_rio
    WHERE codigo_estacion = 'ina:' || e.codigo
      AND NOT es_historico          -- en vivo: nunca el histórico
    ORDER BY medido_en DESC
    LIMIT 1
) n ON true
WHERE e.operador = 'ina' AND e.activa AND e.nivel_alerta_cm IS NOT NULL;

-- Tasa base por estación: qué fracción de los días de la serie histórica
-- estuvo por encima del umbral oficial. ACÁ SÍ va `es_historico`.
SELECT e.codigo, e.nombre,
       count(*) AS dias,
       count(*) FILTER (WHERE n.nivel_cm >= e.nivel_alerta_cm) AS dias_alerta,
       round(100.0 * count(*) FILTER (WHERE n.nivel_cm >= e.nivel_alerta_cm)
             / count(*), 2) AS pct
FROM estaciones_hidro e
JOIN niveles_rio n ON n.codigo_estacion = 'ina:' || e.codigo AND n.es_historico
WHERE e.operador = 'ina' AND e.nivel_alerta_cm IS NOT NULL
GROUP BY e.codigo, e.nombre
ORDER BY pct DESC;
```
