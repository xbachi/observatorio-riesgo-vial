# Módulo Martín — arquitectura resuelta

Resuelve las tres decisiones que el spec dejó abiertas
(ver `docs/revision_modulo_martin.md`), contra el esquema real.

**La idea, en una línea:** Martín usa el sistema en lugar del SINAME, y **el mismo
acto de corregirlo es la captura de conocimiento**. No son dos módulos: es un lazo.

---

## 0. Por qué esto vale más de lo que el spec dice

El spec presenta la captura de reglas como "pasar a datos lo que Martín sabe".
Cierto, pero se queda corto. Medido hoy:

| | |
|---|---:|
| Estaciones hidrométricas activas con geometría | **458** |
| Con umbral oficial publicado ⇒ alimentan `rio_umbral` | **92** |
| **Sin umbral oficial** — *ningún organismo lo publica* | **366** |
| **Sin umbral y a ≤15 km de una ruta** | **307** |

El motor **ya sabe** hacer lo que Martín quiere enseñarle: `rio_umbral` toma el
nivel medido en una estación, lo compara con un umbral, y sube la probabilidad de
los tramos cercanos. Lo hace desde la migración 047.

**Lo único que le falta es el umbral.** Para 366 estaciones no existe publicado, y
por eso hubo que escribir `rio_relativo` (subida contra su propio pasado), que es
un rodeo: no puede decir *cuánto* es mucho, sólo que subió.

Cuando Martín dice *"cuando el Salado en la Ruta 70 pasa los 5,20 m se corta la
11"*, **está dando exactamente el número que falta** — y uno mejor que el oficial
para este uso: el nivel al que el agua tapa una ruta **no es** el nivel al que
Defensa Civil evacúa. Son dos umbrales distintos y nosotros necesitamos el primero,
que ningún organismo publica porque a nadie le interesa salvo a quien manda
camiones.

**307 estaciones × la ruta que tienen al lado es el tamaño real del hueco que este
módulo cierra.** No es una función de captura de conocimiento: es la fuente de un
dato que no se consigue de ninguna otra forma.

---

## 1. Decisión 1 — `tramo_martin` es una VISTA sobre `red_vial`, no una grilla nueva

El spec dice *"nunca mostrar tramos pre-cortados"*. **La UI: de acuerdo. El
almacenamiento: no.**

```sql
-- El lugar como lo piensa Martín. Tiene nombre, no kilómetros.
tramo_martin(
  id, nombre,                    -- "el paso de la 70", "la curva de Recreo"
  ruta, km_desde, km_hasta,      -- calculados por snap, no tipeados
  geom,                          -- LineString sobre la traza real
  autor, creado_en, activo
)

-- El puente. Es lo que hace que el motor y Martín hablen del mismo lugar.
tramo_martin_red_vial(tramo_martin_id, tramo_id)   -- 1 a N
```

Se llena con `ST_DWithin` contra `red_vial`, igual que `evento_tramo`, y **lo
mantiene un trigger**, no el código de la app — mismo criterio que
`tr_events_match_*`: se escribe en la misma transacción que cambia la geometría,
así que no hay ventana donde la pantalla muestre un vínculo viejo.

**Por qué no se puede hacer al revés.** `red_vial` son 20.345 tramos fijos de 10 km
anclados al km 0 de cada ruta, y `CLAUDE.md` prohíbe cambiar ese largo porque
destruye todo el histórico por tramo. Toda la inferencia, la tasa base, el match
geográfico y el backtest viven ahí. Si las reglas de Martín viven en otra grilla,
**nunca se pueden comparar con lo que el motor emitió sobre ese lugar**, y el
backtest de reglas se vuelve imposible por construcción.

Con el puente, Martín ve "el paso de la 70" y el motor ve sus 4 tramos de 10 km.
Nadie pierde nada y la traducción es automática en los dos sentidos.

---

## 2. Decisión 2 — una regla de Martín es una SEÑAL del motor, y arranca en sombra

