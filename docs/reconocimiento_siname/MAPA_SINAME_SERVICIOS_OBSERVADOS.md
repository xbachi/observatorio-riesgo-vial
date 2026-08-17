# Mapa de servicios SINAME observados
**Base:** HARs aportados durante la investigación (16-ago-2026).  
**Alcance:** este inventario reconstruye lo que efectivamente apareció en las capturas. No es una afirmación de que enumere todo el ArcGIS Server: para eso hace falta el JSON del directorio raíz `/server/rest/services?f=pjson` y recorrer cada carpeta.
## Resumen

- **83 servicios internos únicos** observados bajo `gis.minseg.gob.ar/server/rest/services`.
- **1309 requests** hacia esos servicios en el conjunto de HARs.
- Todos los service roots observados son `FeatureServer`; además existen fuentes externas directas WMS/WFS/ImageServer/MapServer que no aparecen en ese directorio interno.
## Mapa lógico

```text
SINAME
├── Eventos / operación
├── Transporte / logística
├── Meteorología
├── Hidrología / inundación
├── Incendios
├── Geología / sismo / volcanes
├── Infraestructura / capacidades
├── Demografía / vulnerabilidad
├── Contexto territorial
├── Ejercicios / escenarios especiales
└── Administración / soporte

Fuentes externas directas (fuera del directorio interno)
├── INA
├── CONAE
├── SEGEMAR
├── NASA/Esri VIIRS
├── Sentinel-2 / MODIS / GOES
└── IGN
```
## Eventos / operación (7)
| Servicio | Layers observados | Requests | Prioridad logística | Upstream conocido |
|---|---|---:|---|---|
| `Centros_de_Evacuacion` | 0 | 23 | **ALTA** | No confirmado desde las capturas |
| `centros_evacuacion` | 0 | 5 | **ALTA** | No confirmado desde las capturas |
| `eventos_siname` | 0 | 53 | **ALTA** | No confirmado desde las capturas |
| `service_acc7554b29a44efb81ebb5425155bd8f` | 0 · Formulario_de_Eventos_SINAME_Xv2X · Point; 1 · rep_unidades; 2 · rep_organizacion | 139 | **ALTA** | No confirmado desde las capturas |
| `survey123_9b8cc5c7a65f403ba0d7e5e03239437f` | 0 · survey · Point | 17 | **ALTA** | No confirmado desde las capturas |
| `survey123_c656bcae933c4d96880defea9eb98d7f` | 0 · survey · Point | 12 | **ALTA** | No confirmado desde las capturas |
| `survey123_c656bcae933c4d96880defea9eb98d7f_results` | 0 | 6 | **ALTA** | No confirmado desde las capturas |

## Transporte / logística (7)
| Servicio | Layers observados | Requests | Prioridad logística | Upstream conocido |
|---|---|---:|---|---|
| `Aeropuertos` | 0 | 5 | **ALTA** | No confirmado desde las capturas |
| `Lineas_de_Ferrocarril` | 45 | 5 | **ALTA** | No confirmado desde las capturas |
| `Pasos_Fronterizos_GNA` | 1 | 1 | **ALTA** | Gendarmería Nacional / pasos fronterizos |
| `puertos_zarate` | 0 | 5 | **ALTA** | No confirmado desde las capturas |
| `Rutas_Nacionales_Vista` | 52 | 1 | **ALTA** | No confirmado desde las capturas |
| `Rutas_Provinciales` | 51 | 5 | **ALTA** | No confirmado desde las capturas |
| `Rutas_RA` | 0 | 2 | **ALTA** | No confirmado desde las capturas |

## Meteorología (4)
| Servicio | Layers observados | Requests | Prioridad logística | Upstream conocido |
|---|---|---:|---|---|
| `Alertas_SMN` | 0 · Alertas_SMN · Polygon | 165 | **ALTA** | SMN |
| `pronostico_nevadas_24hs` | 0 | 1 | **ALTA** | No confirmado desde las capturas |
| `Sistema_Meteorologico_Nacional` | 0 · Estaciones · Point; 1 · Localidades · Point; 2 · Pronosticos · Point | 16 | **ALTA** | SMN |
| `SMN_aviso_corto_plazo` | 0 · SMN - Avisos a muy corto plazo · Polygon | 126 | **ALTA** | SMN |

