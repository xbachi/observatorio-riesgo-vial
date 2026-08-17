# Catálogo SINAME — lectura curada para el observatorio

> Qué es esto: la lectura, desde B, del catálogo REST completo del portal `gis.minseg.gob.ar`
> que el proyecto A capturó el 16-08-2026 con sesión autenticada. Los archivos de origen
> están en `docs/reconocimiento_siname/` (ver su `LEEME.md`: qué se copió y qué no).
> Todo lo que dice "verificado" acá se cotejó contra `catalogo_siname_628.json` o
> `fuentes_clave.json`; lo que no se pudo cotejar está marcado **no verificado**.
>
> Contexto previo de B, que este documento no repite: `docs/siname.md` (institucional, legal,
> veredicto), `docs/siname_capas.md` (descubrimiento autenticado propio, con campos y conteos),
> `docs/fuentes_portal_minseg.md` (capas del portal ya evaluadas), `docs/fuentes_candidatas.md`
> (upstreams públicos). Cliente autenticado: `ingest/sources/siname/cliente.py`
> (`ClienteSiname`, `consultar_geojson`; credenciales `SINAME_USUARIO`/`SINAME_PASSWORD`).

## 1. Resumen

| | |
|---|---|
| Root | `https://gis.minseg.gob.ar/server/rest/services` (ArcGIS Server 11.4) |
| Servicios inventariados | **628**: 563 FeatureServer · 58 MapServer · 1 GPServer · 6 no disponibles (verificado) |
| De ellos en `Hosted/` | 561; los otros 67 son MapServer/raster sueltos en la raíz (verificado) |
| Enlaces hijos (capas y tablas) | 5.819 (verificado) |
| Los 6 no disponibles | `Cantidad_de_homicidios_por_departamento`, `…_por_provincia`, `Cobertura_SistemaP25_tif`, `Homicidios_individualizados`, `Tasa_de_homicidios_por_departamento_municipio`, `…_por_provincia` — nada vial (verificado) |
| Autenticación | Todo el directorio autenticado requiere token del portal. B ya lo tiene: `ClienteSiname` genera token con `SINAME_USUARIO`/`SINAME_PASSWORD` y lo manda **sólo** a `gis.minseg.gob.ar`. Salvo excepciones (`kmRutaNacionales`, `Rutas_Nacionales`, `Rutas_Provinciales`, `Aeropuertos`, `Recursos_de_Infraestructura`, `Bomberos_SINAME` responden sin token según `docs/siname_capas.md`), las capas contestan `499 Token Required` |
| Lo que el catálogo NO es | Un inventario exhaustivo del servidor: cinco carpetas no fueron listables (§6) y las fuentes externas que los webmaps consumen directo (INA, CONAE, SEGEMAR, VIIRS/Esri) no aparecen acá |

**Regla de uso, dicha una vez.** El catálogo es metadata de esquema y se puede citar. Los
registros son protegidos: se ven con el usuario institucional y para el fin por el que se otorgó
(Res. 225/2023 Art. 8). Sin autorización explícita no hay bulk-export, ni almacenamiento
masivo, ni redistribución, ni reuso comercial. Donde exista upstream público, **B va al
upstream** (§5) y deja la capa del portal como referencia o corroboración.

## 2. Servicios por categoría

Categorías y conteos son la clasificación heurística de A (`fuentes_clave.json →
siname_catalog_summary.category_counts`), verificados contra los 628 targets del registry.

| Categoría (A) | Servicios | Qué hay adentro, en una línea |
|---|---:|---|
| Otros / soporte | 156 | rasters sueltos (`*_tif`), capas de prueba, `dummy_layer_*`, homicidios, tableros administrativos |
| Hidrología / inundación | 145 | cotas y susceptibilidad de ~20 ciudades (`cotas_*`, `Susceptibilidad*`, `Intersección_de_Cotas_y_Censo*`), INA, PNA, SHN, ORSEP, ANA, NOA, sequía, `Mapa_Bajante_Paraná` (23 capas) |
| Eventos / operación | 111 | Formulario de Eventos SINAME v2 y sus copias/vistas, `eventos_siname`, Survey123 de campo, centros de evacuación, ejercicios |
| Transporte / logística | 38 | `Rutas_RA`, rutas nacionales/provinciales IGN, `kmRutaNacionales`, `Cruces_y_puentes`, `Infraestructura_de_transporte`, pasos, aparcamientos, puertos, ferrocarril, aeropuertos |
| Meteorología / nieve / clima | 36 | `Alertas_SMN`, `SMN_aviso_corto_plazo`, `Sistema_Meteorologico_Nacional` (6 capas), `pronostico_nevadas_24/48hs`, `Alertas_INMET`, estaciones, alertas de ejercicio |
| Infraestructura / recursos | 34 | hospitales, bomberos, comisarías, plantas, `Recursos_de_Infraestructura` (20 capas), FFAA |
| Territorio / cartografía | 30 | provincias, departamentos, localidades, regiones, curvas de nivel |
| Geología / sismo / volcán | 27 | `INPRES`, volcanes SEGEMAR, `Riesgo_volcánico_SEGEMAR`, `Peligro_RemocionenMasa`, `PeligroDesliz*`, `PeligroAvalanchaNieve`, zonificación sísmica |
| Satélite / teledetección | 21 | Sentinel/SAOCOM/VIIRS de eventos puntuales, `CONAE_EMG_MODI10A2_…Nieve_2001_2022`, `flood_viirs_*` |
| Incendios / fuego | 16 | `Focos_VIIRS`, `Riesgo_de_incendios`, `indices_kriging` (FWI), brigadas, áreas afectadas |
| Población / vulnerabilidad | 14 | INDEC 2022, densidad, IVSD, barrios populares |

