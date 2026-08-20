# El informe mensual de sequía, y por qué no es una fuente vial

Tercera lectura de material operativo, después de `mesa_hidroclimatica_nino_2026.md` y
`briefing_hidrologico_ina.md`. El documento es el **Informe de Sequía de junio de 2026**, del
monitoreo de sequías meteorológicas y agropecuarias de Argentina: una **mesa interinstitucional
de especialistas** que trabaja con el *Protocolo interinstitucional de gestión de información
ante la amenaza de sequías* (`magyp.gob.ar/sitio/areas/d_eda/sequia/2022_protocolo_sequias.pdf`),
combinando observaciones de expertos en campo con índices.

## 1. Veredicto primero: no abrir la fuente

Una sequía no corta una ruta. El informe mide superficie afectada, stock bovino, hectáreas de
cultivo y hogares — ninguno de esos es un efecto vial, y el propio documento aclara que
"pretende identificar áreas con **probable afectación**, y su impacto concreto dependerá del
sistema productivo, el manejo predial, la infraestructura disponible". Es mensual, regional y
retrospectivo: los tres atributos que lo descalifican para ventanas de 6 a 168 horas.

**Pero no es material perdido**, por dos razones distintas: enseña cómo se escribe una
definición que un tercero puede recomputar (§2), y su lectura obligó a medir dos cosas nuestras
que estaban mal documentadas (§3).

## 2. Qué enseña

**a. Un criterio de duración publicado y reproducible.** Textual: *"para el cálculo de la
duración se computan los meses consecutivos con una afectación mayor o igual al 10 % del área
total de cada región en categoría leve, o cualquier porcentaje de área en categorías moderada o
severa"*. Umbral, unidad, denominador y la asimetría entre categorías, todo en una oración.
Cualquiera con los mismos mapas llega al mismo "2 meses" de Patagonia. Ese es el estándar
contra el cual nuestras propias definiciones —qué cuenta como amenaza activa, cuándo vence un
evento— deberían poder medirse.

**b. Cada número viene con su regla de cálculo y su exclusión declarada.** Las hectáreas de
cultivo afectadas salen "mediante el cruce entre el área en sequía moderada y severa y las
categorías regular, mala y muy mala informadas por los delegados del SAGYP"; los hogares "no
contemplan capitales de provincias ni distritales" y se calculan "exclusivamente en casos de
área afectada por categoría severa". O sea: **el impacto es una inferencia declarada, no una
medición**, y el emisor lo dice. Es exactamente la disciplina que sostiene la tabla `impactos`
y el Brier de `core/backtest.py`.

**c. Un cero con regla no es un cero.** El informe publica **0 hectáreas de cultivo afectadas**.
Eso no significa "no hubo daño": significa que el cruce del punto (b) no arrojó superficie.
Leído sin la regla, ese 0 es una afirmación sobre el mundo; leído con ella, es una afirmación
sobre un procedimiento. Misma advertencia que el "0 % — X" de la cuenca superior en Brasil en el
informe de julio (ver `briefing_hidrologico_ina.md` §1), y misma regla que ya rige acá: la
ausencia no es un cero.

**d. Cuarta regionalización del mismo país.** El informe usa NOA, NEA, Centro, Cuyo y
Patagonia — cinco regiones que no son las 8 del SMN (`config/umbrales_smn.yaml`), ni las 168
zonas del SMN (`zonas_smn`), ni las 24 provincias (`provincias`). Cada organismo trae la suya y
ninguna es convertible a otra sin perder información. Un "según la región" en cualquier
documento nuestro tiene que decir **la región de quién**.

**e. Declara de qué depende su calidad.** Cierra con: *"la red de estaciones del SMN y la
continuidad de sus observaciones son fundamentales para garantizar la calidad de los índices e
indicadores de monitoreo"*. Un producto que nombra su propia dependencia crítica. El equivalente
nuestro es el scheduler supervisado y `tiepre`, cuyo archivo se borra al día siguiente.

## 3. Lo que la lectura obligó a medir

