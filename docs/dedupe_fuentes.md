# Deduplicación entre las bases históricas A, B y C

Entregable 0. **Análisis, no código.** Ninguna de estas reglas está implementada;
el adapter (`ingest/adapters/eventos_historicos.py`) no existe todavía y no debe
escribirse hasta que este documento esté aprobado.

Medido el **2026-08-24** con scripts efímeros sobre los archivos originales. Todo
número de acá salió de una corrida; ninguno está estimado ni copiado del prompt.

| | archivo | filas | período | geometría |
|---|---|---|---|---|
| **A** | `010117-19 Base de Datos - Eventos Sinagir.xlsx` | 1.331 | 2016-10-19 → 2019-07-31 | punto real, 1.179 filas (88,6 %) |
| **B** | `Eventos2022 (2).kmz` | 15.174 | 1970-01-02 → 2022-11-14 | centroide de localidad, 100 % |
| **C** | `Base_Eventos_hist_base.xls` | 16.052 | 1970-01-02 → 2016-01-25 | ninguna |

---

## 1. Hallazgo que cambia los números de partida: la fuente C tiene mojibake

**Antes de discutir claves.** La fuente C perdió todos sus caracteres acentuados
en algún export previo: están reemplazados por un signo de pregunta literal.
B no tiene un solo caso.

Confirmado a nivel de bytes: el workbook es **utf_16_le / codepage 1200** y el
`?` es un **`0x3F` literal** en el archivo — `Metán` está guardado como
`b'Met?n'`. **No es recuperable por encoding**: el byte original se perdió, no
está mal interpretado.

| columna de C | filas con `?` | % |
|---|---|---|
| `Efdanos` | 5.183 | 32,3 % |
| `Observ` | 2.363 | 14,7 % |
| `SitiosAfec` | 784 | 4,9 % |
| `Nombre` | 719 | 4,5 % |
| `Departamen` | 522 | 3,3 % |
| `Causa` | 161 | 1,0 % |
| `Provincia` | 0 | 0 % |

`BENITO JU?REZ`, `OLAVARR?A`, `BOL?VAR`, `EXALTACI?N DE LA CRUZ`. **Normalizar
sin acentos NO lo arregla**: quitarle el acento a `JUÁREZ` da `JUAREZ`, pero
`JU?REZ` sigue siendo distinto de `JUAREZ`. Por eso la clave ya probada los
cuenta como departamentos que no existen en B, y los eventos que hay debajo
salen listados como exclusivos de C cuando no lo son.

### 1.1 La corrupción es 1:1, y eso decide dónde se repara y dónde no

Un `?` es exactamente un carácter no-ASCII perdido. En castellano ese conjunto
es **cerrado**: `á é í ó ú ñ ü º ª`. De ahí salen dos tratamientos distintos, y
la diferencia es si el campo es un conjunto cerrado o abierto.

**Departamentos → se reparan.** Son un conjunto cerrado y conocido (los de B, el
INDEC). Reparación determinista y auditable, no fuzzy: tratar `?` como comodín de
UN carácter y buscar, **dentro de la misma provincia**, los departamentos de B de
igual longitud que casen posición por posición. Se acepta sólo si el candidato es
**único**.

- 37 pares `(provincia, departamento)` con `?` evaluados → **34 reparados**
  (candidato único), 503 filas de C.
- **3 no reparados** por cero candidatos, y es la falla segura: `SALLIQUELÓ`
  (Buenos Aires, 5 filas), `GAIMÁN` (Chubut, 7), `MARACÓ` (La Pampa, 7). Esos
  departamentos no existen en B con ningún nombre, así que no hay nada que
  reparar y siguen contando como exclusivos de C.
- No se usó `difflib` ni umbral de similitud: un comodín de longitud fija con
  candidato único se verifica a ojo, un ratio de 0,80 no.

**Texto libre → NO se repara.** `Observ` y `Efdaños` son campo abierto: reparar
el 32,3 % de un campo abierto para después buscarle patrones agrega invención
donde alcanza con relajar el matcher. Regla para el Entregable 2: el regex se
hace **tolerante al comodín** — `INTERRUPCI[?Ó]N`, `RUTA NACIONAL N[?°º]`,
`CIRCULACI[?Ó]N` — y el texto se ingiere tal como vino. La reparación por
candidato único queda **sólo para departamentos**.

### 1.2 La dirección del error no es simétrica

Los 352 movimientos van **todos hacia fusionar**, y las dos equivocaciones
posibles no cuestan lo mismo:

- una **fusión falsa borra un evento en silencio y para siempre** — nadie lo va a
  buscar porque nadie sabe que existía;
- una **separación falsa deja un duplicado visible** — molesta, se encuentra
  después, se arregla.

Por eso la reparación exige candidato único y por eso los 34 pares van listados
acá abajo para revisión visual, en vez de resumidos en un porcentaje. También en
`docs/dedupe_reparaciones.csv`.

