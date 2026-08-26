# Faltantes — qué quedó sin aplicar del super plan A→B y qué hace cada cosa

Estado al 2026-08-17 (tarde). La **Fase 1** del plan (datos y resiliencia) está aplicada: migraciones 082, 084–091 y 093, `core/http.py`, `core/geoservicios.py`, `core/cap.py`, `core/salud_fuentes.py`, `core/dlq.py` (residuo), `core/cuotas.py`, `core/restricciones.py`, fuentes `inpres`, `ina_pronostico`, `pna`, `orsep`, `siname_eventos`, catálogos `volcanes`, `presas`, geom de `puentes_limitados`, y `docs/{catalogo_siname,licencias_fuentes,pasos_ign_diff,puentes_sin_geom}.md`. Suite: 1889 tests. Nada commiteado. Plan completo en `~/.claude/plans/sos-un-evaluador-t-cnico-sprightly-pretzel.md`.

Otra sesión trabaja en paralelo en el worktree `capa-de-decision` (Fase 2: `consulta_ruta.py`, `decision.py`, `itinerarios.py`, migración 081/083). Antes de tocar cualquiera de esas piezas: `git status` + coordinar.

---

## 0. Vigencia — verificado contra el código el 2026-08-25

Este archivo se escribió el **2026-08-17**. Se reconcilió ítem por ítem el **2026-08-25**
porque iba a citarse en un documento externo, y **había envejecido en las dos direcciones**:
cosas dadas por pendientes ya estaban hechas, y una estaba peor de lo declarado. Lo medido:

| Ítem | Decía | Está el 25/08 | Cómo se verificó |
|---|---|---|---|
| R1 | "~25 fuentes" sin `core/http.cliente` | **36** — peor, no mejor | `grep -rn "httpx.Client(" ingest/sources` |
| R2 | pendiente | **HECHO** | `alcanzo_tope_reintentos` cableado en `core/runner.py` |
| R3 / D6 | `rio_pronostico` apagada | **HECHO** — `habilitada: true`, encendida el 20/08 | `reglas_probabilidad.yaml:1740`; rótulo presente en `web/lib/amenazas.ts` |
| R4 | pendiente | pendiente | `open_meteo` no aparece en `web/app/fuentes` ni `web/lib` |
| R5 | pendiente | pendiente | `docs/licencias_fuentes.md` no menciona `ina_pronostico`, `inpres`, `pna` ni `siname_eventos` |
| R6 | pendiente | pendiente | `config/pasos_fronterizos.yaml` sigue con 16 entradas; el diff no se aplicó |
| R7 | suite como gate | **medido**: la suite entera pasa, pero **flakea por contención** con el scheduler | 3 corridas simultáneas dieron 1, 8 y 12 fallos; en serie, 0 reales |
| 2.1 | "probablemente lo cubre 081" | confirmado: `db/migrations/081_itinerarios.sql` existe | `ls db/migrations/081*` |
| 2.2 / 2.3 | en curso, 688 / 703 líneas | en curso, **688 / 844** — `decision.py` avanzó | `wc -l` |
| 2.4 – 2.9 | no empezadas | confirmado sin empezar | no existen `/viajes`, `estado_evidencia`, `traza_amenaza`, tabla `contradicciones`, `config/fenomenos.yaml` |
| 3.1 | hecha | confirmado | `ingest/core/config_guard.py` |
| 3.2 | **"no empezada"** | **EXISTE, 230 líneas** | `ops/release-check.sh` |
| 3.3 / 3.4 | no empezadas | confirmado sin empezar | no existe `web/app/api/mapa/amenazas` |

**Trabajo del 2026-08-25 que este archivo todavía no refleja:**

| Qué | Estado |
|---|---|
| §5 de `PROXIMOS-PASOS.md` (las estaciones que no llegaban al motor) | **Resuelto en sombra**: señal `rio_relativo`, `docs/validacion_rio_relativo.md` |
| Calibración ERA5 (`docs/calibracion_era5_eventos.md`) | **Corrida válida**: 4 defectos del código arreglados, 102 eventos, separabilidad real en precipitación |
| `reglas_probabilidad.yaml` | `version` 4 → 5 |

**Lección operativa:** una lista de faltantes es un dato con fecha de vencimiento. Citarla sin
reconciliar es afirmar sin verificar, y hacia afuera cuesta doble — o se paga de nuevo algo ya
hecho, o se promete como hecho algo que no lo está.

---

## 1. Residuos de la Fase 1 (chicos, sin decisión pendiente)

