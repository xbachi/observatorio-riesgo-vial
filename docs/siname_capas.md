# SINAME — capas y servicios (descubrimiento autenticado)

> Generado el 2026-08-15 19:10 UTC con `uv run cli.py siname descubrir`.
> Acceso con **usuario institucional** del portal `gis.minseg.gob.ar`. El token no se guarda en ningún lado ni figura acá.
> Token vigente hasta 2026-08-15 20:10 UTC.

Para cada endpoint se anota qué responde **con token** y qué responde **sin token** (sonda anónima), o el error exacto si falla.

## 1. La app de Experience Builder

Item `84bad1896a3a4b65990920f7e53b4037`

| endpoint | con token | sin token |
|---|---|---|
| `https://gis.minseg.gob.ar/portal/sharing/rest/content/items/84bad1896a3a4b65990920f7e53b4037` | ok | error 403: You do not have permissions to access this resource or perform this operation. |
| `https://gis.minseg.gob.ar/portal/sharing/rest/content/items/84bad1896a3a4b65990920f7e53b4037/data` | ok | error 403: You do not have permissions to access this resource or perform this operation. |

| campo | valor |
|---|---|
| título | Tablero General SINAME |
| tipo | Web Experience |
| owner | minseg_adm |
| access | shared |
| creado | 2022-08-12 14:37 UTC |
| modificado | 2026-08-07 18:24 UTC |
| descripción | Seguimiento de los eventos declarados por el Sistema Nacional de Alerta y Monitoreo de Emergencias (SINAME) con la posibilidad de particularizar el análisis en Incendios, Cortes de Suministro Eléctrico, Inundaciones y Análisis de Impacto. |

### Referencias encontradas en la config de la app

- `itemId` distintos: **2**
- URLs de servicio distintas: **0**
- otras URLs (`url`/`portalUrl` que no son servicios): **1**

- item `07ae4ffec93b4eba836963cec6821062`
- item `3f98dbd8c40c460f8c15b32c1cb011ac`
- otra URL `https://gis.minseg.gob.ar/portal`

## 2. Items referenciados (cascada app → dashboards → webmaps → capas)

