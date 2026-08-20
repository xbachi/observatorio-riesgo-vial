# Cómo se lee un briefing hidrológico operativo

Registro de aprendizaje, no de un evento. El caso trabajado es el **Reporte Hidrológico
Semanal del INA, mensaje N° 10467, emitido el 19/08/2026**, más los productos que llegaron con
él. Lo que interesa no es la crecida del Gualeguay: es **qué información decide y cuál es
decorado**, y qué de eso el observatorio hoy ve o no ve. Contexto de los organismos y de la
cascada completa: `mesa_hidroclimatica_nino_2026.md`.

Otra lectura de la misma serie, sobre el fenómeno opuesto (déficit, no exceso):
[`informe_sequia_magyp.md`](informe_sequia_magyp.md).

## 1. Llegaron tres productos y no son el mismo producto

| Producto | Emisor | Emisión / cadencia | Horizonte | Nivel de abstracción INA | Para quién |
|---|---|---|---|---|---|
| Reporte Hidrológico Semanal, "Resumen y perspectiva a 7 días", msg. 10467 | INA – SIyAH-LHi | 19/08/2026; **próximo anunciado: miércoles 26/08** | 7 d, con plazo extendido 7–15 d | 3 a 5 (régimen, peligrosidad, umbral) | operadores, defensa civil |
| Informe Semanal interinstitucional, julio 2026 | Secretaría de Obras Públicas con INA, SMN, ORSEP, AFE, COHIFE, CONAE, OHMC | elaborado 28/07/2026 | 2 semanas (28/07 al 10/08) | 6 (síntesis y decisión) | público y decisión política |
| Mapa "Match QPF INA (COSMO+GFS)" | INA | por corrida | días | 1 (insumo) | modeladores |

Confundirlos es el primer error posible. El informe semanal de julio dice cosas ciertas
—El Niño con 100 % de permanencia, NEA con mayor riesgo de excesos hídricos, embalses del
sistema Uruguay al 89,3 %— y **ninguna de ellas sirve para decidir nada hoy en una sección de
control**. El que decide es el mensaje 10467. El QPF es lo que lo hace posible.

Detalle que conviene no perder: en el informe de julio, la ficha de embalses trae
**"Cuenca superior en Brasil — 0 % — X"**. Eso no es un embalse vacío: es un dato ausente
marcado con una cruz. Un parser que lea 0 y lo guarde como porcentaje inventa una sequía
catastrófica. Es el mismo principio que ya rige en este repo para `NULL` en
`probabilidad_ocurrencia` y en las licencias: **la ausencia no es un cero**.

## 2. Anatomía del mensaje 10467

Dos tablas, y cada una contesta una pregunta distinta.