| # | Qué falta | Qué hace / por qué importa | Esfuerzo |
|---|---|---|---|
| R1 | Migrar las ~25 fuentes restantes a `core/http.cliente(clave)` | Que todas reintenten igual (sólo transitorios `{408,425,429,5xx}`/timeout/conexión, nunca 401/403 ni parseo), con timeout e intervalo mínimo por fuente desde `config/politicas_http.yaml`. Hoy sólo `tomtom`, `sigvial`, `conae` lo usan; el resto arma su propio `httpx.Client`. Deuda visible con `grep -rn "httpx.Client(" ingest/sources`. | S por fuente (una línea cada una), M en total |
| R2 | Cablear `dlq.alcanzo_tope_reintentos()` en `core/runner.py` | Que un documento cuyo parser rompió `dlq.max_intentos` (5) veces con la misma `version_parser` no se reintente más hasta que cambie el parser. La función existe en `core/dlq.py` con el call-site documentado en su docstring; faltó llamarla porque `runner.py` estaba fuera de alcance del agente. | S |
| R3 | Habilitar la señal `rio_pronostico` + agregar su rótulo en `web/lib/amenazas.ts` | Que el pronóstico de nivel del INA (`pronostico_nivel`, 23 series ya ingeridas) sume al fenómeno *crecida* con rol `pronostico` en el motor. Está implementado en `core/probabilidad.py` y en `reglas_probabilidad.yaml` con `habilitada: false`; conviene ver 2–3 corridas reales de `ina_pronostico` (cada 6 h) antes de prenderla. Sin el rótulo en `amenazas.ts` la web no sabe nombrarla. | S |
| R4 | Widget de cuota en `/fuentes` para `clima`/`inundacion` | Ambas comparten la clave de cuota `open_meteo` (el tope es del proveedor, no de la fuente); la tarjeta de `/fuentes` busca el contador por `sources.clave` y no lo encuentra. Es sólo UI. | S |
| R5 | Actualizar `docs/licencias_fuentes.md` con las 5 fuentes nuevas y con `puentes_limitados` (parte del `geom` ahora viene de DNV SIG Vial) | Que el relevamiento de licencias no quede desactualizado el mismo día que nació. | S |
| R6 | Aplicar a mano el diff de `docs/pasos_ign_diff.md` | 10 pasos que faltan en `config/pasos_fronterizos.yaml`, 29 con coordenadas >2 km de la referencia, 63 sin referencia; y la capa IGN trae `cruce_pfi` (TERRESTRE/FLUVIAL/LACUSTRE) que sirve para clasificar los pendientes de `paso_continuidad_vial` (077, que asumía que "ninguna fuente publica la modalidad"). Es config curada: la decide un humano, por eso el comando sólo genera el diff. | S–M |
| R7 | Restaurar la corrida de la suite completa como gate | La suite completa (`uv run pytest -q`) tarda ~4 min y se traba cuando la otra sesión corre consultas espaciales sobre la misma DB. No es un bug; es contención. Ver 3.2. | — |

---

## 2. ⚑ Decisiones pendientes (tuyas; bloquean cosas concretas)

| # | Decisión | Qué destraba | Estado actual |
|---|---|---|---|
| D1 | Autorización de reuso comercial de las capas SINAME (`smn_alertas`, `smn_acp`, `rutas_ra`, `pasos_gna`, `fwi`, `snmf`, `aparcaderos`, `mojones`, `pna`, `orsep`, `siname_eventos`) | Poder facturar con esas fuentes adentro. | `sources.reuso_comercial = 'requiere_autorizacion'` |
| D2 | Plan pago de Open-Meteo (Standard US$ 29/mes) | Idem: el tier gratuito prohíbe uso comercial y sostiene toda la rama meteorológica (`clima`, `inundacion`, `reanalisis`). | `reuso_comercial = 'prohibido'` |
| D3 | `origen_impacto`: agregar el valor `parte_oficial` (migración nueva) o quedarse con `corroborado` + `verificado_por='siname_formulario'` | Cómo entra el histórico del Formulario de Eventos SINAME como verdad de campo (`sources/siname_eventos/impactos.py::importar_impactos_siname`, hoy `dry_run=True` por defecto). | Implementado con `corroborado`, sin correr |
| D4 | Licencia de INPRES / SEGEMAR / IGN | Ninguno publica términos; hay que decidir si se asume atribución y se marca `permitido` o se deja `desconocido`. | `desconocido`, `requiere_atribucion=true` |
| D5 | Columnas de altura / ancho / 4x4 / mercancías peligrosas en `observations`/`events` (la 069 sólo tiene tonelaje, cadenas, clase) | El extractor `restriccion_explicita()` las detecta en el texto pero no tiene dónde guardarlas. Recomendación: **no** abrirlas ahora. | Sin columnas |
| D6 | Encender `rio_pronostico` (R3) | Ver arriba. | Apagada |