| provincia | nombre en C | reparado a | filas de C |
|---|---|---|---|
| Buenos Aires | `BENITO JU?REZ` | Benito Juárez | 2 |
| Buenos Aires | `BOL?VAR` | Bolívar | 18 |
| Buenos Aires | `CAPIT?N SARMIENTO` | Capitán Sarmiento | 3 |
| Buenos Aires | `EXALTACI?N DE LA CRUZ` | Exaltación de la Cruz | 4 |
| Buenos Aires | `GENERAL RODR?GUEZ` | General Rodríguez | 10 |
| Buenos Aires | `GUAMIN?` | Guaminí | 6 |
| Buenos Aires | `OLAVARR?A` | Olavarría | 8 |
| Buenos Aires | `PEHUAJ?` | Pehuajó | 26 |
| Buenos Aires | `PRESIDENTE PER?N` | Presidente Perón | 3 |
| Buenos Aires | `SAN ANDR?S DE GILES` | San Andrés de Giles | 2 |
| Buenos Aires | `TAPALQU?` | Tapalqué | 8 |
| Chubut | `M?RTIRES` | Mártires | 6 |
| Córdoba | `JU?REZ CELMAN` | Juárez Celman | 25 |
| Córdoba | `MARCOS JU?REZ` | Marcos Juárez | 34 |
| Corrientes | `SAN COSM?` | San Cosme | 29 |
| Entre Ríos | `FEDERACI?N` | Federación | 17 |
| Entre Ríos | `NOGOY?` | Nogoyá | 13 |
| Formosa | `RAM?N LISTA` | Ramón Lista | 37 |
| Jujuy | `PALPAL?` | Palpalá | 22 |
| La Pampa | `ATREUC?` | Atreucó | 4 |
| La Pampa | `CHAPALEUF?` | Chapaleufú | 4 |
| Misiones | `AP?STOLES` | Apóstoles | 26 |
| Misiones | `GUARAN?` | Guaraní | 12 |
| Neuquén | `?ORQU?N` | Ñorquín | 26 |
| Neuquén | `A?ELO` | Añelo | 2 |
| Neuquén | `CAT?N LIL` | Catán Lil | 26 |
| Neuquén | `LONCOPU?` | Loncopué | 27 |
| Río Negro | `?ORQUINCO` | Ñorquinco | 7 |
| Salta | `MET?N` | Metán | 17 |
| San Juan | `VALLE F?RTIL` | Valle Fértil | 7 |
| Santa Cruz | `G?ER AIKE` | Güer Aike | 39 |
| Santiago del Estero | `GUASAY?N` | Guasayán | 4 |
| Santiago del Estero | `JIM?NEZ` | Jiménez | 4 |
| Tucumán | `BURRUYAC?` | Burruyacú | 25 |

Dos vale la pena mirarlos: `?ORQU?N` → **Ñorquín** y `?ORQUINCO` → **Ñorquinco**
tienen el `?` en la primera posición (la `Ñ`), y `?ORQU?N` tiene dos. El comodín
los resolvió igual porque el candidato seguía siendo único dentro de Neuquén y
Río Negro.

Efecto sobre el solape B↔C:

| | en ambos | solo B | solo C |
|---|---|---|---|
| sin reparar | 10.218 | 903 | 2.016 |
| **reparado** | **10.570** | **551** | **1.663** |

**352 claves cambiaron de lado.** El 39 % de los "exclusivos de B" y el 17,5 % de
los "exclusivos de C" eran el mismo evento con el nombre del departamento roto.
Los 2.017 exclusivos del prompt son en realidad ~1.663.

Impacto que no es de deduplicación y hay que anotar para el Entregable 2: **un
tercio del texto libre de C está corrupto**. Un regex de corte de ruta sobre
`Efdanos` va a fallar en `Ruta Nacional N? 9`, `INTERRUPCI?N`, `CIRCULACI?N`. El
set gold tiene que construirse sabiéndolo, o va a medir encoding y no detección.

---

## 2. La clave de matcheo

### 2.1 La que ya estaba probada, reproducida

`(provincia, departamento, fecha_inicio, clasificación)`, normalizado a
mayúsculas sin acentos: **10.220 en ambos · 905 solo en B · 2.017 solo en C**.
Reproduce el número del prompt al dígito. Es la línea de base contra la que se
mide todo lo demás.

### 2.2 `Codigo` no sirve, y hay que decirlo explícitamente

La tentación obvia es usar `Codigo`, que existe **con el mismo nombre** en B y en
C. **No sirve: la intersección es exactamente 0** — 1.742 códigos distintos en B,
8.184 en C, cero en común. No es que no se solapen los eventos: son **dos
columnas distintas que comparten nombre**.

Forma de `B.Codigo` (15.174 filas):