## 3. Capas prioritarias para riesgo vial y su estado en B

URLs verificadas contra el catálogo (nombre de servicio, tipo y número de capa). "Campos clave"
sale de `docs/siname_capas.md` (B, con token) o de `fuentes_clave.json → key_sources` (A); si dice
*no relevados* es que sólo se conoce el nombre de la capa. **Estado en B**: `consumida` (con la
clave de `sources` o la tabla que la carga) · `candidata` (con la tarea propuesta) · `descartada`
(con el motivo). No hay un backlog numerado en el repo: las tareas se describen, no se numeran.

| Fenómeno | Capa | URL | Campos clave | Estado en B |
|---|---|---|---|---|
| lluvia · viento · nieve · visibilidad (pronóstico) | Alertas_SMN | `https://gis.minseg.gob.ar/server/rest/services/Hosted/Alertas_SMN/FeatureServer/0` | `max_level<N>_{37,39,40,41,42,47}`, `heatlevel`, `cold_level`, `date1..4`, `desc<N>_<cod>`, `updated` | **consumida por `smn_alertas`** (168 zonas, cada 30 min) |
| tormentas (nowcast 1-3 h) | SMN_aviso_corto_plazo | `https://gis.minseg.gob.ar/server/rest/services/Hosted/SMN_aviso_corto_plazo/FeatureServer/0` | `title, link, descriptio, dc_date` + polígono | **consumida por `smn_acp`** (cada 15 min); respaldo público `smn_cap` |
| bloqueo (estado oficial de rutas) | Rutas_RA | `https://gis.minseg.gob.ar/server/rest/services/Hosted/Rutas_RA/FeatureServer/0` | `tipo, nro, nrotext, estado, observaciones, last_edited_date, last_edited_user` + polilínea (15.731 tramos) | **consumida por `rutas_ra`** (30 min) y por `red-vial cargar` (trazas provinciales) |
| bloqueo (frontera) | Pasos_Fronterizos_GNA | `https://gis.minseg.gob.ar/server/rest/services/Hosted/Pasos_Fronterizos_GNA/FeatureServer/1` | `nombre, estado_actual, nombre_provincia, pais_limitrofe, motivo_cierre, cierre_motivo, actualizacion` (99 pasos) | **consumida por `pasos_gna`**; se cruza con `pasos_ar` y `pasos_cl` |
| retención (capacidad) | Aparcamiento_Mendoza · Aparcamiento_Plan_Invierno_Neuquén | `https://gis.minseg.gob.ar/server/rest/services/Hosted/Aparcamiento_Mendoza/FeatureServer/0` · `https://gis.minseg.gob.ar/server/rest/services/Hosted/Aparcamiento_Plan_Invierno_Neuqu%C3%A9n/FeatureServer/0` | `nombre, capacidad, aparcados, libre, codigo, actualizado` | **consumida por `aparcaderos`** (tabla `aparcaderos`). `Aparcamientos/0` y `Aparcamiento_Plan_Invierno_Mendoza/0` existen en el catálogo y no están relevadas: candidata → inspeccionar si agregan playas |
| fuego (pronóstico) | indices_kriging | `https://gis.minseg.gob.ar/server/rest/services/Hosted/indices_kriging/FeatureServer/0` | FWI interpolado por estación/día | **consumida por `fwi`** (tabla `indices_peligro_fuego`) |
| fuego (reporte) · emergencias graves · transporte | Formulario de Eventos SINAME v2 | `https://gis.minseg.gob.ar/server/rest/services/Hosted/service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer/0` (tablas `/1 rep_unidades`, `/2 rep_organizacion`) | `nivel1, nivel2, provincia, departamento, latitud, longitud, status, fhinicio, fhfin, magnitud, danio_transporte, personas_aisladas_total, codigo_evento, id_evento, fuente, description` (21.518 filas; misma capa que `survey123_452abbef…_results/0`) | **consumida por `snmf`** (`nivel1='Incendio'`) **y por `siname_eventos`** (migración 091, `nivel1='Transporte' OR danio_transporte IS NOT NULL`, 60 min, `oficial`; verificado en vivo 2026-08-17: `latitud`/`longitud` de las columnas vienen INVERTIDOS respecto de la geometría, `id_evento` siempre vacío, y con el filtro de `status` no terminado la descarga da casi siempre 0 filas — ver `ingest/sources/siname_eventos/FUENTE.md`). Backfill de verdad de campo aparte en `ingest/sources/siname_eventos/impactos.py` (histórico cerrado → tabla `impactos`, no corre con el scheduler) |
| — (histórico congelado) | eventos_siname | `https://gis.minseg.gob.ar/server/rest/services/Hosted/eventos_siname/FeatureServer/0` | `nivel2, nivel3, status, fhinicio, fhfin, provincia, depto` (6.492 filas) | descartada → congelada, última alta 2025-09-18 (`snmf/FUENTE.md`); sirve para caracterizar, no para operar |
| — (¿otra carga?) | Eventos_Adversos_Diarios_SINAME | `https://gis.minseg.gob.ar/server/rest/services/Hosted/Eventos_Adversos_Diarios_SINAME/FeatureServer/0` (`Carga_de_Eventos_SINAME`) | no relevados | candidata → inspeccionar campos y `max(created_date)`: puede ser otra versión del formulario o una vista |
| km → coordenada | kmRutaNacionales | `https://gis.minseg.gob.ar/server/rest/services/Hosted/kmRutaNacionales/FeatureServer/0` | `cod_ruta, progresiva, latitud, longitud, distrito, id_mojon` (27.143; sin token) | **consumida** por `cli.py mojones cargar` (`sources/siname/mojones.py` → tabla `mojones_km`; sin fila en `sources`, es carga única) |
| crecida (observación + umbral) | DSIG_Altura_Rios (PNA) | `https://gis.minseg.gob.ar/server/rest/services/Hosted/DSIG_Altura_Rios/FeatureServer/0` | `puerto, cod_puerto, rio, fecha, fecha_utc, registro, anterior, variacion, alerta, evacuacion, estado, tiempo, maxima, minima, media, fh_actualizacion, lat, lon` (90 puertos: 86 AR + 4 estaciones/represas brasileñas del Iguazú/Alto Paraná; **SÍ requiere token** — medido el 2026-08-17 contra la URL exacta de `sources/pna/fuente.py:31`: `{"error":{"code":499,"message":"Token Required"}}`. Este renglón decía «sin token, URL directa sin proxy» y era falso) | **consumida por `pna`** (migración 089, `alturas_pna`, 60 min). Umbral embebido por puerto (`alerta`/`evacuacion`), clasificado en `sources/pna/umbrales.py`, no cableado aún en `core/probabilidad.py`. No solapa con `estaciones_hidro`: tabla propia porque `niveles_rio` no tiene columna `fuente`. Ver `sources/pna/FUENTE.md` |
| crecida (embalses) | ORSEP_Presas | `https://gis.minseg.gob.ar/server/rest/services/Hosted/ORSEP_Presas/FeatureServer/0` (`valores`; duplicado más viejo `ORSEPpresas/0`) | `nombre, río, regional, nro, fecha, ultima_fecha, nivel_de_embalse, caudal_de_aporte__qa_, caudal_erogado_total__qe_, caudal_de_alerta_de_crecidas, nivel_de_alerta_de_crecidas__na, nivel_máximo_normal__nmn_, nivel_máximo_extraordinario__nm, nivel_de_cresta_de_vertedero__n, estado, tendencia, ultima_medición_nivel, url` (46 campos) | **consumida** (migración 090, 2026-08-17): catálogo `presas`+`tramo_presa` (20 km, sin dirección de flujo) vía `sources/orsep/carga.py::cargar_presas`, y medición `niveles_presa` vía `orsep` reabierta (`activa=true`, 1440 min). SÍ trae valores por presa (no es catálogo de nombres), pero las 21 filas comparten UN lote congelado desde 2025-06 (>1 año al 2026-08-17). No son las 31 presas fiscalizadas del registro público (hay fusiones y 3 nombres que no están ahí); Salto Grande/Yacyretá siguen sin aparecer. Sin licencia pública: `reuso_comercial`/`redistribucion` = `requiere_autorizacion`. Ver `sources/orsep/FUENTE.md` |
| crecida (INA espejo) | Estaciones_INA_API | `https://gis.minseg.gob.ar/server/rest/services/Hosted/Estaciones_INA_API/FeatureServer/0` (+ `/1 Histórico_de_Alturas`) | `nombre, rio, nivel_alerta, nivel_evacuacion, nivel_aguas_bajas, cero_ign, ultima_medicion, tendencia, url` | descartada → duplica la API a5 y el WFS `public2` que ya consumen `ina`, `ina_wfs`, `ina_pluviometros` |
| crecida (Cuenca del Plata) | Situación_hidrológica_en_Cuenca_Del_Plata_INA | `https://gis.minseg.gob.ar/server/rest/services/Hosted/Situaci%C3%B3n_hidrol%C3%B3gica_en_Cuenca_Del_Plata_INA/FeatureServer/0` | `situacion_hidrologica_delplata` (polilínea de tramos) | descartada → upstream público `alerta.ina.gob.ar/geoserver/public2/ows` (`tramos_condicion_params`, WMS) |
| crecida (NOA) | EstacionesHidroNOAV5 | `https://gis.minseg.gob.ar/server/rest/services/Hosted/EstacionesHidroNOAV5/FeatureServer/0` | `estado` (regla observada `estado='Alerta'`); resto no relevado | **candidata** → Pilcomayo/Bermejo (RN34, RN81, RN86). Tarea: verificar solape con a5; si no solapa, es la única hidrología del NOA. Upstream: Comisiones Pilcomayo/Bermejo, no identificado |
| crecida (aguas arriba) | Estaciones_ANA | `https://gis.minseg.gob.ar/server/rest/services/Hosted/Estaciones_ANA/FeatureServer/0` | no relevados | descartada → `ana` ya consume la telemetría de ANA directo |
| lluvia (aguas arriba) | Alertas_INMET | `https://gis.minseg.gob.ar/server/rest/services/Hosted/Alertas_INMET/FeatureServer/0` | no relevados | candidata baja → alertas meteorológicas de Brasil sobre las cuencas que `ana` mide; sólo si el upstream INMET público (no verificado) es consumible |
| crecida (costa · Río de la Plata) | Alertas_SHN_Rio_de_la_Plata · Alertas_SHN_Costa_Bonaerense | `https://gis.minseg.gob.ar/server/rest/services/Hosted/Alertas_SHN_Rio_de_la_Plata/FeatureServer/0` · `https://gis.minseg.gob.ar/server/rest/services/Hosted/Alertas_SHN_Costa_Bonaerense/FeatureServer/0` | esquema CAP: `identifier, sent, status, msgtype, event, urgency, severity, certainty, headline, areadesc, tipo_mensaje` (ALERTA/AVISO/CESE) + polígono | descartada → `shn` consume el CAP público de `hidro.gob.ar` (§5); la capa aporta sólo el polígono ya dibujado |
| nieve (pronóstico) | pronostico_nevadas_24hs · pronostico_nevadas_48hs | `https://gis.minseg.gob.ar/server/rest/services/Hosted/pronostico_nevadas_24hs/FeatureServer/0` · `https://gis.minseg.gob.ar/server/rest/services/Hosted/pronostico_nevadas_48hs/FeatureServer/0` | no relevados | **candidata** → rol `pronostico` del fenómeno nieve con horizonte explícito. Tarea: inspeccionar campos y emisor (¿SMN? ¿CONAE `MOM_GFS025_SN24hs`?); si es CONAE, ir al WMS público que `docs/aparcamientos_camiones.md` ya identificó |
| nieve (susceptibilidad estática) | PeligroAvalanchaNieve | `https://gis.minseg.gob.ar/server/rest/services/Hosted/PeligroAvalanchaNieve/FeatureServer/0` | no relevados | candidata → prior estático por tramo cordillerano (como `vulnerabilidad` en `reglas_probabilidad.yaml`); una carga, sin corrida periódica |
| bloqueo (remoción en masa, estática) | Peligro_RemocionenMasa · PeligroDeslizPlanar · PeligroDeslizRotacional · Peligrosidad_Movimientos_de_Ladera | `https://gis.minseg.gob.ar/server/rest/services/Hosted/Peligro_RemocionenMasa/FeatureServer/0` · `https://gis.minseg.gob.ar/server/rest/services/Hosted/PeligroDeslizPlanar/FeatureServer/0` · `https://gis.minseg.gob.ar/server/rest/services/Hosted/PeligroDeslizRotacional/FeatureServer/0` · `https://gis.minseg.gob.ar/server/rest/services/Hosted/Peligrosidad_Movimientos_de_Ladera/FeatureServer/0` | no relevados (SEGEMAR) | candidata → mismo uso: prior estático de "corte por derrumbe" para lluvia intensa en tramos susceptibles. Preferir el WFS público de SEGEMAR (`sigam.segemar.gov.ar/geoserver217/wfs`, §5) si publica las mismas capas |
| visibilidad (ceniza) | Riesgo_volcánico_SEGEMAR · VolcanesArgSegemar2025 | `https://gis.minseg.gob.ar/server/rest/services/Hosted/Riesgo_volc%C3%A1nico_SEGEMAR/FeatureServer/0` · `https://gis.minseg.gob.ar/server/rest/services/Hosted/VolcanesArgSegemar2025/FeatureServer/0` | `estado` (regla observada `estado <> 'Verde'`), resto no relevado | candidata baja → contexto para pasos cordilleranos; upstream público SIGAM/OAVV. Sin fenómeno propio en el motor hoy |
| — (sismo) | INPRES | `https://gis.minseg.gob.ar/server/rest/services/Hosted/INPRES/FeatureServer/0` | `idsismo, pubdate, magnitude, epiczone, depth, intensity, provincia, lat_, lon_` (últimos 50) | descartada → sin fenómeno en el motor; si algún día entra, upstream público RSS `contenidos.inpres.gob.ar/rss/ultimos50.xml` |
| meteo (espejo SMN) | Sistema_Meteorologico_Nacional | `https://gis.minseg.gob.ar/server/rest/services/Hosted/Sistema_Meteorologico_Nacional/FeatureServer/{0..5}` = `Estaciones`, `Localidades`, `Pronosticos`, `Alertas_Temperatura`, `Alertas_Corto_Plazo`, `Alertas` | no relevados | descartada → duplica `tiepre` (estaciones), `smn_alertas`, `smn_acp`, `smn_cap`. Sólo interesa `/2 Pronosticos` si trae el pronóstico por localidad del SMN (no verificado) |
| puente / cruce de cauce | Cruces_y_puentes | `https://gis.minseg.gob.ar/server/rest/services/Hosted/Cruces_y_puentes/FeatureServer/0` (`puentes`) | no relevados | **candidata** → hoy `probabilidad.py` aproxima "la ruta cruza un cauce" con `puentes_limitados` (sólo los puentes con limitación de peso, de un PDF de la DNV). Un catálogo de todos los cruces cambia esa aproximación. Tarea: contar registros y ver si trae ruta/km; preferir IGN público si es la misma capa |
| exposición vial | Infraestructura_de_transporte | `https://gis.minseg.gob.ar/server/rest/services/Hosted/Infraestructura_de_transporte/FeatureServer/{0..4}` = `balanzas`, `estaciones_omnibus`, `estaciones_servicio`, `indicadores_km`, `peajes` | `/3`: 2.202 puntos **sin campo de ruta** (`sources/red_vial/SIGVIAL.md`); resto no relevado | `/3 indicadores_km` descartada → no ubica un km sin ruta; las progresivas salen del SIG Vial de la DNV. `/4 peajes` y `/0 balanzas`: candidata baja como puntos de retención, sin tarea hasta que haga falta |
| red (referencia IGN) | Rutas_Nacionales · Rutas_Provinciales | `https://gis.minseg.gob.ar/server/rest/services/Hosted/Rutas_Nacionales/FeatureServer/52` · `https://gis.minseg.gob.ar/server/rest/services/Hosted/Rutas_Provinciales/FeatureServer/51` | `rtn, typ, rst, hct, fdc, sag` (IGN; 2.711 y 12.800 tramos; sin token) | descartada → `red_vial` ya está anclada al SIG Vial de la DNV y a `Rutas_RA`; sirven sólo para cruzar |
| nieve (operación invernal) | Puntos_Invernales | `https://gis.minseg.gob.ar/server/rest/services/Hosted/Puntos_Invernales/FeatureServer/0` | no relevados | candidata → inspeccionar: si son retenes/portales del Plan Invierno, complementan `aparcaderos` y `pasos_gna` |
| — (energía) | Cortes · FC_Cortes | `https://gis.minseg.gob.ar/server/rest/services/Hosted/Cortes/FeatureServer/2` · `https://gis.minseg.gob.ar/server/rest/services/Hosted/FC_Cortes/FeatureServer/0` | `empresa, subestacion, alimentador, usuarios_afectados, hora_estimada_de_normalizacion` | descartada → cortes de **energía eléctrica** (ENRE), no de ruta (`docs/fuentes_portal_minseg.md`) |
| — (sequía) | Riesgo_de_sequías · PSI_INA | `https://gis.minseg.gob.ar/server/rest/services/Hosted/Riesgo_de_sequ%C3%ADas/FeatureServer/0` · `https://gis.minseg.gob.ar/server/rest/services/Hosted/PSI_INA/FeatureServer/{0,1,2}` (`psi_caudal_tri_1970_2025`, `psi_caudal_max_1970_2025`, `psi_PMA_1980_2025`) | no relevados | descartada → no es disrupción vial; a lo sumo antecedente, y eso ya lo cubre `conae` |
| geo base | Provincias_Regiones · Departamentos_Argentina · Localidades | `https://gis.minseg.gob.ar/server/rest/services/Hosted/Provincias_Regiones/FeatureServer/0` · `https://gis.minseg.gob.ar/server/rest/services/Hosted/Departamentos_Argentina/FeatureServer/0` · `https://gis.minseg.gob.ar/server/rest/services/Hosted/Localidades/FeatureServer/65` | no relevados | candidata baja → `red_vial.provincia` es NULL en toda la red; un polígono de provincias lo llena en una pasada. Preferir el WFS público del IGN (mismo dato, licencia clara) |
| hidro base | Cuencas_hidrograficas · cursos_de_agua | `https://gis.minseg.gob.ar/server/rest/services/Hosted/Cuencas_hidrograficas/FeatureServer/18` · `https://gis.minseg.gob.ar/server/rest/services/Hosted/cursos_de_agua/FeatureServer/0` | no relevados | candidata baja → `cursos_de_agua` × `red_vial` da los cruces ruta-cauce que hoy faltan (ver Cruces_y_puentes). Preferir IGN público |
| inundación urbana (patrón) | cotas_colon · Intersección_de_Cotas__y_Censo | `https://gis.minseg.gob.ar/server/rest/services/Hosted/cotas_colon/FeatureServer/29` · `https://gis.minseg.gob.ar/server/rest/services/Hosted/Intersecci%C3%B3n_de_Cotas__y_Censo/FeatureServer/0` | `cota_local, contourmin/max` · `poblacion_afectada, viviendas_afectadas, razon_afectacion` (según Concordia en `key_sources`) | descartada → escenarios urbanos de evacuación, fuera de alcance. Vale como **patrón**: cota INA → banda de cota → área → censo (`key_sources.concordia_scenarios`) |
| fuego (observación) | Focos_VIIRS | `https://gis.minseg.gob.ar/server/rest/services/Hosted/Focos_VIIRS/FeatureServer/2` | no relevados | descartada → `focos_viirs` consume el upstream público de Esri/NASA (§5) |
| fuego (riesgo SNMF) | Riesgo_de_incendios | `https://gis.minseg.gob.ar/server/rest/services/Hosted/Riesgo_de_incendios/FeatureServer/0` | `estado, vigencia, obs1..obs4` + polígono | descartada → `fwi` ya trae el índice numérico; este es el semáforo derivado |
| — (bajante) | Mapa_Bajante_Paraná | `https://gis.minseg.gob.ar/server/rest/services/Hosted/Mapa_Bajante_Paran%C3%A1/FeatureServer/{0..22}` — 23 capas, entre ellas `/7 Eventos_activos_Protección_Civil`, `/11 Estado_de_aguas_INA`, `/4 Remoción_en_masa_PROVINCIAS` | no relevados | candidata baja → inspeccionar `/7` y `/11`: pueden ser vistas vivas de eventos e INA distintas de las de arriba |

