# Requerimientos al backend — dashboard (v1)

Este documento nace del mock de datos en `web/data/`. Cada campo listado abajo está marcado
`@requerimiento-backend` en `web/data/tipos-front.ts`: hoy lo fija a mano (o lo calcula) el
fixture, haciendo de backend. Cuando exista la API real, estos campos tienen que llegar
YA CALCULADOS — el front no deriva lógica de negocio.

## 0. Estado (2026-08-19): RESUELTO, con tres reservas

La tabla de §1 y los endpoints de §2 **existen**. Los campos se calculan en SQL —vistas
`eventos_nucleo`, `observaciones_nucleo`, `amenazas_nucleo`, `fuentes_nucleo` y la función
`hitos_evento`, todas en `db/migrations/112_nucleo_vistas.sql`— y se sirven por
`/api/nucleo/*` desde `web/lib/nucleo/consultas-nucleo.ts`. El front no deriva ninguna de
estas reglas: `web/data/repositorio-db.ts` sólo hace `fetch` y cachea.

La tabla de abajo NO se borra: es la especificación contra la que se implementó y la que
explica POR QUÉ cada campo existe. Lo que sigue son las diferencias entre lo pedido y lo
entregado, que es lo único que se puede perder al leer sólo el código.

**Reserva 1 — `urgencia` y `certeza` nunca vienen del CAP.** §1 proponía mapearlas directo
del XML para los eventos de clima. No se puede: `core/cap.py` parsea el CAP y descarta lo
que no usa, así que ese dato no está guardado en ningún lado. Las dos se derivan SIEMPRE de
las columnas, y para un evento que vino de un CAP la derivada puede no coincidir con lo que
el organismo declaró. Es una aproximación nuestra, no el dato del emisor.

**Reserva 2 — el orden de `certeza` es la regla, y cambió.** Quedó:
revisado por un humano → `observada`; ventana desconocida → `desconocida`; ≥2 fuentes →
`observada`; 1 fuente oficial → `probable`; resto → `posible`. La guarda de la ventana va
antes que el conteo de fuentes (si no sabemos CUÁNDO pasa el hecho no afirmamos que está
observado; cuesta 107 de 1.050 eventos) pero DESPUÉS de la revisión humana. Eso último se
corrigió con un caso a la vista: una carga manual confirmada a mano salía
`certeza = desconocida`, o sea el sistema declarando que no sabe sobre un hecho que una
persona acababa de mirar.

**Reserva 3 — dos umbrales están elegidos, no medidos.** `ok_sin_dato_nuevo` usa N = 3
ciclos de `frecuencia_minutos`, y `caida` se implementa como "≥2 fallidas en 24 h Y más de
2 ciclos sin corrida OK" porque `cobertura_fuentes` publica el CONTEO de fallidas, no la
racha consecutiva que pedía §1.

Además, dos cosas que la implementación agregó y §1 no pedía, porque salieron de comparar
la pantalla nueva contra la vieja antes de borrarla:

* **`FuenteNucleo.cuota`** — consumo mensual contra el tope del PROVEEDOR. `tomtom` se apaga
  al agotarlo, y `clima`/`inundacion` comparten el contador `open_meteo` y se agotan juntas.
* **`DetalleFuente.fallos_parseo`** — el DLQ agrupado por `fingerprint_forma`
  (`incidentes_drift`, migración 084), no el conteo suelto.

Y una respuesta a la pregunta abierta de §2: **`confirmar` NO deja fila en
`event_revisiones`, y está bien.** El trigger sólo versiona enums, ejes temporales y números
que se mueven ≥0,05; la confirmación humana no cambia el HECHO, así que no le corresponde
una versión nueva del evento. Sí aparece en el timeline, porque `hitos_evento` la sintetiza
desde `events.revisado_en`.

## 1. Campos por resolver