| forma | filas |
|---|---|
| 11 dígitos | 12.623 |
| vacío | 2.132 |
| `LETRA-AAAA-NNNNN` | 391 |
| otro | 28 |

Los 11 dígitos son el **código INDEC de departamento** (`02` → CABA, `06` →
Buenos Aires, `10` → Catamarca, `14` → Córdoba… verificado contra la moda de
`Provincia_` por prefijo). En C, en cambio, `Codigo` es lo que el prompt dice:
identificador de evento `G-AAAA-NNNNN`, 8.184 distintos sobre 14.801 filas con
valor.

Dos consecuencias:

1. `Codigo` **no puede ser clave de matcheo entre fuentes**. Sí es la clave de
   agrupación **dentro** de C (§5).
2. `B.Codigo` es un regalo aparte: es el **código INDEC de departamento en 12.623
   filas**, o sea la clave de join contra el shapefile del INDEC que el
   Entregable 1 necesita, sin depender de normalizar nombres. Hay que usarlo, y
   reservar el match por nombre para las 2.551 filas restantes.

### 2.3 Variantes evaluadas y su delta

Todas contra la línea de base de §2.1, con la reparación de §1 aplicada.

| clave | en ambos | solo B | solo C | veredicto |
|---|---|---|---|---|
| K1 `prov+depto+fecha+clasificación cruda` | 10.220 | 905 | 2.017 | línea de base |
| K1 + reparación de mojibake | 10.570 | 551 | 1.663 | **propuesta** |
| K2 `prov+depto+fecha+nivel1 canónico` | 10.218 | 903 | 2.016 | −2, no aporta |
| `Codigo` | 0 | 1.742 | 8.184 | inservible (§2.2) |

**K2 no aporta nada, y eso es un resultado, no un fracaso:** significa que B y C
usan el MISMO vocabulario de `Clasificac` con la misma ortografía, así que
canonizar la taxonomía antes de matchear no mueve la aguja. El delta de −2 son
dos colisiones de clave, no dos eventos.

**La clave propuesta es K1 + la reparación de §1**, sin canonizar la taxonomía:
la reparación gana 352 pares y la canonización no gana ninguno.

### 2.4 ¿La clasificación desempata o sobra?

Sobre los 10.154 grupos `(provincia, departamento, fecha)` presentes en las dos
fuentes:

- clasificación **idéntica**: 10.147 (99,9 %)
- **parcialmente** solapada: 7 (0,1 %)
- **disjunta**: 0

O sea: cuando el lugar y la fecha coinciden, la clasificación coincide casi
siempre. La clasificación **no está desempatando nada** — está confirmando. Eso
es bueno (es una validación cruzada gratis de que las dos fuentes describen los
mismos hechos) y a la vez es una advertencia: **si dos fuentes nunca discrepan,
tampoco son independientes**. Se parecen a dos exports del mismo sistema, no a
dos observadores. Ver §6.

---

## 3. Matriz de solapamiento

Claves `(prov, depto, fecha, nivel1 canónico)` distintas, con la reparación
aplicada:

|  | A | B | C |
|---|---|---|---|
| **A** | 720 | 3 | **0** |
| **B** | 3 | 11.121 | 10.570 |
| **C** | 0 | 10.570 | 12.233 |

`A ∩ B ∩ C = 0`.

### 3.1 A está prácticamente aislada, y por dos razones distintas

**A ∩ C = 0 es estructural, no un problema de matcheo.** A empieza el 2016-10-19
y C termina el 2016-01-25: **no hay un solo día en común**. Ninguna clave podría
matchearlas. No hay nada que deduplicar entre A y C, ahora ni nunca.

**A ∩ B = 3 sí es un resultado medido**, y el que sorprende: A y B comparten
casi tres años (2016-10 a 2019-07), y en ese rango B tiene apenas **271 filas de
sus 15.174 (1,8 %)** contra las 1.331 de A. Las tres claves comunes son:

```
CATAMARCA / TINOGASTA            / 2018-02-06 / INUNDACIÓN
CHACO     / COMANDANTE FERNÁNDEZ / 2018-01-20 / INUNDACIÓN
MISIONES  / OBERÁ                / 2018-06-12 / FENÓMENO HIDROMETEOROLÓGICO
```

Esto es el punto 6 de calidad del prompt visto desde otro ángulo: B no es que
tenga otros eventos en 2016-2019, es que **B ya casi no registra nada** en esos
años. A no compite con B: **la reemplaza**. En la práctica el problema de
deduplicación de tres fuentes es un problema de dos (B↔C) más un apéndice
disjunto (A).

### 3.2 Cobertura por quinquenio

Filas por fuente (no claves):

