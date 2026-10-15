# Fuente: Vialidad Nacional — Estado de Rutas

**Veredicto: IMPLEMENTAR.** Clave: `vialidad_nacional`. Categoría de confianza: `oficial`.

Fecha de investigación y verificación: 2026-08-15 (`curl -sSL`, HTTP 200, 205.432 bytes).

## URL

La página pública `https://www.argentina.gob.ar/transporte/vialidad-nacional/estado-de-rutas`
no trae la tabla en el HTML: la arma en el navegador con el widget **ponchoTable**, que lee una
**Google Sheet pública**.

```
idSpread   = 17AqjqeNvM4nG6cOUsUFKFaKXMiNmztYfzHIxeM9FcXk
hojaNombre = tablavisible
```

Se ingiere el CSV directo, **sin API key y sin OAuth** (la hoja es pública):

```
https://docs.google.com/spreadsheets/d/17AqjqeNvM4nG6cOUsUFKFaKXMiNmztYfzHIxeM9FcXk/gviz/tq?tqx=out:csv&sheet=tablavisible
```

**Un solo request por corrida** devuelve el país entero. Es la fuente oficial más barata del proyecto:
1 GET, sin cuota, sin login.

## Formato del CSV

- **Fila 1**: claves de columna (las que usa el código).
- **Fila 2**: títulos legibles para el humano (se descartan).
- **Fila 3 en adelante**: datos, un tramo por fila.
- Hay ~16 columnas vacías al final de cada fila (artefacto del gviz). Se ignoran.
- Encoding UTF-8. Las columnas se leen **por clave**, nunca por posición.

| Clave (fila 1) | Título (fila 2) | Contenido |
|---|---|---|
| `filtro-provincia` | Provincia | `Buenos Aires`, `Santa Fe`, … |
| `filtro-ruta` | Ruta | número o designación pelada: `3`, `145`, `A012`, `1S40` |
| `filtro-tramo` | Tramo | `CABA - Cañuelas`, `Emp. RN N° 33 - Emp. RN N° 22` |
| `estado` | Estado | **HTML**: `<span class='label bg-verdin'>HABILITADA</span>` |
| `calzada` | Calzada | `PAVIMENTO`, `RIPIO`, … |
| `extension` | Km | **longitud del tramo en km, NO progresiva**. Inútil como `km_desde`/`km_hasta`. |
| `conoce-mas` | Conocé más | HTML con link al tarifario de peajes. Se descarta. |
| `observaciones` | Observaciones | **texto libre**, a veces vacío, a veces varios párrafos |
| `actualizado` | Actualizado | `14/8/2026 09:00` — hora ART, formato `d/m/yyyy HH:MM` |

## Contrato del servicio: encabezado esperado

`filas_del_csv` exige que la fila 1 traiga **exactamente** este conjunto de claves (las
columnas vacías del final, artefacto del gviz, no cuentan ni para "falta" ni para "sobra"):

```
filtro-provincia, filtro-ruta, filtro-tramo, estado, calzada, extension,
conoce-mas, observaciones, actualizado
```

Si falta o sobra una clave, se levanta `ErrorVialidadNacional("drift de esquema: faltan […] /
nuevas […]")` **antes** de llamar al LLM: no tiene sentido gastar un token clasificando un
sheet cuya forma cambió. Antes esto sólo miraba `filtro-provincia` (el único caso visto era
el gviz devolviendo HTML de login en vez de CSV); exigir el conjunto completo detecta además
que Vialidad Nacional agregue o saque una columna sin cerrar la hoja — el síntoma anterior era
silencioso: una clave nueva se ignoraba y una clave perdida devolvía `None` en cada
`tramo.get(clave)`, y nadie se enteraba hasta notar el hueco en el dashboard.

La excepción se levanta dentro de `extraer()` (no en `descargar()`, que guarda el crudo igual
aunque el parseo falle) y cae en la DLQ de `parse_failures` (migración 079, ver `core/dlq.py`):
el `raw_document` queda guardado y el fallo se puede reprocesar con `cli.py reprocess` una vez
que alguien actualice `CABECERA_ESPERADA` en `fuente.py` para la forma nueva.

## Conteos verificados (corrida 2026-08-15)

- **660 tramos** (las notas previas hablaban de 682; el sheet varía día a día).
- `estado`: **HABILITADA 646**, **CORTE TOTAL 8**, **RESTRINGIDA 4**, **CORTE PARCIAL 2**.
- **23 provincias**, todas ingeridas. Las más pobladas de tramos: Buenos Aires 68, Santa Fe 39,
  Córdoba 38, La Pampa 38.
