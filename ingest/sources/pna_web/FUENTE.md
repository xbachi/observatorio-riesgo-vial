# `pna_web` — Altura de los ríos, sitio público de Prefectura

**Qué es**: la misma altura de río que hoy entra por la capa SINAME
`DSIG_Altura_Rios` (fuente `pna`), publicada por Prefectura en su propio sitio,
**sin credencial** y **con un año de historia**.

**Qué NO es**: no es un hecho reportado. Es MEDICIÓN: `extraer()` devuelve
siempre `[]`, no genera `observations` ni `events`, y no enciende ninguna señal
nueva del motor. Escribe en `alturas_pna` con `fuente = 'pna_web'` desde
`persistir_extra`.

## Contrato verificado (2026-08-20)

```
GET https://contenidosweb.prefecturanaval.gob.ar/alturas/?page=historico&tiempo=365&id=280
→ HTTP 200, text/html, ~285 kB, sin login, sin cookie, sin token
```

El `id` es el **mismo `cod_puerto`** que `puertos_pna.id_externo` (migración
098), así que el catálogo congelado que ya está en el repo es la lista de qué
pedir. 90 puertos ⇒ 90 GETs, y **eso es el backfill, no la corrida normal**.

### El índice: 90 puertos en un GET (default desde 2026-08-20)

```
GET https://contenidosweb.prefecturanaval.gob.ar/alturas/index.php
→ HTTP 200, text/html, ~110 kB, 90 filas
```

Una fila por puerto con las **dos últimas lecturas** y cuatro datos que la
página de un puerto NO publica: `Variación`, `Estado` (BAJA/CRECE/ESTABLE),
`Periodo` (horas entre lecturas) y `Registro Anterior`. En `alturas_pna` son
columnas reales (`variacion`, `estado_pna`, `horas_entre_lecturas`,
`registro_precedente`) que hasta hoy sólo llenaba la capa de SINAME.

Las celdas se leen por `data-label`, no por posición: el orden de columnas de
una tabla HTML no es un contrato. El `id_externo` sale del link a la vista
histórica (`?page=historico&tiempo=7&id=10`), único lugar de la fila donde
aparece.

**Por qué el cambio.** El histórico cada 6 h son ~27 MB por corrida para
capturar 2 lecturas nuevas por puerto. El índice hace lo mismo con ~110 kB:
**200× menos tráfico**. El backfill sigue disponible con `PNA_WEB_HISTORICO=1`,
y es lo que hay que correr si el scheduler estuvo caído más de un día — el año
entero sigue en la página de cada puerto, así que un hueco no se pierde para
siempre (a diferencia de `tiepre`).

**`-` no es 0.** Medido el 2026-08-20: BOUVIER publica `-` en el registro
actual y SANTA TERESITA también (con anterior `0.00`). Esas lecturas se
saltean; escribirlas como 0 inventaría una bajante que nadie midió.

### Lo que trae cada página

| Dónde | Qué | A dónde va |
|---|---|---|
| `<table class="fpTable">` | 728 filas `Fecha` / `Registro (Mts)` — un año a 12 h | una fila de `alturas_pna` cada una |
| `<b>Puerto: </b>ROSARIO en río PARANA` | estación y río | `estacion`, `rio` |
| `<b>Alerta: </b>5.00 Mts` · `<b>Evacuación: </b>5.30 Mts` | umbrales oficiales del puerto | se **comparan** contra `puertos_pna`, no se pisan (ver abajo) |
| `<b>Dependencia informante: </b>Prefectura Rosario` | quién informa | no se persiste: `alturas_pna` no tiene columna y no vale inventarla |

## Las cinco trampas, y dónde se resuelve cada una

**1. `tiempo` lo ignora la TABLA, pero no el GRÁFICO.** El formulario ofrece
7 / 30 / 180 / 365 días. Medido el 2026-08-20 sobre el puerto 580:

| `tiempo` | filas de la tabla | puntos del gráfico | peso |
|---|---|---|---|
| 7 | **729** | 14 | 291 kB |
| 365 | **729** | 729 | 306 kB |

La tabla —que es lo que este scraper lee— trae el año entero siempre. La serie
del gráfico sí respeta el parámetro, pero no se usa. Consecuencia: **bajar
`tiempo` no ahorra tráfico**, el peso está en la tabla.

Esto decía antes que por eso no había modo backfill. La conclusión no se
sostuvo: el modo backfill existe (`PNA_WEB_HISTORICO=1`) y su razón de ser no
es `tiempo` sino **cuántas páginas se piden** — 90 con el histórico contra 1
con el índice.