No es un motor paralelo. Es una señal más, con su fenómeno, su rol y su peso,
exactamente como las ~18 que ya existen.

```sql
regla_martin(
  id, tramo_martin_id, causa,        -- agua|piquete|niebla|humo|nieve|derrumbe|obra
  efecto,                            -- corte_total|corte_parcial|restriccion
  lead_time_min_h, lead_time_max_h,
  duracion_min_h, duracion_max_h,
  base_rate_num, base_rate_den,
  estado,                            -- criterio_martin | verificado | jubilada
  autor, version, creado_en, vigente_hasta
)

regla_martin_condicion(
  id, regla_id,
  fuente_tipo,                       -- estacion_hidro | celda_clima | subcuenca | sin_fuente
  fuente_id,                         -- FK real a estaciones_hidro / celdas_clima / subcuencas_pma
  variable, operador, umbral, unidad,
  ventana_h,
  descripcion_libre                  -- sólo para sin_fuente
)
```

Tres cosas que cambian respecto del spec y no son cosméticas:

- **`fuente_id` es una FK real** a las tablas que ya existen, no un entero suelto.
  El spec definía `estacion`/`observacion` que **no existen**: son
  `estaciones_hidro`, `celdas_clima` y `subcuencas_pma`, y cada una tiene su propia
  naturaleza a propósito.
- **`fuente_tipo = sin_fuente` se conserva tal cual**, y es la mejor idea del spec:
  la lista de condiciones sin fuente **es el backlog de qué datos salir a buscar**.
  Hoy ya sabemos que ahí va a aparecer "el suelo viene cargado", y para eso existe
  `pma_subcuenca` (lámina de lluvia areal, 274 subcuencas) que nadie está usando
  para decidir.
- **Todo en rangos y `NULL` permitido**, como pide el spec. Eso ya es la regla del
  proyecto.

### Cómo entra al motor

Una `regla_martin` con `estado = criterio_martin` produce un aporte con
`senal = 'regla_martin'`, fenómeno según la causa, rol `observacion` o
`pronostico` según la fuente. **Y arranca en `correlacion.senales_en_sombra`**: se
calcula, se persiste en `amenazas.senales`, y **no decide**.

Es el patrón del proyecto y se acaba de usar con `rio_relativo`. Permite medir,
antes de encender: *cuántos WATCH/WARNING/CRITICAL agregarían las reglas de Martín
sobre las mismas amenazas*. Sin eso, encender 20 reglas de golpe cambia el tablero
sin que nadie sepa cuánto.

**Encenderla es una decisión con evidencia, no un `habilitada: true` de paso.**

---

## 3. Decisión 3 — dos relojes distintos, y hay que decirlo

El spec pone captura y verificación en el mismo cronograma. No van juntos.

| Reloj | De qué depende | Horizonte |
|---|---|---|
| **Captura** | De la agenda de Martín | 20 reglas en 4-6 semanas es alcanzable |
| **Verificación** | De que existan datos, no de código | **Meses** |

Por qué el segundo no se acelera escribiendo código: el backtest hoy devuelve
`NO CALCULABLE` por `historia_insuficiente` (9,8 días de los 42 que exige) y
`completitud_del_corpus_no_afirmada`. Y de **367.525 impactos, sólo 2.237 están
firmados por un humano**.

**Consecuencia de producto:** `criterio_martin` tiene que ser un estado
*respetable*, no una sala de espera. Una regla en ese estado dispara alerta, se
muestra marcada como criterio de Martín, y sirve. Si la UI la presenta como "sin
verificar todavía", Martín va a leer que no le creemos.

---

## 4. El lazo, que es lo que el spec parte en dos

Martín usando el sistema **es** la sesión de elicitación. Cada corrección es un
dato, y ya hay clasificación para ellas (§4.4 del spec, correcta):

| Tipo | Se persiste en | ¿Confirma? |
|---|---|---|
| 1. Resolución de nombre | `alias` | no |
| 2. Fuente equivocada | default de zona | no |
| 3. Dato roto | flag de calidad | no |
| 4. **Regla** | `regla_martin` | **sí, siempre** |