| Campo | Tipo | Entidad | Por qué lo necesita el front | Pantalla que bloquea | Propuesta de derivación (sin implementar) |
|---|---|---|---|---|---|
| `situacion` | `Situacion` (`ACTIVO\|PRONOSTICADO\|SIN_CONFIRMAR\|EN_CONFLICTO\|VENCIDO\|REVOCADO`) | `EventoNucleo` | Es el eje principal de agrupación/color en la lista y el mapa; combina `estado` + `naturaleza_ventana` + `contradicciones` + revisión humana, que hoy viven en columnas separadas | Lista de eventos, mapa, insignias | `ACTIVO` = `estado='activo' ∧ naturaleza_ventana='observada' ∧ (revisado_por_humano ∨ cantidad_fuentes≥2 ∨ alguna fuente `oficial`)`; `PRONOSTICADO` = `estado='activo' ∧ naturaleza_ventana∈{anunciada,pronosticada} ∧ ocurrido_desde > ahora`; `SIN_CONFIRMAR` = `estado='activo' ∧ cantidad_fuentes=1 ∧ confianza<0.5 ∧ ¬revisado_por_humano`; `EN_CONFLICTO` = `contradicciones ≠ []`; `VENCIDO` = `estado='vencido'`; `REVOCADO` = `estado='desmentido' ∨ veredicto_humano∈{incorrecto,no_es_vial}` |
| `urgencia` | `Urgencia` (CAP: `inmediata\|esperada\|futura\|pasada\|desconocida`) | `EventoNucleo` | Ordena la lista junto con severidad; el CAP del SMN ya trae esto para clima, falta para el resto de tipos | Lista de eventos | Para eventos con `naturaleza_ventana` CAP-like, mapear directo del XML; para el resto, derivar de `ocurrido_desde` vs `ahora` (pasado/futuro) y de `estado` |
| `certeza` | `Certeza` (CAP: `observada\|probable\|posible\|improbable\|desconocida`) | `EventoNucleo` | Idem urgencia, orden de presentación | Lista de eventos | CAP directo para clima; para el resto, función de `cantidad_fuentes`, `categoria_confianza` de las fuentes y `revisado_por_humano` |
| `categoria` / `subcategoria` | `CategoriaAmenaza`, `Subcategoria` | `EventoNucleo`, `ObservacionNucleo` | Filtros, iconografía del mapa, capas conceptuales | Filtros de mapa/lista, leyenda | Tabla fija `fenomeno_por_tipo_evento` (ya existe en `ingest/config/reglas_probabilidad.yaml`, el mock la espeja en `web/data/taxonomia.ts`); publicarla tal cual por evento en vez de que el front la reconstruya. **Ojo con `otro`**: hoy la tabla lo manda a `ambiental`/`contaminacion`, y como la lista se agrupa por categoría eso arma un bloque "Ambiental" que en el escenario de 500 se lleva 36 eventos que no tienen nada de ambientales. Un tipo sin clasificar necesita una categoría propia ("Sin clasificar") en vez de heredar una ajena; no lo cambio acá porque la asignación es regla de negocio |
| `fenomeno` | `Fenomeno \| null` | `EventoNucleo`, `AmenazaNucleo` | Cruza con las señales de `amenazas.senales` para explicar "por qué" de una amenaza | Detalle de evento, detalle de amenaza | Misma tabla que categoría/subcategoría |
| `pendiente_validacion` | `boolean` | `EventoNucleo` | Bandeja de revisión humana | Bandeja de revisión | `estado='activo' ∧ ¬revisado_por_humano ∧ (situacion='SIN_CONFIRMAR' ∨ confianza<0.5)` |
| `caja` | `Caja \| null` (bbox de `geom`) | `EventoNucleo` | Encuadrar el mapa al abrir un evento sin recalcular bbox client-side por cada geometría (algunas tienen miles de vértices, ver migración 076 del corredor provincial) | Detalle de evento, "centrar en mapa" | `ST_Extent(geom)` calculado una vez y cacheado junto al evento, no recalculado en cada request |
| `estado_salud` | `EstadoSalud` (`sana\|ok_sin_dato_nuevo\|atrasada\|caida\|sin_cerrar\|pausada\|apagada`) | `FuenteNucleo` | Semáforo de fuentes, explica por qué falta un dato | Panel de fuentes, `/fuentes` | Desde la vista `cobertura_fuentes` + `sources.pausada_hasta` + `sources.activa` + `corridas_sin_cerrar`: `apagada` si `¬activa`; `pausada` si `pausada_hasta > now()`; `sin_cerrar` si `corridas_sin_cerrar>0`; `caida` si `fallidas_24h` consecutivas recientes; `atrasada` si `atraso_ciclos>1.5`; `ok_sin_dato_nuevo` si `ultima_corrida_ok` reciente pero `ultimo_dato_nuevo_en` > N ciclos; si no, `sana` |
| `metodo_ingesta` | `MetodoIngesta` (`tipo_fuente` + `manual\|sensor\|social`) | `FuenteNucleo` | El enum `tipo_fuente` de la DB no tiene `manual`; sin este campo la carga manual no se puede distinguir en el panel de fuentes | Panel de fuentes | Agregar `manual`/`sensor`/`social` al enum Postgres `tipo_fuente`, o mantener esta columna derivada en la vista |
| `ultimo_dato_nuevo_en` | `string \| null` | `FuenteNucleo` | Distingue "corrió" de "trajo algo nuevo" (caso `smn_cap`: corre OK cada hora pero hace 31 h que no cambia nada) | Panel de fuentes | `MAX(observations.creado_en) WHERE source_id=…`, separado de `ultima_corrida_ok` |
| `ultimo_documento_id` | `number \| null` | `FuenteNucleo` | Link directo al último crudo desde el panel de fuentes | Panel de fuentes | `raw_documents` más reciente por `source_id` |
| `observaciones_hoy` | `number` | `FuenteNucleo` | Volumen del día, detecta fuentes ruidosas o mudas | Panel de fuentes | `COUNT(observations) WHERE source_id=… AND creado_en >= hoy 00:00 ART` |
| `ultima_clase_fallo` | `ClaseFallo \| null` | `FuenteNucleo` | Explica el semáforo (`AUTH` ≠ `TIMEOUT` ≠ `SCHEMA`) | Panel de fuentes | `ingestion_runs.clase_fallo` de la corrida más reciente en error |
| `errores_parser_24h` | `number` | `FuenteNucleo` | Señal de drift de parser sin esperar al DLQ completo | Panel de fuentes | `COUNT(parse_failures) WHERE source_id=… AND creado_en >= ahora-24h` |
| `precision_historica` | `PrecisionHistorica \| null` | `FuenteNucleo` | "Esta fuente, ¿suele acertar?" — sólo tiene sentido si hubo revisión humana | Panel de fuentes, detalle de fuente | `events.veredicto_humano` agrupado por la(s) fuente(s) que originaron cada evento; `null` si nunca hubo revisión humana sobre eventos de esa fuente |
| `hitos` | `HitoEvento[]` | `DetalleEvento` | Timeline del evento (primera observación, confirmación, cambios de severidad/estado) | Detalle de evento | Derivable 100% de `event_revisiones` + `observations` ordenadas por tiempo; no hace falta una tabla nueva, sólo un endpoint que las traduzca a hitos legibles |
| `AmenazaNucleo.geom` | `GeometriaGeoJSON \| null` | `AmenazaNucleo` | Pintar el tramo en el mapa sin que el front joinee contra `red_vial` | Mapa de amenazas | `JOIN red_vial ON amenazas.tramo_id = red_vial.id`, traer `red_vial.geom` |
| `AmenazaNucleo.ruta` / `km_desde` / `km_hasta` / `provincia` | `string\|null`, `number\|null` ×2, `string\|null` | `AmenazaNucleo` | Texto legible ("RN9 km 280-290, Santa Fe") sin joinear en el cliente | Lista y detalle de amenazas | Mismo JOIN contra `red_vial`, incluyendo `red_vial.provincia` (migración 095) |
| `AmenazaNucleo.evidencia` | `AmenazaEvidencia[]` | `AmenazaNucleo` | "Por qué el motor dice esto": qué señales, qué eventos/observaciones lo sostienen | Detalle de amenaza | Ya existe `amenaza_evidencia` (migración 035) + `amenaza_evidencia_como_se_veia` para la versión bitemporal correcta (evita el problema de juzgar con el evento de hoy, ver migración 054) |
| `ObservacionNucleo.fuente_clave` | `string` | `ObservacionNucleo` | Mostrar "quién lo dijo" sin un segundo request | Detalle de evento, detalle de documento | `JOIN sources.clave` |
| `ObservacionNucleo.linaje_raiz` | `string` | `ObservacionNucleo` | Calcular `cantidad_fuentes` real (linajes distintos) en el cliente cuando hace falta recomponer, y explicar "esto es una republicación" | Detalle de evento (caso "4 fuentes, 1 linaje") | `JOIN sources.linaje_raiz` |

