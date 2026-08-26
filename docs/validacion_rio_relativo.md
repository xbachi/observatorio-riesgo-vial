# `rio_relativo` — la señal de las estaciones sin umbral oficial

**Estado: EN SOMBRA desde el 2026-08-25.** Se calcula, se persiste y **no decide**.
Este documento existe para que encenderla sea una decisión con evidencia y no un
`habilitada: true` puesto de paso.

## El hueco que cierra

Medido el 2026-08-25 sobre `estaciones_hidro`:

| | |
|---|---:|
| Estaciones en el catálogo | **473** |
| Con umbral oficial ⇒ alimentan `rio_umbral` | 96 |
| **Sin umbral oficial ⇒ no alimentaban nada** | **377** |
| De ésas, **con lectura en las últimas 48 h** | **288** |
| De ésas, con un tramo de la red ya asignado | 264 |

El umbral **no existe publicado** por ningún organismo para esas 377. No es un
filtro mal puesto.

⚠️ Ese número **no es el que decía `docs/PROXIMOS-PASOS.md` §5** («271 de 367»,
19/08). Se re-midió antes de trabajar; el catálogo creció.

## Por qué no alcanzaba con la señal que ya existía

`rio` —la señal relativa de ANA— devuelve `{ruta → …}` porque sus **8** estaciones
declaran `rutas_afectadas` **a mano** en `config/estaciones_hidro.yaml`. Las del
INA vienen de un catálogo remoto: tienen ese campo vacío y en cambio tienen
**geometría**. La asociación correcta es geométrica, y eso cambia el tipo de
retorno, no un parámetro.

Es exactamente lo que ya había dejado escrito el docstring de
`_leer_niveles_sobre_umbral`, incluida la parte que evita el atajo:

> Y es `ST_DWithin(r.geom, e.geom, radio)` y no `estaciones_hidro.tramo_id`: ese
> campo guarda el tramo MÁS CERCANO, uno solo de 10 km, y una crecida no afecta
> un tramo sino todo lo que tiene alrededor.

## Qué se implementó

- `core/probabilidad._leer_subidas_rio_por_tramo` — lector geométrico, radio 15 km,
  `NOT es_historico`, sólo estaciones **sin** umbral (las que lo tienen ya
  alimentan `rio_umbral`; contarlas dos veces sería corroboración falsa).
- `aporte_rio` se parametrizó con el nombre de la señal. **Sin eso, poner `rio` en
  sombra habría apagado también la señal de ANA, que hoy sí decide.**
- Bloque `rio_relativo` en `config/reglas_probabilidad.yaml`, con la misma rampa
  que `rio` (50→300 cm, peso máx. 0,35), fenómeno `crecida` y rol `observacion`.
- `version` del YAML: **4 → 5**. Un cambio de comportamiento siempre la sube, o no
  se puede reconstruir con qué reglas salió cada amenaza.

**No inventa ningún umbral.** Compara la serie contra su propio pasado. Derivar un
umbral de percentiles está prohibido y hay un precedente medido: una estación con
el umbral mal referido daba **94,8 % de los días “en alerta”**.

## Lo que produce hoy

`1.036 tramos` alcanzados desde **83 estaciones** distintas, distancia mediana
8,7 km. Subida mediana 4 cm (la rampa arranca en 50, así que la mayoría no aporta
nada — que es el punto de la rampa). En la primera corrida real quedaron **703
amenazas sobre 134 tramos** con el grupo `crecida_sombra`.

## La comparación, que es para lo que existe la sombra

Misma corrida, con la señal en sombra y fuera de sombra:

| Ventana | WATCH en sombra | WATCH si decidiera | Δ | WARNING | CRITICAL |
|---|---:|---:|---:|---:|---:|
| 6 h | 210 | 245 | **+35** | 32 → 32 | 204 → 204 |
| 24 h | 311 | 363 | **+52** | 61 → 61 | 214 → 214 |
| 72 h | 338 | 390 | **+52** | 62 → 62 | 214 → 214 |

**Encenderla agregaría entre 35 y 52 WATCH y no movería ni un WARNING ni un
CRITICAL.** Es un cambio de sensibilidad en la banda baja, no de las alertas duras.

Y la prueba de que hoy no decide: con la señal en sombra el tablero es **idéntico**
a la línea de base sin la señal (`radio_km: 0`) — INFO 16.361, WATCH 307,
WARNING 61, CRITICAL 214 en las dos.

## Qué falta para encenderla

Lo que la sombra todavía no puede contestar: **si esos 35-52 WATCH nuevos son
aciertos**. Para eso hace falta verdad de campo sobre crecidas en esos tramos, que
es lo mismo que bloquea el backtest (`completitud_del_corpus_no_afirmada`). El
número de arriba dice cuánto cambiaría el tablero; **no dice si cambiaría para
bien**, y esa distinción es la razón de que arranque en sombra.

Cómo se enciende, cuando haya evidencia: sacar `rio_relativo` de
`correlacion.senales_en_sombra`, **subir `version`**, y reiniciar el scheduler.
