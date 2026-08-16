# Fuente `smn_acp` — Avisos a muy Corto Plazo del SMN (nowcasting 1–3 h)

**La única anticipación de 1 a 3 horas del observatorio.**

```bash
uv run cli.py run --source smn_acp [--dry-run]     # 2 GET, cada 15 min
```

| | |
|---|---|
| Capa | `https://gis.minseg.gob.ar/server/rest/services/Hosted/SMN_aviso_corto_plazo/FeatureServer/0` |
| Auth | token del portal SINAME, vía `ClienteSiname` (`sources/siname/cliente.py`) |
| Geometría | `esriGeometryPolygon` |
| Campos | `objectid, title, link, descriptio, dc_date, SHAPE__Length, SHAPE__Area, globalid` |
| Emisor | SMN, Coordinación de Pronósticos Inmediatos (CPI) |
| Categoría | `oficial` |
| Escribe en | `observations` → `events` (hecho reportado, **no** medición) |
| Verificado | 2026-08-16 |

## Qué tapa

El piso de anticipación del observatorio son las alertas del SMN a 24 h
(`smn_alertas`): "va a haber tormentas mañana en el NEA". Un ACP es otro
producto: **"esta celda está sobre esta área y en las próximas horas la tapa"**,
dibujada sobre radar por un pronosticador de turno. Es la diferencia entre una
región y un tramo.

Medido sobre los polígonos de la muestra sintética, contra `red_vial`:

| Polígono | Tramos | Rutas | km de red | Rutas más cubiertas |
|---|---|---|---|---|
| Sur de Santa Fe / este de Córdoba | **149** | 31 | 1.308 km | RP40S, RP66, RP13, RP20, RN34 |
| Noreste de Mendoza | **140** | 43 | 940 km | RP50, RP60, RN7, RP31, RN40 |

## Por qué esta capa y no otra (hay cuatro con nombre parecido)

Verificado el 2026-08-16 contra el portal:

| Item | Qué es |
|---|---|
| `SMN_aviso_corto_plazo` (`15fb30b5…`) | **La buena.** `lastEditDate` del mismo día, 8 campos con dato, `refreshInterval: 5` en el webmap oficial |
| `SMN_Avisos_a_corto_plazo` (`81f2b332…`) | **Cáscara vacía.** Plantilla de Collector: sus únicos campos son `objectid, globalid, created_user, created_date, last_edited_user, last_edited_date`. Ni un campo de dato, 0 filas, sin editar desde 2026-04-21 |
| `SMN Avisos a corto plazo` (`f22c7b97…`) | Proxy de 2022 del mismo servicio. `error 500: Error invoking service` |
| `SMN Aviso a Corto Plazo (PNA)` (`ca1bd403…`) | Proxy de 2024. Mismo 500 |

Apuntar a la segunda daría una fuente que **nunca falla y nunca reporta nada**,
que es el peor de los dos errores: no se nota.

## Autenticación: no hay vía anónima (probado)

Se probó primero sin token, porque una fuente que no depende de la credencial
institucional es más robusta (es lo que pasó con `indices_kriging` / `fwi`).
Acá **no**:

```
GET .../SMN_aviso_corto_plazo/FeatureServer/0?f=json         -> {"error":{"code":499,"message":"Token Required"}}
GET .../SMN_aviso_corto_plazo/FeatureServer/0/query?...      -> 499 Token Required
```

Y el origen que el propio item del portal declara tampoco sirve. El item dice:

> URL para generar token `https://api-test.smn.gob.ar/v1/api-token/auth`
> URL origen de los datos `https://api-test.smn.gob.ar/v1/warning/shortterm`

Ese endpoint contestó **200 con `[]` exactamente una vez** (14:44:00 UTC del
2026-08-16) y **401 `Unauthorized` en todas las llamadas siguientes**, con algún
`522` de Cloudflare en el medio; el poller de esta investigación lo consultó
cada 3 minutos durante la sesión y no volvió a dar 200 ni una vez. El resto de
`/v1/*` (`/v1/warning`, `/v1/warning/alerts`, `/v1/swagger`) da 401 siempre.
Un 200 aislado seguido de 401 sostenidos es cache de borde, no acceso público:
**no se usa**.

