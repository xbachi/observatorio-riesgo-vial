# Requerimientos al backend — dashboard (v1)

Este documento nace del mock de datos en `web/data/`. Cada campo listado abajo está marcado
`@requerimiento-backend` en `web/data/tipos-front.ts`: hoy lo fija a mano (o lo calcula) el
fixture, haciendo de backend. Cuando exista la API real, estos campos tienen que llegar
YA CALCULADOS — el front no deriva lógica de negocio.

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

## 3. Bugs de lógica vistos, no arreglados

_(vacía por ahora)_

## 4. Cómo conectar la API real

Reemplazar `web/data/repositorio-mock.ts` por una implementación que haga `fetch` a los
endpoints de la sección 2, respetando la misma interfaz `Repositorio` (`web/data/repositorio.ts`).
Nada más del paquete cambia: `web/data/index.ts` sigue exportando `repositorio` con el mismo
nombre, `web/data/hooks.ts` sigue funcionando si se reimplementan sus llamadas internas con
`useEffect + fetch` (o React Query) en lugar de leer la instantánea síncrona de `almacen.ts`, y
ningún componente de `web/components`/`web/app` necesita tocarse porque consumen los hooks y los
tipos de `web/data`, nunca el mock directamente. `web/data/fixtures/*`, `web/data/escenarios.ts`,
`web/data/almacen.ts` y `web/data/bitacora.ts` dejan de usarse y pueden borrarse cuando se retire
el mock.