---

## 3. Fase 2 — Producto (no aplicada por pedido; la otra sesión avanza en `capa-de-decision`)

| # | Tarea | Qué hace | Estado / choque |
|---|---|---|---|
| 2.1 | Migración `viajes` / `viaje_tramos` / `decisiones_viaje` (append-only) + mover la frontera del CLAUDE.md ("fuera de alcance: viajes") | Registrar un viaje (tramos ruta/km, salida, duración ≤168 h) y las decisiones del operador (`tipo_accion`, `decision`, `justificacion`, `alerta_id` sin FK) sin poder editarlas ni borrarlas. | La otra sesión ya aplicó `081_itinerarios.sql` — **probablemente lo cubre**; verificar antes de duplicar |
| 2.2 | Consulta ruta × ventana temporal | Dado un itinerario y `[desde, hasta]`, qué amenazas lo cubren, qué eventos las sostienen *tal como se veían* y qué no se pudo afirmar (`abstenciones` con vocabulario cerrado). Aporte de A: bases de match (`tramo_geom / ruta_km_declarada / sin_match`), temporal (`intersecta / fuera_antes / fuera_despues / indeterminado`), `eventos_no_vinculados` ⇒ `MATCH_LIMITADO`. | **En curso** en `ingest/core/consulta_ruta.py` (688 l., otra sesión) |
| 2.3 | "Resumen para decidir" | Traducir 2.2 a un estado (`BLOQUEADO / REVISAR / SIN_ALERTAS_CONSOLIDADAS / MATCH_LIMITADO`), una recomendación (`NO_DESPACHAR_HASTA_VALIDAR / REVISAR_ANTES_DE_DESPACHAR / VERIFICAR_CON_OPERADOR`), próximos pasos fijos por rama, `calidad_datos[]` (fuentes pausadas, cobertura degradada, eventos sin fin) y `limitaciones[]`; guardar cada evaluación como foto append-only (`viaje_evaluaciones`). | **En curso** en `ingest/core/decision.py` (703 l., otra sesión) |
| 2.4 | Página `/viajes` (PASO 1 preparar → PASO 2 decidir → PASO 3 qué pasó) | UI del loop cerrado: alta del viaje, resumen arriba, señales por tramo con ETA prorrateada (`duracion_declarada_proporcional_al_km`, rotulada "no es ruteo"), form de decisión reusando `alertas-decisiones.ts`, "qué pasó" escribiendo `impactos origen='manual'`; monitoreo cada 5/10/15 min que se pausa con la pestaña oculta. | No empezada |
| 2.5 | `estado_evidencia` separado de `estado` en `amenazas` | Que una amenaza diga por separado **cuán grave** es (`INFO…CRITICAL`) y **cuán buena es la evidencia** (`verificada / corroborada / inferida / contradicha / insuficiente / desconocida`); hoy B las mezcla. Incluye `justificacion[]`/`metodologia[]` en `composicion` y la regla "un cierre no-fresco no fuerza CRITICAL". | No empezada |
| 2.6 | `traza_amenaza(id) RETURNS jsonb` | Explicabilidad auditable por amenaza: cadena evento→observación→crudo→fuente (con licencia y linaje) y `limitaciones[]` generadas desde los huecos reales (`FALTA_PUBLICADO_EN`, `EVIDENCIA_BORRADA:n`, `CONTRADICCION_ABIERTA:id`, `COBERTURA_DEGRADADA`); panel "Cómo llegamos a esta conclusión" en `/amenazas/[id]`. | No empezada |
| 2.7 | Contradicciones con resolución auditada | Tabla `contradicciones` + timeline `contradiccion_resoluciones` append-only, poblada por trigger desde `events.contradicciones` (jsonb), con **reapertura automática** si llega evidencia incompatible sobre una resuelta y dedup de una abierta por `(clave, campo)`; panel en `/revision`. | No empezada |
| 2.8 | Catálogo de fenómenos (`config/fenomenos.yaml` + tabla + `cli.py fenomenos sync`) | Declarar por fenómeno qué fuentes lo cubren, en qué estado está cada conector y qué **no** se puede afirmar con él; panel "fenómeno × fuente × salud" en `/cobertura`. | No empezada |
| 2.9 | Validaciones de corredores / puntos de control | Reglas de A para `corredores.yaml`: id `^[a-z][a-z0-9]*(-[a-z0-9]+)*$`, 2..50 puntos, km no decreciente, exactamente 1 origen (km 0) y 1 destino, `opcion_frontera` sólo después del destino, lat/lon en par y nunca geocodificar. Son las anclas de la ETA de 2.4. | No empezada |