| período | A | B | C |
|---|---|---|---|
| 1970-1974 | 0 | 1.608 | **1.747** |
| 1975-1979 | 0 | 1.231 | **1.295** |
| 1980-1984 | 0 | 1.698 | **1.875** |
| 1985-1989 | 0 | 1.223 | **1.301** |
| 1990-1994 | 0 | 970 | **1.042** |
| 1995-1999 | 0 | 1.001 | **1.043** |
| 2000-2004 | 0 | 2.214 | **2.324** |
| 2005-2009 | 0 | 3.601 | **3.670** |
| 2010-2014 | 0 | 654 | **982** |
| 2015-2019 | **1.331** | 884 | 773 |
| 2020-2024 | 0 | **90** | 0 |

**Corrección a la expectativa del prompt.** El prompt dice "C gana en cobertura
2005-2015". Medido: **C gana en TODOS los quinquenios de 1970 a 2014**, no sólo
en ese tramo. La brecha más grande en términos relativos es 2010-2014 (982 contra
654, +50 %). B sólo gana en 2015-2019 y es la única con datos post-2016.

---

## 4. Regla de precedencia por campo

Cuando dos fuentes describen el mismo evento, quién gana **campo por campo**.
Nunca "gana la fuente X entera": una fuente puede ser la mejor para geometría y
la peor para texto.

### 4.1 Geometría — **A > B > C**, y ninguna sirve para atribuir un tramo

| fuente | qué tiene | `geo_precision` |
|---|---|---|
| A | 1.179/1.331 con lat/lon, **730 puntos únicos** | `punto` |
| B | 15.174/15.174, **2.106 puntos únicos → 7,2 eventos por punto** | `localidad` |
| C | nada | `departamento` |

Corrección a la expectativa del prompt: **B no gana en geometría, gana en
cobertura geométrica**. Es la única con coordenada en el 100 % de las filas, pero
esa coordenada es un centroide de localidad. A tiene menos filas con coordenada
(88,6 %) pero son puntos reales.

Precedencia: **A si tiene lat/lon; si no, B; si no, C.** Y como A∩B = 3, en la
práctica esto casi nunca se ejerce: cada fuente aporta su propia geometría.

**Innegociable, y va también en `docs/ingesta_eventos_historicos.md`:** con
`geo_precision` en `localidad` o `departamento` **no se puede afirmar nada sobre
un tramo de `red_vial`**. Un centroide con 7,2 eventos encima no ubica un corte,
y el radio de 2.000 m de `radio_geom_m` sobre ese punto agarraría cualquier ruta
que pase por el pueblo. Sólo las 1.179 filas de A con `geo_precision = punto`
son candidatas a un match contra `red_vial`, y aun ésas hay que verificarlas.

### 4.2 Fecha — **C > B**, con una salvedad

Las dos parsean al 100 % sin nulos. Empatan. El desempate es que C tiene más
filas en todo el rango compartido (§3.2), así que ante un evento presente en las
dos con fechas distintas (§7), **la fecha de C es la que hay que mirar primero**
— pero no automáticamente: los 34 casos de §7 van a revisión humana.

`FechaFin` no entra en ninguna precedencia: `&lt;Null&gt;` en todas menos 351
filas de B, y el entero `0` en C. Es basura en las dos.

### 4.3 Texto libre — **A > C ≈ B**, con el mojibake pesando

| campo | no vacías | % | largo medio |
|---|---|---|---|
| **A.`Situación`** | 444 | 33,4 % | **145,7** |
| A.`Caracterización` | 1.325 | 99,5 % | 22,5 |
| B.`Efdaños` | 10.842 | 71,5 % | 64,1 |
| C.`Efdanos` | 11.172 | 69,6 % | **68,6** |
| B.`Observ` | 6.517 | 42,9 % | 27,6 |
| C.`Observ` | 6.426 | 40,0 % | 27,5 |
| B.`SitiosAfec` | 8.668 | 57,1 % | 15,2 |
| C.`SitiosAfec` | 8.671 | 54,0 % | 15,3 |
| B.`Causa` | 14.061 | 92,7 % | 9,7 |
| C.`Causa` | 11.114 | 69,2 % | 9,6 |

A gana por calidad, no por volumen: `Situación` está en un tercio de las filas
pero con 145 caracteres de prosa operativa contra los 64 de `Efdaños`. Es el
único campo de las tres fuentes que escribe número de ruta, kilómetro, causa y
desvío en la misma oración.

B y C **empatan en volumen y desempatan por encoding**: los conteos son casi
idénticos (son el mismo texto), pero el de C tiene el 32,3 % de `Efdanos`
corrupto. **Precedencia: A, después B, después C** — al revés que en fecha, y
por el mojibake, no por el contenido.

### 4.4 Clasificación — **empate**, se conserva la de las dos

99,9 % de acuerdo (§2.4). No hay nada que desempatar. Se guardan las etiquetas
originales de cada fuente en `raw` y el canónico se calcula una vez.

### 4.5 Resumen

