# San Juan — DPV (parte de rutas)

## Qué publica
`https://sisanjuan.gob.ar/23-servicios/parte-de-rutas` lista **un parte por día**; cada uno vive en una
URL fechada y estable:

```
/23-parte-de-rutas/2026-08-06/68588-parte-de-rutas-06-08-2026
```

El cuerpo (`<div class="itemFullText">`) va agrupado por **departamento**, y dentro, una línea por ruta:

```
Pocito
  Estado general: con sectores intransitables.
  RP 159: calle 6, intersección con RP 64 (calle Chacabuco al oeste). Intransitable
          por hundimiento de losa en puente.
    Desvío: circular por calle Chacabuco hasta la RP 155 y continuar por calle Costa Canal.
Rivadavia – Chimbas
  RP 113: calle Benavídez, tramo RP 10 – RP 98. Corte parcial. Transitable con precaución
          por tareas de repavimentación. Equipos trabajando.
```

## Por qué vale la pena
Es **la fuente vial provincial más rica del país** de las relevadas: trae departamento, ruta, tramo entre
intersecciones, estado, **causa** y **desvío**, en texto plano, con hora de publicación y URL por fecha.
Neuquén y Santa Cruz no publican desvío; ninguna publica la causa tan explícita.

Esta fuente **casi se pierde por una afirmación falsa**: un relevamiento previo la descartó por "bloqueo de
bots", y yo lo repetí sin probarlo. Responde `200` con un User-Agent de navegador. Está anotado en
`docs/fuentes_estado_rutas.md` porque el error importa más que la fuente.

## Vocabulario de estados — medido, no supuesto
Se contaron las variantes sobre **22 partes** (`cosecha/recon/sj_vocab.py`). El conjunto es chico y cerrado:

| Texto en el parte | Tipo |
|---|---|
| `intransitable` / `INTRANSITABLE` / `vía intransitable` | corte total |
| `corte parcial` | corte parcial |
| `transitable con precaución` | precaución (tipo por causa) |

Por eso va **sin LLM**: las reglas alcanzan. El texto completo queda en `descripcion_original`, así que si
alguna vez hace falta el LLM se corre `cli.py reprocess` sobre el crudo sin volver a pedirle nada al sitio.

## Dos cosas que NO se convierten en observación

1. **`Estado general: <X>`** por departamento es un **resumen** de las rutas que se enumeran debajo.
   Emitirlo contaría el mismo hecho dos veces.
2. **`El resto de las rutas provinciales se encuentran transitables con precaución.`** es una afirmación
   sobre un conjunto **sin enumerar**. No sabemos qué rutas son; convertirlo en observaciones sería
   inventar los sujetos de la frase.

## Sin km, con las consecuencias conocidas
El parte ubica los tramos por **intersección y calle** ("calle 6, intersección con RP 64"), nunca por
progresiva. `km_desde`/`km_hasta` van en `NULL` y no se geocodifica. Eso arrastra la misma limitación de
dedup documentada en `../neuquen/FUENTE.md`: sin km y sin geometría, los tramos de una misma ruta se
consolidan en un evento. Vale la misma advertencia y la misma medición.

## Es snapshot
El parte publica el estado de la red provincial: una ruta que deja de figurar se normalizó.
`es_snapshot = True`, con las tres guardas del runner.

## Cadencia
Diario en días hábiles (medido: 21/08, 20/08, 19/08, 18/08, 14/08, 13/08…). Se consulta cada **120 min**:
la URL del día cambia, así que el runner busca el parte más reciente del índice.

## Backfill
El índice pagina con `?start=N`; a `start=200` todavía había partes de **2025-09-30**. `PARTE_SJ_BACKFILL=N`
baja los N partes más recientes en vez de sólo el último. Cada parte es un `raw_document` propio con su
`id_externo` = la URL fechada, así que no se duplica.

## Legal
`robots.txt` de `sisanjuan.gob.ar` no prohíbe esta ruta (sólo `/administrator/`, `/bin/`, `/cache/`,
`/cli/`, `/includes/`, `/installation/`). Portal oficial del Gobierno de San Juan.
`reuso_comercial` y `redistribucion` quedan en `desconocido`.

## Dos pérdidas conocidas y aceptadas

1. **Caminos sin número de ruta.** El parte a veces reporta `Camino Sierra de Elizondo: INTRANSITABLE`
   o `Camino a Sierras de Riveros y Chávez`. Son hechos reales, pero no hay ruta a la que atarlos, y
   pegarlos a la ruta nombrada más cerca en el texto los pondría en el camino equivocado. Se descartan
   con log. Medido: 1–2 por parte.
2. **Rutas citadas como referencia.** `RP 519 – Tramo RP 507 a RP 510` nombra tres rutas pero el sujeto
   es una sola. Se toma **la primera**, que es la que encabeza la línea. Por eso el conteo de rutas del
   cuerpo (22 en el parte del 24/02/2026) es mayor que el de observaciones (15): la diferencia son
   referencias, no hechos perdidos.

## Bug encontrado al escribir el parser (queda anotado)

La primera versión partía el cuerpo por `<li>`/`<p>`. En los partes de 2026-02 y anteriores **varias
rutas viajan dentro de un mismo `<li>`**, separadas por `<br /> • `. Resultado medido en el parte del
24/02/2026: el cuerpo nombra 22 rutas y el parser extraía **6**. Se arregló partiendo también por
`<br>` y por el bullet (`RE_SEPARADOR`), y pasó a 15. Un parser que pierde dos tercios sin avisar es
peor que uno que falla.

## El "bloqueo de bots" era medio cierto, y la mitad cierta importa

El relevamiento decía "bloqueo de bots detectado al fetch". Probé con User-Agent de navegador, dio `200`,
y lo di por falso. **Las dos cosas eran ciertas a medias**: el sitio no filtra por User-Agent, pero
**sí devuelve `403` por RITMO**. Lo disparé yo mismo al medir el vocabulario — unas 200 páginas seguidas
sin pausa y el portal empezó a contestar `403` de 520 bytes a todo, índice incluido.

Consecuencias, ya aplicadas:

- La política de esta fuente lleva `intervalo_min_s: 1.0` en `config/politicas_http.yaml`. La corrida
  normal pide **2 URLs cada 120 min** (índice + parte del día), así que no se acerca al límite.
- El **backfill sí se acerca**: `PARTE_SJ_BACKFILL=N` pide N+1 URLs seguidas. Con el intervalo de 1 s,
  100 partes son ~100 s, que fue justo el ritmo que gatilló el 403 la primera vez. Para un backfill
  grande conviene subir `intervalo_min_s` a 2–3 s, no bajarlo.
- El cortacircuito ya cubre el caso: `403` clasifica como `AUTH` en `core.http.clasificar_fallo`, y
  **AUTH pausa largo sin reintentar**, que es exactamente lo correcto acá — insistir contra un 403 por
  ritmo lo empeora.

Anotado porque la lección se repite: descartar una afirmación entera porque una parte es falsa es el
mismo error que aceptarla entera. El "no anda" era falso; el "bloquea" era verdad.