## 2. Endpoints/acciones que el mock simula

| Endpoint simulado | Devuelve | Notas |
|---|---|---|
| `GET /eventos?situacion=&severidad=&categoria=&subcategoria=&soloPendientes=&texto=&idsVisibles=` | `EventoNucleo[]` | **Ya ordenado server-side** por severidad → urgencia → certeza → confianza desc → id asc (`web/data/orden.ts::compararEventos`). El front NO reordena. `idsVisibles` (para "sólo lo que está en el mapa") debe incluir siempre los eventos sin `geom`, o el filtro esconde lo no geolocalizable sin que el usuario lo note |
| `GET /eventos/:id` | `DetalleEvento` | Observaciones + documentos + revisiones + amenazas cuya evidencia referencia el evento + hitos + fuentes involucradas, en un solo round-trip |
| `GET /fuentes` | `FuenteNucleo[]` | Incluye salud calculada, no sólo la fila de `sources` |
| `GET /fuentes/:id` | `DetalleFuente` | Incluye repetidoras/originadora resueltas por `linaje_raiz`, no ids sueltos |
| `GET /documentos/:id` | `DetalleDocumento` | Documento + observaciones que nacieron de él + eventos a los que pertenecen esas observaciones |
| `GET /salud` | `SaludSistema` | Agregación (`eventos_activos`, `fuentes_online`, `fuentes_con_error`, `observaciones_24h`, `pendientes_revision`) + `fuentes_con_problema` completas para el panel |
| `POST /eventos/:id/confirmar` | `EventoNucleo` | Debe dejar `event_revisiones.motivo='cambio'` (el trigger real sólo lo hace si cambia algo enum/temporal/≥0,05; si "confirmar" no cambia ningún campo trackeado, evaluar si de verdad necesita revisión o sólo un hito de auditoría aparte) |
| `POST /eventos/:id/editar` | `EventoNucleo` | `campos_cambiados` = claves realmente modificadas; recalcular `geom`/`caja` si cambió `ruta`/`km_desde`/`km_hasta` |
| `POST /eventos/:id/descartar` | `EventoNucleo` | `estado='desmentido'`, deja `event_revisiones.motivo='cambio'` con `campos_cambiados=['estado']` |
| `POST /eventos/:id/combinar` | `EventoNucleo` (el destino) | Reasigna `observations.event_id` del origen al destino, recalcula `cantidad_fuentes` del destino por linajes distintos, cierra el origen como `desmentido` |
| `POST /cargas` | `ResultadoCarga` | Crea `raw_documents` (fuente `manual`) + `observations` (`extraido_por='regla'`) y, según `clase`, un `events` nuevo. La `situacion` que resulte de la clase (`evento_confirmado→ACTIVO`, `prediccion→PRONOSTICADO`, `reporte_sin_verificar→SIN_CONFIRMAR`) la fija el backend con las mismas reglas de la fila 1 de la tabla de arriba, no una regla aparte para cargas manuales |