| campo | gana | por qué |
|---|---|---|
| geometría | A → B → C | punto real > centroide > polígono |
| fecha inicio | C → B | empatan en calidad; C tiene más cobertura |
| fecha fin | ninguna | basura en las tres |
| texto libre | A → B → C | A por prosa operativa; B sobre C por encoding |
| clasificación | empate | 99,9 % de acuerdo |
| código INDEC de depto | B | 12.623 filas lo traen; C y A no |
| duración | A (censurada) | B texto libre, C 63 % en cero |

---

## 5. Agrupación interna de C por `Codigo`

Independiente del matcheo entre fuentes. Medido:

- 16.052 filas, **14.801 con `Codigo`** y 1.251 sin él.
- **8.184 eventos** distintos.
- 1.502 multi-departamento · 459 multi-provincia · máximo **64 departamentos**
  en un solo evento.

Esa es la huella espacial real del evento y hay que preservarla: un evento de 64
departamentos no es 64 eventos, y tampoco es un punto.

**Las 1.251 filas sin `Codigo` no se agrupan ni se descartan**: cada una es su
propio evento, marcada `codigo_ausente: true`. Agruparlas por lugar+fecha sería
inventar una identidad que la fuente no declaró.

Se guardan `n_departamentos` y `n_provincias` como proxy de extensión.

---

## 6. Advertencia sobre independencia (no es burocracia)

`core/confianza.py` da **+0,15 por fuente independiente extra**. Si A, B y C
entran como tres fuentes, un evento presente en B y C cobraría ese bono.

**No hay que dárselo.** La evidencia de que B y C no son independientes:

1. Comparten el vocabulario exacto de `Clasificac`, ortografía incluida.
2. Comparten los mismos nombres de columna (`SitiosAfec`, `Efdaños`/`Efdanos`,
   `MmCaidos`, `FFAA`), con las mismas abreviaturas.
3. Cuando coinciden lugar y fecha, coinciden en clasificación el 99,9 % de las
   veces y **nunca discrepan del todo**.
4. Los conteos de texto libre por campo son casi idénticos (§4.3).

Son dos exports del mismo sistema en dos momentos, no dos observadores. **B y C
cuentan como UNA fuente** a los efectos de confianza. A sí es independiente
(otro vocabulario, otras columnas, otro organismo declarado en `Fuente`), pero
como A∩B = 3 el bono casi nunca se dispara igual.

---

## 7. Casos ambiguos — **sin resolver**, para revisión humana

Mismo `(provincia, departamento, nivel1)`, fecha corrida ±1 o ±2 días, y **sin**
match exacto. Con la reparación de §1 aplicada: **36 filas, 34 casos únicos**.

**No se resuelven automáticamente.** Un desfase de un día puede ser (a) el mismo
evento fechado distinto, (b) dos eventos reales consecutivos —una inundación que
sigue creciendo—, o (c) la diferencia entre "cuándo empezó" y "cuándo se
reportó". Las tres son indistinguibles desde los datos, y elegir una por regla
sería una decisión que después nadie puede auditar.

Reparto: 12 a +1 día · 11 a −1 · 6 a −2 · 5 a +2.
Por nivel1: Inundación 12 · Incendio 8 · Sismo 5 · Fenómeno Hidrometeorológico 4
· Colapso 2 · Actividad Volcánica 2 · Material Peligroso 1.

Lista completa (también en `docs/dedupe_ambiguos.csv`):