---

## 4. Fase 3 — Operación, calidad, UX (no aplicada)

| # | Tarea | Qué hace | Estado |
|---|---|---|---|
| 3.1 | `validate_runtime_config` | Bloquear el arranque sin `DASHBOARD_PASSWORD`, `DATABASE_URL` sin sslmode fuera de dev, webhook sin https/allowlist. | **Hecha** por la otra sesión (`core/config_guard.py`); residuo: documentar `ENTORNO` / `OBSERVATORIO_SIN_AUTH` en `.env.example` |
| 3.2 | `ops/release-check.sh` | Gate único: `db migrate --check` (falla si hay archivo no aplicado, número repetido o hueco no declarado — hoy 068 reservado y 083 vive en el otro worktree), `uv run pytest -q`, `uv run pytest -m auditoria` contra la DB real, `pnpm lint && pnpm build`, `ops/verify-backup.sh <último>`, smoke `curl` a `/`, `/amenazas`, `/fuentes`, `/cobertura` == 200. Sin Playwright (dependencia nueva, no). | No empezada |
| 3.3 | Backtest extras | `verdad_de_campo_completa: bool` como entrada explícita (nunca inferida), `horizonte_max_horas` en el match, `predicciones_excluidas` / `verdad_excluida` con motivo, tabla `evaluaciones_sombra` (referencia humana independiente `INFO…CRITICAL|desconocido` con fuente/URL/nota) y comparación `coincide / difiere / sin_resolver`. | No empezada |
| 3.4 | UX | "Resumen para decidir" arriba de todo; disclaimers pegados a cada panel negando una capacidad concreta ("no es ruteo", "no es una probabilidad", "última carga = ingesta, no publicación"); eyebrows como pregunta (`CÓMO LLEGAMOS A ESTA CONCLUSIÓN`, `DÓNDE IMPACTA`, `POR QUÉ APARECE UNA ALERTA`, `DE DÓNDE SALE CADA DATO`); `/metricas` "En armado (n/N)" en vez de 0 %; **mapa con amenazas encima** (`web/app/api/mapa/amenazas/route.ts` desde `amenazas_vigentes JOIN red_vial` ≥ WATCH — hoy el mapa sólo dibuja eventos y corredores); `aria-live` / `role=status`. | No empezada |

---

## 5. Descartado de A a propósito (para no volver a evaluarlo)

`road_graph.py` (Dijkstra sobre 5 tramos de fixture; sin datos no hay desvíos) · Concordia (tabla estática cota↔población) · `event_reports` / `situation_reports` · organizaciones / api_users / scopes / auth por variables de entorno (multi-tenant fuera de alcance) · `vehicle_profiles` / `truck_constraints` / `evaluate_vehicle_compatibility` (diferido; la 069 queda) · `notifications.py` email/whatsapp/Redis (canal a persona fuera de alcance; B ya tiene webhook con allowlist) · `pasos_chile.py` (peor que el ArcGIS MOP de B) · mocks, fixtures, HAR, `siname_dashboard_snapshot.py` · heurística de drift por string (`"json" in error`) · matching "checkpoint más cercano ≤150 km" (B usa `ST_DWithin` contra tramos) · `custom_route_profiles` por organización (B tiene `corredores.yaml`) · manifiesto SHA-256 / gates Docker / compose / cache-busting · FIRMS con key (ya `focos_viirs` vía ArcGIS público) e INPRES `/formato` (endpoint muerto) · `app.js` monolítico y token pegado a mano · `license_use_policy` por crudo (B licencia por fuente).

---

## 6. Sugerencia de orden si seguimos

1. R2, R3 (tras 2–3 corridas de `ina_pronostico`), R4, R5 — media jornada, cierran la Fase 1 sin residuos.
2. 3.2 `release-check.sh` — un día; es el gate que evita que las dos sesiones se pisen sin enterarse.
3. 3.4 sólo la parte del **mapa con amenazas** — medio día; hoy la inferencia propia no se dibuja.
4. R1 (migración gradual del cliente HTTP) — se hace fuente por fuente cuando se toca cada una.
5. Fase 2: recién cuando la otra sesión termine 2.2/2.3, y sobre eso: 2.5 (estado_evidencia) y 2.6 (traza) son las que más suman al producto sin depender de la UI.