## 4. Patrones de consulta observados

**Estadísticas sobre el formulario de eventos** (13 queries observadas en `siname-endpoints.json`,
todas contra `service_acc…/FeatureServer/0/query`; transcriptas, no copiadas):

```
where=fhinicio BETWEEN timestamp '2026-07-17 03:00:00' AND CURRENT_TIMESTAMP
&outStatistics=[{"onStatisticField":"nivel1","outStatisticFieldName":"count_result","statisticType":"count"}]
&groupByFieldsForStatistics=nivel1&orderByFields=nivel1 ASC
&resultOffset=0&resultRecordCount=50&returnGeometry=false&spatialRel=esriSpatialRelIntersects&f=json
```

Variantes: `sum` de `familias_evacuadas_total` (y de las otras métricas `personas_*_total`,
`viviendas_afectadas_total`) sin `groupBy`; listado `orderByFields=fhinicio DESC` con
`resultRecordCount=100`; y `where=(fhinicio<CURRENT_TIMESTAMP) AND (fhinicio BETWEEN …)`.
El histórico ofrece presets "Últimos 30 días / 7 días / Hoy / Histórico" y filtra por
`provincia`, `nivel1`, `status` (`Extinguido`, `Terminado`) y `region`. Para B esto es la
receta de una lectura barata: `returnGeometry=false` + `outStatistics` cuesta una llamada y no
mueve un registro; la lectura de detalle se hace filtrada por `nivel1`/`danio_transporte` y
por `fhinicio`, paginada con `resultOffset`.