| provincia | departamento | fecha en C | desfase | nivel1 | `Codigo` de C |
|---|---|---|---|---|---|
| Neuquén | Loncopué | 1972-05-29 | +2 | Inundación | F-1972-00115 |
| Santa Fe | La Capital | 1973-06-11 | +1 | Inundación | F-1973-00342 |
| Jujuy | Santa Bárbara | 1973-11-20 | −1 | Sismo | A-1973-00003 |
| Santa Fe | 9 de Julio | 1974-05-07 | −2 | Inundación | F-1974-00487 |
| Córdoba | Ischilín | 1981-02-02 | −1 | Inundación | F-1981-00120 |
| Chaco | Mayor Luis J. Fontana | 1981-02-16 | −1 | Inundación | F-1981-00187 |
| Santa Fe | La Capital | 1983-02-26 | +1 | Inundación | F-1983-00425 |
| Santa Fe | La Capital | 1983-06-02 | −1 | Inundación | F-1983-00480 |
| Tucumán | Cruz Alta | 2000-03-10 | −1 | Inundación | F-2000-00032 |
| Córdoba | Punilla | 2001-07-14 | −2 | Incendio | E-2001-00085 |
| San Juan | Calingasta | 2002-12-04 | +1 | Fenómeno Hidromet. | G-2002-00069 |
| Río Negro | Bariloche | 2005-07-26 | +1 | Incendio | *(sin código)* |
| Córdoba | Calamuchita | 2005-10-21 | −2 | Incendio | E-2005-02175 |
| Córdoba | Calamuchita | 2005-10-21 | −2 | Incendio | *(sin código)* |
| Mendoza | General Alvear | 2005-12-19 | +2 | Incendio | *(sin código)* |
| Salta | Gral. José de San Martín | 2006-04-10 | −2 | Inundación | *(sin código)* |
| Santa Fe | La Capital | 2007-03-27 | +2 | Inundación | F-2007-00116 |
| Santa Fe | Rosario | 2007-03-29 | +1 | Inundación | *(sin código)* |
| CABA | CABA | 2007-05-20 | +1 | Material Peligroso | I-2007-00038 |
| CABA | CABA | 2007-05-29 | +2 | Colapso | H-2007-00031 |
| CABA | CABA | 2007-06-14 | +1 | Colapso | H-2007-00053 |
| Chubut | Futaleufú | 2008-02-24 | +1 | Incendio | E-2007-01453 |
| Buenos Aires | Quilmes | 2008-04-10 | +2 | Incendio | E-2007-01516 |
| CABA | CABA | 2008-11-14 | +1 | Fenómeno Hidromet. | D-2008-00169 |
| Corrientes | Itatí | 2011-02-20 | +2 | Inundación | *(sin código)* |
| Chaco | San Fernando | 2013-07-03 | −1 | Inundación | F-2013-3144 |
| Córdoba | Marcos Juárez | 2013-10-31 | +1 | Inundación | *(sin código)* |
| San Juan | Capital | 2015-02-02 | +1 | Sismo | A-2015-3271 |
| Mendoza | La Paz | 2015-02-26 | −1 | Fenómeno Hidromet. | G-2015-2632 |
| Mendoza | Santa Rosa | 2015-02-26 | −1 | Fenómeno Hidromet. | G-2015-2632 |
| Salta | Los Andes | 2015-03-05 | −1 | Sismo | A-2015-2553 |
| San Juan | Calingasta | 2015-03-22 | +1 | Sismo | A-2015-2552 |
| Neuquén | Los Lagos | 2015-04-24 | −1 | Actividad Volcánica | 1111 |
| Neuquén | Lacar | 2015-04-24 | −1 | Actividad Volcánica | 1111 |

Notas de lectura para quien los revise:

- **Los cinco sismos son los más fáciles y los más informativos.** Un sismo tiene
  hora exacta publicada por INPRES; un desfase de un día es un error de fecha en
  una de las dos, no dos sismos. Y como ya ingerimos INPRES (migración 086), se
  pueden resolver **contra un tercero** en vez de por criterio. Empezar por acá.
- **Los dos últimos son un mismo evento** (mismo `Codigo` 1111, Los Lagos y
  Lacar, 2015-04-24, Actividad Volcánica): es la erupción del Calbuco. Muestra
  que un caso ambiguo puede ser multi-departamento, así que la resolución es por
  **evento**, no por fila.
- **Las dos filas de Calamuchita del 2005-10-21** difieren en que una trae
  `Codigo` y la otra no. Es duplicación interna de C, y ya no está fuera de
  alcance: se midió, ver §10.
- **Santa Fe / La Capital aparece cuatro veces** (1973, 1983 ×2, 2007). Es la
  zona de mayor frecuencia de inundación del país; ahí "un día de diferencia" es
  perfectamente compatible con dos eventos reales. Son los menos resolubles.

**Lo que este análisis NO buscó** y hay que decirlo antes de que alguien lea el
34 como "hay 34 ambigüedades": sólo se buscó desfase temporal **entre B y C**,
con lugar y tipo idénticos. No se buscó el mismo evento con el **departamento**
distinto (vecinos limítrofes), ni con el **nivel1** distinto, ni desfases
mayores a 2 días. Esas tres familias existen y no están contadas. La
duplicación **dentro** de cada fuente sí está, en §10.

---

## 8. Duplicados DENTRO de cada fuente

No es lo mismo que el solape entre fuentes y hay que resolverlo antes de
ingestar, no después: infla toda tasa base del Entregable 3, y una vez adentro
cuesta mucho más sacarlo.

Ninguna fuente se identifica por su propia clave técnica: `A.ID` (1.331/1.331),
`B.FID` (15.174/15.174) y `C.GID`/`C.OBJECTID` (16.052/16.052) son únicos por
construcción y **no dicen nada sobre si la fila es un duplicado de contenido**.

### 8.1 Fuente B — 1.147 filas de exceso (7,6 %), el caso más grave

Agrupando por **las 17 columnas de atributo juntas** (localidad, departamento,
provincia, inicio, clasificación, código, evacuados, mm caídos, efectos, FFAA,
causa, observaciones, duración, fecha fin **y las dos coordenadas**):

- 993 grupos con más de una fila
- 2.140 filas involucradas → **1.147 de exceso (7,6 % del archivo)**
- máximo 6 filas idénticas

