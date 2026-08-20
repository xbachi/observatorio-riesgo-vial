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
pedir. 90 puertos ⇒ 90 GETs por corrida.

### Lo que trae cada página

| Dónde | Qué | A dónde va |
|---|---|---|
| `<table class="fpTable">` | 728 filas `Fecha` / `Registro (Mts)` — un año a 12 h | una fila de `alturas_pna` cada una |
| `<b>Puerto: </b>ROSARIO en río PARANA` | estación y río | `estacion`, `rio` |
| `<b>Alerta: </b>5.00 Mts` · `<b>Evacuación: </b>5.30 Mts` | umbrales oficiales del puerto | se **comparan** contra `puertos_pna`, no se pisan (ver abajo) |
| `<b>Dependencia informante: </b>Prefectura Rosario` | quién informa | no se persiste: `alturas_pna` no tiene columna y no vale inventarla |

## Las cinco trampas, y dónde se resuelve cada una

**1. El parámetro `tiempo` es decorativo.** El formulario ofrece 7 / 30 / 180 /
365 días. Medido: `tiempo=7` y `tiempo=365` devuelven **las mismas 728 filas**,
desde 2025-08-20. El servidor lo ignora. Consecuencia de diseño: **no hay modo
`--backfill`**, porque no habría diferencia entre una corrida de backfill y una
normal — cada corrida trae el año entero y el upsert lo vuelve barato. Un flag
que no cambia nada es peor que no tenerlo: promete un control que no existe.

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