## Hidrología / inundación (12)
| Servicio | Layers observados | Requests | Prioridad logística | Upstream conocido |
|---|---|---:|---|---|
| `Alertas_SHN_Costa_Bonaerense` | 0 · Alertas_SHN_Costa_Bonaerense · Polygon | 15 | **ALTA** | SHN (Costa Bonaerense; XML identificado en investigación previa) |
| `Alertas_SHN_Rio_de_la_Plata` | 0 · Polygon layer · Polygon | 15 | **ALTA** | SHN (Río de la Plata; CapRP_xml.asp identificado) |
| `Cuencas_hidrograficas` | 18 · Cuencas_hidrograficas · Polygon | 5 | **ALTA** | No confirmado desde las capturas |
| `Cuerpos_de_Agua` | 0 · areas_de_aguas_continentales_perenne · Polygon | 5 | **ALTA** | No confirmado desde las capturas |
| `cursos_de_agua` | 0 · cursos_de_agua · Polyline | 5 | **ALTA** | No confirmado desde las capturas |
| `DSIG_Altura_Rios` | 0 · Altura_rios · Point | 31 | **ALTA** | Prefectura Naval Argentina (PNA) |
| `Estaciones_INA_API` | 0 · Estaciones_INA_API · Point; 1 · Histórico_de_Alturas | 5 | **ALTA** | INA |
| `EstacionesHidroNOAV5` | 0 · EstacionesHicroNOAV5 · Point | 18 | **ALTA** | Comisiones Pilcomayo/Bermejo + fuente hidroeléctrica observada |
| `ORSEP_Presas` | 0 | 1 | **ALTA** | ORSEP |
| `Riesgo_de_sequías` | 0 · riesgo_de_sequias · Polygon | 5 | **ALTA** | No confirmado desde las capturas |
| `Situación_hidrológica_en_Cuenca_Del_Plata_INA` | 0 · situacion_hidrologica_delplata · Polyline | 3 | **ALTA** | INA |
| `Tramos_de_Ríos_Subterraneos` | 46 | 5 | **ALTA** | No confirmado desde las capturas |

## Incendios (3)
| Servicio | Layers observados | Requests | Prioridad logística | Upstream conocido |
|---|---|---:|---|---|
| `brigadas_SNMF` | 0 · brigadas_SNMF · Point | 18 | **MEDIA** | SNMF |
| `Riesgo_de_incendios` | 0 · Riesgo de incendios · Polygon | 16 | **ALTA** | SNMF |
| `SNMFRiesgotrimestral` | 0 · SNMFRiesgotrimestral · Polygon | 5 | **MEDIA** | SNMF |

## Geología / sismo / volcanes (4)
| Servicio | Layers observados | Requests | Prioridad logística | Upstream conocido |
|---|---|---:|---|---|
| `INPRES` | 0 · INPRES - Ultimos 50 sismos · Point | 16 | **ALTA** | INPRES |
| `Peligrosidad_Movimientos_de_Ladera` | 0 · PeligrosidadMovimientosLadera · Point | 6 | **ALTA** | No confirmado desde las capturas |
| `VolcanesArgSegemar2025` | 0 · VolcanesARG_2025 · Point | 14 | **ALTA** | SEGEMAR |
| `Zonificación_sismica` | 0 · zonificacion_sismica · Polygon | 5 | **MEDIA** | No confirmado desde las capturas |

## Infraestructura / capacidades (17)
| Servicio | Layers observados | Requests | Prioridad logística | Upstream conocido |
|---|---|---:|---|---|
| `Bomberos_para_SINAME` | 0 · Formulario · Point | 14 | **MEDIA** | No confirmado desde las capturas |
| `Centrales_nucleares` | 0 | 6 | **MEDIA** | No confirmado desde las capturas |
| `Cinotecnia` | 0 · Cinotecnia · Point | 17 | **MEDIA** | No confirmado desde las capturas |
| `Comisarías` | 0 · cipet_policia · Point | 7 | **MEDIA** | No confirmado desde las capturas |
| `Estaciones_de_Bombeo` | 50 | 5 | **MEDIA** | No confirmado desde las capturas |
| `Estaciones_Elevadoras` | 49 | 5 | **MEDIA** | No confirmado desde las capturas |
| `FFSS___Ubicaciones_2024_v5` | 0 · FFSS - Ubicaciones 2024_v5 · Point | 12 | **MEDIA** | No confirmado desde las capturas |
| `Hospitales_CIPET` | 2 · cipet_hospitales · Point | 16 | **MEDIA** | No confirmado desde las capturas |
| `Mapa_de_Cuidados_MMGYD` | 4 · mapa-cuidados-mmgyd · Point | 7 | **MEDIA** | No confirmado desde las capturas |
| `Ministerios_de_Educación` | 58 | 5 | **MEDIA** | No confirmado desde las capturas |
| `Organizaciones_civiles_de_respuesta` | 0 · Resgistro ROR · Point | 17 | **MEDIA** | No confirmado desde las capturas |
| `Parques_Nacionales` | 0 | 6 | **MEDIA** | No confirmado desde las capturas |
| `ParquesIndustriales` | 0 | 6 | **MEDIA** | No confirmado desde las capturas |
| `Plantas_Depuradoras` | 48 | 5 | **MEDIA** | No confirmado desde las capturas |
| `Plantas_Potabilizadoras` | 47 | 5 | **MEDIA** | No confirmado desde las capturas |
| `Recursos_de_Infraestructura` | 1; 2; 3 · Combustibles · Point; 4; 5; 6; 7 · Centros_Salud · Point; 9; 10; 11; 12; 14; 15; 17; 19; 20; 24 | 90 | **MEDIA** | No confirmado desde las capturas |
| `Universidades` | 57 | 6 | **MEDIA** | No confirmado desde las capturas |