Los tipos 1-3 se aplican en el acto y en el mismo mensaje. El tipo 4 abre la ficha.

**Y hay un cuarto insumo que el spec ve bien y conviene subrayar:** el log de
consultas. Si mira el Salado y las lluvias de Recreo juntos cinco veces y después
se corta la 11, eso es una regla candidata **extraída del comportamiento**, que él
nunca habría ofrecido porque ni sabe que la tiene.

Límite duro, y no se afloja: **el patrón sugiere, Martín confirma, recién ahí nace
la regla.** Si el sistema crea reglas solo, crea basura, él la ve, y se pierde lo
único que no se recupera.

---

## 4bis. La máquina del tiempo YA ESTÁ. Sólo le falta el verbo.

Ésta es la advertencia más cara del spec —*"si guardás sólo el estado actual,
rehacerlo después es carísimo"*— y la buena noticia es que **el núcleo ya la
cumplió**, con más profundidad de la que el spec pide. Verificado el 2026-08-26:

| Lo que hace falta para ir para atrás | Qué hay |
|---|---|
| Series con timestamp, no último valor | `weather_samples`: **5.100.031 observaciones + 2.023.431 pronósticos**, con **17.839 momentos de emisión distintos** |
| Pronóstico y observación conviviendo | Sí: `es_pronostico` + `emitido_en` son parte de la clave |
| Qué sabíamos en el instante T | **`evento_como_se_veia(event_id, instante)`** y **`eventos_como_se_veian(instante)`**, funciones que ya existen |
| Historial de cada hecho | `event_revisiones`, **10.837 revisiones**, escritas por trigger |
| Qué versión usó el motor al inferir | `amenaza_evidencia.event_revision_id` |
| Estado actual sin escanear la historia | `amenaza_vigente`, mantenida por trigger |

Eso no es "casi gratis": **es gratis, ya está pago.** Y responde algo más fino que
"cómo estaba el Salado el 12 de marzo": responde **qué creía el sistema el 12 de
marzo**, que no es lo mismo. Sin `event_revisiones` un backtest juzga la inferencia
de ayer con el evento corregido de hoy, y no puede juzgar nada.

**Lo que falta es sólo la superficie:** el verbo `rango_temporal` del chat y un
endpoint que sirva el mapa en el instante T. Días de trabajo, no un rediseño.

⚠️ Un límite honesto que hay que decirle a Martín antes de la primera sesión: la
historia propia arranca el **2026-08-15**. "Mostrame el 12 de marzo de 2019" no
tiene respuesta desde `events` — para eso están `eventos_historicos` (24.679
registros de protección civil, 1970-2022) y el reanálisis ERA5, que son otra cosa
y hay que presentarlos como tales. Prometerle una máquina del tiempo que llega a
2019 sobre datos que arrancan en agosto sería el peor error posible: pierde la
confianza y no vuelve.

---

## 4ter. El log de consultas: lo único de todo esto que no existe

El spec tiene razón en que es lo más valioso y es, además, **lo único de este
documento que no tiene nada construido detrás**. `consulta_log` no existe.

```sql
consulta_log(
  id, usuario, ts,
  texto_original, audio_url,
  herramientas_llamadas jsonb,   -- qué verbos y con qué argumentos
  capas_resultantes jsonb,       -- estado del mapa DESPUÉS de la acción
  instante_consultado,           -- NULL = ahora; con valor = máquina del tiempo
  latencia_ms,
  segundos_en_pantalla
)
```

### Qué convierte esto en una regla candidata, y qué lo convierte en ruido

Co-ocurrir no alcanza. Tres filtros, y ninguno es opcional:

1. **Contra la tasa base de su propia rutina.** Si mira el Salado todos los días,
   que aparezca junto a Recreo no dice nada. Lo que importa es que aparezcan
   juntos **más de lo que se esperaría por separado**. Sin esta corrección, el
   sugeridor va a proponer la rutina de la mañana como si fuera una regla.