**"Análisis de Impacto"** (widget SituationAwareness, app `fa4db0691955…`; según
`MASTER_SPEC` §8 y `key_sources.siname_impact` — sale de un HAR nativo que **no está copiado**,
así que acá es cita, no verificación): el cliente construye un **buffer de ~10 km** (233
vértices, polígono precalculado, no `distance=` del servidor) y dispara **38 queries** con el
mismo polígono, `geometryType=esriGeometryPolygon&spatialRel=esriSpatialRelIntersects&returnCountOnly=true&returnGeometry=false&inSR=102100&outSR=102100`
sobre eventos activos, localidades, salud, combustibles, escuelas, plantas, rutas
provinciales/51, ferrocarril/45, aeropuertos, organizaciones de respuesta; y un **segundo anillo
de ~80 km** con 15 queries sobre 14 capas (barrios populares, centrales nucleares, parques
industriales, brigadas SNMF, centros de evacuación, puertos, universidades…). El motivo del
80 km no se resolvió. B ya tiene el equivalente resuelto con `geography` + `evento_tramo` a
`radio_geom_m`; lo único que vale la pena copiar es la idea de **radio por capa**, no el número.

**Reglas de umbral observadas en los renderers** (de `key_sources`, no de documentación oficial;
validar antes de copiar):

