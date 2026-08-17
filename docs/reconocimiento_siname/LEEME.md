# Reconocimiento SINAME — material importado del proyecto A

Copia curada, el 2026-08-17, de la captura y el análisis que el proyecto A
(`~/Desktop/LOGISTICA-APP`, carpetas `output/network/` y
`Riesgo_Logistico_SINAME_Master_Bundle_v3/`) hizo sobre el portal ArcGIS
Enterprise del Ministerio de Seguridad (`gis.minseg.gob.ar`) el 16 de agosto de
2026, con un usuario autenticado. Nada de esto se produjo desde B; B lo importa
como **mapa de descubrimiento**, no como fuente. La lectura curada está en
`docs/catalogo_siname.md`.

## Qué hay acá

| Archivo | Qué es | Origen en A | Fecha de captura |
|---|---|---|---|
| `catalogo_siname_628.json` (423 KB) | Catálogo estructural del directorio REST autenticado: 628 servicios (563 FeatureServer, 58 MapServer, 1 GPServer, 6 no disponibles), 5.819 enlaces hijos. Por servicio: `name`, `type`, `url`, `layersAndTables[{name,url}]`. **Sólo estructura**: no hay registros, atributos, geometrías, cookies ni tokens. | `output/network/siname-rest-catalog-compact.json` (idéntico byte a byte al del bundle v3) | `generatedAt: 2026-08-16T04:59:05Z` |
| `fuentes_clave.json` (22 KB) | Extracto del `SOURCE_REGISTRY_RIESGO_LOGISTICO_SINAME_v3.json`: bloques `security`, `siname_catalog_summary` (conteos por tipo/categoría/carpeta), `key_sources` (17 fuentes clave con upstream público, capa espejo en SINAME, campos observados y reglas de umbral observadas) y `known_gaps`. Un `_meta` dice qué bloques se omitieron y por qué. | `Riesgo_Logistico_SINAME_Master_Bundle_v3/SOURCE_REGISTRY_*_v3.json` (versión 3.0, `generated_at: 2026-08-16`) | 2026-08-16 |
| `MAPA_SINAME_SERVICIOS_OBSERVADOS.md` (14 KB) | Los 83 servicios internos que efectivamente aparecieron en los HAR (1.309 requests), agrupados por tema, con prioridad logística y upstream conocido, más 11 fuentes externas directas (INA, CONAE, SEGEMAR, VIIRS/Esri, IGN…). Copiado tal cual. | bundle v3 | 2026-08-16 |
| `INFORME_CAPTURA_SINAME.md` (11 KB) | Inventario de red observado desde el navegador: 18 vistas recorridas, 770 entradas, 754 URLs únicas, familias de llamadas y hallazgos de construcción del portal. Copiado tal cual. | `output/network/` | `2026-08-16T03:17Z` |
| `CAPTURA_FOCALIZADA_SINAME.md` (7 KB) | Captura dirigida a cuatro módulos: Análisis de Impacto (widget SituationAwareness), Consulta Histórica (filtros y agregaciones observadas), tablero ENOS y los tres informes de previsión (que son PDF, no servicios). Copiado tal cual. | `output/network/` | 2026-08-16 |

Los tres `.md` se revisaron antes de copiar: las únicas menciones a *token* o
*cookie* son prosa (qué se redactó y cómo exportar un HAR sanitizado). El JSON
del catálogo se verificó por script: cero URLs con query string, cero claves
distintas de `name/type/url/layersAndTables`, la palabra "token" aparece una
sola vez y es en la frase `scope: "... no feature records, credentials, tokens,
or session data"`.

## Qué NO se copió, y por qué