2. **Atado a un desenlace.** Mirar dos cosas juntas es un hábito; mirarlas juntas
   **y que después haya un corte** es una hipótesis. El desenlace sale de
   `impactos`, que ya existe — con la salvedad conocida de que sólo **2.237 de
   367.525** están firmados por un humano.
3. **Umbral de N y ventana.** El spec dice cinco veces. Razonable como piso, pero
   hay que publicarlo en el propio mensaje: *"van cinco veces"* es parte del
   argumento, no un detalle.

⚠️ **`segundos_en_pantalla` es la señal más tentadora y la más sucia.** Se queda
mirando porque le interesa, o porque lo llamaron por teléfono, o porque se fue a
buscar un café. Sirve para ordenar candidatos, **nunca para decidir solo**.

### El límite que no se afloja

**El patrón sugiere, Martín confirma, recién ahí nace la regla.** Nunca
automático. Si el sistema empieza a crear reglas solo, crea basura, él la ve, y se
pierde lo único que no se recupera: que confíe en que el sistema no inventa.

Es exactamente el mismo criterio con el que el motor se niega a publicar su propio
backtest cuando no puede sostenerlo.

### Y no es sólo para reglas

El log contesta preguntas que hoy nadie puede contestar: **qué mira primero un tipo
con 30 años**, en qué orden, y qué busca y no encuentra. Eso último —las consultas
que terminan sin resultado— es la lista de qué le falta al sistema, escrita por el
uso y no por una reunión.

---

## 5. Lo que ya está construido y no hay que rehacer

El spec asume campo virgen. Hay **18 pantallas**. Antes de la Fase A conviene
mirar qué de esto ya cubre las 6-8 acciones del inventario:

| Necesidad del spec | Qué existe hoy |
|---|---|
| Mapa con capas | `/mapa` (MapLibre sobre `red_vial` + eventos) |
| Amenazas persistentes | `/amenazas`, `/amenazas/[id]` con composición y evidencia |
| Qué falta por tramo y por fuente | `/cobertura` |
| Cola de revisión humana | `/revision` |
| "Lo que me enseñaste" | probablemente una extensión de `/revision`, no una pantalla nueva |
| Vista de cobertura de reglas | probablemente una capa de `/cobertura` |
| Ajustar parámetros del motor | `/laboratorio` |

**Falta de verdad:** el chat con sus verbos, las tres pantallas de marcado
(lugar → causa → condiciones), y el puente `tramo_martin`.

---

## 6. Orden propuesto

| # | Trabajo | Depende de |
|---|---|---|
| 1 | Migración: `tramo_martin` + puente + trigger de match | nada |
| 2 | Marcado en `/mapa`: click sobre la traza, snap, nombre | 1 |
| 3 | `regla_martin` + `regla_martin_condicion` con FK reales | 1 |
| 4 | Elicitación con Opus + ficha en castellano llano | 3 |
| 5 | Señal `regla_martin` **en sombra** + medición del delta | 3 |
| 6 | Inventario con Martín **contra las 18 pantallas** | nada — puede ir primero |
| 7 | Chat de consulta con verbos acotados | 6 |
| 8 | Log de consultas y sugeridor de co-ocurrencias | 7 |

**1, 2 y 3 son el camino crítico**: hasta que exista el puente y la ficha, no hay
dónde poner lo que Martín diga. El chat es importante para la adopción, pero **no
bloquea la captura**: se puede empezar a marcar tramos y cargar reglas con
formulario mientras el chat se construye.

---

## 7. Lo que hay que medir antes de encender

Igual que con `rio_relativo`, y por la misma razón:

- Cuántas amenazas cambiarían de estado si las reglas de Martín decidieran.
- De las 307 estaciones sin umbral cerca de una ruta, cuántas quedan cubiertas.
- Cuántas condiciones caen en `sin_fuente` — porque **ése es el backlog de datos
  a conseguir**, y es información que no se obtiene de ninguna otra forma.