## Demografía / vulnerabilidad (11)
| Servicio | Layers observados | Requests | Prioridad logística | Upstream conocido |
|---|---|---:|---|---|
| `BarriosPopulares` | 0 · BarriosPopulares · Polygon | 11 | **MEDIA** | No confirmado desde las capturas |
| `BarriosZarate` | 0 | 5 | **MEDIA** | No confirmado desde las capturas |
| `Comunidades_Originaria` | 0 | 5 | **MEDIA** | No confirmado desde las capturas |
| `Densidad_Poblacional_por_Departamento` | 0 · Densidad Poblacional por Departamento · Polygon | 3 | **MEDIA** | No confirmado desde las capturas |
| `departamentos__pob` | 0 | 1 | **MEDIA** | No confirmado desde las capturas |
| `Indec2022V1` | 0 · Indec2022V1 · Polygon | 22 | **MEDIA** | No confirmado desde las capturas |
| `Indec2022V1_Puntos` | 0 | 4 | **MEDIA** | No confirmado desde las capturas |
| `indice_de_privacion_material_de_los_hogares_por_radio_2022` | 0 · Export_indice_de_privacion_material_de_los_hogares_por_radio_2022 · Polygon | 5 | **MEDIA** | No confirmado desde las capturas |
| `Indice_de_vulnerabilidad_social_ante_desastres_2022_(Dep)` | 0 · ivsd_2022_depto · Polygon | 5 | **MEDIA** | No confirmado desde las capturas |
| `Población_por_Departamento` | 0 · Población por Departamento · Polygon | 3 | **MEDIA** | No confirmado desde las capturas |
| `UrbanizacionesCerradasBsAsV1` | 0 | 5 | **MEDIA** | No confirmado desde las capturas |

## Contexto territorial (10)
| Servicio | Layers observados | Requests | Prioridad logística | Upstream conocido |
|---|---|---:|---|---|
| `Curvas_de_nivel_IGN` | 0 · curvas_de_nivel_ign · Polyline | 5 | **BAJA** | IGN |
| `Departamento` | 0 · departamento · Polygon | 4 | **BAJA** | No confirmado desde las capturas |
| `Departamentos_Argentina` | 0 | 5 | **BAJA** | No confirmado desde las capturas |
| `Localidades` | 65 · Localidades · Point | 16 | **BAJA** | No confirmado desde las capturas |
| `paises_america` | 0 · América · Polygon | 5 | **BAJA** | No confirmado desde las capturas |
| `Parajes` | 0 | 4 | **BAJA** | No confirmado desde las capturas |
| `Provincias_Argentinas` | 30 | 48 | **BAJA** | No confirmado desde las capturas |
| `Provincias_Argetina` | 0 · provincias_ign · Polygon | 111 | **BAJA** | No confirmado desde las capturas |
| `Provincias_Regiones` | 0 | 6 | **BAJA** | No confirmado desde las capturas |
| `Regiones` | 7 | 3 | **BAJA** | No confirmado desde las capturas |

## Ejercicio / escenario especial (2)
| Servicio | Layers observados | Requests | Prioridad logística | Upstream conocido |
|---|---|---:|---|---|
| `EjercicioAtucha2025` | 0 | 5 | **BAJA** | No confirmado desde las capturas |
| `lugares_interes_zarate` | 0 | 5 | **BAJA** | No confirmado desde las capturas |