Son filas **byte a byte iguales en todo lo que describe el hecho**, distinguibles
sólo por `FID`. No hay lectura benigna: no es "el mismo evento en dos
localidades" (la localidad también es igual) ni "dos reportes distintos" (el
texto es igual). Es duplicación en el export.

**Propuesta: colapsar por la 17-upla, conservando el `FID` menor** y guardando
los demás en `raw.fids_duplicados`. Es la única de las tres donde la fusión
automática es segura, justamente porque no hay ninguna diferencia que perder.

### 8.2 Fuente C — 406 de exceso (2,5 %) por fila completa, y una clave que no es la que parece

Por fila completa (16 columnas): 343 grupos, 749 filas, **406 de exceso (2,5 %)**,
máximo 5. Mismo tratamiento que B.

Pero **`(Codigo, provincia, departamento)` NO es la identidad de una fila de C**,
y conviene decirlo porque es la trampa obvia: da 1.519 claves repetidas y 3.026
filas de exceso, un número que invita a colapsar y sería un desastre. De esas
1.519, sólo 356 son copias exactas; **1.163 difieren en algo**. La razón es que
un evento puede tocar varias **localidades** del mismo departamento, y la
localidad vive en `Nombre`.

Con la clave correcta `(Codigo, provincia, departamento, Nombre)` quedan 824
grupos y 1.735 filas de exceso (10,8 %) — que tampoco se colapsan solas, porque
difieren en contenido. Se listan, no se fusionan.

### 8.3 Fuente C — las 1.251 filas sin `Codigo`

Verificado, y descarta una hipótesis que yo había insinuado al mirar el caso
Calamuchita: **no hay filas "cáscara"**. Cero filas tienen `Codigo` y ningún
contenido, y cero filas están vacías del todo. Las 14.801 con código tienen
contenido y las 1.251 sin código también. No es un patrón de registro partido.

Lo que sí hay: **366 de esas 1.251 (29,3 %) tienen un gemelo** con el mismo
`(provincia, departamento, localidad, fecha, clasificación)` que **sí** tiene
`Codigo`. Ésos son los candidatos a duplicado interno, y el par de Calamuchita
del 2005-10-21 es uno de ellos (una fila trae el código, la otra trae el texto
del incendio de 8.500 ha).

**No se fusionan automáticamente**, por la asimetría de §1.2: si el gemelo sin
código fuera un evento distinto del mismo día en la misma localidad, fusionarlo
lo borra sin dejar rastro. Van a la lista de revisión junto con los 34 de §7.

### 8.4 Fuente A — 7 filas de exceso (0,5 %)

**CORREGIDO contra la primera versión de este documento, que decía 11 (0,8 %).**
Ese 11 salió de la clave `(provincia, departamento, localidad, fecha, tipo)`,
que es un SUBCONJUNTO de las 21 columnas de A: colapsaba filas que difieren en
`Asist.`, `Afect.`, `Trabajan`, `Sup. Af. (HA)` o `Fuente`. Firmando la fila
entera son **5 grupos y 7 filas de exceso**. El número autoritativo es 7, que es
el que el adapter escribió.

La lección no es de aritmética: **firmar un subconjunto de columnas fusiona en
silencio filas que difieren en una columna que no miramos**, y es el error caro
de los dos (§1.2). Con la firma parcial la fuente A daba 165 colapsos contra los
7 reales — 158 filas distintas fusionadas sin dejar rastro. La firma va sobre la
fila cruda entera menos su identificador técnico, siempre.

Ojo con la clave por otro motivo: sin `Localidad/Lugar` daría 609 de exceso y
máximo 25, pero eso no es duplicación — es una inundación provincial tocando 25
localidades del mismo departamento el mismo día. La localidad es parte de la
identidad.

Corolario para la fuente C: tiene **dos** identificadores técnicos únicos por
fila (`GID` y `OBJECTID`, 16.052/16.052 cada uno). Dejar `OBJECTID` dentro de la
firma bloquea todo colapso y da **0 duplicados**, que se lee exactamente igual
que "la fuente está limpia".

### 8.5 Resumen

Números finales, ya aplicados por el adapter (`ingest/adapters/eventos_historicos.py`):

| fuente | clave de identidad | grupos | exceso | % | tratamiento |
|---|---|---|---|---|---|
| B | fila cruda entera menos `FID` | 993 | 1.147 | 7,6 % | colapsar (seguro) |
| C | fila cruda entera menos `GID`+`OBJECTID` | 343 | 406 | 2,5 % | colapsar (seguro) |
| A | fila cruda entera menos `ID` | 5 | 7 | 0,5 % | colapsar (seguro) |
| C | sin `Codigo` con gemelo | — | 312 | 1,9 % | **revisión humana** |