## 3. Intervenciones en una guardia

La ficha y las respuestas de escritura incluyen `version_revision` y `vigente`. La situación tiene en cuenta el fin informado aunque el proceso de vencimiento todavía no haya actualizado el estado histórico.

La interfaz real envía `firma` al editar y combinar. Contiene el `actor` y la `version` que se leyó al abrir, más `versionDestino` en una combinación. El servidor comprueba las versiones bajo bloqueo y devuelve 409 si cambiaron. La corrección sólo envía los campos modificados. Se respeta la posición propia del documento y se recalcula la interpolada cuando cambia la referencia kilométrica. Los clientes anteriores sin `firma` conservan la atribución genérica `dashboard` y carecen de esta comprobación de concurrencia. Para revisar, la interfaz usa la acción de veredicto con nombre, motivo y versión.

`POST /cargas` valida ubicación, horarios, origen y evidencia en el servidor. Un duplicado devuelve 409 y los datos inválidos devuelven 400. La evidencia admite notas, enlaces web y referencias de archivos. Las referencias de PDF, imagen y video guardan metadatos. La aplicación no recibe su contenido binario. Una sesión vencida devuelve 401 a la API y a los formularios abiertos, sin repetir la escritura.

## 4. Cómo está conectada la API real

Hecho. `web/data/repositorio-activo.ts` elige el backend y expone la misma superficie para los
dos, así que ni `hooks.ts` ni un solo componente sabe cuál está corriendo:

* **default → Postgres** (`repositorio-db.ts`): hidrata de `/api/nucleo/instantanea`, refresca
  cada 60 s y al volver a foco, y pide los detalles por id con caché.
* **`NEXT_PUBLIC_NUCLEO_DATOS=mock` → fixtures** (`repositorio-mock.ts`), con los escenarios.

`almacen.ts` se conserva en los dos casos como caché de cliente para `useSyncExternalStore`;
lo que cambió es de dónde sale la instantánea, no cómo se lee.

**La instantánea NO trae observaciones, documentos ni revisiones completos** (11.912 / 14.500 /
>100.000 filas): esos tres arreglos vienen vacíos y se llenan por detalle. Dos consecuencias
visibles: el panel lateral del mapa pide el detalle del evento seleccionado en vez de filtrar
un arreglo vacío, y las capas "Observaciones" y "Datos crudos" del mapa se muestran apagadas
con la nota "sin datos".

**El mock se conserva a propósito**, no por inercia: cubre estados que la base real no tiene
hoy —cuota de API al 91,5 %, cortacircuito abierto por `AUTH`, 500 eventos para medir la
lista bajo carga, escenarios `vacio` y `apagon`— y son justo los que hay que poder mirar sin
esperar a que pasen de verdad. `web/data/fixtures/*`, `escenarios.ts` y `bitacora.ts` sólo se
usan por esa rama.