| Fuente | Regla observada | Lectura |
|---|---|---|
| PNA `DSIG_Altura_Rios` | `evacuacion <= registro` → evacuación; `registro >= alerta AND registro <> evacuacion` → alerta | los umbrales van en el registro; A anota un posible solape alerta/evacuación |
| NOA `EstacionesHidroNOAV5` | `estado = 'Alerta'` | el estado viene ya calculado |
| SEGEMAR `Riesgo_volcánico_SEGEMAR` | `estado <> 'Verde'` | semáforo del OAVV |
| VIIRS (cluster propio de SINAME) | ventana ~36 h; `join_count >= 25` para "zona riesgosa"; renderer 1-100 alerta potencial, >100 riesgo | el algoritmo de clustering no está expuesto (no afirmar DBSCAN) |
| SMN `Alertas_SMN` | tipos `37 lluvia · 39 viento · 40 niebla · 41 tormentas · 42 nieve · 47 Zonda`; severidad `3 amarillo · 4 naranja · 5 rojo`; calor/frío `2/3/4` | **discrepancia**: `smn/FUENTE.md` de B verificó contra la simbología del portal que `40` es "Advertencias (aviso genérico)", no niebla. Hasta resolverla, vale lo de B |

## 5. Upstreams primarios que evitan el portal