Tampoco se usó la vía que circula en foros (sacar el JWT del `localStorage` de
`smn.gob.ar` para pegarle a `ws1.smn.gob.ar/v1`). Es una credencial que no nos
otorgaron.

## LA decisión: la identidad del aviso

Con la capa refrescándose cada 5 minutos, esto es donde la fuente se arruina:
un error acá son **cientos de eventos duplicados por día**.

La respuesta está en la doctrina publicada del propio SMN, **Nota Técnica SMN
2022-134** ("Caracterización de los Avisos meteorológicos a muy Corto Plazo en
el Período 2014-2021", Ishikame, Lohigorry y Pappalardo, diciembre 2022),
sección 3.2:

> "El origen de este problema reside en parte en la **actual imposibilidad de
> cancelar un ACP en vigencia y/o de actualizar la forma del mismo**."

**Un ACP es inmutable.** No se re-emite con la ventana extendida, no se corrige
y no se cancela. Entonces su identidad es su contenido — que es exactamente la
llave que el SMN usa para desduplicar su propio archivo histórico, en esa misma
Nota Técnica:

> "Cuando la fecha, hora y título del ACP eran iguales, se eliminaron las filas
> duplicadas dejando solo una entrada por cada ACP."

```
id_externo    = <emisión ISO en ART>|<título normalizado>|<centroide a 0,1°>
clave_estable = smn_acp:<id_externo>
```

- **La emisión** (`dc_date`) y **el título** son la llave del SMN.
- **El centroide redondeado a 0,1° (~11 km)** es el único agregado: separa dos
  ACP simultáneos con el mismo título en provincias distintas (el SMN no
  necesitaba distinguirlos porque su archivo tenía una fila por ACP; nosotros
  vemos los dos en el mismo snapshot).
- **`objectid` y `globalid` no entran.** El ETL del Ministerio reescribe la capa
  entera, así que se regeneran. Usarlos como identidad es el error que hace
  explotar la fuente, y hay un test que lo prohíbe.

### Lo que se descartó, y por qué importa

La primera idea era reconstruir la identidad **por continuidad geométrica entre
corridas**, como `shn` reconstruye el hilo del episodio desde `raw_documents`.
Habría estado mal, y la misma Nota Técnica dice por qué:

> "Otras de las cuestiones asociadas a la complejidad del polígono se relaciona
> con **el solapamiento del polígono de un nuevo ACP con parte del perímetro de
> otro ya vigente**."

Dos polígonos que se pisan son **dos avisos distintos**. El matcheo geométrico
los habría fusionado en uno solo, y eso no se ve en ninguna métrica: se pierde
un aviso y el otro parece "actualizado".

### "Un aviso re-emitido con la ventana extendida"

**En este producto no existe**: el SMN no puede actualizar un ACP en vigencia.
Un aviso nuevo sobre la misma área es otro ACP, con otra hora de emisión, y le
corresponde otro evento. Está probado en los dos sentidos
(`test_un_aviso_nuevo_sobre_la_misma_area_es_OTRO_evento` y
`test_un_aviso_reemitido_con_la_ventana_extendida_actualiza_el_mismo_evento`);
el segundo prueba el mecanismo que lo absorbería si el producto cambiara: dos
observaciones con la misma clave van al mismo evento y `recalcular_evento` se
queda con la ventana más larga.

## La ventana: el fin no se publica

Tabla II de la Nota Técnica, cambios vigentes desde el 17/11/2021:

| Característica | Antes del 17/11/2021 | Después |
|---|---|---|
| Plazo de validez | 3 horas desde la emisión | **1, 2 o 3 horas desde la emisión (la elección queda a criterio del pronosticador)** |

**Cuál de las tres eligió no está en ningún campo de la capa.** Entonces:

| Eje | Valor |
|---|---|
| `publicado_en` | `dc_date` (la emisión) |
| `ocurrido_desde` | la emisión — un ACP describe lo que pasa *desde que se emite* |
| `ocurrido_hasta` | **`NULL`**. Inventarlo sería inferir horarios |
| `naturaleza_ventana` | **`pronosticada`** — es nowcasting, el fenómeno no pasó |
| `vigencia_hasta` (deprecada) | emisión **+ 3 h**: la *cota* publicada, no una duración inventada |

La cota va a `vigencia_hasta` porque es la columna que `marcar_vencidos` usa
como regla 1. Sin ella, un aviso de 1 hora se quedaría vivo las 6 h de la regla
de silencio: un falso positivo de cinco horas sobre un producto cuyo valor
entero son tres.

## El cierre: la ausencia es el cese

Como el SMN **no puede cancelar** un ACP, la única señal de que terminó es que
**desaparece de la capa**. `persistir_extra` cierra (`estado = 'vencido'`) los
eventos activos de esta fuente cuya `clave_estable` no está en el snapshot. Es
el mismo lugar donde `shn` cierra por CESE, con la diferencia de que acá el cese
es una ausencia.

Dos propiedades que lo hacen seguro:

- **Es reversible por construcción.** La clave se deriva del contenido del
  aviso, así que si el aviso vuelve a aparecer (por ejemplo si cayéramos justo
  en medio de una reescritura del ETL) `dedup._evento_por_clave_estable` reabre
  **el mismo** evento. Un cierre de más cuesta una revisión, no un evento
  duplicado. Hay test.
- **`reprocess` no puede disparar el cierre.** `reprocesar_raw_document` no
  llama a `persistir_extra`, así que reprocesar un crudo viejo no cierra nada de
  hoy.

Al cerrar, `vigencia_hasta` queda en `least(vigencia_hasta, now())`: de las dos
cotas que tenemos —la publicada (emisión + 3 h) y el momento en que vimos que el
aviso ya no estaba— gana la más ajustada. Para un ACP de 1 h eso son dos horas
menos de falso positivo.

Respeta el veredicto humano (`estado <> 'desmentido'`) y no toca eventos de
otras fuentes (filtra por el prefijo `smn_acp:` de la clave estable). Las dos
cosas tienen test.

### Por qué el documento lleva el `lastEditDate` adentro

Esta es la trampa muda de la fuente. El runner dedupea los crudos por
`contenido_hash` y **se saltea el documento repetido antes de llamar a
`persistir_extra`** (`core/runner.py`, el `continue` del `SELECT id FROM
raw_documents WHERE contenido_hash`). El snapshot sin avisos es byte a byte
idéntico siempre:

```json
{"capa": "...", "geojson": {"features": [], "type": "FeatureCollection"}, "last_edit_date": 1786887186055}
```

Sin el `last_edit_date`, el caso que más importa —*se apagaron todos los
avisos*— **nunca habría llegado al cierre**. Con él:

- vacío que sigue vacío → documento idéntico → repetido → no escribe nada;
- vacío del momento en que se apagó el último aviso → otro `lastEditDate` →
  documento nuevo → se procesa y cierra.

Cuesta un GET más por corrida (`FeatureServer/0?f=json`), y se lee **antes** que
los features para que el snapshot sea siempre igual o más nuevo que la marca que
lo acompaña. Medido: `lastEditDate` no se mueve mientras la capa no cambia
(10:33 a las 11:45 y a las 12:00 del 2026-08-16), o sea que el ETL escribe por
novedad y no por reloj — que es la condición para que esto funcione.

## Frecuencia: 15 minutos

El origen refresca cada 5 min (`refreshInterval: 5` en el webmap oficial), pero
no hace falta seguirle el paso:

- **a 60 min se desperdicia el producto**: un ACP dura 1, 2 o 3 h, así que con
  una consulta por hora se lo puede ver cuando le quedan 10 minutos, o no verlo
  nunca si duró una hora y cayó entre dos consultas;
- **a 15 min** el peor caso agrega 15 min de latencia sobre una ventana de 60 a
  180 min y ningún ACP se puede perder entero;
- **a 5 min** se triplican los pedidos para ganar 10 minutos sobre un fenómeno
  cuyo polígono, a la escala de un tramo de ruta, no cambia en ese rato (la
  tolerancia de dedup del proyecto es ±15 km).

Son 2 GET × 96 corridas = **192 pedidos por día**, y una corrida sin novedad no
escribe ni una fila. Medido en dos corridas seguidas:

```
corrida 1: encontrados=1 nuevos=1 repetidos=0
corrida 2: encontrados=1 nuevos=0 repetidos=1
```

## Mapeo a `Observacion`

| Campo | De dónde sale |
|---|---|
| `tipo` | del título oficial, por impacto vial (ver abajo) |
| `severidad` | `SEVERAS` → `critica`, `FUERTES` → `alta`, sin adjetivo → **`None`** |
| `causa` | `title` tal cual |
| `descripcion_original` | `title` + hora de emisión + `descriptio` |
| `publicado_en` / `ocurrido_desde` | `dc_date` |
| `ocurrido_hasta` | **siempre `None`** |
| `naturaleza_ventana` | **`pronosticada`** |
| `geom_wkt` | el polígono del aviso |
| `id_externo` | `<emisión>|<título>|<centroide>` |
| `ruta`, `km_desde`, `km_hasta` | **siempre `None`** |
| `localidad`, `provincia` | **siempre `None`** (la capa no los publica) |
| `probabilidad_ocurrencia` | **`None`** (sólo TomTom informa una probabilidad real) |
| `extraido_por` | `regla` (sin LLM) |
| `confianza_extraccion` | **0,9** |

`0,9` y no el `0,95` de `smn_alertas`: allá los campos son categóricos, acá el
`tipo` y la `severidad` salen de matchear palabras contra la lista oficial de
títulos, que la propia Nota Técnica documenta con erratas reales
(`RAGAFAS`, `CIADA DE GRANIZO`, títulos `"si"` y `"9"`) y con una opción 14 de
texto libre.

### El tipo y la severidad salen de la tabla oficial

Tabla A.II de la Nota Técnica, umbrales textuales del SMN:

| Título | Umbrales que implica |
|---|---|
| TORMENTAS **FUERTES** | actividad eléctrica · ráfagas **60–90 km/h** · **20–40 mm en 1 h** · granizo 0,1–2 cm |
| TORMENTAS **SEVERAS** | actividad eléctrica · ráfagas **>90 km/h** · **>40 mm en 1 h** · granizo >2 cm · posible formación de tornados F1 o superior |

El adjetivo **es** la escala: la Nota Técnica dice que "la categoría 'tormenta
fuerte' o 'tormenta severa' indica el nivel de intensidad de los fenómenos". No
se inventa nada al mapearlo; lo que sí se pierde es resolución (dos niveles
publicados contra cuatro nuestros). Sin adjetivo → `None`, mismo criterio que
`shn` con `severity = Unknown`.

El `tipo` se resuelve por **impacto vial**, en este orden:

1. `ráfagas` / `viento` → **`viento_fuerte`**. Es lo que vuelca un camión, y el
   umbral del propio SMN arranca en 60 km/h.
2. `lluvias intensas` → **`agua_sobre_calzada`**. El título del SMN implica
   "precipitación acumulada entre 20 y 40 mm en 1 hora" (o >40 en severas): el
   título **ya es** una afirmación de acumulado. Mismo criterio que
   `sources/smn` y `sources/shn` — el fenómeno mapea a un tipo vial sólo cuando
   la fuente afirma el mecanismo, nunca por analogía.
3. `niebla` / `visibilidad` → `visibilidad_reducida`; `nieve` → `nieve_hielo`.
4. el resto (granizo, tornados, actividad eléctrica) → **`otro`** con la causa
   cargada. Un granizo no corta la calzada por sí mismo y no hay tipo nuestro
   para él; inventar uno sería peor que dejarlo como contexto.

### Nunca inferir km ni horarios

El SMN no publica ruta, progresiva, localidad ni provincia: los cuatro campos
van en `None` y el aviso se ubica por el polígono. El cruce con `red_vial` lo
hace el motor por geometría.

### La zona horaria

El SMN emite en **Hora Oficial Argentina** ("Fecha y hora en que fue emitido el
ACP en Hora Oficial Argentina (HOA)", Nota Técnica). `dc_date` es un campo de
**texto** en la capa, así que si viene sin offset se interpreta ART. Leerlo como
UTC correría el aviso tres horas **sin dar ningún error**: el evento quedaría
vigente cuando ya pasó, o al revés. Hay test.

## Qué quedó frágil

- **No hay ni una captura real con avisos.** Al 2026-08-16 la capa estuvo en
  **0 features** toda la ventana de trabajo (`lastEditDate` 10:33, `COUNT = 0` a
  las 11:45, 12:00, 12:04…). Es lo esperable —un ACP dura horas y en agosto la
  convección es escasa— pero significa que **el contenido real de `title`,
  `descriptio` y `dc_date` no está verificado contra un aviso vivo**: la
  estructura de los 8 campos sí (contra el `FeatureServer`), el vocabulario de
  los títulos sí (contra la Tabla A.II de la Nota Técnica), el **formato exacto
  de `dc_date` no**. `muestras/aviso_SINTETICO.json` lo dice en el nombre, en
  una clave `_ADVERTENCIA` adentro del archivo y en un test. **El primer ACP
  real que ingiramos hay que mirarlo a mano y actualizar esta sección.**
- **`dc_date` es texto libre.** El parser acepta ISO, `dd/mm/yyyy HH:MM` y epoch
  en ms, y asume ART si no hay offset. Si el ETL escribe en otro formato, el
  aviso se ingiere igual pero con la clave degradada (`sin-fecha|…`), lo que
  colapsaría dos ACP del mismo título y área en días distintos. Queda contado en
  `ingestion_runs.nota` y logueado; además `_contar_emisiones_raras` avisa si
  aparece una emisión de hace más de 12 h o en el futuro, que es cómo se vería
  un error de zona horaria.
- **El ancla geográfica tiene bordes.** Un centroide a menos de 0,0001° de un
  múltiplo de 0,05° cambia de celda con un reescrito de 10 metros y partiría el
  aviso en dos eventos. Es ~0,2 % de los centroides posibles, se apaga solo (el
  aviso dura ≤3 h) y cuesta un evento de más, no un aviso perdido. Está escrito
  como test (`test_el_ancla_se_parte_si_el_centroide_cae_justo_en_el_borde_de_la_grilla`)
  para que no sea una sorpresa.
- **El cierre por ausencia asume que la capa publica sólo lo vigente.** La
  evidencia es fuerte (0 filas con `lastEditDate` del mismo día, popup y
  `refreshInterval` de un producto en vivo, y el SMN no puede cancelar un ACP
  así que alguien tiene que borrarlo cuando expira) pero es **inferida**: no hay
  documentación del ETL del Ministerio. Si la capa resultara ser una ventana
  rodante de 24 h, cerraríamos tarde, no temprano — el daño sería que la cota de
  3 h de `vigencia_hasta` haría el trabajo igual.
- **Un ACP por evento.** Un brote convectivo son muchos ACP y van a ser muchos
  eventos. Es la realidad del producto (cada ACP es un aviso distinto), pero
  infla el conteo de `events` respecto de fuentes que consolidan por ruta.
- **Depende de la credencial institucional del portal.** Si se cae el token, se
  cae la fuente: no hay vía anónima (ver arriba).

## Muestras

| Archivo | Qué es |
|---|---|
| `sin_avisos_2026-08-16.json` | **real**, en vivo. El snapshot vacío tal cual quedó en `raw_documents` |
| `aviso_SINTETICO.json` | **SINTÉTICO**. Estructura real (8 campos) y títulos textuales de la Tabla A.II; `dc_date`, `descriptio` y los polígonos son inventados |

## Fuentes

- Ishikame, G., P. Lohigorry y L. Pappalardo, 2022: *Caracterización de los
  Avisos meteorológicos a muy Corto Plazo en el período 2014-2021*. Nota Técnica
  SMN 2022-134.
  `https://repositorio.smn.gob.ar/bitstream/handle/20.500.12160/2202/Nota_Tecnica_SMN_2022-134.pdf`
- Portal SINAME, item `15fb30b548b249a4856e6578f28a5f3d` y webmap
  `6fd88ee331ef438f8e95b6fef7985ec9` (capa "Avisos a corto plazo (SMN)",
  `refreshInterval: 5`).
- `docs/siname_capas.md` (inventario del portal).