**2. Las fechas son hora local argentina, y eso está medido, no supuesto.** La
página muestra `2026-08-19 12:00 → 2.97 Mts` para Rosario. La fila que ya tenía
`alturas_pna` por SINAME para ese puerto es `medido_en = 2026-08-19 12:00 ART`
con `registro = 2.970`. Coinciden exactamente, así que las fechas de la web son
`America/Argentina/Buenos_Aires`, no UTC. Si alguna vez se comprueba lo
contrario se cambia SOLO `TZ_PNA` y se reprocesa.

**3. `emitido_en` es `medido_en`, a propósito.** La página no publica ninguna
marca de "cuándo se actualizó el lote" — eso existe en la capa SINAME
(`fh_actualizacion`) y acá no. La tentación es usar la lectura más nueva de la
página como `emitido_en` de todas las filas, y sería un error operativo:
cambiaría cada 12 h, el `WHERE ... IS DISTINCT FROM` del upsert dispararía sobre
las 728 filas y les reescribiría `capturado_en`, o sea que **se perdería cuándo
vimos cada lectura por primera vez**. Con `emitido_en = medido_en` la fila es
estable y una relectura no toca nada.

**4. Lo que la página NO publica queda en `NULL`, no se deriva.**
`registro_precedente` está sólo para la última lectura (`Registro anterior:`),
`horas_entre_lecturas` y `estado_pna` (CRECE/BAJA/ESTAC.) no están en ninguna
parte. Se podrían calcular de la serie: sería **nuestra** aritmética presentada
como dato de la fuente. `NULL` es "no lo informa", y no es cero.

**5. Los umbrales se contrastan, no se pisan.** `alerta`/`evacuacion` vienen en
la página Y están en `puertos_pna`. Son dos publicaciones **del mismo
organismo**, y cuál de las dos está vieja no lo decide un scraper. Se escribe el
valor de la página en la fila de medición (que es lo que el puerto informaba en
ese momento) y una discrepancia contra el catálogo se **loguea** y sale en
`nota()`, para que quede en `ingestion_runs` y alguien la mire.

## Lo que la primera corrida midió (2026-08-20)

63.464 lecturas, 90 puertos, de 2025-08-20 a 2026-08-20. Dos números que valen
más que el total:

**2.567 filas (4 %) tienen fecha y NO tienen registro.** La página lista el día
con la celda vacía. Se escriben igual, con `registro = NULL`: la fila es la
constancia de que ese día el puerto no informó. Saltearlas convertiría un hueco
declarado en un hueco invisible, que es peor.

**De los 528 pares que las dos fuentes comparten `(id_externo, medido_en)`, 14
discrepan — y los 14 son el mismo caso**: la capa SINAME dice `0.000` donde la
web no publica nada (PILCOMAYO, BOUVIER, SANTA TERESITA, BELLA VISTA). O sea:
**la capa SINAME convierte una ausencia en un cero**. Un cero es una afirmación
sobre el río; una ausencia es una afirmación sobre el informante, y no son la
misma cosa — es exactamente el error que `core/backtest.py` no se permite con
los impactos. Esto no se "arregla" acá: se deja medido, las dos series conviven
por la clave de la migración 117, y quien calibre contra alturas de PNA ahora
puede elegir la fuente que no fabrica ceros.

## Por qué existe si ya está `pna`

Dos razones, y las dos son del proyecto, no de la fuente:

1. **Independencia de la credencial.** `docs/independencia_siname.md` §1 tenía
   `pna | No identificado`. Esta fuente lo cierra: si mañana se corta
   `SINAME_USUARIO`, la altura de los ríos sigue entrando.
2. **Historia.** La capa SINAME devuelve el **último valor** por puerto: una base
   nueva arranca con un punto por estación. La web devuelve 365 días. Sin serie
   no hay tendencia, y sin tendencia la altura de un río no dice nada — el cero
   de la regla es local y el valor absoluto no es comparable entre puertos.

Las dos conviven por diseño: la migración 117 metió `fuente` en la clave de
`alturas_pna` justamente para que ninguna pise a la otra y un backtest pueda
preguntar cuál estaba mirando.

## Cadencia y política HTTP

`frequencia_minutos = 360` (6 h) contra una fuente que publica cada 12 h: no se
gana nada pidiendo más seguido. `config/politicas_http.yaml` le pone
`intervalo_min_s: 1.0` porque son 90 GETs seguidos contra un sitio de un
organismo público que no nos debe nada.

## Licencia

El sitio no publica términos de uso. `reuso_comercial` y `redistribucion`
quedan en `desconocido`, que **no es `permitido`** (migración 085). La auditoría
`pytest -m auditoria` lo lista hasta que alguien lo confirme con el organismo.