| Organismo | Endpoint | Estado en B |
|---|---|---|
| SMN alertas / avisos / advertencias | `https://ws2.smn.gob.ar/alertas`, `/avisos_a_muy_corto_plazo`, `/advertencias` (listados como API pública por `key_sources`) | **Verificado el 2026-08-17: NO son una API.** Los tres devuelven 200 con el **HTML de la web del SMN** (~100 kB de `<!DOCTYPE html…`), no JSON. B usa los feeds CAP `ssl.smn.gob.ar/feeds/CAP/…` (`smn_cap`, CC BY 4.0), que sí lo son |
| SMN API (upstream del espejo) | `https://api-test.smn.gob.ar/v1/warning/{alert,heat,cold}/area` y `/shortterm` — IDs `37 lluvia, 39 viento, 40 niebla(?), 41 tormentas, 42 nieve, 47 Zonda`; severidad `3/4/5`, calor-frío `2/3/4`; campos `date1..date4`, `max_level<N>_<id>`, `desc<N>` | **no es contrato público** (host `api-test`). B ya lo probó: un 200 con `[]` aislado y después 401 sostenido (`smn_acp/FUENTE.md`); no usar. Ojo: `ws2.smn.gob.ar` no es el `ws.smn.gob.ar` que B midió caído en `fuentes_candidatas.md` §1.4 |
| SHN | `https://www.hidro.gob.ar/cap/CapRP_xml.asp` (Río de la Plata), `https://www.hidro.gob.ar/cap/CapCosta_xml.asp` (costa bonaerense), CAP 1.2 | **consumido por `shn`** |
| INA | `https://alerta.ina.gob.ar/a5` (API), `https://alerta.ina.gob.ar/geoserver/public2/ows` (WFS: `ultimas_alturas_con_timeseries`, `precip_*_view`, `tramos_condicion_params`) | **consumido por `ina`, `ina_wfs`, `ina_pluviometros`** |
| CONAE | `https://geoservicios2.conae.gov.ar/geoserver/EstatusHidrico/wms` (`MHS_GPMIMERG_APIDIARIO_1`), `https://geoservicios2.conae.gov.ar/geoserver/wms` (`PrecipitacionAcumulada:MOM_GFS025_SN24hs_1`, `…SN48hs_1`), `https://geoservicios2.conae.gov.ar/geoserver/Inundaciones/wms`, `https://geoservicios3.conae.gov.ar/geoserver/HumedadDeSuelos/wms` | **consumido por `conae`** (API, percentiles, número de curva, agua en superficie); las capas de nieve `MOM_GFS025_SN24/48hs` son la candidata natural para "pronóstico de nevadas" (§3) |
| NASA FIRMS / VIIRS | `https://services9.arcgis.com/RHVPKKiFTONKtxq3/arcgis/rest/services/Satellite_VIIRS_Thermal_Hotspots_and_Fire_Activity/FeatureServer/0` | **consumido por `focos_viirs`** |
| SEGEMAR / SIGAM | `https://sigam.segemar.gov.ar/geoserver217/wfs` (`e2.5M.VolcanesInventario`, `VolcanesEvaluacionExposicion`, `VolcanesEvaluacionPeligrosidad`, `VolcanesRiesgoRelativo`, `e5M.AMS.Fallas`) | no consumido; upstream de las capas Peligro*/volcánicas del §3 (no verificado que publique las de remoción en masa) |
| INPRES | `http://contenidos.inpres.gob.ar/rss/ultimos50.xml` | no consumido (sin fenómeno) |
| ORSEP | `https://www.argentina.gob.ar/orsep` — sin dato HTTP público (sigue verificado); el dato SÍ está por el canal SINAME protegido | `orsep` reabierta 2026-08-17 vía la capa del portal, no vía un upstream público; ver §3 y `sources/orsep/FUENTE.md` |
| Pasos | `https://www.argentina.gob.ar/seguridad/pasosinternacionales/listado` · `https://rest-sit.mop.gob.cl/arcgis/rest/services/VIALIDAD/Pasos_Fronterizos/MapServer/0` | **consumidos por `pasos_ar`, `pasos_cl`** |

