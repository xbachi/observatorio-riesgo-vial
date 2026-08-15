# FUENTE: SINAME — portal ArcGIS Enterprise del Ministerio de Seguridad

Host: `https://gis.minseg.gob.ar` (Portal + ArcGIS Server + Dashboards + Experience Builder).
App raíz del visor: item `84bad1896a3a4b65990920f7e53b4037` ("Tablero General SINAME").

Contexto y relevamiento previo (sin credenciales): `docs/siname.md`.
Salida del descubrimiento autenticado: `docs/siname_capas.md`.

## Acceso: usuario institucional, no credencial prestada

El acceso es un **usuario autorizado otorgado a la entidad** para entidades privadas.
No son las credenciales personales de un tercero. Aun así:

- El permiso es **de la entidad y para el fin por el que se otorgó** (Res. 225/2023, Art. 8:
  la información se usa únicamente para los fines a los que fue destinada).
- **No compartir el token ni las credenciales**, ni pegarlas en tickets, chats o logs.
- **No commitear credenciales.** Van sólo en el `.env` de la raíz, que está gitignoreado.
- **Antes de ingerir o redistribuir cualquier capa**: revisar los términos de uso del portal
  y confirmar que el alcance del permiso cubre el uso previsto. Que una capa responda con
  token no equivale a licencia de reutilización.
- El acceso queda logueado del lado del Ministerio. Nada de scrapeo agresivo: el
  descubrimiento es una corrida puntual, no periódica.

## Variables de entorno

Agregar al `.env` de la raíz del repo (el `.env.example` no las trae):

```
SINAME_USUARIO=
SINAME_PASSWORD=
```

Sin ellas, cualquier comando de SINAME falla con un mensaje que dice exactamente
qué agregar y termina con código 1.

## Cómo funciona el acceso

1. **Token**: `POST https://gis.minseg.gob.ar/portal/sharing/rest/generateToken`,
   form-urlencoded, con `username`, `password`, `client=referer`,
   `referer=https://gis.minseg.gob.ar`, `expiration=<minutos>`, `f=json`.
2. La respuesta trae `token` y `expires` (**epoch en milisegundos**).
3. **ArcGIS devuelve HTTP 200 aunque falle.** Con credenciales inválidas contesta:

   ```json
   {"error":{"code":400,"message":"Unable to generate token.",
             "details":["Invalid username or password."]}}
   ```

   Por eso el cliente **siempre mira el cuerpo**, nunca sólo el código HTTP, y levanta
   `ErrorSiname` con el `message` + `details`.
4. **Renovación**: el token se cachea en memoria (nunca en disco) y se pide de nuevo
   cuando faltan menos de 5 minutos para `expires`. Si una consulta vuelve con error
   `498` (token inválido) o `499` (token requerido), se renueva y se reintenta una vez.
5. **Consultas**: `GET <url>?f=json&token=<token>`, timeout 30 s y 1 reintento ante
   timeout o 5xx.
6. **El token sólo viaja a `gis.minseg.gob.ar`.** Los webmaps del portal referencian
   capas base de Esri (`tiles.arcgis.com`, `sentinel.arcgis.com`, …); esas se consultan
   anónimas. Mandarles nuestro token sería filtrar la credencial a un tercero.
7. **El token nunca se loguea.** En los logs aparece como `<token oculto>` y el logger de
   `httpx` está bajado a WARNING justamente porque loguea la URL completa (con el token).

## Comando

```bash
cd ingest
uv run cli.py siname descubrir                 # escribe docs/siname_capas.md
uv run cli.py siname descubrir --salida /tmp/x.md
```

Qué hace, tolerando fallas parciales (cada error queda anotado en el markdown):

1. Lee el item de la app y su `data` (config de Experience Builder).
2. Extrae recursivamente todos los `itemId` y todas las URLs de
   FeatureServer/MapServer/ImageServer, incluidos los ids que viajan dentro de URLs
   (`/portal/apps/dashboards/<id>`): **la app de SINAME es una cáscara que embebe
   dashboards por URL**, sin esto no se descubre nada.
3. Recorre en cascada app → dashboards → webmaps → capas, siguiendo también las
   **tablas catálogo** (`Tableros_SINAME` lista los tableros reales con su URL).
4. Describe cada servicio y cada capa (nombre, geometría, campos) y cuenta registros
   (`where=1=1&returnCountOnly=true`) en las capas que parecen de eventos/cortes/rutas.
5. Lista las carpetas cerradas del Server (`00-GDBMINSEG`, `00-GDB_DBM01_MINSEG`,
   `DB_ARGIS_TABLEROS`).

Para cada endpoint anota qué responde **con token** y qué responde **sin token**.

## Qué se vio con este usuario (2026-08-15)

- El usuario **no** tiene permiso sobre las tres carpetas cerradas del ArcGIS Server:
  responden `403 User does not have permissions to access this folder`. Todo lo que se ve
  sale de la carpeta `Hosted` y de los items compartidos del portal.
- La app embebe dos dashboards ("Eventos Adversos Diarios", escritorio y mobile) que a su
  vez apuntan, vía la tabla `Hosted/Tableros_SINAME`, a los tableros de Incendios,
  Eléctrico e Inundaciones.
- Capas viales encontradas (detalle y campos en `docs/siname_capas.md`):
  `Hosted/Rutas_RA/FeatureServer/0` ("Estado de Rutas Nacionales y Provinciales",
  15.731 registros, con campos `estado` y `observaciones`),
  `Hosted/Pasos_Fronterizos*` (158 y 99 registros),
  `Hosted/Rutas_Nacionales` y `Hosted/Rutas_Provinciales`.
- `Hosted/Cortes/FeatureServer/2` son **cortes de suministro eléctrico** (campos
  `empresa`, `subestacion`, `usuarios_afectados`), no cortes de ruta.

Nada de esto está integrado al pipeline: por ahora es sólo relevamiento. Antes de
convertirlo en fuente hay que resolver los términos de uso y decidir el encaje con
`core/confianza.py` (SINAME es consolidador multi-organismo: no debe contarse como
fuente independiente de las que ya ingerimos; ver `docs/siname.md` §6).