**Tabla 1 — por sistema hidrológico** (Alto Paraná, Iguazú, eje del Paraguay, Paraná
argentino, Uruguay). Dos columnas: *Situación / dinámica reciente* y *Perspectiva a 7 días y
plazo extendido (7–15 días)*. Es decir: **lo que pasó y lo que viene, separados**, y el
horizonte largo escrito con verbos más blandos ("todavía con probabilidad durante la
transición agosto/septiembre"). Esa separación es la misma de los ejes temporales de la
migración 022: `ocurrido_*` no es `publicado_en` ni es lo que sabemos nosotros.

**Tabla 2 — por sección de control**: cuenca, sección, variable, rango previsto a 7 días y
escenario hidrológico con su tendencia. Es la tabla parseable, y **la unidad de decisión es la
sección de control**: Guairá, Itaipú, Pto. Andresito, Pto. Iguazú, Confluencia, Yacyretá
afluente y efluente, Bahía Negra, Concepción, Pilcomayo, Formosa, Corrientes, Goya, La Paz,
Santa Fe, Rosario, San Javier, Santo Tomé, Paso de los Libres, Concordia, Concepción del
Uruguay, Boca Gualeguaychú.

## 3. Cuatro trampas de lectura, todas presentes en este mensaje

**a. La columna "Rango / Previsión (7 días)" contiene tres cosas distintas.**
- Un rango pronosticado: Guairá `6.500 – 8.900 m³/s`.
- Un valor único, marcado `(Promedio esperado)`: Bahía Negra `3,88 m`.
- **Un rango OBSERVADO, marcado `(Obs. últimos 7 días)`**: Concordia `8,50 – 10,14 m`,
  Concepción del Uruguay `4,20 – 4,98 m`, Boca Gualeguaychú `2,18 – 3,06 m`.

Las tres viven bajo un encabezado que dice "Previsión". Un extractor que trate la columna como
una sola cosa **guarda observación como pronóstico**, y eso no es un error cosmético: destruye
la métrica de anticipación (`ocurrido_desde − primera_vez_visto`) y mete al Brier puntos que no
son predicciones. La distinción vive en un paréntesis de siete caracteres.

**b. La variable cambia de fila en fila.** Arriba caudal en m³/s, abajo altura en m. No son
convertibles sin curva H-Q, y el umbral de alerta está definido en altura.

**c. Régimen y umbral se mezclan en la misma celda.** "Aguas medias altas" es **régimen**
(nivel 3: dónde está el río respecto de su propia historia). "Próximo a alerta", "probable
excedencia alerta", "oscilante en alerta" es **umbral operativo** (nivel 5: qué hay que hacer).
La celda de Concepción del Uruguay dice las dos: `Aguas medias altas (oscilante/probable
excedencia alerta)`. Sólo la segunda mitad autoriza una acción.

**d. El horizonte es doble y el lenguaje lo marca.** A 7 días hay rangos numéricos; a 7–15
días hay probabilidad cualitativa. Tratar las dos con la misma confianza es un error que el
propio documento se cuida de no cometer.

## 4. El caso Gualeguay: qué se afirmó y qué habríamos visto

El aviso, en prosa (no está en la tabla 2 — los tributarios de Entre Ríos llegan sólo como
texto corrido):

> A estar atentos con el río Gualeguay (a partir del 19/8 podría aproximarse o superar el nivel
> de alerta en la sección del balneario de Rosario del Tala, y hay previsión de montos
> abundantes sobre el aporte al tramo inferior a partir del 17/8), arroyo Gualeguaychú y arroyo
> Nogoyá (a partir del 17/8). Es presumible además que el aporte de ambas márgenes sostenga
> oscilante en aguas medias altas al tramo inferior.

Ese párrafo tiene **cuatro piezas y cada una hace un trabajo distinto**: la sección nombrada
(balneario de Rosario del Tala), la ventana con fecha de inicio (a partir del 19/8), la razón
física (montos abundantes sobre el aporte, desde el 17/8) y el hedge explícito ("podría",
"es presumible").

### Qué tenemos, medido contra la base

- La estación existe: **`Gualeguay - Rosario del Tala`** (operador `ina`, código 2203),
  `nivel_alerta_cm = 700`, con serie horaria viva (2.347 registros, último 19/08 20:00).
- Está **a 75 m de `RP39` km 210–220, Entre Ríos** (tramo 12138). El arroyo Nogoyá cae sobre
  **`RN12` km 340–350** (tramo 283). O sea: el aviso hidrológico toca dos tramos reales de
  `red_vial`, uno de ellos una ruta nacional.
- La serie de los últimos días en Rosario del Tala:

| día | mín (cm) | máx (cm) |
|---|---|---|
| 13/08 | 373 | 452 |
| 14/08 | 358 | 421 |
| 15/08 | 350 | 410 |
| 16/08 | 334 | 408 |
| 17/08 | 340 | 415 |
| 18/08 | 383 | 480 |
| 19/08 | 417 | **507** |

El giro está a la vista: bajaba hasta el 16, tocó piso, y el 18–19 arranca a subir. Y aun así,
**el observatorio no habría dicho nada**. La señal `rio_umbral` de `core/probabilidad.py`
dispara sólo con `nivel_cm >= nivel_alerta_cm` (frescura ≤ 72 h, radio 15 km). Con 507 sobre un
alerta de 700 no hay aporte, no hay amenaza, no hay alerta.

**Ésta es la lección central: la variable observable en la sección de control no es la variable
que decide.** Los 193 cm que faltan no los cierra el limnímetro: los cierra el QPF aguas arriba
más la condición antecedente más el tránsito. El INA puede decir "a partir del 19/8" porque
modela el aporte; nosotros sólo podríamos decirlo después de que pasó. La señal
`rio_pronostico` —que existe en el motor y está **apagada** en el YAML hasta validarla— es
exactamente este hueco.

### Lo que sí quedó validado contra un tercero

Nuestros umbrales reproducen las frases del INA sin que nadie los hubiera cotejado antes:

| Sección | `nivel_alerta_cm` nuestro | Lo que dice el briefing | ¿Coincide? |
|---|---|---|---|
| Boca Gualeguaychú | 290 | `2,18 – 3,06 m` · "oscilante/**alerta**" | sí: 3,06 m supera 2,90 |
| Concepción del Uruguay | 530 | `4,20 – 4,98 m` · "**probable excedencia** alerta" | sí: 4,98 roza 5,30 sin superarlo |
| Concordia | 1.100 | `8,50 – 10,14 m` · "**próximo a** alerta" | sí: 10,14 debajo de 11,00 |

Tres de tres. `estaciones_hidro.nivel_alerta_cm` no es una tabla heredada de procedencia
dudosa: reproduce el criterio operativo del organismo que emite el alerta.

## 5. Qué información decide, en orden

De mayor a menor poder de decisión, tal como se ve en este material:

1. **La sección de control nombrada.** Sin sección no hay decisión: "el río Uruguay está alto"
   no manda a nadie a ningún lado; "Boca Gualeguaychú en alerta" sí.
2. **La distancia al umbral y la dirección**, no el valor absoluto. 507 cm no significa nada;
   507 sobre 700 y subiendo, sí.
3. **La fecha de inicio de la ventana.** "A partir del 19/8" es lo que convierte un diagnóstico
   en un aviso anticipable, y es el único campo con el que después se puede medir si sirvió.
4. **La razón física** (aporte aguas arriba desde el 17/8). Es lo que permite falsar el aviso:
   sin razón declarada, un pronóstico que falla no enseña nada.
5. **El rango, nunca el valor central.** El propio documento publica rangos donde puede.
6. **El régimen** (aguas medias altas) como contexto de lectura.

Y lo que **no** decide, aunque ocupe más lugar en los informes: la fase ENOS, la perspectiva
trimestral, el porcentaje de llenado de los embalses, el mapa regional de humedad de suelo.
Todo eso explica *por qué* el sistema está donde está; nada de eso mueve un camión.

## 6. Qué se lleva el observatorio

Nada de esto está implementado; queda anotado con su razón.

1. **Un briefing es un hecho reportado con ventana pronosticada, no una medición.** Si se
   ingiere, cada aviso es una `observation` con `naturaleza_ventana = 'pronosticada'`,
   `ocurrido_desde` = la fecha declarada (19/08), `publicado_en` = la emisión, y la sección de
   control como localidad. Es **material de primera calidad para la métrica de anticipación**:
   fuente oficial, ventana explícita, verificable después contra nuestra propia serie.
2. **`rio_pronostico` sigue siendo el hueco**, y este caso lo demuestra con números en vez de
   con una intuición.
3. **El número de mensaje (10467) es identidad estable** — clave natural para `clave_estable`.
   Y la cadencia no hay que inferirla: el documento la declara al pie ("próximo mensaje
   completo: miércoles 26 de agosto"), que es justo lo que `marcar_vencidos` necesita para no
   cerrar un aviso antes de que la fuente vuelva a hablar.
4. **Los tributarios de Entre Ríos no están en la tabla: están en prosa.** Un extractor que
   sólo parsee la tabla 2 pierde exactamente el aviso que motivó todo esto. Acá el LLM tiene
   trabajo real, y con la regla de siempre: nunca inferir el km, la fecha ni el nivel.
5. **Hallazgo lateral, medido**: Rosario del Tala está **dos veces** en `estaciones_hidro`
   —código `2` ("Rosario del Tala", río GUALEGUAY) y código `2203`
   ("Gualeguay - Rosario del Tala")—, ambas con alerta 700, y la segunda ya está marcada
   `duplicada_de = 2`. Pero la copia canónica **dejó de reportar el 29/04/2026** y la que tiene
   dato vivo es la marcada como duplicada. Peor: la vista `prior_crecida_estacion` **no filtra
   duplicadas**, así que la tasa base de RP39 sale de la copia muerta, que además es la más
   alta de las dos (870 días sobre alerta en 9.094 contra 93 en 2.102 → 9,6 % vs 4,4 %), porque
   cuando dos estaciones alcanzan el mismo tramo el desempate es "gana la de mayor tasa". No es
   un dato erróneo: es un desempate que, ante una sección duplicada, **elige sistemáticamente
   la versión más alarmista**. Vale revisarlo aparte.