- `actualizado` más frecuente: `14/8/2026 09:00` (127 tramos), `15/8/2026 08:00` (46).

## Frecuencia

Actualización **~diaria alrededor de las 09:00 ART**, por tramo (cada distrito carga lo suyo, así que
conviven varias marcas de `actualizado` en el mismo sheet). Un tramo puede quedar días sin tocar.
`frecuencia_minutos` = 30 en `sources` (el request es gratis; el `contenido_hash` del runner evita
reprocesar cuando el sheet no cambió).

## Cobertura: todo el país

**No hay filtro por provincia.** El sheet trae las 23 provincias y se ingieren todas: el observatorio
es nacional. Hasta 2026-08-15 existía una constante `PROVINCIAS_INTERES`
(`Buenos Aires, Santa Fe, Córdoba, La Pampa`) que descartaba ~72 % de los tramos y, lo importante,
**la mayoría de los cortes reales** (los pasos cordilleranos de Mendoza, San Juan y la Patagonia).
Se eliminó junto con el `continue` que la aplicaba.

El `DocumentoCrudo` siempre guardó **el CSV completo del país** (el crudo nunca se filtró), así que
los crudos históricos se recuperaron con `cli.py reprocess --raw-document <id>`, sin una sola
descarga nueva.

## Reglas de extracción

### Paso 1 — reglas (`extraido_por='regla'`, `confianza_extraccion=0.9`)

Sólo se generan observaciones para tramos con **estado ≠ HABILITADA**:

| `estado` | `tipo` | `severidad` |
|---|---|---|
| `CORTE TOTAL` | `corte_total` | `alta` |
| `CORTE PARCIAL` | `corte_parcial` | `media` |
| `RESTRINGIDA` | `restriccion_vehicular` | `media` |
| cualquier otro valor no vacío | `otro` | `baja` (+ log `WARNING`, es un valor nuevo del vocabulario) |
| `HABILITADA` / vacío | — | no genera observación |

Mapeo de campos:

- `ruta` = `_ruta_vialidad_nacional(filtro-ruta)` → `3` ⇒ `RN3`, pero `A012` ⇒ **`A012`** y
  `1S40` ⇒ **`1S40`**, sin prefijo. Ver abajo: la columna no siempre es una ruta numerada.
- `jurisdiccion` = `'nacional'` (siempre: es la red nacional).
- `provincia` = `filtro-provincia`; `localidad` = `filtro-tramo`.
- `descripcion_original` = `"<tramo> — <estado>: <observaciones>"`.
- `vigencia_desde` = `actualizado` parseado como ART (`d/m/Y H:M`); `vigencia_hasta` = `None`.
- `id_externo` = `"<provincia>|<ruta>|<tramo>"` (el sheet no trae id propio; esta tripla es estable).
- `geom` = `None`. **El sheet no da coordenadas y no se geocodifica.**

### La columna `Ruta` no siempre es una ruta nacional numerada

Trae además **accesos** (`A005`), **variantes** (`1V09`, `V143`, `1S40`) y **complementarias**
(`24CA`): códigos que **DNV numera SIN el prefijo `RN`**, y así los guarda `mojones_km` —y por lo
tanto `red_vial`— tal cual: `A002`…`A015`, `1V03`…`1V66`, `V143`, `1S40`, `24CA`/`24CB`/`24CJ`. Son
**22 rutas, todas con `km_oficial = true`**, o sea justamente las que sí admiten refuerzo por
progresiva.

Hasta el 2026-08-17 este scraper armaba `f"RN{columna}"` a ciegas y producía `RNA005`, `RNA012` y
`RN1S40`, nombres que no existen en `red_vial`. **No era una laguna de `core.geo.normalizar_ruta`**:
esa función ya devuelve `A005` intacto (su fallback coincide con la convención de DNV). Era este
scraper mintiéndole sobre qué prefijo correspondía, y por eso el arreglo vive acá y no ahí.
`dnv_obras` nunca tuvo el defecto porque nunca antepone nada.

Qué NO arregla, medido: los eventos afectados **siguen sin matchear**, porque ninguna de sus
observaciones trae `km_desde` (ver la sección siguiente: el sheet no publica progresiva) y la fuente
no geocodifica. Ése es otro hueco y no se tapa infiriéndolo. Lo que cambia es que el nombre deja de
ser un string inexistente y pasa a ser el real, con tramos de km oficial esperando la primera vez que
el corte se reporte con progresiva.

