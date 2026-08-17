# Captura focalizada SINAME — 16 de agosto de 2026

## Alcance y seguridad

Recorrido autenticado y de solo lectura sobre módulos puntuales del portal SIG del Ministerio de Seguridad. Las URL que requerían autenticación se normalizaron: no se almacenan cookies, encabezados, cuerpos ni `token`.

Este archivo **no es un HAR nativo de Chrome**. Es un registro observado, sanitizado, generado desde la superficie del navegador disponible. Para un HAR nativo hay que usar DevTools del usuario (instrucciones al final).

## 1. Análisis de Impacto

Aplicación: `fa4db06919554924873b5e81ba2df14f` (Web AppBuilder).

El módulo cargó el widget ArcGIS `SituationAwareness`. Sus controles visibles permiten:

- definir un incidente por **punto**, **línea** o **polígono**;
- configurar un **radio de influencia** en kilómetros;
- consultar el mapa de contexto.

Recursos observados:

```text
/portal/sharing/rest/content/items/fa4db06919554924873b5e81ba2df14f
/portal/sharing/rest/content/items/fa4db06919554924873b5e81ba2df14f/data
/portal/apps/webappviewer/widgets/SituationAwareness/SetAsIncident.js
/portal/apps/webappviewer/widgets/SituationAwareness/AddRemoveFromIncident.js
```

El mapa intentó agregar la capa «Pasos Fronterizos Internacionales (PNA)» y reportó que no pudo hacerlo. No se dibujó una geometría artificial: para capturar el `buffer` y las consultas espaciales exactas hay que dibujar un incidente real en el mapa y ejecutar el análisis desde DevTools con Preserve Log.

## 2. Eventos Históricos

Tablero: `30187ecda4da4410bec72ba59a9a25ac`.

Filtros verificados:

- Rango de fechas: «Últimos 30 días», «Últimos 7 días», «Hoy» e «Histórico». No expone preajustes de 90 días ni año; esos rangos se realizarían desde el calendario.
- Provincia: 24 provincias más CABA.
- Tipo: Antrópico, Búsqueda de Personas, Ecológico, Fenómeno Hidrometeorológico, Incendio, Inundación, Nevadas, Remoción en Masa, Salud, Simulacro, Sismo y Transporte.
- Estado: Todos, Extinguido y Terminado.

Se ejercitó la combinación: **Histórico · Buenos Aires · Transporte · Terminado**.

Servicio analítico principal observado:

```text
/server/rest/services/Hosted/service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer/0
```

Campos y agregaciones observadas:

- Dimensiones: `fhinicio`, `provincia`, `nivel1`, `status`, `region`.
- Conteo de eventos por dimensión con `groupByFieldsForStatistics`.
- Serie/listado ordenado por `fhinicio DESC`.
- Métricas de impacto: `personas_fallecidas_total`, `personas_heridas_total`, `personas_evacuadas_total`, `personas_desaparecidas_total`, `familias_evacuadas_total`, `viviendas_afectadas_total`.
- Las consultas usan `returnGeometry=false` en indicadores, estadísticas `sum`/`count` y `spatialRel=esriSpatialRelIntersects`.

Capas auxiliares cargadas por el tablero:

```text
/server/rest/services/Hosted/eventos_siname/FeatureServer/0
/server/rest/services/Hosted/Regiones/FeatureServer/7
/server/rest/services/Hosted/Provincias_Regiones/FeatureServer/0
/server/rest/services/Hosted/Departamentos_Argentina/FeatureServer/0
```

## 3. Seguimiento ENOS (El Niño–Oscilación del Sur)

Experiencia: `0d89a79ee80b4e07b988174fbf61fe34`.

Se abrieron Estado actual, Monitoreo, Análisis Impacto y Localidades. El módulo de Localidades mostró estaciones/localidades de Misiones, Chaco, Corrientes, Buenos Aires, Santa Fe y Entre Ríos, además de mapas de susceptibilidad a inundaciones.

Fuentes verificadas:

```text
/server/rest/services/Hosted/Estaciones_ANA/FeatureServer/0
/server/rest/services/Hosted/cursos_de_agua/FeatureServer
/server/rest/services/Hosted/Cuerpos_de_Agua/FeatureServer
/server/rest/services/Hosted/Localidades/FeatureServer
/server/rest/services/Hosted/Alertas_SMN/FeatureServer
/server/rest/services/Hosted/SMN_aviso_corto_plazo/FeatureServer
/server/rest/services/Hosted/Riesgo_de_sequ%C3%ADas/FeatureServer
/server/rest/services/Hosted/Indice_de_vulnerabilidad_social_ante_desastres_2022_(Dep)/FeatureServer
```

También consume numerosos Web Maps por `sharing/rest/content/items/{id}/data`, que encapsulan capas y simbología de los mapas de impacto local.

## 4. Previsión diaria, semanal y trimestral

Los tres ítems fueron identificados como documentos PDF, no como APIs de variables meteorológicas:

| Horizonte | Ítem | Tipo | Última actualización observada |
|---|---|---|---|
| Diaria | `592817fdede848018229a29d48bc3799` | PDF — Informe Previsión Diaria | 15-ago-2026 |
| Semanal | `fdac543836054269ac1ea88176e381d0` | PDF — Informe de Previsión Semanal | 10-ago-2026 |
| Trimestral | `bfc11439ea0f43b1ab3342bbd29cffab` | PDF — Escenario Trimestral de Riesgos | 16-jul-2026 |

Los documentos se sirven mediante:

```text
/portal/sharing/rest/content/items/{itemId}/data
```

Conclusión: son insumos prospectivos documentales; no se observó un servicio de predicción estructurado detrás de estos tres ítems.

## 5. Inventario de Mapas Interactivos

La página «Mapas Interactivos de Amenazas y Vulnerabilidad» expone al menos:

- Tablero de Análisis de Vulnerabilidad Social: `988c1a5ab61d4c8a9c99241ea6cce4d3`.
- Escenarios de inundación: Colón, Clorinda, Concordia, Quilmes, Goya, Santa Victoria Este, Formosa, Concepción del Uruguay, Villa María, Corrientes, Paso de los Libres, Esquina, Reconquista–Avellaneda, Resistencia, Valle Paranacito, Laguna Fea y Tucumán–Santiago del Estero.
- Mapas de Riesgo Comunitarios (incluye comunidades de Salta).

Cada escenario se presenta como una aplicación ArcGIS individual y debe capturarse en una corrida de red independiente para conservar una traza pequeña y atribuible.

## Cómo exportar el HAR nativo, sanitizado

1. En Chrome abre **un único módulo** y presiona `⌥⌘I`.
2. Abre **Network**, activa **Preserve log** y, si corresponde, **Disable cache**.
3. Pulsa el icono de limpiar (Clear).
4. Recorre solo la interacción objetivo: dibujar incidente/radio, elegir filtros o activar capas.
5. Clic derecho sobre la lista → **Save all as HAR with content**.
6. Antes de compartirlo, elimina o reemplaza estos datos en el JSON: valores de `token`, `Cookie`, `Set-Cookie`, `Authorization`, cabeceras de sesión y cualquier cuerpo con credenciales.
7. Nombra cada archivo por módulo y acción, por ejemplo `impacto-buffer-10km.har` o `historicos-transporte-ba-historico.har`.

## Próxima captura de mayor valor

Para reconstruir el análisis espacial falta un único recorrido nativo: Análisis de Impacto → Dibujar punto sobre un incidente real → radio de 10 km → ejecutar → exportar HAR. Allí deben aparecer la geometría, distancia/unidades, `intersects` y las capas consultadas.