- `07ae4ffec93b4eba836963cec6821062` — **Tablero de Eventos Adversos Diarios Mobile** (`Dashboard`, owner `minseg_adm`, access `shared`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
  - encola 2 item(s) y 0 servicio(s) nuevos
- `3f98dbd8c40c460f8c15b32c1cb011ac` — **Tablero de Eventos Adversos Diarios (Selector - DKTP)** (`Dashboard`, owner `minseg_adm`, access `shared`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
  - encola 1 item(s) y 0 servicio(s) nuevos
- `a0d4e36cd61a45be89feb38938aeb56f` → error: El portal respondió error 400: Item does not exist or is inaccessible.
- `f8e29dffa3134dc3a55a5a5546beb81c` — **Tableros SINAME** (`Feature Service`, owner `minseg_adm`, access `shared`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `0060da54bb994965bbfbd8e22f524740` — **Logo AFE (Blanco/Fondo oscuro)** (`Image`, owner `minseg_adm`, access `public`, sin token: responde)
- `3407bd16533d4e75ba6a7c65f03610b3` — **Versión Móvil Eléctrico** (`Dashboard`, owner `minseg_adm`, access `shared`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
  - encola 2 item(s) y 0 servicio(s) nuevos
- `398d45525a4148d09e468d43d05e8ced` — **Eventos Activos** (`Dashboard`, owner `guillermina.morgan`, access `shared`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
  - encola 3 item(s) y 0 servicio(s) nuevos
- `5c3df4dd17b5484e908cb67d6b4373ec` — **Eléctrico** (`Dashboard`, owner `minseg_adm`, access `shared`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `60f851fbcfa84be1b38b8286442f6de4` — **Incendios (IRI) Mobile** (`Dashboard`, owner `minseg_adm`, access `shared`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
  - encola 3 item(s) y 0 servicio(s) nuevos
- `8be18548e2b14d1ab1a497b21a998f84` — **Inundaciones** (`Dashboard`, owner `minseg_adm`, access `shared`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
  - encola 4 item(s) y 0 servicio(s) nuevos
- `d7f2e86a390748e4a169f7faee1ff6bd` — **Incendios (IRI)** (`Dashboard`, owner `minseg_adm`, access `shared`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
  - encola 2 item(s) y 0 servicio(s) nuevos
- `fbc1f0fc7bb44d5ea2e85de917056c96` — **Versión Móvil Inundaciones** (`Dashboard`, owner `minseg_adm`, access `shared`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `99ef921edf7c4ef99be5d005176f9009` — **Flujos Actuales** (`Web Map`, owner `minseg_adm`, access `shared`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
  - capas operacionales: 9
    - `Regiones` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Regiones_Energeticas/FeatureServer/0`
    - `Pto_Region` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Regiones_Energeticas/FeatureServer/3`
    - `Lineas de alta tensión` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/20`
    - `Transformadoras` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/4`
    - `Generadoras_Electricas` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/5`
    - `FC Flujos CAMMESA` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Flujos/FeatureServer/0`
    - `Eventos SINAME` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/eventos_siname/FeatureServer/0`
    - `TB_DemandaRegion` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Demanda_Region/FeatureServer/5`
    - `TB_GeneracionRegion` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Generacion/FeatureServer/5`
  - encola 6 item(s) y 6 servicio(s) nuevos
- `b3eab4cf8a394cbe9dfd738f0fafd42b` — **Cortes** (`Web Map`, owner `minseg_adm`, access `shared`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
  - capas operacionales: 7
    - `Provincias Argentinas` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Provincias_Argentinas/FeatureServer/30`
    - `Lineas de alta tensión` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/20`
    - `Generadoras Electricas` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/5`
    - `Transformadoras` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/4`
    - `Centros de Salud` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/7`
    - `Bomberos` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/8`
    - `FC Cortes` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Cortes/FeatureServer/2`
  - encola 5 item(s) y 2 servicio(s) nuevos
- `6d6038f0f3be4b5285e17d7d65e2b45c` — **Nuevo Mapa de Eventos Adversos** (`Web Map`, owner `guillermina.morgan`, access `shared`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
  - capas operacionales: 8
    - `Provincias Argentinas` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Provincias_Argentinas/FeatureServer/30`
    - `Formulario de Eventos SINAME (v2) - Formulario de Eventos SINAME Xv2X` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer/0`
    - `Copia de Formulario de Eventos SINAME (v2) - Formulario de Eventos SINAME Xv2X` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer/0`
    - `Eventos` → `(sin url)`
    - `Formulario de Eventos SINAME (v2) - Rep organizacion` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer/2`
    - `Formulario de Eventos SINAME (v2) - Rep unidades` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer/1`
    - `Formulario de Eventos SINAME (v2) - Rep organizacion` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer/2`
    - `Formulario de Eventos SINAME (v2) - Rep unidades` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer/1`
  - encola 2 item(s) y 2 servicio(s) nuevos
- `6fd88ee331ef438f8e95b6fef7985ec9` — **Nuevo Mapa de Eventos Adversos Activos-Para tablero** (`Web Map`, owner `guillermina.morgan`, access `shared`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
  - capas operacionales: 22
    - `Provincias Argentinas` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Provincias_Argentinas/FeatureServer/30`
    - `Estado de Rutas Nacionales y Provinciales` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Rutas_RA/FeatureServer/0`
    - `FFAA Desplegadas` → `https://gis.minseg.gob.ar/portal/sharing/servers/a999204a3bbc411fa8722072c713b923/rest/services/Hosted/service_718ab7650f7046a09ccc013e063eedbc/FeatureServer/0`
    - `Sismos sentidos (Últ. 24hs) - INPRES` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/INPRES/FeatureServer/0`
    - `Aeropuertos no operativos` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Aeropuertos/FeatureServer/0`
    - `Avisos a corto plazo (SMN)` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/SMN_aviso_corto_plazo/FeatureServer/0`
    - `Eventos` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer/0`
    - `Incendios` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer/0`
    - `Pasos Fronterizos Internacionales (GNA)` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Pasos_Fronterizos_GNA/FeatureServer/1`
    - `Formulario de Eventos SINAME (v2) - Rep organizacion` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer/2`
    - `Formulario de Eventos SINAME (v2) - Rep unidades` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer/1`
    - `Formulario de Eventos SINAME (v2) - Rep organizacion` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer/2`
    - `Formulario de Eventos SINAME (v2) - Rep unidades` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer/1`
    - `service_acc7554b29a44efb81ebb5425155bd8f - rep_organizacion` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer/2`
    - `service_acc7554b29a44efb81ebb5425155bd8f - rep_unidades` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer/1`
    - `Formulario de Eventos SINAME (v2) - Rep organizacion` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer/2`
    - `Formulario de Eventos SINAME (v2) - Rep unidades` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer/1`
    - `Formulario de Eventos SINAME (v2) - Rep organizacion` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer/2`
    - `Formulario de Eventos SINAME (v2) - Rep unidades` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer/1`
    - `Formulario de Eventos SINAME (v2) - Rep organizacion` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer/2`
    - `Formulario de Eventos SINAME (v2) - Rep unidades` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer/1`
    - `Estaciones INA API - Histórico de Alturas` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Estaciones_INA_API/FeatureServer/1`
  - encola 9 item(s) y 8 servicio(s) nuevos
- `9423e56642344be190dce8dd26acd14d` — **Formulario de Eventos SINAME (v2)_results** (`Feature Service`, owner `minseg_adm`, access `shared`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `032d2151f43b48af8547462200f2beff` → error: El portal respondió error 403: You do not have permissions to access this resource or perform this operation.
- `939e7b45b5c6486d989078be35c1b6a5` — **iri_map_departamentos** (`Web Map`, owner `minseg_adm`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
  - capas operacionales: 2
    - `minseg_fpi_localidades` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/test_gdb/FeatureServer/0`
    - `Provincias Argentina` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Provincias_Argetina/FeatureServer/0`
  - encola 4 item(s) y 2 servicio(s) nuevos
- `dd28c2bc521f4a9c9de2a5324133c2af` → error: El portal respondió error 403: You do not have permissions to access this resource or perform this operation.
- `0e44fc0cdb444adc9f8d52652390ffb8` — **SHN Avisos Río de la Plata** (`Web Map`, owner `minseg_adm`, access `shared`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
  - capas operacionales: 1
    - `SHN Avisos Río de la Plata` → `https://gis.minseg.gob.ar/portal/sharing/servers/be7cf29b96e947418d6ca6482d4308b0/rest/services/Hosted/alertatodo/FeatureServer/0`
  - encola 2 item(s) y 2 servicio(s) nuevos
- `2b9c99086c284c78b44c5d0a44d58d88` — **Seguimiento de Represas ORSEP** (`Web Map`, owner `minseg_adm`, access `shared`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
  - capas operacionales: 2
    - `Provincias Argentina` → `https://sig.prefecturanaval.gob.ar/server/rest/services/Hosted/Provincias_Argetina/FeatureServer/0`
    - `ORSEPpresas_2023 - valores` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/ORSEP_Presas/FeatureServer/0`
  - encola 2 item(s) y 2 servicio(s) nuevos
- `3d8160706b1c4a91b5d148778e3b865f` — **Inundaciones - General** (`Web Map`, owner `minseg_adm`, access `shared`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
  - capas operacionales: 38
    - `Límites y lugares` → `https://services.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer`
    - `Esri Hydro Reference Overlay` → `https://tiles.arcgis.com/tiles/P3ePLMYs2RVChkJx/arcgis/rest/services/Esri_Hydro_Reference_Overlay/MapServer`
    - `CONAE_EMG_INU_ACT278_R01_Autopista RN3` → `https://gis.minseg.gob.ar/server/rest/services/CONAE_EMG_INU_ACT278_R01__tif/MapServer`
    - `CONAE_EMG_INU_ACT278_3__PlantaDepuradora` → `https://gis.minseg.gob.ar/server/rest/services/CONAE_EMG_INU_ACT278_3__PlantaDepuradora/MapServer`
    - `CONAE_EMG_INU_20250308_Ingeniero_White` → `https://gis.minseg.gob.ar/server/rest/services/CONAE_EMG_INU_20250308_Ingeniero_White/MapServer`
    - `CONAE_EMG_INU__HospitalDrJosePenna` → `https://gis.minseg.gob.ar/server/rest/services/CONAE_EMG_INU__HospitalDrJosePenna/MapServer`
    - `Provincias Argentinas` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Provincias_Argentinas/FeatureServer/30`
    - `Lineas de Ferrocarril` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Lineas_de_Ferrocarril/FeatureServer/45`
    - `Rutas Provinciales` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Rutas_Provinciales/FeatureServer/51`
    - `Rutas Nacionales` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Rutas_Nacionales/FeatureServer/52`
    - `Pasos Fronterizos` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Pasos_Fronterizos/FeatureServer/53`
    - `Recursos de Infraestructura - Puentes (General)` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/15`
    - `Recursos de Infraestructura - Puertos` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/14`
    - `Recursos de Infraestructura - Estaciones de Ferrocarril` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/24`
    - `Recursos de Infraestructura - Aerodromos` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/12`
    - `Recursos de Infraestructura - Antenas` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/11`
    - `Recursos de Infraestructura - Fuerzas_Federales` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/10`
    - `Recursos de Infraestructura - Fuerzas_Armadas` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/9`
    - `Recursos de Infraestructura - Bomberos` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/8`
    - `Recursos de Infraestructura - Centros_Salud` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/7`
    - `Recursos de Infraestructura - Presas` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/6`
    - `Recursos de Infraestructura - Transformadoras` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/4`
    - `Recursos de Infraestructura - Poliductos` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/22`
    - `Recursos de Infraestructura - Oleoductos` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/21`
    - `Recursos de Infraestructura - Lineas de alta tensión` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/20`
    - `Recursos de Infraestructura - Generadoras_Electricas` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/5`
    - `Recursos de Infraestructura - Gasoductos` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/19`
    - `Recursos de Infraestructura - Combustibles` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/3`
    - `Recursos de Infraestructura - Acueducto` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/17`
    - `Recursos de Infraestructura - Clubes_Deportes` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/2`
    - `Universidades` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Universidades/FeatureServer/57`
    - `Ministerios de Educación` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Ministerios_de_Educación/FeatureServer/58`
    - `Recursos de Infraestructura - Centros Educativos` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/1`
    - `Últimas Alturas INA` → `https://gis.minseg.gob.ar/portal/sharing/servers/de25d8447b6c4920a10f5d408921305d/rest/services/Hosted/INA_ultimas_alturas/FeatureServer/2`
    - `Eventos SINAME` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/eventos_siname/FeatureServer/0`
    - `Centros_Evacuados_Con_Evacuados` → `https://gis.minseg.gob.ar/portal/sharing/servers/8b719928e94b4e25b1030fce4d8dc7c9/rest/services/Centros_Evacuados_Con_Evacuados/FeatureServer/1`
    - `Centros de Evacuacion` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Centros_de_Evacuacion/FeatureServer/0`
    - `Centros_Evacuados_Con_Evacuados - Evacuados_Final_StatsTable` → `https://gis.minseg.gob.ar/portal/sharing/servers/8b719928e94b4e25b1030fce4d8dc7c9/rest/services/Centros_Evacuados_Con_Evacuados/FeatureServer/0`
  - encola 15 item(s) y 15 servicio(s) nuevos
- `ed38603a5ec34614943a2aabb6e68b99` — **PNA - Últimas Alturas** (`Web Map`, owner `minseg_adm`, access `shared`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
  - capas operacionales: 30
    - `Límites y lugares` → `https://services.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer`
    - `Esri Hydro Reference Overlay` → `https://tiles.arcgis.com/tiles/P3ePLMYs2RVChkJx/arcgis/rest/services/Esri_Hydro_Reference_Overlay/MapServer`
    - `Provincias Argentinas` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Provincias_Argentinas/FeatureServer/30`
    - `Lineas de Ferrocarril` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Lineas_de_Ferrocarril/FeatureServer/45`
    - `Rutas Nacionales` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Rutas_Nacionales/FeatureServer/52`
    - `Pasos Fronterizos` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Pasos_Fronterizos/FeatureServer/53`
    - `Recursos de Infraestructura - Puentes (General)` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/15`
    - `Recursos de Infraestructura - Puertos` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/14`
    - `Recursos de Infraestructura - Estaciones de Ferrocarril` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/24`
    - `Recursos de Infraestructura - Aerodromos` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/12`
    - `Recursos de Infraestructura - Antenas` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/11`
    - `Recursos de Infraestructura - Fuerzas_Federales` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/10`
    - `Recursos de Infraestructura - Fuerzas_Armadas` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/9`
    - `Recursos de Infraestructura - Bomberos` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/8`
    - `Recursos de Infraestructura - Centros_Salud` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/7`
    - `Recursos de Infraestructura - Presas` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/6`
    - `Recursos de Infraestructura - Transformadoras` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/4`
    - `Recursos de Infraestructura - Poliductos` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/22`
    - `Recursos de Infraestructura - Oleoductos` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/21`
    - `Recursos de Infraestructura - Lineas de alta tensión` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/20`
    - `Recursos de Infraestructura - Generadoras_Electricas` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/5`
    - `Recursos de Infraestructura - Gasoductos` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/19`
    - `Recursos de Infraestructura - Combustibles` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/3`
    - `Recursos de Infraestructura - Acueducto` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/17`
    - `Recursos de Infraestructura - Clubes_Deportes` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/2`
    - `Universidades` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Universidades/FeatureServer/57`
    - `Ministerios de Educación` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Ministerios_de_Educación/FeatureServer/58`
    - `Recursos de Infraestructura - Centros Educativos` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer/1`
    - `DSIG Altura Rios` → `https://gis.minseg.gob.ar/portal/sharing/servers/4b3ceb12c0fa4ba09b71d701e8b7fcb8/rest/services/Hosted/DSIG_Altura_Rios/FeatureServer/0`
    - `Eventos SINAME` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/eventos_siname/FeatureServer/0`
  - encola 1 item(s) y 1 servicio(s) nuevos
- `36dc4251bec7432a9aa0c23ce2b04d9d` — **Alertas de Incendio (Pre)** (`Form`, owner `minseg_adm`, access `public`, sin token: responde)
- `8217aafdcc0f4f90b7e9acd8656cddbe` — **iri_map** (`Web Map`, owner `minseg_adm`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
  - capas operacionales: 18
    - `Imagenes` → `(sin url)`
    - `IRI` → `https://gis.minseg.gob.ar/server/rest/services/fpi/MapServer`
    - `Provincias` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/minseg_pfi_poligonos/FeatureServer/0`
    - `Departamentos` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Departamentos_Afectados/FeatureServer/7`
    - `Referencias (Hybrid)` → `(sin url)`
    - `Riesgo de incendios` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Riesgo_de_incendios/FeatureServer/0`
    - `Vientos` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/ab3eca/FeatureServer/0`
    - `Áreas Protegidas` → `(sin url)`
    - `Transformadores` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/a4c027/FeatureServer/0`
    - `Líneas de alta tensión` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/a1c02f/FeatureServer/0`
    - `Bomberos SINAME` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/Bomberos_SINAME/FeatureServer/0`
    - `Alertas Potenciales` → `(sin url)`
    - `Focos` → `(sin url)`
    - `Incendios` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/eventos_siname/FeatureServer/0`
    - `Bomberos` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/a0fcee/FeatureServer/0`
    - `Incendios no extinguidos` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer/0`
    - `Formulario de Eventos SINAME (v2) - Rep organizacion` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer/2`
    - `Formulario de Eventos SINAME (v2) - Rep unidades` → `https://gis.minseg.gob.ar/server/rest/services/Hosted/service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer/1`
  - encola 23 item(s) y 20 servicio(s) nuevos
- `1dbd514f8f7242418ad2c640204e4fb9` — **Regiones Energeticas** (`Feature Service`, owner `minseg_adm`, access `shared`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `3c66fd32d4c944ca8e9e338af9cdc41e` — **Eventos SINAME** (`Feature Service`, owner `minseg_adm`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `55253142ea534123882314f0d880ddab` — **Dark Gray Canvas Base (WGS84)** (`Vector Tile Service`, owner `esri_livingatlas`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `58d21b1a6bbf46bfafc49d11a0a1dfb7` — **Demanda_Region** (`Feature Service`, owner `minseg_adm`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `b7a71f68254044758d7aca7314413982` — **Generacion** (`Feature Service`, owner `minseg_adm`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `d9c64d8fa86640a7820bdb24eb1b63f5` — **Flujos** (`Feature Service`, owner `minseg_adm`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `2f9556c1b8874b91bc225e5148c5cbcb` — **Provincias Argentinas** (`Feature Service`, owner `minseg_adm`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `5d616bbc75f64e9d81e90b99ab0ffd8c` — **Recursos de Infraestructura** (`Feature Service`, owner `minseg_adm`, access `public`, sin token: responde)
- `5e9b3685f4c24d8781073dd928ebda50` — **Dark Gray Canvas Base** (`Vector Tile Service`, owner `esri_livingatlas`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `747cb7a5329c478cbe6981076cc879c5` — **Dark Gray Canvas Reference** (`Vector Tile Service`, owner `esri_livingatlas`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `e902b0c4d024406d844622523cbbbf45` — **Cortes ENRE** (`Feature Service`, owner `minseg_adm`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `acc7554b29a44efb81ebb5425155bd8f` → error: El portal respondió error 400: Item does not exist or is inaccessible.
- `b995b4d644d0474ca72f325cfd90d3df` — **Formulario de Eventos SINAME (v2)** (`Feature Service`, owner `minseg_adm`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `007d395269ce4e73af953dcb1ef50aa2` — **INPRES - Ultimos 50 sismos** (`Feature Service`, owner `minseg_adm`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `15fb30b548b249a4856e6578f28a5f3d` — **SMN - Avisos a muy corto plazo** (`Feature Service`, owner `minseg_adm`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `5e48e1def1d54321979abd98e5f39ad4` — **Aeropuertos** (`Feature Service`, owner `minseg_adm`, access `public`, sin token: responde)
- `718ab7650f7046a09ccc013e063eedbc` → error: El portal respondió error 400: Item does not exist or is inaccessible.
- `7569c117329a4504b63836dbdff97c7e` — **Rutas RA** (`Feature Service`, owner `guillermina.morgan`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `8428718aaffb482aa91826c1b2ebab06` — **Pasos Fronterizos Internacionales (GNA)** (`Feature Service`, owner `minseg_adm`, access `shared`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `a999204a3bbc411fa8722072c713b923` — **DespliegueFFAA2024** (`Feature Service`, owner `minseg_adm`, access `shared`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `dcbdf604698e43b7b4766fb305449ff2` → error: El portal respondió error 400: Item does not exist or is inaccessible.
- `fd30649b7f2d4f1984bf296623d9e541` — **Estaciones INA API** (`Feature Service`, owner `minseg_adm`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `22ba6e04e4c74aeaa637fa57c9518f04` → error: El portal respondió error 400: Item does not exist or is inaccessible.
- `5091109a36d14e169080619da1a9bf86` — **Provincias Argentina** (`Feature Service`, owner `minseg_adm`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `d8f405cb94944b0d8aab490b392f3220` → error: El portal respondió error 400: Item does not exist or is inaccessible.
- `f00d16aced9a4739a613f64d2a29c26c` — **minseg_iri_localidades** (`Feature Service`, owner `minseg_adm`, access `public`, sin token: responde)
- `6b4a9dcce9104a94a4d5f8ca931478a6` — **SHN Avisos Río de la Plata** (`Feature Service`, owner `minseg_adm`, access `shared`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `be7cf29b96e947418d6ca6482d4308b0` — **SHN Alturas Río de la Plata (PNA)** (`Feature Service`, owner `minseg_adm`, access `shared`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `10df2279f9684e4a9f6a7f08febac2a9` — **World Imagery** (`Map Service`, owner `esri_livingatlas`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `1c507ab262a74b528023753efd203339` — **ORSEP Presas** (`Feature Service`, owner `sebastian.portillo@minseg.gob.ar`, access `shared`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `0656e2433be24ab28eb2ae151d9ec869` — **Centros de Evacuacion** (`Feature Service`, owner `minseg_adm`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `2dfe56a64a5d45d3bf3999f97e61647c` — **CONAE_EMG_INU_ACT278_3__PlantaDepuradora** (`Map Service`, owner `minseg_adm`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `40e599a965794b00ada1c16aec4e9aa4` — **CONAE_EMG_INU_20250308_Ingeniero_White** (`Map Service`, owner `minseg_adm`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `46b6edd855244aefa19b91388635d665` — **Ministerios de Educación** (`Feature Service`, owner `minseg_adm`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `76d0131ded534308a45a74e529a48792` — **Lineas de Ferrocarril** (`Feature Service`, owner `minseg_adm`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `7ccb3047e83f4c5fbe7a5d36f516f401` — **CONAE_EMG_INU_ACT278_R01_Autopista RN3** (`Map Service`, owner `minseg_adm`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `89da5432201b41e98a0abd326d9255f2` — **CONAE_EMG_INU__HospitalDrJosePenna** (`Map Service`, owner `minseg_adm`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `8b719928e94b4e25b1030fce4d8dc7c9` — **Centros_Evacuados_Con_Evacuados** (`Feature Service`, owner `minseg_adm`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `9f86716d941c4410b0b406d911754b2c` — **Esri Hydro Reference Overlay** (`Map Service`, owner `esri_livingatlas`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `a842e359856a4365b1ddf8cc34fde079` → error: El portal respondió error 400: Item does not exist or is inaccessible.
- `d068969950cf4e00a4ef74dffad500c3` — **Rutas Nacionales** (`Feature Service`, owner `minseg_adm`, access `public`, sin token: responde)
- `d81ad39b75c844b8b843ee21784338e8` — **Rutas Provinciales** (`Feature Service`, owner `minseg_adm`, access `public`, sin token: responde)
- `da372542bd4b4b05801645de97e36830` — **Universidades** (`Feature Service`, owner `minseg_adm`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `dd91f47a621f4d2faf7112deaa0444d9` — **Pasos Fronterizos** (`Feature Service`, owner `minseg_adm`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `de25d8447b6c4920a10f5d408921305d` — **INA ultimas alturas (PNA)** (`Feature Service`, owner `minseg_adm`, access `shared`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `4b3ceb12c0fa4ba09b71d701e8b7fcb8` → error: El portal respondió error 400: Item does not exist or is inaccessible.
- `03a33e1f4e82406696647a71c0052a7c` — **Estaciones SMN** (`Feature Service`, owner `minseg_adm`, access `public`, sin token: responde)
- `064bd7308da44a839044ed3bb38b490e` — **minseg_lineas_alta_tension** (`Feature Service`, owner `minseg_adm`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `098672cba9384cd015f6cc0ac9d22634` → error: El portal respondió error 400: Item does not exist or is inaccessible.
- `09d52809d3c34fafbb3d22fe57a331e9` — **iri** (`Map Service`, owner `minseg_adm`, access `public`, sin token: responde)
- `0ecf5ebe072f4c3eb7b3633c7fde246b` — **Actuales MODIS** (`Feature Service`, owner `minseg_adm`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `1e43941c7c0b01d67cb1746905459517` → error: El portal respondió error 400: Item does not exist or is inaccessible.
- `225fe7e12f9048d09ad95c52be439071` — **Parques Nacionales** (`Feature Service`, owner `sebastian.portillo@minseg.gob.ar`, access `public`, sin token: responde)
- `2a2e806e6e654ea78ecb705149ceae9f` — **Hybrid Reference Layer (Local Language)** (`Vector Tile Service`, owner `esri_livingatlas`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `38ea822c35dd4361a1dcb868649bee80` — **minseg_iri_transformadores** (`Feature Service`, owner `minseg_adm`, access `public`, sin token: responde)
- `428e7a62c3e148c0b7e51dc2badb01c1` — **Bomberos Formatter** (`Feature Service`, owner `minseg_adm`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `454cd343e051268fb91dcece6f1c6917` → error: El portal respondió error 400: Item does not exist or is inaccessible.
- `4a2e344d45ce4f2d967c54684f0a244e` — **LandsatC2L2** (`Image Service`, owner `minseg_adm`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `4b294173643f47bc92bbee41bb4ffe5c` — **Cluster Polygon de Focos** (`Feature Service`, owner `minseg_adm`, access `public`, sin token: responde)
- `5836aa90bd0f45839181eaf66ae4f479` — **Bomberos SINAME** (`Feature Service`, owner `minseg_adm`, access `public`, sin token: responde)
- `5e77024531e6433ed14bc4922da44144` → error: El portal respondió error 400: Item does not exist or is inaccessible.
- `7409f0a48f7d4e729b6168256f3e690e` — **minseg_iri_provincias** (`Feature Service`, owner `minseg_adm`, access `public`, sin token: responde)
- `79eb31bef5ea96c7ebbf40e04a3ce18c` → error: El portal respondió error 400: Item does not exist or is inaccessible.
- `80b42cc24e7b4fcf82ff9854d5e16298` — **focos_viir_cluster** (`Feature Service`, owner `minseg_adm`, access `public`, sin token: responde)
- `8cb951970df24489a5ee86344d272f16` — **Departamentos_Afectados** (`Feature Service`, owner `minseg_adm`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `8ee51fff170244bc9a0cbbef04f7f22f` — **Actuales VIIRS** (`Feature Service`, owner `minseg_adm`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `c9565bd44eb445a6b389b764deab3569` — **Areas Protegidas Provinciales** (`Feature Service`, owner `minseg_adm`, access `public`, sin token: responde)
- `f4cf317fcf394a23a19fb4653b2a3013` — **Actuales GOES** (`Feature Service`, owner `minseg_adm`, access `org`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `f61f2dae4f895ec7f2807038eafd2939` → error: El portal respondió error 400: Item does not exist or is inaccessible.

## 3. Servicios referenciados

65 servicios distintos (los que descubrieron la app, los dashboards y los webmaps).

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/Tableros_SINAME/FeatureServer`

- sin token: error 499: Token Required
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 0 · tablas: 1
  - capa 0 `Hoja1` (`Table`)
    - campos (4): `objectid, tipo, nombre, url`
    - tabla catálogo: 8 filas, 7 items referenciados
      - {'tipo': 'DKT', 'nombre': 'General', 'objectid': 1, 'url': 'https://gis.minseg.gob.ar/portal/apps/dashboards/398d45525a4148d09e468d43d05e8ced'}
      - {'tipo': 'DKT', 'nombre': 'Incendios', 'objectid': 2, 'url': 'https://gis.minseg.gob.ar/portal/apps/dashboards/d7f2e86a390748e4a169f7faee1ff6bd'}
      - {'tipo': 'DKT', 'nombre': 'Eléctrico', 'objectid': 3, 'url': 'https://gis.minseg.gob.ar/portal/apps/dashboards/5c3df4dd17b5484e908cb67d6b4373ec'}
      - {'tipo': 'DKT', 'nombre': 'Inundaciones', 'objectid': 4, 'url': 'https://gis.minseg.gob.ar/portal/apps/dashboards/8be18548e2b14d1ab1a497b21a998f84'}
      - {'tipo': 'MOBILE', 'nombre': 'General', 'objectid': 5, 'url': 'https://gis.minseg.gob.ar/portal/apps/dashboards/398d45525a4148d09e468d43d05e8ced'}
      - {'tipo': 'MOBILE', 'nombre': 'Incendios', 'objectid': 6, 'url': 'https://gis.minseg.gob.ar/portal/apps/dashboards/60f851fbcfa84be1b38b8286442f6de4'}
      - {'tipo': 'MOBILE', 'nombre': 'Eléctrico', 'objectid': 7, 'url': 'https://gis.minseg.gob.ar/portal/apps/dashboards/3407bd16533d4e75ba6a7c65f03610b3'}
      - {'tipo': 'MOBILE', 'nombre': 'Inundaciones', 'objectid': 8, 'url': 'https://gis.minseg.gob.ar/portal/apps/dashboards/fbc1f0fc7bb44d5ea2e85de917056c96'}

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/Demanda_Region/FeatureServer`

- sin token: error 499: Token Required
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 0 · tablas: 1
  - capa 5 `TB_DemandaRegion` (`Table`)
    - campos (12): `objectid, fecha, demhoy, demayer, demsemanaant, temphoy, tempayer, tempsemanaant, demprevista, tempprevista, nombre, region`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/Flujos/FeatureServer`

- sin token: error 499: Token Required
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 0 `Flujos` (`esriGeometryPoint`)
    - campos (5): `objectid, id, valor, rot, internacional`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/Generacion/FeatureServer`

- sin token: error 499: Token Required
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 0 · tablas: 1
  - capa 5 `Generacion` (`Table`)
    - campos (8): `objectid, fecha, sumtotal, hidraulico, termico, nuclear, renovable, nombre`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/Recursos_de_Infraestructura/FeatureServer`

- sin token: responde
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 20 · tablas: 0
  - capa 1 `Centros Educativos` (`esriGeometryPoint`)
    - campos (14): `objectid, categoria, subcategor, elemento, tipologia, nombre, provincia, departamen, lat, lon, gna, gestion, tema, globalid`
  - capa 2 `Clubes_Deportes` (`esriGeometryPoint`)
    - campos (14): `objectid, categoria, subcategor, elemento, domicilio, nombre, telefono, provincia, departamen, lat, lon, gna, tema, globalid`
  - capa 17 `Acueducto` (`esriGeometryPolyline`)
    - campos (13): `objectid, categoria, subcategor, elemento, tipologia, depende_de, nombre, tema, emplazamiento, profundidad, fuente, SHAPE__Length, globalid`
  - capa 3 `Combustibles` (`esriGeometryPoint`)
    - campos (15): `objectid, categoria, subcategor, elemento, localidad, domicilio, nombre, depende_de, provincia, departamen, lat, lon, gna, tema, globalid`
  - capa 19 `Gasoductos` (`esriGeometryPolyline`)
    - campos (14): `objectid, categoria, subcategor, elemento, tipologia, depende_de, nombre, tema, tramo, emplazamiento, profundidad, fuente, SHAPE__Length, globalid`
  - capa 5 `Generadoras_Electricas` (`esriGeometryPoint`)
    - campos (14): `objectid, categoria, subcategor, elemento, tipologia, nombre, depende_de, provincia, departamen, lat, lon, gna, tema, globalid`
  - capa 20 `Lineas de alta tensión` (`esriGeometryPolyline`)
    - campos (12): `objectid, categoria, subcategor, elemento, depende_de, nombre, tema, tension, fases, emplazamiento, SHAPE__Length, globalid`
  - capa 21 `Oleoductos` (`esriGeometryPolyline`)
    - campos (13): `objectid, categoria, subcategor, elemento, tipologia, depende_de, nombre, tema, emplazamiento, profundidad, fuente, SHAPE__Length, globalid`
  - capa 22 `Poliductos` (`esriGeometryPolyline`)
    - campos (13): `objectid, categoria, subcategor, elemento, tipologia, depende_de, nombre, tema, emplazamiento, profundidad, fuente, SHAPE__Length, globalid`
  - capa 4 `Transformadoras` (`esriGeometryPoint`)
    - campos (16): `objectid, categoria, subcategor, elemento, nombre, depende_de, provincia, departamen, lat, lon, gna, potencia, tension_entrada, tension_salida, tema, globalid`
  - capa 6 `Presas` (`esriGeometryPoint`)
    - campos (18): `objectid, categoria, subcategor, elemento, tipologia, localidad, nombre, depende_de, provincia, departamen, lat, lon, gna, tamaño, rio, peligrosidad, tema, globalid`
  - capa 7 `Centros_Salud` (`esriGeometryPoint`)
    - campos (16): `objectid, categoria, subcategor, elemento, localidad, domicilio, nombre, telefono, provincia, departamen, lat, lon, gna, dependencia, tema, globalid`
  - capa 8 `Bomberos` (`esriGeometryPoint`)
    - campos (34): `objectid, join_count, target_fid, categoria, elemento, tipologia, localidad, domicilio, nombre, provincia, lat, lon, nam, numero, origen_latlon, tema, mujeres_activas, hombres_activos, reserva, total, autobombas_menos4000, autobombas_mas4000, ambulancias, unidades_rescate, grupos_electrogenos, eq_re`
  - capa 9 `Fuerzas_Armadas` (`esriGeometryPoint`)
    - campos (23): `objectid_1, objectid1, objectid, categoria, subcategor, elemento, tipologia, localidad, domicilio, nombre, depende_de, telefono, email, provincia, departamen, lat, lon, gna, f_join_id_, denominacion, arma, tema, globalid`
  - capa 10 `Fuerzas_Federales` (`esriGeometryPoint`)
    - campos (20): `objectid, categoria, subcategor, elemento, tipologia, localidad, domicilio, nombre, depende_de, telefono, provincia, departamen, lat, lon, gna, oficiales, suboficiales, tropa, tema, globalid`
  - capa 11 `Antenas` (`esriGeometryPoint`)
    - campos (12): `objectid, categoria, subcategor, elemento, provincia, departamen, lat, lon, gna, prestadora, tema, globalid`
  - capa 12 `Aerodromos` (`esriGeometryPoint`)
    - campos (13): `objectid, categoria, subcategor, elemento, nombre, provincia, departamen, lat, lon, gna, codigo, tema, globalid`
  - capa 24 `Estaciones de Ferrocarril` (`esriGeometryPoint`)
    - campos (13): `objectid, categoria, subcategor, elemento, tipologia, nombre, provincia, departamen, lat, lon, gna, tema, globalid`
  - capa 14 `Puertos` (`esriGeometryPoint`)
    - campos (16): `objectid, categoria, subcategor, elemento, tipologia, nombre, telefono, email, provincia, departamen, lat, lon, gna, gestion, tema, globalid`
  - capa 15 `Puentes (General)` (`esriGeometryPoint`)
    - campos (16): `objectid, categoria, subcategor, elemento, tipologia, nombre, provincia, departamen, lat, lon, gna, estado, material, obstaculo, tema, globalid`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/Regiones_Energeticas/FeatureServer`

- sin token: error 499: Token Required
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 2 · tablas: 0
  - capa 3 `Pto_Region` (`esriGeometryPoint`)
    - campos (3): `objectid, region, valor`
  - capa 0 `Regiones` (`esriGeometryPolygon`)
    - campos (5): `objectid, region, valor, SHAPE__Length, SHAPE__Area`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/eventos_siname/FeatureServer`

- sin token: error 499: Token Required
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 0 `eventos_siname` (`esriGeometryPoint`) · **6492 registros**
    - campos (44): `objectid, globalid, denominacion, lugar, notalugar, coordenadas, lugarevento, depto, provincia, nivel2, nivel3, subnivel1, subnivel2, description, status, fhinicio, fhfin, magnitud, profundidad, created_user, created_date, last_edited_user, last_edited_date, link1, link2, nivel1, regional, ubicacion`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/Cortes/FeatureServer`

- sin token: error 499: Token Required
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 2 `Cortes` (`esriGeometryPoint`) · **18 registros**
    - campos (13): `objectid, id_corte, lat, lon, num, tipo, empresa, partido, localidad, subestacion, alimentador, usuarios_afectados, hora_estimada_de_normalizacion`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/Provincias_Argentinas/FeatureServer`

- sin token: error 499: Token Required
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 30 `Provincias_Argentinas` (`esriGeometryPolygon`)
    - campos (12): `objectid, gid, entidad, objeto, fna, gna, nam, in1, fdc, sag, SHAPE__Length, SHAPE__Area`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer`

- sin token: error 499: Token Required
- con token: ok
- nombre: `Formulario de Eventos SINAME (v2)` · tipo geometría: `-` · capas: 1 · tablas: 2
  - capa 0 `Formulario_de_Eventos_SINAME_Xv2X` (`esriGeometryPoint`) · **21518 registros**
    - campos (47): `objectid, globalid, uniquerowid, nivel1, nivel2, nombredelincendio, description, provincia, departamento, lugar, otro_lugar, region, notalugar, latitud, longitud, status, fhinicio, fhfin, magnitud, profundidad, observestado, danio_poblacion, danio_transporte, danio_infraestructura_humana, danios_viv`
  - capa 1 `rep_unidades` (`Table`) · **5725 registros**
    - campos (31): `objectid, globalid, fecha_actualizacion_datos, sup_afectada_ha, personas_evacuadas, familias_evacuadas, personas_autoevacuadas, familias_autoevacuadas, personas_afectadas, personas_aisladas, personas_desaparecidas, personas_heridas, personas_fallecidas, viviendas_afectadas, descripcion_personas, lin`
  - capa 2 `rep_organizacion` (`Table`) · **9928 registros**
    - campos (27): `objectid, globalid, fecha_actualizacion_datos2, grupo, unidades, apellido_nombre_responsalbe, telefono_responsable, efectivos_desplegados, descripcion_rec_aereos, matricula_aereos, cantidad_medios_aereos, descripcion_rec_terrestres, cantidad_medios_terrestres, descripcion_rec_acuaticos, cantidad_med`

### `https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer`

- **host externo** (capa de Esri u otro): se consulta sin token
- sin token: ok
- nombre: `<div style='text-align:Left;font-size:12pt'><p><span>World Imagery provides one meter or better satellite and aerial imagery in many parts of the world and lower resolution satellite imagery worldwide. The map includes 15m TerraColor imagery at small and mid-scales (~1:591M down to ~1:288k) for the ` · tipo geometría: `-` · capas: 19 · tablas: 0
- descripción: <DIV STYLE="text-align:Left;font-size:12pt"><P><SPAN>World Imagery provides one meter or better satellite and aerial imagery in many parts of the world and lower resolution satellite imagery worldwide. The map includes 15m TerraColor imagery at small and mid-scales (~1:591M down to ~1:288k) for the 
  - capa 0 `World Imagery` (`esriGeometryPolygon`)
    - campos (14): `OBJECTID, Shape, SRC_DATE, SRC_RES, SRC_ACC, SRC_DESC, NICE_NAME, NICE_DESC, SRC_DATE2, MinMapLevel, MaxMapLevel, DrawOrder, BlockName, ReleaseName`
  - capa 1 `Low Resolution 15m Imagery` (`esriGeometryPolygon`)
    - campos (14): `OBJECTID, Shape, SRC_RES, SRC_ACC, SRC_DESC, NICE_DESC, NICE_NAME, SRC_DATE2, SRC_DATE, MinMapLevel, MaxMapLevel, DrawOrder, BlockName, ReleaseName`
  - capa 2 `High Resolution 60cm Imagery` (`esriGeometryPolygon`)
    - campos (14): `OBJECTID, Shape, SRC_DATE, SRC_DESC, SRC_RES, SRC_ACC, NICE_NAME, NICE_DESC, SRC_DATE2, MinMapLevel, MaxMapLevel, DrawOrder, BlockName, ReleaseName`
  - capa 3 `High Resolution 30cm Imagery` (`esriGeometryPolygon`)
    - campos (14): `OBJECTID, Shape, SRC_DATE, SRC_RES, SRC_ACC, SRC_DESC, NICE_NAME, NICE_DESC, SRC_DATE2, MinMapLevel, MaxMapLevel, DrawOrder, BlockName, ReleaseName`
  - capa 4 `Citations` (`esriGeometryPolygon`)
    - campos (14): `OBJECTID, Shape, SRC_DATE, SRC_RES, SRC_ACC, SRC_DESC, MinMapLevel, MaxMapLevel, NICE_NAME, DrawOrder, SRC_DATE2, NICE_DESC, BlockName, ReleaseName`
  - capa 5 `1.9cm Resolution Metadata` (`esriGeometryPolygon`)
    - campos (17): `OBJECTID, Shape, SRC_DATE, SRC_RES, SRC_ACC, SAMP_RES, SRC_DESC, MinMapLevel, MaxMapLevel, NICE_NAME, DrawOrder, SRC_DATE2, NICE_DESC, Shape_Length, Shape_Area, BlockName, ReleaseName`
  - capa 6 `3.7cm Resolution Metadata` (`esriGeometryPolygon`)
    - campos (17): `OBJECTID, Shape, SRC_DATE, SRC_RES, SRC_ACC, SAMP_RES, SRC_DESC, MinMapLevel, MaxMapLevel, NICE_NAME, DrawOrder, SRC_DATE2, NICE_DESC, Shape_Length, Shape_Area, BlockName, ReleaseName`
  - capa 7 `7.5cm Resolution Metadata` (`esriGeometryPolygon`)
    - campos (17): `OBJECTID, Shape, SRC_DATE, SRC_RES, SRC_ACC, SAMP_RES, SRC_DESC, MinMapLevel, MaxMapLevel, NICE_NAME, DrawOrder, SRC_DATE2, NICE_DESC, Shape_Length, Shape_Area, BlockName, ReleaseName`
  - capa 8 `15cm Resolution Metadata` (`esriGeometryPolygon`)
    - campos (17): `OBJECTID, Shape, SRC_DATE, SRC_RES, SRC_ACC, SAMP_RES, SRC_DESC, MinMapLevel, MaxMapLevel, NICE_NAME, DrawOrder, SRC_DATE2, NICE_DESC, Shape_Length, Shape_Area, BlockName, ReleaseName`
  - capa 9 `30cm Resolution Metadata` (`esriGeometryPolygon`)
    - campos (17): `OBJECTID, Shape, SRC_DATE, SRC_RES, SRC_ACC, SAMP_RES, SRC_DESC, MinMapLevel, MaxMapLevel, NICE_NAME, DrawOrder, SRC_DATE2, NICE_DESC, Shape_Length, Shape_Area, BlockName, ReleaseName`
  - capa 10 `60cm Resolution Metadata` (`esriGeometryPolygon`)
    - campos (17): `OBJECTID, Shape, SRC_DATE, SRC_RES, SRC_ACC, SAMP_RES, SRC_DESC, MinMapLevel, MaxMapLevel, NICE_NAME, DrawOrder, SRC_DATE2, NICE_DESC, Shape_Length, Shape_Area, BlockName, ReleaseName`
  - capa 11 `1.2m Resolution Metadata` (`esriGeometryPolygon`)
    - campos (17): `OBJECTID, Shape, SRC_DATE, SRC_RES, SRC_ACC, SAMP_RES, SRC_DESC, MinMapLevel, MaxMapLevel, NICE_NAME, DrawOrder, SRC_DATE2, NICE_DESC, Shape_Length, Shape_Area, BlockName, ReleaseName`
  - capa 12 `2.4m Resolution Metadata` (`esriGeometryPolygon`)
    - campos (17): `OBJECTID, Shape, SRC_DATE, SRC_RES, SRC_ACC, SAMP_RES, SRC_DESC, MinMapLevel, MaxMapLevel, NICE_NAME, DrawOrder, SRC_DATE2, NICE_DESC, Shape_Length, Shape_Area, BlockName, ReleaseName`
  - capa 13 `4.8m Resolution Metadata` (`esriGeometryPolygon`)
    - campos (17): `OBJECTID, Shape, SRC_DATE, SRC_RES, SRC_ACC, SAMP_RES, SRC_DESC, MinMapLevel, MaxMapLevel, NICE_NAME, DrawOrder, SRC_DATE2, NICE_DESC, Shape_Length, Shape_Area, BlockName, ReleaseName`
  - capa 14 `9.6m Resolution Metadata` (`esriGeometryPolygon`)
    - campos (17): `OBJECTID, Shape, SRC_DATE, SRC_RES, SRC_ACC, SAMP_RES, SRC_DESC, MinMapLevel, MaxMapLevel, NICE_NAME, DrawOrder, SRC_DATE2, NICE_DESC, Shape_Length, Shape_Area, BlockName, ReleaseName`
  - capa 15 `19m Resolution Metadata` (`esriGeometryPolygon`)
    - campos (17): `OBJECTID, Shape, SRC_DATE, SRC_RES, SRC_ACC, SAMP_RES, SRC_DESC, MinMapLevel, MaxMapLevel, NICE_NAME, DrawOrder, SRC_DATE2, NICE_DESC, Shape_Length, Shape_Area, BlockName, ReleaseName`
  - capa 16 `38m Resolution Metadata` (`esriGeometryPolygon`)
    - campos (17): `OBJECTID, Shape, SRC_DATE, SRC_RES, SRC_ACC, SAMP_RES, SRC_DESC, MinMapLevel, MaxMapLevel, NICE_NAME, DrawOrder, SRC_DATE2, NICE_DESC, Shape_Length, Shape_Area, BlockName, ReleaseName`
  - capa 17 `75m Resolution Metadata` (`esriGeometryPolygon`)
    - campos (17): `OBJECTID, Shape, SRC_DATE, SRC_RES, SRC_ACC, SAMP_RES, SRC_DESC, MinMapLevel, MaxMapLevel, NICE_NAME, DrawOrder, SRC_DATE2, NICE_DESC, Shape_Length, Shape_Area, BlockName, ReleaseName`
  - capa 18 `150m Resolution Metadata` (`esriGeometryPolygon`)
    - campos (17): `OBJECTID, Shape, SRC_DATE, SRC_RES, SRC_ACC, SAMP_RES, SRC_DESC, MinMapLevel, MaxMapLevel, NICE_NAME, DrawOrder, SRC_DATE2, NICE_DESC, Shape_Length, Shape_Area, BlockName, ReleaseName`

### `https://fly.maptiles.arcgis.com/arcgis/rest/services/World_Imagery_Firefly/MapServer`

- **host externo** (capa de Esri u otro): se consulta sin token
- sin token: ok
- nombre: `This layer presents an alternative view of the World Imagery map designed to be used as a neutral imagery basemap, with de-saturated colors, that is useful for overlaying other brightly styled layers.  This map is intended to support 'firefly cartography' and other cartographic designs that require ` · tipo geometría: `-` · capas: 5 · tablas: 0
- descripción: This layer presents an alternative view of the World Imagery map designed to be used as a neutral imagery basemap, with de-saturated colors, that is useful for overlaying other brightly styled layers.  This map is intended to support 'firefly cartography' and other cartographic designs that require 
  - capa 0 `Citations` → error: HTTP 404 en https://fly.maptiles.arcgis.com/arcgis/rest/services/World_Imagery_Firefly/MapServer/0: <!DOCTYPE HTML PUBLIC "-//IETF//DTD HTML 2.0//EN"> <html><head> <title>404 Not Found</title> </head><body> <h1>Not Found</h1> <p>The requested URL was not found on this server.</p> </body></htm
  - capa 1 `Citations 1m` → error: HTTP 404 en https://fly.maptiles.arcgis.com/arcgis/rest/services/World_Imagery_Firefly/MapServer/1: <!DOCTYPE HTML PUBLIC "-//IETF//DTD HTML 2.0//EN"> <html><head> <title>404 Not Found</title> </head><body> <h1>Not Found</h1> <p>The requested URL was not found on this server.</p> </body></htm
  - capa 2 `Citations 60cm` → error: HTTP 404 en https://fly.maptiles.arcgis.com/arcgis/rest/services/World_Imagery_Firefly/MapServer/2: <!DOCTYPE HTML PUBLIC "-//IETF//DTD HTML 2.0//EN"> <html><head> <title>404 Not Found</title> </head><body> <h1>Not Found</h1> <p>The requested URL was not found on this server.</p> </body></htm
  - capa 3 `Citations 30cm` → error: HTTP 404 en https://fly.maptiles.arcgis.com/arcgis/rest/services/World_Imagery_Firefly/MapServer/3: <!DOCTYPE HTML PUBLIC "-//IETF//DTD HTML 2.0//EN"> <html><head> <title>404 Not Found</title> </head><body> <h1>Not Found</h1> <p>The requested URL was not found on this server.</p> </body></htm
  - capa 4 `Citations 15cm` → error: HTTP 404 en https://fly.maptiles.arcgis.com/arcgis/rest/services/World_Imagery_Firefly/MapServer/4: <!DOCTYPE HTML PUBLIC "-//IETF//DTD HTML 2.0//EN"> <html><head> <title>404 Not Found</title> </head><body> <h1>Not Found</h1> <p>The requested URL was not found on this server.</p> </body></htm

### `https://gis.minseg.gob.ar/portal/sharing/servers/a999204a3bbc411fa8722072c713b923/rest/services/Hosted/service_718ab7650f7046a09ccc013e063eedbc/FeatureServer`

- sin token: error 403: You do not have permissions to access this resource or perform this operation.
- con token: ok
- nombre: `DespliegueFFAA2024V2` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 0 `survey` (`esriGeometryPoint`)
    - campos (34): `objectid, globalid, loca1, depar1, prov1, pregunta_sprovinciain_t_tulo_4, clasificaci_n_de_la_activid01, evento_desencadenan01, evento_other01, _es_espec_fico01, comando_responsable_apoyo_a_01, comando_responsable_ayuda_hum01, unidad_ejecutora01, inicio01, total_efectivos01, oficiales01, suboficiale`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/Aeropuertos/FeatureServer`

- sin token: responde
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 0 `Aeropuertos` (`esriGeometryPoint`)
    - campos (13): `fid, gid, entidad, fna, gna, nam, fun, fdc, sag, provincia, globalid, estadooper, observaciones`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/Estaciones_INA_API/FeatureServer`

- sin token: error 499: Token Required
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 1 · tablas: 1
  - capa 0 `Estaciones_INA_API` (`esriGeometryPoint`)
    - campos (33): `objectid, nombre, rio, pais, id_externo, tipo, automatica, propietario, abreviatura, url, real, nivel_alerta, nivel_evacuacion, nivel_aguas_bajas, lon, lat, globalid, codigo_sitio, tabla_id, distrito, cero_ign, nombre_red, redes_id, tipo_nombre, promedio_ayer, promedio_hoy, ultima_medicion, tendenci`
  - capa 1 `Histórico_de_Alturas` (`Table`)
    - campos (13): `objectid, globalid, codigo_sitio, id, tipo, series_id, timestart, timeend, timeupdate, description, unit_id, valor, stats`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/INPRES/FeatureServer`

- sin token: error 499: Token Required
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 1 · tablas: 0
- descripción: URL origen de los datos http://contenidos.inpres.gob.ar/rss/ultimos50.xmlInformacion publicada por el INPRES en https://www.inpres.gob.ar/desktop/
  - capa 0 `INPRES - Ultimos 50 sismos` (`esriGeometryPoint`)
    - campos (11): `objectid, idsismo, pubdate, magnitude, epiczone, depth, profundidad, intensity, provincia, lat_, lon_`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/Pasos_Fronterizos_GNA/FeatureServer`

- sin token: error 499: Token Required
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 1 `Pasos_Fronterizos_GNA` (`esriGeometryPoint`) · **99 registros**
    - campos (9): `objectid, estado_actual, nombre_provincia, pais_limitrofe, actualizacion, cierre_motivo, nombre, observaciones, motivo_cierre`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/Rutas_RA/FeatureServer`

- sin token: error 499: Token Required
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 0 `Rutas` (`esriGeometryPolyline`) · **15731 registros**
    - campos (20): `fid, objectid, gid, rtn, typ, rst, hct, fdc, sag, shape_leng, tipo, nro, nrotext, estado, SHAPE__Length, created_user, created_date, last_edited_user, last_edited_date, observaciones`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/SMN_aviso_corto_plazo/FeatureServer`

- sin token: error 499: Token Required
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 0 `SMN - Avisos a muy corto plazo` (`esriGeometryPolygon`)
    - campos (8): `objectid, title, link, descriptio, dc_date, SHAPE__Length, SHAPE__Area, globalid`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/survey123_452abbef5f244e3e8783e1a6db29c662_results/FeatureServer`

- sin token: error 499: Token Required
- con token: ok
- nombre: `Feature service view of results for the survey 452abbef5f244e3e8783e1a6db29c662` · tipo geometría: `-` · capas: 1 · tablas: 2
  - capa 0 `Formulario_de_Eventos_SINAME_Xv2X` (`esriGeometryPoint`) · **21518 registros**
    - campos (47): `objectid, globalid, uniquerowid, nivel1, nivel2, nombredelincendio, description, provincia, departamento, lugar, otro_lugar, region, notalugar, latitud, longitud, status, fhinicio, fhfin, magnitud, profundidad, observestado, danio_poblacion, danio_transporte, danio_infraestructura_humana, danios_viv`
  - capa 1 `rep_unidades` (`Table`)
    - campos (31): `objectid, globalid, fecha_actualizacion_datos, sup_afectada_ha, personas_evacuadas, familias_evacuadas, personas_autoevacuadas, familias_autoevacuadas, personas_afectadas, personas_aisladas, personas_desaparecidas, personas_heridas, personas_fallecidas, viviendas_afectadas, descripcion_personas, lin`
  - capa 2 `rep_organizacion` (`Table`)
    - campos (27): `objectid, globalid, fecha_actualizacion_datos2, grupo, unidades, apellido_nombre_responsalbe, telefono_responsable, efectivos_desplegados, descripcion_rec_aereos, matricula_aereos, cantidad_medios_aereos, descripcion_rec_terrestres, cantidad_medios_terrestres, descripcion_rec_acuaticos, cantidad_med`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/Provincias_Argetina/FeatureServer`

- sin token: error 499: Token Required
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 0 `provincias_ign` (`esriGeometryPolygon`)
    - campos (5): `nprov, fid, SHAPE__Length, SHAPE__Area, globalid`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/test_gdb/FeatureServer`

- sin token: responde
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 0 `p7c4f0` (`esriGeometryPolygon`)
    - campos (10): `objectid, departamen, area_total, codpcia, proc_prov, provincia, area_afect, SHAPE__Length, SHAPE__Area, area_porc`

### `https://gis.minseg.gob.ar/portal/sharing/servers/be7cf29b96e947418d6ca6482d4308b0/rest/services/Hosted/alertatodo/FeatureServer`

- sin token: error 500: Error invoking service
- con token: error: El portal respondió error 500: Error invoking service (Error generating token)

### `https://services.arcgisonline.com/arcgis/rest/services/Ocean/World_Ocean_Base/MapServer`

- **host externo** (capa de Esri u otro): se consulta sin token
- sin token: ok
- nombre: `<div style='text-align:Left;font-size:12pt'><p><span>This map is designed to be used as a base map by marine GIS professionals and as a reference map by anyone interested in ocean data. The base map features marine bathymetry. Land features include inland waters and roads overlaid on land cover and ` · tipo geometría: `-` · capas: 1 · tablas: 0
- descripción: <DIV STYLE="text-align:Left;font-size:12pt"><P><SPAN>This map is designed to be used as a base map by marine GIS professionals and as a reference map by anyone interested in ocean data. The base map features marine bathymetry. Land features include inland waters and roads overlaid on land cover and 
  - capa 0 `World_Ocean_Base` (`esriGeometryPolygon`)
    - campos (3): `FID, Shape, Id`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/ORSEP_Presas/FeatureServer`

- sin token: error 499: Token Required
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 0 `valores` (`esriGeometryPoint`)
    - campos (46): `nro, nombre, río, fecha, nivel_máximo_extraordinario__nm, nivel_máximo_normal__nmn_, nivel_de_cresta_de_vertedero__n, nivel_de_alerta_de_crecidas__na, estado, nivel_de_embalse, variación_nivel, tendencia, nivel_medio_mensual_últimos_5_a, caudal_de_alerta_de_crecidas, caudal_de_aporte__qa_, variación`

### `https://sig.prefecturanaval.gob.ar/server/rest/services/Hosted/Provincias_Argetina/FeatureServer`

- **host externo** (capa de Esri u otro): se consulta sin token
- sin token: error: Falló https://sig.prefecturanaval.gob.ar/server/rest/services/Hosted/Provincias_Argetina/FeatureServer tras 2 intentos: [Errno 8] nodename nor servname provided, or not known

### `https://gis.minseg.gob.ar/portal/sharing/servers/8b719928e94b4e25b1030fce4d8dc7c9/rest/services/Centros_Evacuados_Con_Evacuados/FeatureServer`

- sin token: error 500: Error invoking service
- con token: error: El portal respondió error 500: Error invoking service (Unable to generate token with the credentials provided with username: MINSEG and source_url:https://services9.arcgis.com/zIYxqH3KndMvzyCV/arcgis/rest/services/Centros_Evacuados_Con_Evacuados/FeatureServer)

### `https://gis.minseg.gob.ar/portal/sharing/servers/de25d8447b6c4920a10f5d408921305d/rest/services/Hosted/INA_ultimas_alturas/FeatureServer`

- sin token: error 500: Error invoking service
- con token: error: El portal respondió error 500: Error invoking service (Error generating token)

### `https://gis.minseg.gob.ar/server/rest/services/CONAE_EMG_INU_20250308_Ingeniero_White/MapServer`

- sin token: error 499: Token Required
- con token: ok
- nombre: `Map2` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 11 `CONAE_EMG_INU_ACT278_2.tif` (`Raster Layer`)

### `https://gis.minseg.gob.ar/server/rest/services/CONAE_EMG_INU_ACT278_3__PlantaDepuradora/MapServer`

- sin token: error 499: Token Required
- con token: ok
- nombre: `Map2` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 12 `CONAE_EMG_INU_ACT278_3.tif` (`Raster Layer`)

### `https://gis.minseg.gob.ar/server/rest/services/CONAE_EMG_INU_ACT278_R01__tif/MapServer`

- sin token: error 499: Token Required
- con token: ok
- nombre: `Map2` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 9 `CONAE_EMG_INU_ACT278_R01_.tif` (`Raster Layer`)

### `https://gis.minseg.gob.ar/server/rest/services/CONAE_EMG_INU__HospitalDrJosePenna/MapServer`

- sin token: error 499: Token Required
- con token: ok
- nombre: `Map2` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 10 `CONAE_EMG_INU_ACT278_1.tif` (`Raster Layer`)

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/Centros_de_Evacuacion/FeatureServer`

- sin token: error 499: Token Required
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 0 `Centros de Evacuacion` (`esriGeometryPoint`)
    - campos (10): `objectid, globalid, nombre, datos_contacto, tipo, capacidad_total, capacidad_dispo, visible, denominacion, evacuados`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/Lineas_de_Ferrocarril/FeatureServer`

- sin token: error 499: Token Required
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 45 `Lineas de Ferrocarril` (`esriGeometryPolyline`)
    - campos (15): `objectid, gid, entidad, objeto, fna, gna, nam, fun, rgc, ltn, loc, fdc, tema, SHAPE__Length, globalid`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/Ministerios_de_Educación/FeatureServer`

- sin token: error 499: Token Required
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 1 · tablas: 0
- descripción: Ministerios de Educación de la República Argentina
  - capa 58 `Ministerios de Educación` (`esriGeometryMultipoint`)
    - campos (10): `objectid, gmlid, cod_prov, pais, provincia, localidad, direccion, telefono, nombre, tema`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/Pasos_Fronterizos/FeatureServer`

- sin token: error 499: Token Required
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 53 `Pasos Fronterizos` (`esriGeometryPoint`) · **158 registros**
    - campos (26): `objectid, gid, cod_pfi, nom_pfi, cat_pfi, pres_aci, pres_cf, cant_cf, region, nom_adf, num_adf, tipo_aci, prov, depto, muni, lat_pfi, lon_pfi, cruce_pfi, hab_migr, mod_migr, espec, autoridad, ffss_arg, pvecino, tema, globalid`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/Rutas_Nacionales/FeatureServer`

- sin token: responde
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 52 `Rutas Nacionales` (`esriGeometryPolyline`) · **2711 registros**
    - campos (10): `objectid, gid, rtn, typ, rst, hct, fdc, sag, tema, SHAPE__Length`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/Rutas_Provinciales/FeatureServer`

- sin token: responde
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 51 `Rutas Provinciales` (`esriGeometryPolyline`) · **12800 registros**
    - campos (10): `objectid, gid, rtn, typ, rst, hct, fdc, sag, tema, SHAPE__Length`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/Universidades/FeatureServer`

- sin token: error 499: Token Required
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 1 · tablas: 0
- descripción: Universidades / unidades académicas activas 2020 según listado que nos pasó gestioninfo
  - capa 57 `Universidades` (`esriGeometryPoint`)
    - campos (11): `objectid, gmlid, cueanexo_unid_aca, universidad, facultad, sector, provincia, domicilio, cp, localidad, tema`

### `https://services.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer`

- **host externo** (capa de Esri u otro): se consulta sin token
- sin token: ok
- nombre: `<div style='text-align:Left;font-size:12pt'><p><span>This map presents country boundaries, first order (State/Province) internal administrative boundaries for most countries, second order administrative boundaries for the United States (counties) and some countries in Europe, and place names for the` · tipo geometría: `-` · capas: 1 · tablas: 0
- descripción: <DIV STYLE="text-align:Left;font-size:12pt"><P><SPAN>This map presents country boundaries, first order (State/Province) internal administrative boundaries for most countries, second order administrative boundaries for the United States (counties) and some countries in Europe, and place names for the
  - capa 0 `World_Boundaries_and_Places` (`esriGeometryPolygon`)
    - campos (3): `FID, Shape, Id`

### `https://tiles.arcgis.com/tiles/P3ePLMYs2RVChkJx/arcgis/rest/services/Esri_Hydro_Reference_Overlay/MapServer`

- **host externo** (capa de Esri u otro): se consulta sin token
- sin token: ok
- nombre: `World Hydro Reference Overlay` · tipo geometría: `-` · capas: 1 · tablas: 0
- descripción: <div>This tile layer is designed to provide a a hydrologically oriented set of features to use with the World Terrain Base Layer or other simple base maps. The map features a hydro-centric design based on the amount of water flowing within the drainage network such that symbols of the same size and 
  - capa 0 `World Hydro Reference Overlay` (`esriGeometryPolygon`)
    - campos (7): `OBJECTID, Shape, CONTINENT, SQMI, SQKM, Shape_Length, Shape_Area`

### `https://gis.minseg.gob.ar/portal/sharing/servers/4b3ceb12c0fa4ba09b71d701e8b7fcb8/rest/services/Hosted/DSIG_Altura_Rios/FeatureServer`

- sin token: error 400: Item does not exist or is inaccessible.
- con token: error: El portal respondió error 400: Item does not exist or is inaccessible.

### `https://earthlive.maptiles.arcgis.com/arcgis/rest/services/GOES/GOES31D/MapServer`

- **host externo** (capa de Esri u otro): se consulta sin token
- sin token: ok
- nombre: `NOAA GOES IR Colorized Composite` · tipo geometría: `-` · capas: 0 · tablas: 0
- descripción: Earth Live!, IR Colorized

### `https://gis.minseg.gob.ar/portal/sharing/servers/4a2e344d45ce4f2d967c54684f0a244e/rest/services/LandsatC2L2/ImageServer`

- sin token: error 500: Error invoking service
- con token: error: El portal respondió error 500: Error invoking service (Unable to generate token with the credentials provided with username: MINSEG and source_url:https://landsat.imagery1.arcgis.com/arcgis/rest/services/LandsatC2L2/ImageServer)

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/Bomberos_SINAME/FeatureServer`

- sin token: responde
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 0 `Bomberos SINAME` (`esriGeometryPoint`)
    - campos (32): `fid, objectid, target_fid, categoria, elemento, tipología, localidad, domicilio, nombre, provincia, latitud, longitud, nam, numero, mujeres_ac, hombres_ac, reserva, total, autobombas, autobomb_1, ambulancia, unidades_r, grupos_ele, equipos_re, escalera_m, brigada_in, brigada_es, brigada_ac, brigada_`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/Departamentos_Afectados/FeatureServer`

- sin token: error 499: Token Required
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 7 `Departamentos_Afectados` (`esriGeometryPolygon`)
    - campos (10): `objectid, departamen, provincia, personas, mujeres, varones, hogares, eventos, SHAPE__Length, SHAPE__Area`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/Parques_Nacionales/FeatureServer`

- sin token: responde
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 1 · tablas: 0
- descripción: 🗺️ Servicio de Entidades de Parques Nacionales         📌 Fuente:     🗓️ Actualización: 27/01/2026
  - capa 0 `apn_limites` (`esriGeometryPolygon`)
    - campos (19): `objectid, cat_gral, nombre, sup_total, sup_terr, sup_mar, ano, latitud, longitud, ecorregion, organismo, uicn_cat, cat_int, provincia, rotulo, region_dnc, region_dno, SHAPE__Length, SHAPE__Area`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/Riesgo_de_incendios/FeatureServer`

- sin token: error 499: Token Required
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 0 `Riesgo de incendios` (`esriGeometryPolygon`)
    - campos (9): `fid, estado, vigencia, obs1, obs2, obs3, SHAPE__Length, SHAPE__Area, obs4`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/a0f601/FeatureServer`

- sin token: error 499: Token Required
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 0 `df40e0` (`esriGeometryPoint`)
    - campos (15): `fid, latitude, longitude, brightness, scan, track, satellite, instrument, confidence, version, bright_t31, frp, daynight, class, acquire_time`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/a0fcee/FeatureServer`

- sin token: error 499: Token Required
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 0 `ab675de7` (`esriGeometryPoint`)
    - campos (33): `objectid, tipología, numero, posee_brigada_de_riesgos_especi, agregue_informacion_adicional_s, col_k, provincia, nombre, posee_brigada_para_incendios_fo, unidades_de_rescate, longitud, total, domicilio, teléfono, target_fid, localidad, nam, reserva, hombres_activos, equipos_de_respiracion_autonoma, `

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/a17097/FeatureServer`

- sin token: responde
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 0 `qd56f1` (`esriGeometryPoint`)
    - campos (15): `fid, join_count, departamen, provincia, area, bc_provinc, bc_nombre, bc_localid, max_frp, bc_teléfon, bc_domicil, close_iri, start_time, end_time, important`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/a1c02f/FeatureServer`

- sin token: error 499: Token Required
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 0 `x5d31f` (`esriGeometryPolyline`)
    - campos (4): `fid, depende_de, nombre, SHAPE__Length`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/a3a1a4/FeatureServer`

- sin token: error 499: Token Required
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 0 `w448fc` (`esriGeometryPoint`)
    - campos (15): `fid, latitude, longitude, bright_ti4, scan, track, satellite, instrument, confidence, version, bright_ti5, frp, daynight, class, acquire_time`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/a4c027/FeatureServer`

- sin token: responde
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 0 `f47cb3` (`esriGeometryPoint`)
    - campos (3): `fid, depende_de, nombre`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/a71f9c/FeatureServer`

- sin token: error 499: Token Required
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 0 `z40bb9` (`esriGeometryPoint`)
    - campos (15): `fid, latitude, longitude, bright_ti4, scan, track, satellite, instrument, confidence, version, bright_ti5, frp, daynight, class, acquire_time`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/ab3eca/FeatureServer`

- sin token: responde
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 0 `i3a606` (`esriGeometryPoint`)
    - campos (17): `fid, localidad, fecha, condicion, visib, temp, sensacion, humedad, viento, presion, grado, provincia, longitud, latitud, orientacion, fecha_actualizacion_smn, ultima_actualizacion_capa`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/acdb74/FeatureServer`

- sin token: responde
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 0 `qf70b1` (`esriGeometryPolygon`)
    - campos (16): `fid, join_count, start_time, end_time, max_frp, departamen, provincia, close_iri, bc_provinc, bc_nombre, bc_domicil, bc_teléfo, bc_localid, SHAPE__Length, SHAPE__Area, important`

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/minseg_pfi_poligonos/FeatureServer`

- sin token: responde
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 0 `hb52ac` (`esriGeometryPolygon`)
    - campos (8): `objectid, nam, area_afec, SHAPE__Length, SHAPE__Area, porc_afec, area_total, globalid`

### `https://gis.minseg.gob.ar/server/rest/services/fpi/MapServer`

- sin token: responde
- con token: ok
- nombre: `Map` · tipo geometría: `-` · capas: 1 · tablas: 0
  - capa 0 `fpi` (`Raster Layer`)

### `https://modis.arcgis.com/arcgis/rest/services/MODIS/ImageServer`

- **host externo** (capa de Esri u otro): se consulta sin token
- sin token: ok
- nombre: `MODIS` · tipo geometría: `-` · capas: 0 · tablas: 0

### `https://sentinel.arcgis.com/arcgis/rest/services/Sentinel2/ImageServer`

- **host externo** (capa de Esri u otro): se consulta sin token
- sin token: ok
- nombre: `Sentinel-2, 10, 20 and 60m Multispectral, Multitemporal, 13-band images with visual renderings and indices. This image service is sourced from the Sentinel-2 on AWS collections, is updated daily with new imagery, and consists of imagery collected within the past 14 months. This service can be applie` · tipo geometría: `-` · capas: 0 · tablas: 0
- descripción: Sentinel-2, 10, 20 and 60m Multispectral, Multitemporal, 13-band images with visual renderings and indices. This image service is sourced from the Sentinel-2 on AWS collections, is updated daily with new imagery, and consists of imagery collected within the past 14 months. This service can be applie

### `https://services1.arcgis.com/RTK5Unh1Z71JKIiR/arcgis/rest/services/Mapa_Interactivo_de_Biodiversidad/FeatureServer`

- **host externo** (capa de Esri u otro): se consulta sin token
- sin token: ok
- nombre: `Herramienta interactiva de soporte para la toma de desiciones sobre manejo responsable de los recursos naturales, con base ambiental y de biodiversidad.` · tipo geometría: `-` · capas: 24 · tablas: 0
- descripción: Herramienta interactiva de soporte para la toma de desiciones sobre manejo responsable de los recursos naturales, con base ambiental y de biodiversidad.
  - capa 0 `APN_WGS84` (`esriGeometryPolygon`)
    - campos (4): `OBJECTID, NOMBRE, SUP_Ha, FUENTE`
  - capa 1 `APP_SiFAP_2014_WGS84_WM` (`esriGeometryPolygon`)
    - campos (12): `OBJECTID, NOMBRE, SUPERFICIE, PROVINCIA, CATEGORIA, CATEG_UICN, ECOREGION, ADMINISTRA, CREACION, INSTRUMLEG, NUMINSTLEG, observacio`
  - capa 2 `AVPs_WGS84` (`esriGeometryPolygon`)
    - campos (8): `OBJECTID, NOMBRE, SUP_Ha, FUENTE, ARCHIVO, LIBRO, AVP_num, ENLACE`
  - capa 3 `AICAS_WGS84` (`esriGeometryPolygon`)
    - campos (7): `OBJECTID, NOMBRE, CODIGO_NAC, CODIGO_PRO, SUP_HA, FUENTE, ENLACE`
  - capa 4 `CorredoresBiologicos_WGS84` (`esriGeometryPolygon`)
    - campos (4): `OBJECTID, NOMBRE, SUP_Ha, FUENTE`
  - capa 5 `RB_SR_WGS84` (`esriGeometryPolygon`)
    - campos (5): `OBJECTID, NOMBRE, TIPO, SUP_Ha, FUENTE`
  - capa 6 `OTBN_Salta_WGS84` (`esriGeometryPolygon`)
    - campos (4): `OBJECTID, CATEGORIA, PROVINCIA, SUP_Ha`
  - capa 7 `OTBN_Cordoba_WGS84` (`esriGeometryPolygon`)
    - campos (4): `OBJECTID, CATEGORIA, PROVINCIA, SUP_HA`
  - capa 8 `OTBN_Santiago_WGS84` (`esriGeometryPolygon`)
    - campos (6): `OBJECTID, CATEGORIA, PROVINCIA, SUP_Ha, MaxSimpTol, MinSimpTol`
  - capa 9 `OTBN_Formosa_WGS84` (`esriGeometryPolygon`)
    - campos (4): `OBJECTID, CATEGORIA, PROVINCIA, SUP_Ha`
  - capa 10 `OTBN_Jujuy_WGS84` (`esriGeometryPolygon`)
    - campos (6): `OBJECTID, CATEGORIA, PROVINCIA, SUP_HA, MaxSimpTol, MinSimpTol`
  - capa 11 `Terrestres_WGS84` (`esriGeometryPolygon`)
    - campos (8): `OBJECTID, FID_terres, CODIGO, NOMBRE, SUP_Ha, SIGNIF_, ARCHIVO, ENLACE`
  - capa 12 `Sist_Acuaticos` (`esriGeometryPolygon`)
    - campos (8): `OBJECTID, FID_acuati, CODIGO, NOMBRE, SUP_Ha, SIGNIF_, ARCHIVO, ENLACE`
  - capa 13 `Herpeto_WGS84` (`esriGeometryPolygon`)
    - campos (8): `OBJECTID, FID_herpet, CODIGO, NOMBRE, SUP_Ha, SIGNIF_, ARCHIVO, ENLACE`
  - capa 14 `Aves_WGS84` (`esriGeometryPolygon`)
    - campos (8): `OBJECTID, FID_aves_f, CODIGO, NOMBRE, SUP_Ha, SIGNIF_, ARCHIVO, ENLACE`
  - capa 15 `Mamiferos_WGS84` (`esriGeometryPolygon`)
    - campos (8): `OBJECTID, FID_mamife, CODIGO, NOMBRE, SUP_Ha, SIGNIF_, ARCHIVO, ENLACE`
  - capa 16 `Plantas_WGS84` (`esriGeometryPolygon`)
    - campos (8): `OBJECTID, FID_planta, CODIGO, NOMBRE, SUP_Ha, SIGNIF_, ARCHIVO, ENLACE`
  - capa 17 `Jaguar_Misiones_WGS84_COPIA` (`esriGeometryPolygon`)
    - campos (2): `OBJECTID, PlanManejo`
  - capa 18 `BAAP_Misiones_WGS84` (`esriGeometryPolygon`)
    - campos (11): `OBJECTID, ID, GRIDCODE, AREA, PERIMETER, HECTARES, ACRES, PERFEET, Categoria, Nombre, Link`
  - capa 19 `Refugios_FVSA_WGS84` (`esriGeometryPoint`)
    - campos (16): `OBJECTID, ID, NOMBRE, PROV, ECOR, CREACIÓN, PROPIET, PLAN_MANEJ, GIS, landsat_PA, ACT_PROD, Lat, Long, Categoria, POINT_X, POINT_Y`
  - capa 20 `Reservas_FVSA_WGS84` (`esriGeometryPoint`)
    - campos (3): `OBJECTID, OID_, NOMBRE`
  - capa 21 `Red_Reservas_Privadas_WGS84_WM` (`esriGeometryPoint`)
    - campos (42): `OBJECTID, Id, Lat__Y_, Long__X_, Categoría, Nombre, Estado_act, Miembro_RE, Categorí_, Provincia, Departamen, Cabecera_D, Localidad, Categorí_1, Base_del_S, Reconocimi, Tipo_de_re, Tipo_de__1, Perfil_del, Propietari, Superficie, Superfic_1, Año_de_Cr, Instrument, Declaraci, Ecorregió, Subecorreg, Ti`
  - capa 22 `Ecorregiones_WGS84` (`esriGeometryPolygon`)
    - campos (4): `OBJECTID, ECOREGION, SUP_Ha, FUENTE`
  - capa 23 `Provincias_Arg` (`esriGeometryPolygon`)
    - campos (3): `OBJECTID, nprov, NOMBRE`

### `https://basemaps.arcgis.com/arcgis/rest/services/World_Basemap_GCS_v2/VectorTileServer`

- **host externo** (capa de Esri u otro): se consulta sin token
- sin token: ok
- nombre: `-` · tipo geometría: `-` · capas: 0 · tablas: 0

### `https://basemaps.arcgis.com/arcgis/rest/services/World_Basemap_v2/VectorTileServer`

- **host externo** (capa de Esri u otro): se consulta sin token
- sin token: ok
- nombre: `-` · tipo geometría: `-` · capas: 0 · tablas: 0

### `https://gis.minseg.gob.ar/portal/sharing/servers/6b4a9dcce9104a94a4d5f8ca931478a6/rest/services/Hosted/alertatodo/FeatureServer`

- sin token: error 500: Error invoking service
- con token: error: El portal respondió error 500: Error invoking service (Error generating token)

## 4. Carpetas del ArcGIS Server

Las tres carpetas que sin token devuelven `Token Required`.


### `00-GDBMINSEG`

- sin token: error 499: Token Required
- con token: error: El portal respondió error 403: User does not have permissions to access this folder.

### `00-GDB_DBM01_MINSEG`

- sin token: error 499: Token Required
- con token: error: El portal respondió error 403: User does not have permissions to access this folder.

### `DB_ARGIS_TABLEROS`

- sin token: error 499: Token Required
- con token: error: El portal respondió error 403: User does not have permissions to access this folder.

## 5. Resumen

| métrica | valor |
|---|---|
| items referenciados | 95 |
| webmaps | 10 |
| servicios inspeccionados | 65 |
| servicios que respondieron | 58 |
| servicios con error | 7 |
| capas descriptas | 118 |
| carpetas cerradas abiertas con token | 0/3 |

> Antes de ingerir cualquiera de estas capas: revisar los términos de uso del portal y el alcance del permiso otorgado a la entidad (ver `sources/siname/FUENTE.md` y `docs/siname.md` §5).