El sheet no es prolijo con estos códigos: el mismo acceso aparece con guion (`A-001`, `A-017`) y en
minúscula (`1v09`) en distintas filas, así que se limpia todo signo antes de reconocerlo.

**Lo que se dejó deliberadamente afuera**, porque no se puede establecer la identidad con certeza y
adivinarla sería inventar una equivalencia (mismo criterio que el `E-98`/`RPE57` rechazado en
`4730ee3`):

- `A017` y `A019` — el código es correcto pero **no están cargadas en `mojones_km`**. Siguen sin
  matchear por nombre: es hueco de `red_vial`, no de nombre.
- `Compl A`, `Compl B`, `Compl I`, `Compl J`, `Compl K` — complementaria sin ruta padre; no hay forma
  de saber a cuál de las del país corresponde.
- `IV66`, `1V65`, `1V143`, `4V09` — probables errores de tipeo de la propia planilla.
- Nombres propios (`Au. Riccheri`, `Ex 34`, `S/N`, `Región XII - Chile`): no son códigos DNV.

### Kilómetros y sentido

**No hay km de progresiva en ninguna columna** (`extension` es la longitud del tramo, no el km).
Los km se sacan sólo de `observaciones`, con regex conservadora:

- rango: `km 95 al km 107`, `kilómetro 40 a 55` ⇒ `km_desde=95`, `km_hasta=107`
- suelto: `kilómetro 692` ⇒ `km_desde = km_hasta = 692`
- **si no aparece ningún km, ambos quedan en `None`.** Nunca se infiere (ver `CLAUDE.md`).

`sentido`: regex `SENTIDO (ASCENDENTE|DESCENDENTE|AMBOS)` sobre `observaciones`; si no aparece,
`desconocido`.

### Paso 2 — LLM (Sonnet `claude-sonnet-4-6`, prompt `prompts/extraer_evento.md`)

Se usa **sólo sobre el campo `observaciones`** y sólo cuando tiene texto libre de más de
`MIN_CHARS_LLM` (40) caracteres. Dos usos:

1. **Enriquecer** las observaciones de reglas (tramos no HABILITADA): completa `causa`, `km_desde`,
   `km_hasta`, `sentido` y `vigencia_hasta` si el texto los trae. El resultado del LLM **no pisa** lo
   que la regla ya extrajo: sólo rellena campos que quedaron en `None` (o `sentido = desconocido`).
   Si aportó algo ⇒ `extraido_por='llm'` y `modelo_llm='claude-sonnet-4-6'`.
   **`vigencia_hasta` pasa además por `vigencia_hasta_confiable`**: se acepta sólo si cae entre
   un día antes de la publicación del parte y `HORIZONTE_VIGENCIA_DIAS` (90) después. Es el único
   campo que decide si el evento sigue `activo` — `core/dedup.marcar_vencidos` aplica la regla de
   las 6 h sin reporte **sólo cuando es NULL** — y el LLM de esta fuente recibe *sólo el texto del
   tramo*, sin la fecha del parte, así que cualquier fecha absoluta que devuelva es una conjetura
   (empezando por el año). Fuera de rango se loguea y queda `NULL`, que es el comportamiento
   correcto: el evento vive mientras la fuente lo siga reportando.
2. **Confirmar eventos escondidos en tramos HABILITADA**: si `observaciones` menciona palabras clave
   fuertes (`corte`, `intransitable`, `anegad`, `restricci`, `desvío`/`desvio`, `obra`) se le pregunta
   al LLM. Sólo si el LLM devuelve al menos una observación se genera una observación
   `obra` (si el LLM dice `obra`) u `otro`, con `extraido_por='llm'`.
   **`banquina` NO es palabra clave** (aparece en casi todos los tramos de Santa Fe como
   "corte de pasto en banquinas", que no es un evento vial).
   Frases excluidas explícitamente aunque contengan una clave: `corte de pasto`, `corte de malezas`,
   `corte de yuyos` (mantenimiento de rutina, 11 tramos de Santa Fe el 2026-08-15).

Detalles operativos:

- **Si el LLM no devuelve JSON válido** tras el reintento, la fuente escribe una fila en
  **`extraction_failures`** (`paso='extraer'`, texto crudo del modelo, y provincia/ruta/tramo en el
  mensaje de error) y sigue con lo que dieron las reglas. Antes sólo quedaba un `log.warning`: se
  pagaba Sonnet y no quedaba rastro. `raw_document_id` va en `NULL` (el runner inserta el crudo
  después de `extraer`). En `--dry-run` no se escribe nada.