## Administración / soporte (6)
| Servicio | Layers observados | Requests | Prioridad logística | Upstream conocido |
|---|---|---:|---|---|
| `a17097` | 0 · qd56f1 · Point | 5 | **BAJA** | No confirmado desde las capturas |
| `acdb74` | 0 · qf70b1 · Polygon | 4 | **BAJA** | No confirmado desde las capturas |
| `App_User_Advanced_Tracking` | no resuelto | 2 | **BAJA** | No confirmado desde las capturas |
| `dummy_layer_1` | 0 | 1 | **BAJA** | No confirmado desde las capturas |
| `dummy_layer_2` | 0 | 1 | **BAJA** | No confirmado desde las capturas |
| `Usuarios_Indicador_VW` | 0 | 1 | **BAJA** | No confirmado desde las capturas |

## Fuentes externas directas observadas

Estas fuentes no dependen del catálogo `gis.minseg.gob.ar/server/rest/services`; las aplicaciones pueden consumirlas directamente o vía proxy.

| Grupo | Host | Endpoint/capa | Protocolo | Función |
|---|---|---|---|---|
| Hidrología | `alerta.ina.gob.ar` | `/geoserver/public2/ows` / tramos_condicion_params | WMS | condición hidrológica de tramos |
| Satélite / hidrología | `geoservicios2.conae.gov.ar` | `/geoserver/EstatusHidrico/wms` / capabilities observado | WMS | estatus hídrico |
| Satélite / inundación | `geoservicios2.conae.gov.ar` | `/geoserver/Inundaciones/wms` / capabilities observado | WMS | inundaciones |
| Satélite / precipitación | `geoservicios2.conae.gov.ar` | `/geoserver/PrecipitacionAcumulada/wms` / capabilities observado | WMS | precipitación acumulada |
| Satélite / suelo | `geoservicios3.conae.gov.ar` | `/geoserver/HumedadDeSuelos/wms` / capabilities observado | WMS | humedad de suelos |
| Geología / volcanes | `sigam.segemar.gov.ar` | `/geoserver217/wfs` / VolcanesInventario / EvaluacionExposicion / EvaluacionPeligrosidad / RiesgoRelativo / Fallas | WFS | amenaza geológica |
| Incendios | `services9.arcgis.com` | `Satellite_VIIRS_Thermal_Hotspots_and_Fire_Activity/FeatureServer/0` / VIIRS thermal hotspots | ArcGIS FeatureServer | focos térmicos / incendios |
| Satélite | `sentinel.arcgis.com` | `Sentinel2/ImageServer` / Sentinel-2 | ArcGIS ImageServer | imagen satelital |
| Satélite | `modis.arcgis.com` | `MODIS/ImageServer` / MODIS | ArcGIS ImageServer | imagen satelital |
| Satélite | `earthlive.maptiles.arcgis.com` | `GOES/GOES31D/MapServer` / GOES | ArcGIS MapServer | meteorología satelital |
| Base cartográfica | `wms.ign.gob.ar` | `GeoWebCache/TMS mapabase_hibrido` / mapabase_hibrido | TMS | base cartográfica |

## Lectura para el producto logístico

El catálogo se divide naturalmente en cuatro capas útiles para nuestro producto: **señales precursoras** (meteorología/hidrología/satélite), **eventos confirmados** (SINAME, Vialidad, etc.), **geometría de exposición** (rutas, fronteras, ferrocarril, aeropuertos) y **activos/impacto** (hospitales, industria, infraestructura crítica, población). El producto debe transformar esas capas en exposición por tramo y ETA, no replicar el dashboard.

## Limitación importante

El directorio REST de ArcGIS Server cataloga servicios publicados en ese ArcGIS Server. No contiene necesariamente las fuentes externas que un Web Map/Web App consume directamente (WMS/WFS/ArcGIS Online, etc.). Por eso `server/rest/services` es una parte central del mapa, pero **no es “todo lo que consume SINAME”**.

## Qué falta para convertir esto en inventario exhaustivo del servidor

Abrir en el navegador autenticado `https://gis.minseg.gob.ar/server/rest/services?f=pjson`, guardar el JSON y subirlo. Con eso se recorren automáticamente `folders[]` y `services[]`, se consulta cada service root/layer y se compara contra este inventario observado para identificar servicios nunca usados en nuestros HARs.