- **`siname-portal-observed.har`** (883 KB, 770 entradas). Es una captura de red
  con la sesión autenticada. En esta copia los `token=` ya están reemplazados
  por `[REDACTED]` y los arrays de cookies están vacíos, pero el `README` del
  bundle es explícito: los HAR crudos pueden contener parámetros de
  autenticación y **no deben entrar en un repositorio compartido**. Todo lo útil
  que trae (qué URLs consulta cada tablero) ya está resumido en
  `INFORME_CAPTURA_SINAME.md` y en el mapa de servicios. No hay motivo para
  tenerlo acá.
- **`siname-endpoints.json`** y **`siname-endpoints-sanitized.json`** (306 KB
  cada uno; 754 URLs). Misma familia: son URLs completas con sus parámetros de
  query, redactados en origen (`token=%5BREDACTED%5D` 213 veces). Aun redactados,
  son la huella de una sesión de navegador de un usuario concreto. La única parte
  que sirve para B —el patrón de las 13 queries a Feature Services observadas—
  está transcripta en `docs/catalogo_siname.md` §4.
- **`siname-widgets-report.json`** (102 KB): estados de filtros y pestañas de los
  tableros; sin valor para B más allá de lo que ya dice `CAPTURA_FOCALIZADA`.
- **`siname-rest-catalog-compact.json.gz.b64`**: es el mismo catálogo comprimido;
  redundante.
- Del `SOURCE_REGISTRY` se dejaron afuera `siname_services` (duplica el catálogo,
  con una categoría y prioridad heurísticas de A encima), `portal_assets` (ids de
  apps, ya en los `.md`), `whatsapp_and_manual_sources` (canales de WhatsApp de
  vialidades; B tiene su propio relevamiento en `docs/canales_difusion.md`) y
  `purpose`.
- **`MASTER_SPEC_RIESGO_LOGISTICO_SINAME_v3.md`** (214 KB) y el `.docx`: son la
  especificación del producto de A, con un modelo de dominio ajeno a B. Se leyó
  para verificar cifras y se citan sus secciones desde `docs/catalogo_siname.md`,
  pero no se copia.

## Advertencia de licencia (del bundle, y vale igual acá)

Los registros de SINAME son **protegidos**: se ven con un usuario autorizado y
para el fin por el que se otorgó ese usuario (Res. 225/2023, Art. 8; ver
`docs/siname.md` §5 y `ingest/sources/siname/FUENTE.md`). Que una capa responda
con token **no** equivale a permiso de exportación masiva, almacenamiento,
redistribución ni reuso comercial. Las reglas de A, copiadas en
`fuentes_clave.json → security`: no almacenar ni reutilizar tokens/cookies de
HAR; no usar una sesión de navegador como backend; preferir el upstream oficial
público o una integración formal; **separar acceso técnico de permiso de
reutilización comercial**.

Lo que sí es reutilizable sin conflicto es lo que hay en esta carpeta: **metadata
de esquema** (nombres de servicios, tipos, URLs de capas), que es lo mismo que el
directorio REST del servidor devuelve a cualquier usuario con permiso de lectura.
No hay un solo registro de datos en estos archivos.

## Cómo se relaciona con lo que B ya tenía

- `docs/siname.md` — relevamiento institucional y legal, cadena del visor y el
  veredicto ("no es fuente de cortes en tiempo real; sí de emergencias graves").
- `docs/siname_capas.md` — descubrimiento autenticado propio de B
  (`uv run cli.py siname descubrir`, 2026-08-15): 65 servicios inspeccionados con
  campos y conteos. Este catálogo de 628 lo **complementa** (más servicios, sin
  campos); no lo reemplaza.
- `docs/fuentes_portal_minseg.md` — capas del portal ya evaluadas para B
  (`Rutas_RA`, `Pasos_Fronterizos_GNA`, `kmRutaNacionales`, `FC_Cortes`…).
- `docs/fuentes_candidatas.md` — upstreams públicos (SMN, INA, SHN, pasos).
- `docs/catalogo_siname.md` — la lectura curada de esta carpeta: qué capa sirve
  para qué fenómeno, cuál ya consume B y bajo qué clave, cuál es candidata y cuál
  se descarta.