- **Sin LLM disponible el paso 2 se saltea entero** con un `WARNING` (una sola vez por corrida) y
  la corrida sigue en verde con las observaciones de reglas. "Disponible" depende de `LLM_MOTOR`
  (`core/llm.py::llm_disponible`): con `suscripcion` (default) hace falta la CLI `claude` en el PATH;
  con `api`, `ANTHROPIC_API_KEY`. En ese caso **los tramos HABILITADA con
  palabras clave se ignoran**: no hay forma de confirmarlos y no se inventan eventos.
- En `--dry-run` no se llama a Sonnet (lo corta `ClienteLLM`); el runner propaga el flag a
  `fuente.llm.dry_run`.
- Los textos de `observaciones` se **cachean por texto** dentro de la corrida: el mismo párrafo
  repetido en N tramos (pasa seguido) cuesta una sola llamada.
- El costo se acumula en `fuente.llm.costo_acumulado_usd`, que el runner ya suma a
  `ingestion_runs.costo_llm_usd` al cerrar la corrida.
- Un `ExtraccionFallida` (JSON inválido tras el reintento) se loguea como `WARNING` y no tira la
  corrida: se conserva la observación de reglas.

### Presupuesto de LLM por corrida

Antes había un **tope de llamadas** (`MAX_LLAMADAS_SONNET_POR_DOC = 15`) calibrado para 4 provincias.
Con el país entero hacen falta ~35 llamadas, así que el tope cortaba **siempre** y perdía tramos
**en silencio**. Se reemplazó por un presupuesto en dólares, leído de la variable de entorno
`VN_PRESUPUESTO_LLM_USD` (default `PRESUPUESTO_LLM_USD_DEFAULT = 0.50`).

**Cómo funciona:**

- Antes de cada llamada *nueva* (las cacheadas no cuestan) se compara `llm.costo_acumulado_usd`
  contra el presupuesto. La comparación es *antes* de gastar, así que la última llamada puede
  pasarse un poco del tope: el desvío máximo es el costo de una llamada (~US$ 0,007).
- Al agotarse **no se corta la extracción**: los tramos restantes siguen con lo que dieron las
  reglas (que es la mayor parte: tipo, severidad, ruta, provincia, tramo, `vigencia_desde`). Los
  tramos que sí tienen el texto cacheado se siguen enriqueciendo gratis.
- Lo que se pierde queda **contado y visible**: `WARNING` en el log y resumen en
  `ingestion_runs.nota` (hook `FuenteBase.nota()`), con cuántos tramos quedaron sin enriquecer y
  cuántos `HABILITADA` sin confirmar. Nunca se corta en silencio.
- `VN_PRESUPUESTO_LLM_USD=0` deshabilita el LLM (queda todo por reglas, y así queda anotado).
  Un valor ilegible cae al default con `WARNING`.

**Prioridad cuando el presupuesto no alcanza para todos** (`_Pendiente.orden`):

1. `CORTE TOTAL` → 2. `CORTE PARCIAL` → 3. `RESTRINGIDA` → 4. estado desconocido (`otro`) →
5. tramos `HABILITADA` a confirmar.
6. A igualdad de estado, **el texto de `observaciones` más largo primero** (más texto = más campos
   para extraer).

El criterio es: un corte total mal caracterizado (sin km, sin causa, sin fin de vigencia) hace más
daño operativo que una restricción, y confirmar un evento escondido en un tramo `HABILITADA` es lo
menos urgente de todo (es un evento que hoy nadie declara).

**Por qué US$ 0,50 de default.** Medido sobre el CSV del 2026-08-15 (660 tramos, 23 provincias):
38 candidatos ⇒ **35 llamadas distintas** tras el caché ⇒ **≈ US$ 0,23 por documento**
(~US$ 0,0066 por llamada: prompt de sistema ~850 tokens + observación ~90, salida ~250, a
US$ 3/US$ 15 por millón). El default deja **~2× de margen** para un día de muchos cortes
(temporal de nieve en la cordillera, inundaciones) sin llegar nunca a duplicar el gasto esperado si
el sheet se vuelve loco. Para bajarlo en un entorno de prueba alcanza con exportar la variable.

**Ojo con la frecuencia.** `frecuencia_minutos = 30` y el `contenido_hash` sólo evita reprocesar
cuando el sheet **no cambió**; cada cambio (los distritos cargan a lo largo del día) es un documento
nuevo que vuelve a pagar las ~35 llamadas. El presupuesto es **por corrida**, no mensual: si el
gasto agregado molesta, lo que hay que bajar es `frecuencia_minutos` en `sources`, no el presupuesto.

## Fragilidad

**Baja-media.**

