# SINAME — capas y servicios (descubrimiento autenticado)

> Generado el 2026-08-15 19:03 UTC con `uv run cli.py siname descubrir`.
> Acceso con **usuario institucional** del portal `gis.minseg.gob.ar`. El token no se guarda en ningún lado ni figura acá.
> Token vigente hasta 2026-08-15 20:03 UTC.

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
  - referencia 2 item(s) nuevo(s) y 0 URL(s) de servicio
- `3f98dbd8c40c460f8c15b32c1cb011ac` — **Tablero de Eventos Adversos Diarios (Selector - DKTP)** (`Dashboard`, owner `minseg_adm`, access `shared`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
  - referencia 2 item(s) nuevo(s) y 0 URL(s) de servicio
- `a0d4e36cd61a45be89feb38938aeb56f` → error: El portal respondió error 400: Item does not exist or is inaccessible.
- `f8e29dffa3134dc3a55a5a5546beb81c` — **Tableros SINAME** (`Feature Service`, owner `minseg_adm`, access `shared`, sin token: error 403: You do not have permissions to access this resource or perform this operation.)
- `0060da54bb994965bbfbd8e22f524740` — **Logo AFE (Blanco/Fondo oscuro)** (`Image`, owner `minseg_adm`, access `public`, sin token: responde)
  - data → error: El portal respondió 200 con contenido no-JSON ('����\x00\x10JFIF\x00\x01\x01\x01\x01J\x01J\x00\x00��\x00C\x00\x03\x02\x02\x03\x02\x02\x03\x03\x03\x03\x04\x03\x03\x04\x05\x08\x05\x05\x04\x04\x05\n\x07\x07\x06\x08\x0c\n\x0c\x0c\x0b\n\x0b\x0b\r\x0e\x12\x10\r\x0e\x11\x0e\x0b\x0b\x10\x16\x10\x11\x

## 3. Servicios referenciados

1 servicios distintos.

### `https://gis.minseg.gob.ar/server/rest/services/Hosted/Tableros_SINAME/FeatureServer`

- sin token: error 499: Token Required
- con token: ok
- nombre: `-` · tipo geometría: `-` · capas: 0 · tablas: 1
  - capa 0 `Hoja1` (`Table`)
    - campos (4): `objectid, tipo, nombre, url`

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
| items referenciados | 5 |
| webmaps | 0 |
| servicios inspeccionados | 1 |
| servicios que respondieron | 1 |
| servicios con error | 0 |
| capas descriptas | 1 |
| carpetas cerradas abiertas con token | 0/3 |

> Antes de ingerir cualquiera de estas capas: revisar los términos de uso del portal y el alcance del permiso otorgado a la entidad (ver `sources/siname/FUENTE.md` y `docs/siname.md` §5).

