# Revisión del spec "Módulo Martín"

Contraste del spec contra el esquema y el código reales, al 2026-08-26. No es una
opinión de estilo: cada punto está verificado contra la base o el repo.

---

## Lo que el spec acierta, y no es poco

Vale decirlo primero porque condiciona el resto: **quien escribió esto piensa como
el proyecto**, aunque no lo haya leído.

- **"`NULL` es respuesta válida" / "un campo inventado es peor que uno vacío"** es
  exactamente la regla de abstención que ya gobierna el núcleo (`S/I` en Neuquén,
  `desconocida` en `paso_continuidad_vial`, los motivos de bloqueo del backtest).
- **"No preguntes por qué"** es el punto más fino del documento. Los expertos
  predicen mejor de lo que explican, y el mecanismo que den va a ser una
  racionalización. Es correcto y contraintuitivo.
- **Versionado con `vigente_hasta`** replica el patrón de `event_revisiones`: sin
  eso no se puede responder qué creía Martín en marzo.
- **"El patrón SUGIERE, Martín CONFIRMA"** evita el fallo que mataría la adopción.
- **Verbos acotados en vez de NL→SQL** es la decisión correcta y encaja con la
  preferencia del proyecto por lo determinista.
- **La lectura del scoreboard** —si las correcciones caen a cero no aprendió, dejó
  de mirar— es la clase de métrica que el proyecto ya usa.
- **§1.1 (la suscripción no habilita la API)** está bien traído y corrige un
  supuesto que veníamos arrastrando.

---

## 1. El esquema que dice "ya existente" no existe

§2 presenta `estacion(...)` y `observacion(...)` como *"ya existente en el núcleo,
referencia"*. Verificado: **ninguna de las dos existe.**

| El spec dice | Lo que hay |
|---|---|
| `estacion` | `estaciones_hidro` — 473 filas, con `geom`, `tramo_id`, umbrales oficiales, `propagacion_dias_*` |
| `observacion` | `niveles_rio` (680.262 filas), `weather_samples` (7,1 M), `alturas_pna`, `pma_subcuenca`… |

No es cosmético: `observacion(estacion_id, variable, valor)` es un modelo genérico
de una sola tabla, y el núcleo tiene **una tabla por naturaleza de medición** a
propósito —una lámina areal no tiene punto, un pronóstico convive con su
observación en la misma clave, el caudal y la altura comparten fila—. Colapsar eso
en `observacion` perdería distinciones que costaron migraciones enteras.

**Qué hacer:** el módulo no define su modelo de medición. Lee el que hay.

---

## 2. `tramo` choca con `red_vial`, y ésta es LA decisión del documento

El spec propone `tramo(id, ruta, km_desde, km_hasta, nombre_martin, …)` y dice
**"Nunca mostrar tramos pre-cortados"**.

El núcleo tiene `red_vial`: **20.345 tramos fijos de 10 km** anclados al km 0 de
cada ruta, y `CLAUDE.md` es explícito en que `LARGO_TRAMO_KM` no se cambia porque
**destruye todo el histórico por tramo**. Toda la inferencia, la tasa base, el
match geográfico y el backtest viven sobre esa grilla.

Las dos cosas **pueden** convivir, y de hecho deberían: el tramo de Martín es un
objeto de UI con nombre propio que **mapea a N tramos de `red_vial`**. Pero el
spec no lo dice. Si alguien lo implementa literal:

- Las reglas de Martín viven en una geometría y el motor en otra.
- Nunca se pueden comparar, porque no comparten unidad espacial.
- El backtest de §9 se vuelve imposible: no hay forma de cruzar una regla con las
  amenazas que se emitieron sobre ese lugar.

**Es la decisión más importante del spec y está sin tomar.** Recomendación:
`tramo_martin` es una vista con nombre sobre `red_vial`, con una tabla puente
`tramo_martin_tramo`. La UI le muestra "el paso de la 70"; el motor sigue viendo
sus 10 km. Nadie pierde nada.

---

## 3. `base_rate` duplica una señal que ya existe

El motor ya tiene `tasa_base`: eventos históricos **ya cerrados** por tramo, con
su propia regla anti-doble-conteo (cuenta el complemento exacto de los estados que
alimentan la inferencia, para no sumar dos veces la misma evidencia).

El spec agrega `base_rate_num/den` estimado a ojo por Martín. **No es redundante
—una es medición y la otra es prior— pero el spec no dice cuál gana.** Sin eso el
motor va a tener dos números que responden la misma pregunta con distinto valor y
nadie va a saber cuál usó.

Va a hacer falta declararlo igual que se declaró `solo_medicion`: qué parte de una
amenaza es propia y qué parte es relay.

---

## 4. El backtest de §9 "semana 6+" no llega en ese plazo

§10.6 dice que el backtest *"es la única parte del sistema capaz de saber algo que
Martín no sabe"*. Es cierto, y es justamente por eso que hay que decir en qué
estado está.

Corrido hoy, devuelve **`NO CALCULABLE`** por dos motivos de vocabulario cerrado:

- `historia_insuficiente` — exige 42 días de historia de amenazas, hay 9,8.
- `completitud_del_corpus_no_afirmada` — nadie firmó que el catálogo de impactos
  esté completo, así que no se puede distinguir "no pasó" de "no lo registramos".

Y de **367.525 impactos, sólo 2.237 están firmados por un humano.** Promover una
regla de `criterio_martin` a `verificado` necesita verdad de campo sobre **ese**
tramo y **esa** causa, y eso no existe todavía para casi ningún tramo.

**Capturar 20 reglas en 6 semanas es alcanzable. Verificarlas es un horizonte de
meses**, y depende de que alguien firme impactos, no de escribir código. El spec
debería separar esos dos relojes o el gate de C se lee como incumplido cuando en
realidad está esperando datos.

---

## 5. Falta definir cómo se relacionan las reglas de Martín con el motor

El núcleo ya tiene un motor de reglas: `reglas_probabilidad.yaml`, ~18 señales
encendidas y 2 en sombra, con fenómeno, rol, peso, ventana y `version`.

El spec crea un **segundo** sistema de reglas, en tablas. Las preguntas que no
contesta, y sin las cuales se construyen dos cosas que compiten:

- ¿Una regla de Martín es **una señal nueva** del motor, con su peso y su rol?
- ¿O es un **motor paralelo** que emite sus propias alertas al lado?
- Si las dos disparan sobre el mismo tramo, ¿corroboran, compiten, o se suman?
- ¿`criterio_martin` entra al cálculo de probabilidad o sólo al tablero?

El proyecto ya tiene el patrón para esto y es el correcto: **arranca en sombra**
(`correlacion.senales_en_sombra`), se calcula, se persiste y **no decide**, hasta
tener la comparación escrita. Es lo que se acaba de hacer con `rio_relativo`.

---

## 6. El spec asume campo virgen y hay 18 pantallas construidas

§3.1 propone una sesión de inventario de 90 minutos con Martín usando el SINAME.
Correcto. Pero §3.2 y §9 hablan como si la app no existiera: ya hay `/mapa`,
`/cobertura`, `/amenazas`, `/amenazas/[id]`, `/fuentes`, `/carga`, `/metricas`,
`/revision`, `/laboratorio`, `/explorador-3d` y ocho más.

**La Fase A puede estar mucho más cerca de lo que el spec cree.** El inventario
debería correrse contra lo que ya hay, no contra cero: la pregunta no es "qué
construimos" sino "de las 6-8 acciones que hace, cuáles ya están y cuáles faltan".

Además, §7 ("Lo que me enseñaste") y §5.4 (vista de cobertura) se parecen mucho a
`/revision` y `/cobertura`. Puede que sean extensiones, no pantallas nuevas.

---

## 7. El enum de capas de §4.2 no coincide con lo que hay

`mostrar_capa` declara 8 capas. Mapeo real:

| Capa del spec | Dónde vive hoy |
|---|---|
| `nivel_rio` | `niveles_rio` + `estaciones_hidro` ✅ |
| `caudal_rio` | `niveles_rio.caudal_m3s` — **sólo 21 estaciones**, no 473 |
| `lluvia_acumulada` | `weather_samples`, `ina_pluviometros`, `pma_subcuenca` (tres cosas distintas) |
| `lluvia_pronostico` | `weather_samples` con `es_pronostico` |
| `alertas_smn` | `events` de `smn_alertas` / `smn_cap` |
| `estado_rutas` | `events` ✅ |
| `amenazas_activas` | `amenaza_vigente` ✅ |
| `cortes_historicos` | `eventos_historicos` (24.679) — **pero es corpus de calibración y no entra al motor** |

El prompt de §4.3 ya avisa bien lo del caudal ("no todas tienen curva de aforo").
Está medido: son **21 de 473**. Ese aviso hay que dejarlo tal cual.

---

## 8. Falta el costo

El núcleo extrae **30.856 de 33.693 observaciones (91,6 %) por regla y no por
LLM**, y eso es deliberado: hace que el costo marginal por documento sea
despreciable.

Un chat conversacional con Sonnet en cada consulta más Opus en cada elicitación
cambia esa economía, y el spec no la cuantifica. No es objeción —el chat vale la
pena— pero hay que ponerle número antes, no después, porque el proyecto ya tiene
`config/precios_llm.yaml` y mide costo por corrida.

---

## Veredicto

**El spec es bueno y hay que hacerlo.** Las tres piezas están bien elegidas y los
gates son falsables, que es lo raro en un documento así.

Lo que hay que resolver **antes de escribir código**, en este orden:

1. **`tramo_martin` como vista sobre `red_vial`**, no como grilla paralela (§2).
   Es lo único que no se puede arreglar después.
2. **Declarar la relación con el motor** (§5): recomendación fuerte, que las
   reglas de Martín arranquen **en sombra**, como `rio_relativo`.
3. **Reescribir §2 contra el esquema real** (§1): el módulo lee el modelo de
   medición que hay, no define uno nuevo.
4. **Separar el reloj de captura del de verificación** (§4).
5. Correr el inventario de la Fase A contra las 18 pantallas existentes (§6).

Los puntos 6, 7 y 8 son ajustes de redacción y presupuesto, no de arquitectura.
