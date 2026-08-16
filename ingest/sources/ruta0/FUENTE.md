# Fuente `ruta0` — ruta0.com, "Estado de rutas"

Relevado el **2026-08-16**. Sitio **privado**, sin API, sin contrato, sin
términos de uso para datos. Se integra por decisión explícita del usuario,
sabiendo lo que se compra. Este documento es lo que se compra.

## Qué problema viene a resolver

El observatorio tenía **un solo ojo por fenómeno**: sabía lo que se pronostica
(SMN, Open-Meteo) pero casi nada de lo que efectivamente pasó sobre el
pavimento. Las tres fuentes viales de texto que ya teníamos son además
**espacialmente ciegas** (0 de 24, 0 de 20 y 0 de 28 observaciones con
geometría), así que sus eventos no matcheaban ningún tramo de `red_vial` y los
pesos por tramo eran código muerto.

`ruta0` es la única fuente disponible que publica **estado vial por tramo con
traza**. En la primera corrida real: 111 observaciones, **111 con geometría**,
**108 intersecando un tramo de `red_vial`** (590 tramos distintos tocados).
Los eventos con dos o más fuentes pasaron de **7 a 12**, y sobre la calzada
—sacando pasos fronterizos— de **1 a 6**.

## De dónde sale el dato

No hay endpoint de datos. La página arma el mapa con JavaScript inline:

| Qué | De dónde | Llamadas |
|---|---|---|
| Tramos con estado (326, de los cuales 111 con novedad) | bloques `capas[<id>] = {...}` dentro del HTML de `/estado-de-rutas/` | 1 |
| Traza de cada tramo (polilínea codificada, precisión 1e5) | `GET /estado_rutas.aspx?ajax=near_geo&ids=<hasta 400>` | 1 |
| Pasos fronterizos (36) | `GET /estado_rutas.aspx?ajax=pasos` | 1 |
| Panel "Alertas Vialidad Nacional" (13) | HTML de la misma página | 0 |

**Tres llamadas por corrida**, cada 180 min → 24 llamadas por día. Es un
servicio de terceros al que le estamos pidiendo un favor: el `User-Agent` se
identifica, no finge ser un navegador.

`?ajax=red_gris&pais=1` **no** es la fuente de estado: son 1.977 arrays
`[id, ruta, desde, hasta, lat1, lon1, lat2, lon2]` **sin estado**, la red gris
de contexto del mapa. Los "4.127 tramos" que anuncia la home son los tramos
monitoreados en total, no los que tienen novedad.

## El color es el tipo de evento

No hay campo `estado`. Lo único que dice qué le pasa al tramo es el color de la
polilínea. La leyenda que publica el propio sitio:

| Color | Leyenda del sitio | Lo mapeamos a |
|---|---|---|
| `#16a34a` | Transitable | *nada* (no es un hecho reportable) |
| `#d97706` | Con precaución | `otro` / baja |
| `#ea580c` | *no figura en la leyenda* | `corte_parcial` / media |
| `#dc2626` | Difícil / cortado | `corte_total` / alta |
| `#94a3b8` | Sin datos recientes | *nada* |

Dos cosas incómodas, dichas de frente:

1. **`#ea580c` no está en la leyenda.** Se lee como corte parcial por descarte:
   el listado `/estado-de-rutas/cortes/` ("cortes parciales y totales en este
   momento") trae exactamente los tramos rojos y naranjas, y el panel de
   alertas rotula los rojos como `CORTE TOTAL`.
2. **`#dc2626` mezcla "difícil" con "cortado".** El mismo color cubre una ruta
   en mal estado y una ruta cortada. Por eso `confianza_extraccion = 0.70` y no
   0.90 como en `rutas_ra`, que sí lee un campo `estado`.

`estadoSrc` **no** dice qué pasa: dice de dónde salió el dato.

## Procedencia: qué parte es evidencia nueva y qué parte es un eco

El sitio declara la procedencia tramo por tramo. Sobre los 326 con estado
(2026-08-16):

| `estadoSrc` | Tramos | Qué es |
|---|---|---|
| `Vialidad: Habilitada` | 205 | republicación de DNV, sin novedad |
| `Reporte de viajero` | 116 | **contenido generado por usuarios** |
| `Vialidad: Corte total` | 5 | republicación de DNV |

O sea: de los 111 tramos con novedad, **106 son reportes de viajeros**. Ese es
el aporte real y es el único material genuinamente independiente de lo que ya
ingerimos. Los 5 restantes son un eco de `vialidad_nacional`.

Por eso **no** se ingieren como observaciones dos bloques que el sitio sí
publica:

* **Los pasos fronterizos.** `pasos_ar`, `pasos_gna` y `pasos_cl` ya los
  cubren, y ruta0 los republica. Sumar una cuarta voz sobre lo único que ya
  estaba corroborado sería inflar la confianza sin agregar información.
* **El panel "Alertas Vialidad Nacional".** Es el mismo parte que bajamos
  nosotros con `vialidad_nacional`.

Los dos se bajan igual y quedan en `raw_documents.metadatos`, para poder
**contrastar** las dos lecturas y como canario del esquema.

## Monitor de esquema (`contrato.py`)

Son endpoints internos sin contrato y el color es el tipo de evento: un cambio
que pase inadvertido no produce "menos datos", produce **cientos de eventos mal
tipados con geometría y todo**. El proyecto ya se comió dos degradaciones
silenciosas; ésta era la candidata a ser la tercera.

Todo lo que sigue **falla la corrida** (estado `error`, motivo en
`ingestion_runs.error_mensaje`), verificado contra el HTML real:

| Simulación | Resultado |
|---|---|
| renombrar `estadoSrc` → `origenDato` | `capas: 326 tramo(s) sin los campos ['estadoSrc']` |
| cambiarle el **significado** al rojo en la leyenda (forma idéntica) | `leyenda: ruta0 le cambio el significado a ['#dc2626']` |
| `near_geo` devuelve una página de error con HTTP 200 | `el endpoint devolvio HTML en vez de JSON` |
| aparece un color nuevo sin declarar | `colores desconocidos ['#7c3aed']` |
| menos de 50 tramos, o menos del 50 % con traza | falla con el conteo real |

El chequeo de leyenda es el importante: es el único que detecta un cambio de
**semántica**, donde todos los campos siguen estando y la cantidad sigue dando.

## Encaje con el dedup

* Sin km (el bloque no publica progresivas y **no se inventan**), así que la
  fusión con `vialidad_nacional` depende de `provincia`, que sale del slug de
  la URL del tramo (`/estado-de-rutas/rn-9/tucuman/...`). Es un *decode*, no
  una inferencia. La grafía importa: `core/dedup._normalizar_texto` no saca
  tildes, así que la tabla usa `Río Negro`, `Tucumán`, `Córdoba`.
* `localidad` = `"<desde> - <hasta>"`, misma convención que
  `vialidad_nacional`.
* `id_externo` = `<id de capa>:<tipo>`. El tipo va adentro a propósito:
  `clave_estable` es `<fuente>:<id_externo>` y `_evento_por_clave_estable` no
  compara tipo, así que con la sola id un tramo que pasa de parcial a total
  colgaría la observación nueva del evento viejo.
* `naturaleza_ventana = observada`, `ocurrido_desde = publicado_en`,
  `ocurrido_hasta = null` (lo cierra `marcar_vencidos`).
* `publicado_en` se decodifica de `fechaRel` ("hace 5 dias") y se trunca a la
  hora, para que dos corridas seguidas no muevan el dato. La etiqueta cruda
  queda en la descripción.

## Categoría de confianza: `medio` (0,40)

* **No `oficial`**: es privada, no tiene potestad sobre ninguna ruta ni
  responsabilidad por lo que publica.
* **No `tomtom`**: TomTom mide con flota y publica su propia probabilidad de
  ocurrencia; acá no hay nada de eso.
* **No `gremial`**: FADEEAC republica a la DVBA con el emisor identificado y
  responde ante sus asociados. ruta0 no responde ante nadie.
* **Sí `medio`**: un publicador privado que reproduce material de terceros y
  produce material propio de calidad desigual. Con la penalidad de
  desactualización (−0,20 pasadas 24 h) la mayoría de sus reportes queda cerca
  de **0,20**, que es lo que valen.

Si alguna vez se agrega una categoría `comunidad`, tiene que quedar **por
debajo** de `medio`, no por encima.

## Lo que NO puede hacer

`ruta0` **no está** en `cierre_confirmado.autoridades_viales`
(`config/reglas_probabilidad.yaml`) y no se la agrega. El atajo a `CRITICAL`
sin pasar por el modelo es de quien tiene la potestad de cerrar la ruta.
Hay un test que lo verifica: `tests/test_ruta0.py::test_ruta0_no_es_autoridad_vial`.
Tampoco emite `severidad = critica` en ningún caso.

## Qué tan frágil es (medido, no estimado)

* **El 95 % de lo que publica está vencido.** De las 111 observaciones de la
  corrida real: 5 con menos de 6 h, 1 entre 6 y 24 h, **61 de 1 a 3 días y 44
  de más de 3 días**. Un "corte total" de hace 5 días no es un corte total.
* **El rojo no siempre es un corte.** Es un reporte de viajero sobre el estado
  del camino. Un caso concreto: `RN9 San Miguel de Tucumán ⇄ Tafí Viejo`,
  marcado rojo por un reporte de "hace 5 días", en una autopista que ninguna
  fuente oficial reporta cortada.
* **Amplía cobertura de verdad**: toca 69 rutas distintas, **50 de las cuales
  ninguna fuente oficial menciona hoy**.
* **Hereda los errores de DNV, no los inventa.** El panel de Vialidad que
  republica trae `CORTE TOTAL … Transitable` (RN150) y `CORTE TOTAL …
  Posibilidad de animales sueltos sobre calzada` (RN145) — exactamente la misma
  inconsistencia entre campo estructurado y texto libre que se le achaca a
  `Rutas_RA`. Que aparezca idéntica en las tres indica que el problema está
  **aguas arriba, en el parte de DNV**, y no en cómo lo ingerimos.
* **Discrepa con la autoridad en casos concretos**: `RN143 / Mendoza` (ruta0
  `corte_total`, Vialidad `HABILITADA, transitable con extrema precaución`) y
  `RN34 / Jujuy` (ruta0 `corte_total`, Vialidad `HABILITADA, obra`).
* **Riesgo estructural**: endpoints AJAX internos de un sitio privado. Pueden
  cambiar cualquier día sin aviso. Cuando pase, la corrida falla ruidosamente
  y hay que tocar `config/ruta0.yaml` — que es exactamente lo que queremos.