Total colapsado automáticamente: **1.560 filas (4,8 % de las 32.557)**.
Total a revisión humana: **345** — 312 gemelos (§8.3) + 33 desfases (§7).

Los 312 y los 33 son MENOS que los 366 y 34 medidos más arriba, y no es una
contradicción: la cola se calcula **después** de colapsar duplicados, así que
las filas que resultaron ser copias exactas ya no generan gemelo ni desfase. Los
366 y los 34 son el diagnóstico sobre los archivos crudos; los 312 y los 33 son
el trabajo que realmente queda.

---

## 9. Dos reglas para el Entregable 3, escritas ahora

Se escriben acá aunque apliquen recién a la calibración, porque para entonces
las decisiones que las hacen necesarias ya van a estar tomadas y olvidadas.

### 9.1 `nivel2_inferido` no se usa para calibrar

Las etiquetas recuperadas del KMZ temático (§ `recuperacion_nivel2` en
`ingest/config/taxonomia_historica.yaml`) se propagaron **por localidad**. Si el
Entregable 3 calibra por localidad sobre esas etiquetas, el modelo aprende la
propagación y no el fenómeno: le estaríamos preguntando si acierta algo que
nosotros mismos rellenamos con la moda de esa localidad.

**E3 las segrega o las reporta aparte.** Nunca mezcladas con el `nivel2`
declarado por la fuente, y nunca en la misma tasa.

Agravante medido: la recuperación **no es muestra aleatoria**. La fracción sin
contraparte va de 0 % (CABA, Tierra del Fuego) y 2,3 % (Neuquén) a 100 %
(Misiones), 58,8 % (Jujuy), 41,7 % (La Pampa) y 27,1 % (Buenos Aires). Cualquier
tasa sobre `nivel2_inferido` sobre-representa la Patagonia y sub-representa el
NEA y la pampa bonaerense.

### 9.2 A no se empalma con B/C en ningún cálculo de tasa base

A tiene **1.331 eventos en 2,75 años**; B tiene **271 en ese mismo rango**. No es
la continuidad de una serie: es otro registro con otro criterio de qué se anota.

La serie real es **C (1970 → 2016-01) + A (2016-10 → 2019-07) + un agujero
(2019-07 → 2022-11, donde sólo hay las 90 filas residuales de B)**.

Tratarlas como una sola serie **inventa un pico en 2016** que es puro cambio de
instrumento. Cualquier tasa base se calcula **por tramo de serie**, con el corte
declarado, o no se calcula.

Esto es el punto 6 de calidad del prompt llevado a su conclusión: el prompt dice
"cualquier tasa base calculada sobre 2016-2022 es inválida". Es más fuerte que
eso — el problema no empieza en 2016, empieza en el empalme.

---

## 10. `merged_from`

```
merged_from: [
  {fuente: "A"|"B"|"C", archivo: <nombre>, fila: <source_row_id>,
   codigo: <Codigo original o null>, aporto: [<campo>, ...]}
]
```

- Una entrada por **fila de origen**, no por fuente: un evento de C con 64
  departamentos deja 64 entradas y ahí se ve por qué su footprint es tan grande.
- `aporto` lista qué campos del evento final vinieron de esa fila, según §4. Sin
  esto, `merged_from` dice quién estuvo pero no quién ganó, y la pregunta real
  seis meses después es la segunda.
- Se escribe **siempre**, incluso con una sola fuente. Un `merged_from` de
  longitud 1 es información: dice que nadie corroboró.
- Es lo que permite recalcular §6: contar fuentes **distintas** en `merged_from`
  y aplicarle la regla de que B y C valen por una.

---

## 11. Qué queda decidido y qué no

**Decidido (si se aprueba este documento):**

1. Clave K1 + reparación de mojibake por comodín (§1, §2.3).
2. `Codigo` no matchea entre fuentes; sí agrupa dentro de C (§2.2, §5).
3. `B.Codigo` de 11 dígitos es el código INDEC de departamento y es la vía
   preferente de join contra el shapefile (§2.2).
4. Precedencia por campo de §4.5.
5. B y C cuentan como una sola fuente para confianza (§6).
6. `merged_from` con `aporto` por campo (§10).
7. Colapso automático de 1.564 filas duplicadas dentro de cada fuente (§8.5).
8. Las dos reglas del Entregable 3 (§9).
9. El texto libre de C no se repara; el regex del Entregable 2 va con comodín (§1.1).

**Sin decidir, a resolver por humano:**

1. Los 34 casos de §7 — empezando por los 5 sismos contra INPRES.
2. Los 366 gemelos sin `Codigo` de C (§8.3). Son el grueso de la revisión.
3. Las tres familias de ambigüedad que ni siquiera se buscaron (§7, último
   párrafo). Decidir si se buscan antes del Entregable 1 o después.

**Gate: el Entregable 1 no arranca sin aprobación de esto.**