**a. Llega tarde por construcción, y nuestro propio dato ya lo contradice.** El informe es de
junio y llegó el 19/08. Al 18/08, el percentil del índice de precipitación antecedente que
ingerimos de CONAE da **85,5 en Cuyo y 78,3 en Patagonia** (promedio de celda, provincias del
IGN): por encima de la mediana histórica, o sea húmedo. No es que el informe esté mal — describe
un mes que ya pasó, y agosto trajo lluvia y nieve en cordillera y Patagonia. Es la demostración
de que un producto mensual no se puede leer como estado presente.

**b. Hueco de cobertura, y justo donde el informe apunta.** Sobre las 2.163 celdas con condición
antecedente, la **humedad de suelo (percentil) tiene 0 % de cobertura en Patagonia (637 celdas)
y 0 % en Cuyo (222)**, contra 47,8 % en el resto del país. El API sí las cubre; lo que falta es
la familia de humedad. Encaja con lo que ya advierte `sources/conae/fuente.py`: GeoServer
**omite en silencio** las capas cuyo bbox no cubre el punto — no devuelve un hueco, devuelve una
lista más corta. Las dos regiones que el informe declara en sequía son exactamente las dos donde
no tenemos el indicador de humedad. Vale revisar el bbox de las capas `DSS_*`.

**c. No es una esquina del país.** Patagonia son **3.674 tramos de `red_vial` (18,1 %)** y Cuyo
**2.755 (13,5 %)**: entre las dos, **31,6 % de la red**. Si algún día la sequía importa para
algo vial, importa sobre un tercio del país.

**d. Corrección al YAML: el modulador de condición antecedente ya está vivo.**
`config/reglas_probabilidad.yaml` dice, en el bloque `precipitacion_antecedente`, que "la tabla
`condicion_antecedente` está VACÍA (la fuente `conae` la está terminando otro agente)" y que el
modulador "sale como `sin_dato` y factor 1,00". **Eso ya no es cierto**: la tabla tiene 4.308
filas (15 al 18/08) y la vista `condicion_antecedente_por_tramo` cubre **20.282 de 20.345
tramos con `dias_atraso = 1`**, dentro del `dias_atraso_max: 3`. El modulador está actuando sobre
el 99,7 % de la red y el comentario dice lo contrario. Hay que actualizar esa nota antes de que
alguien depure un factor creyendo que está neutro.

**e. El lado seco ya está bien resuelto, y conviene saberlo.** La curva del modulador es
`[[20, 0.85], [50, 1.00], [80, 1.15], [95, 1.30]]`: un suelo seco **baja** la probabilidad de
`lluvia` y `crecida`, porque la primera lluvia se absorbe. Es el reverso exacto del caso
Gualeguay, y ya está modelado. La sequía, para un observatorio vial, entra por acá — como
atenuador de inundación — y no como amenaza propia.

**f. La cadena sequía → fuego → ruta también está cerrada, y documentada.** El motor tiene el
fenómeno `fuego` con dos señales (`indice_fuego` por FWI, `foco_calor` por VIIRS-FIRMS a 20 km,
que es distancia de pluma y no de fuego) y el modulador `humo_observado` sobre el
`estado_tiempo` de las estaciones del SMN, con la regla de que **un foco de calor no emite
evento hasta que la visibilidad observada lo confirme** (migración 050). Y del lado del hecho
reportado: los incendios del SNMF entran como `tipo = otro` a propósito —`tipo_evento` describe
el **efecto vial** y la capa no publica ninguno— con `fenomeno_por_fuente_evento: snmf → fuego`
para que el mismo incendio no se cuente tres veces contra el foco y el índice. Verificado en
base: los 77 eventos de `snmf` (75 vencidos, 2 activos) están todos como `otro`, que es lo
esperado, no un defecto.

## 4. Qué se lleva el observatorio

1. **No abrir fuente.** El informe no entra al pipeline ni como medición ni como hecho.
2. **Revisar el bbox de las capas de humedad de CONAE** (§3b): 0 % de cobertura en Patagonia y
   Cuyo es un hueco silencioso, del tipo que la propia fuente advierte que GeoServer produce.
3. **Actualizar el comentario de `precipitacion_antecedente` en el YAML** (§3d): declara vacío
   algo que cubre el 99,7 % de la red.
4. **Adoptar el estándar de definición del §2a** cuando se escriba qué cuenta como amenaza
   activa: umbral, unidad, denominador y asimetría entre categorías, en una oración recomputable
   por un tercero.
5. **Al escribir "según la región", decir la región de quién** (§2d).