## 6. Huecos del catálogo

- **Carpetas no listables** con el rol del usuario de A (y del de B, `docs/siname_capas.md` §4):
  `00-GDB_DBM01_MINSEG`, `00-GDBMINSEG`, `DB_ARGIS_TABLEROS`, `Geofuego_GPTools`, `PatentesPSV`
  (`Utilities` sí). Los 628 son lo visible/descubrible, no todo el servidor.
- **Falta el `services?f=pjson` de la raíz** guardado como archivo: A reconstruyó el catálogo
  recorriendo `Hosted` y los servicios raíz, no desde el JSON del directorio. Sin él no se puede
  probar que la lista es completa ni comparar `folders[]`/`services[]` en el tiempo. B lo puede
  bajar con `ClienteSiname` en una llamada; es la primera cosa que conviene hacer si se
  vuelve a mirar el portal.
- `Hosted.txt` de A declara 3 `VectorTileServer` que no están en el catálogo (discrepancia
  anotada por A, sin causa).
- Sin campos para la mayoría de las capas del §3: el catálogo compacto no describe capas. Lo
  que hay de campos viene del descubrimiento de B (65 servicios) y de las 17 `key_sources`.
- `Arg_RP10/50/100/500` y `pron_1/2/3` (MapServer raíz) están sólo identificados por nombre:
  no etiquetar como períodos de retorno ni pronóstico hasta leer su metadata.
- Semántica del ID `40` del SMN (niebla vs. advertencia genérica), ver §4.
- Licencia por capa: ninguna capa del portal declara términos; ver `docs/licencias_fuentes.md`.

## 7. Enlaces

`docs/siname.md` · `docs/siname_capas.md` · `docs/fuentes_portal_minseg.md` ·
`docs/fuentes_candidatas.md` · `docs/aparcamientos_camiones.md` · `docs/licencias_fuentes.md` ·
`docs/reconocimiento_siname/LEEME.md` · `ingest/sources/siname/FUENTE.md` ·
`ingest/sources/siname/cliente.py`