- La hoja es pública y sin key; si algún día la cierran, el gviz devuelve HTML de login en vez de CSV
  (se detecta porque la fila 1 no trae `filtro-provincia`, y se levanta error).
- El `id` del spreadsheet está hardcodeado en el JS de la página; si lo cambian hay que actualizar
  `ID_SPREADSHEET` en `fuente.py`.
- `estado` viene **envuelto en HTML** (`<span class='label bg-verdin'>`): se limpian los tags con
  regex antes de comparar. Si agregan un valor nuevo al vocabulario, cae en `otro` con `WARNING`
  (no se pierde el evento).
- Las columnas se leen por clave: agregar o reordenar columnas no rompe el parser.

## Variables de entorno

| Variable | Default | Para qué |
|---|---|---|
| `VN_PRESUPUESTO_LLM_USD` | `0.50` | Presupuesto de Sonnet **por corrida**. `0` deshabilita el LLM. |

## Cobertura vs. corredores

- `c1` Rosario–Córdoba RN9: **cubierta** (tramos de RN9 en Santa Fe y Córdoba, más A012 y RN34).
- `c2` Rosario–Bahía Blanca RN33/RN35: **cubierta** (RN33 Santa Fe y Buenos Aires, RN35 La Pampa).
- `c3` Accesos AMBA: **parcial** — los accesos concesionados no son red nacional pura; la RN3, RN9 y
  RN205 aparecen desde CABA/Cañuelas, pero el estado del acceso urbano no.

Fuera de los corredores, la fuente cubre **el resto del país**: los cortes que más aparecen son los
pasos cordilleranos (RN7 Cristo Redentor, RN145 Pehuenche, RN150 Agua Negra) y la Patagonia
(RN40, RN1S40). En la corrida del 2026-08-15, **12 de los 14** tramos con novedad estaban fuera de
las 4 provincias que se filtraban antes (Mendoza 6, San Juan 3, Buenos Aires 2, Río Negro 1,
Santa Cruz 1, Santiago del Estero 1).

## Motor del LLM: suscripción por defecto, API sólo si se pide

Desde el 2026-10-15 **el motor por defecto es la suscripción Claude Max** (`LLM_MOTOR=suscripcion`): la
extracción corre por la CLI de Claude Code (`claude -p --output-format json --json-schema ...`), que usa el
login del usuario y no consume créditos de API. La API paga queda para `LLM_MOTOR=api`; en ese modo sigue
existiendo el respaldo de antes (`LLM_RESPALDO_SUSCRIPCION=1`: sólo ante un error de saldo, reintenta por la
CLI). Implementación, banderas y advertencias en `core/llm_suscripcion.py`; tests en
`tests/test_llm_respaldo_suscripcion.py`.

Lo que cambia con la suscripción:

- **Costo:** `costo_llm_usd`, `VN_PRESUPUESTO_LLM_USD` y el tope mensual registran 0 (no se paga por token).
  Lo que la CLI informa como costo nocional va aparte a `ClienteLLM.costo_nocional_usd`.
- **Límites de uso:** la suscripción tiene topes (ventana de 5 h y semanal). Al toparlos, la CLI falla y
  `ClienteLLM` levanta `LimiteSuscripcion`: no vuelve a lanzar la CLI en esa corrida, el documento queda en
  el DLQ (`parse_failures`) y la corrida cierra `parcial` con `clase_fallo = RATE_LIMIT`, así que **no se
  cierra nada por ausencia**. La corrida siguiente del scheduler reintenta.

Las tres guardas que lo hacen aceptable como puente: apagado por defecto, se dispara **únicamente** ante
`credit balance is too low` (un 429, un 401 o un esquema roto siguen fallando como antes), y es ruidoso.

### Qué tan grande es el problema que resuelve, medido

- El crédito agotado **degrada, no apaga**: el 2026-08-22, con la API rechazando, la fuente siguió
  produciendo **160 observaciones y 34 eventos activos**, todas las corridas en `ok`. El estado del tramo
  sale de un mapeo por reglas sobre una columna estructurada; el LLM sólo trabaja sobre el texto libre de
  `observaciones` (km, fechas, y eventos escondidos en tramos declarados `HABILITADA`).
- Hay además **caché en disco**: en un reproceso de ese día, 33 de 36 candidatos se resolvieron por caché
  y el LLM no se llamó ni una vez.
- Costo real (`ingestion_runs.costo_llm_usd`): **$6,22 en 6 días** esta fuente, **$2,06** `medios`. Del
  orden de $35–40 al mes todo el sistema — más barato de recargar que de rodear.
