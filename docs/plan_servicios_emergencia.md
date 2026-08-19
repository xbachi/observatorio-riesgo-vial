# Plan — Servicios de emergencia (CIPET): hospitales, comisarías, bomberos

Fecha: 2026-08-19. Estado: **implementado** el 2026-08-19 (migración 110,
`sources/cipet/`, `cli.py servicios`, `job_cipet` del scheduler,
`/api/mapa/servicios` y el panel "Servicios cerca" de la ficha).

Tres cosas salieron distinto de lo previsto y están anotadas en
`ingest/sources/cipet/FUENTE.md` §7-9: dos bomberos vienen sin `<SchemaData>` y
se rescatan por `<description>` (sin eso el conteo daba 1.201, no 1.203); de los
931 hospitales con algo en `camas`, 911 tienen un número y el resto texto; y la
provincia se resuelve contra `provincias_partes`, no `provincias`, porque el
`ST_Intersects` contra los polígonos enteros no terminaba.

## Contexto

Llegan a diario tres KMZ con la ubicación de hospitales, comisarías y cuarteles
de bomberos de todo el país, atribuidos a **CIPET**. Hoy no entran a ningún
lado: se miran en Google Earth y se pierden.

El objetivo aprobado es **contexto operativo, no inferencia**: verlos en el mapa
y, parado sobre un evento, poder contestar *qué hay cerca* (los servicios más
próximos, con distancia y teléfono). **No tocan `amenazas` ni el motor de
probabilidad.** El motivo no es pereza sino que son dos ejes distintos: la
probabilidad de que un tramo se corte y la capacidad de respuesta si se corta no
son la misma afirmación, y mezclarlas ensucia la única métrica que el
observatorio sabe calibrar. Si más adelante se quiere un indicador de
consecuencia por tramo, sale de estas mismas tablas sin tocar `amenazas`.

## Lo que se midió en los archivos (2026-08-19)

Los tres archivos, tal como llegaron a `~/Downloads`:

| Archivo | Puntos | Schema interno |
|---|---|---|
| `cipet_hospitales.shp.kmz` | 1.338 | `cipet_hospitales` |
| `comisarias.kmz` | 2.352 | `cipet_policia` |
| `bomberos(fuente CIPET) (1).kmz` | 1.203 | `cipet_bomberos` |

Total: **4.893 puntos**, cobertura nacional (las 24 jurisdicciones), todos
`<Point>`, ninguna línea ni polígono.

Hallazgos que condicionan el diseño, todos verificados:

1. **El archivo llega a diario; el dato tiene tres años.** La `fecha_de_a` más
   nueva de los tres archivos es de **2023** (1 hospital, 211 bomberos; el resto
   2021–2022). La cadencia diaria es del envío, no del contenido. Por eso esto
   **no es una fila de `sources`** —no hay nada que cambie entre corridas, igual
   que `volcanes` (migración 087) y `presas` (090)— sino un **catálogo estático**
   con un vigilante de carpeta encima.

2. **El orden de los `<Placemark>` no es estable.** Los KML salen de Google Earth
   Pro y los `cartodb_id` vienen desordenados (380, 1116…; 563, 2000…). Un
   `sha256` del archivo diría "cambió" todos los días. Es exactamente el problema
   que CLAUDE.md documenta para `rutas_ra` y que resolvió
   `core.geoservicios.serializar_estable`. **El hash tiene que ser canónico**:
   sobre las filas ordenadas por `fuente_id`, no sobre los bytes del archivo.

3. **`x_coord`/`y_coord` son basura; la geometría es la verdad.** Valen `0` en
   **345 hospitales** y **80 comisarías**, y cuando no valen 0 difieren del punto
   real (hospital `cartodb_id` 380: atributo `-59,7925 / -34,1747`, geometría
   `-59,79969978 / -34,17909226`, ~0,8 km). En cambio las 4.893 geometrías
   `<coordinates>` caen **todas** dentro del bbox argentino, son **todas
   distintas** y ninguna es `0,0`. Mismo caso que `siname_eventos`, donde
   `properties.latitud/longitud` vienen invertidas y la geometría está bien:
   **usar siempre `<Point><coordinates>`**, y guardar los atributos crudos en
   `propiedades` para poder auditar sin volver a pedir el archivo.

4. **La provincia declarada no es confiable.** Viene sin normalizar (`Cordoba`,
   `Sgo. Del Estero`, `Neuquen`) y hay al menos un caso que se contradice a sí
   mismo: `HOSPITAL MUNICIPAL DE SAN CARLOS - SALTA` con `provincia = "Buenos
   Aires"` y `localidad = "Capitan Sarmiento"`. Se resuelve por geometría contra
   `provincias` (migración 095), guardando las dos y de dónde salió cada una,
   igual que `red_vial.provincia_origen`.

5. **Encoding roto en 11 registros**: doble encoding UTF-8 (`GRAL: BÃ¡sicas` por
   `GRAL: Básicas`), 10 en hospitales y 1 en comisarías. Se repara en el parser.

6. **`cartodb_id` es único dentro de cada archivo** (0 duplicados en los tres):
   sirve como identidad estable junto con la categoría.

7. **La anidación XML difiere entre archivos.** Hospitales y comisarías son
   `<Document><Schema>…<Placemark>`; bomberos es
   `<Folder><Document id="root_doc"><Schema>…<Folder><Placemark>`. El parser tiene
   que buscar los `Placemark` a cualquier profundidad, no en una ruta fija.

8. **Campos con contenido aprovechable**: hospitales `camas` (931 con valor) y
   `modalidad` (290 dicen "24 Horas"); bomberos `autobombas` (602) y `ambulancia`
   (373); los tres traen `telefono`.

## Dónde se implementa

En **`main`**, no en el worktree `cargamanual`. La rama `cargamanual` salió de
`6e74cb2` y quedó en la migración 104, mientras que las **105–109 están en `main`
sin commitear** y ya aplicadas en la base local. Abrir la 110 desde una rama que
no tiene las cinco previas deja un hueco que `cli.py db migrate --check` rechaza
(ver `db/migrations/NUMEROS_RESERVADOS.md`), y declararlas como "salteadas" sería
falso: existen. Si después se quiere el trabajo en la otra rama, mover archivos
nuevos es trivial.

## Diseño

### 1. Migración `110_servicios_emergencia.sql`

```sql
CREATE TYPE categoria_servicio AS ENUM ('hospital', 'comisaria', 'bomberos');

CREATE TABLE servicios_emergencia (
    id                  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    categoria           categoria_servicio NOT NULL,
    fuente_id           text NOT NULL,        -- cartodb_id del CIPET
    nombre              text NOT NULL,        -- `descripcio`
    geom                geography(POINT, 4326) NOT NULL,
    provincia_declarada text,                 -- lo que dice el archivo, sin tocar
    provincia           text,                 -- resuelta contra `provincias`
    provincia_origen    text NOT NULL DEFAULT 'declarada',  -- geom|declarada|sin_resolver
    localidad           text,
    partido             text,
    direccion           text,
    telefono            text,
    camas               int,
    autobombas          int,
    ambulancias         int,
    atencion_24h        boolean,
    relevado_en         date,                 -- `fecha_de_r`
    actualizado_en      date,                 -- `fecha_de_a`
    propiedades         jsonb NOT NULL DEFAULT '{}'::jsonb,
    visto_desde         timestamptz NOT NULL DEFAULT now(),
    visto_hasta         timestamptz,          -- NULL = sigue viniendo
    UNIQUE (categoria, fuente_id)
);
CREATE INDEX ix_servicios_emergencia_geom ON servicios_emergencia USING GIST (geom);
CREATE INDEX ix_servicios_emergencia_cat ON servicios_emergencia (categoria)
    WHERE visto_hasta IS NULL;

CREATE TABLE tramo_servicio (
    servicio_id bigint NOT NULL REFERENCES servicios_emergencia (id) ON DELETE CASCADE,
    tramo_id    bigint NOT NULL REFERENCES red_vial (id) ON DELETE CASCADE,
    distancia_m double precision NOT NULL,
    PRIMARY KEY (servicio_id, tramo_id)
);
CREATE INDEX ix_tramo_servicio_tramo ON tramo_servicio (tramo_id);

CREATE TABLE servicios_cargas (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    categoria       categoria_servicio NOT NULL,
    archivo         text NOT NULL,
    contenido_hash  text NOT NULL,     -- canónico, ver más abajo
    filas           int NOT NULL,
    altas           int NOT NULL DEFAULT 0,
    cambios         int NOT NULL DEFAULT 0,
    bajas           int NOT NULL DEFAULT 0,
    descartadas     int NOT NULL DEFAULT 0,
    sin_novedad     boolean NOT NULL DEFAULT false,
    cargado_en      timestamptz NOT NULL DEFAULT now()
);
```

Reglas que van como `COMMENT ON` (el repo documenta en la base, no sólo en el
código):

- **Nunca se borra una fila.** Si un registro deja de venir en la entrega, se le
  pone `visto_hasta = now()`. Un servicio que desaparece del archivo no es un
  servicio que dejó de existir: puede ser un error de la entrega.
- `contenido_hash` es **canónico**: `sha256` sobre las filas normalizadas y
  ordenadas por `fuente_id`, nunca sobre los bytes del archivo (ver hallazgo 2).
- `tramo_servicio` se puebla con `ST_DWithin` sobre `geography` **sin cast**, y
  se recalcula a demanda (no por trigger): catálogo fijo contra red fija, igual
  que `tramo_volcan`.

Radio: **`RADIO_TRAMO_SERVICIO_M = 25_000`**. Distinto del de volcanes (30 km,
que es alcance de ceniza): acá lo que importa es tiempo de respuesta, y a más de
25 km por ruta el servicio ya no es el que llega primero. Es una constante del
módulo de carga, no del YAML, porque cambiarla sólo obliga a recalcular la tabla
puente.

### 2. Parser — `ingest/sources/cipet/kmz.py`

Sin dependencia nueva: `zipfile` + `xml.etree.ElementTree` de la stdlib alcanzan
(CLAUDE.md: preguntar antes de agregar dependencias, y acá no hace falta).

- `detectar_categoria(kml) -> categoria` por el `name`/`id` del `<Schema>`
  (`cipet_hospitales` / `cipet_policia` / `cipet_bomberos`). **Por el schema, no
  por el nombre del archivo**: el archivo ya llegó como
  `bomberos(fuente CIPET) (1).kmz`, y el `<Document>` interno de bomberos se
  llama `bomberos santa fe.kml` aunque traiga los 1.203 puntos del país.
- `leer_kmz(ruta) -> (categoria, filas, descartadas)`. Busca `.//kml:Placemark`
  a cualquier profundidad (hallazgo 7).
- Geometría de `<Point><coordinates>`; `x_coord`/`y_coord` van a `propiedades`
  pero **no** se usan (hallazgo 3).
- Descarta —contando, sin silenciar— el placemark sin punto válido o fuera del
  bbox argentino (`-74..-53`, `-56..-21`).
- Repara el doble encoding UTF-8 (hallazgo 5).
- `hash_canonico(filas) -> str` (hallazgo 2).

Lógica pura, sin red ni base: testeable con muestras chicas en
`ingest/sources/cipet/muestras/`.

### 3. Carga — `ingest/sources/cipet/carga.py`

`cargar_kmz(ruta) -> dict`, en una transacción:

1. Parsear y calcular el hash canónico.
2. Si coincide con la última carga de esa categoría ⇒ escribir
   `servicios_cargas` con `sin_novedad = true` y **no tocar**
   `servicios_emergencia`. Esta es la rama esperada casi todos los días.
3. Si cambió: `INSERT … ON CONFLICT (categoria, fuente_id) DO UPDATE`, marcar
   `visto_hasta` a los que ya no vienen, reabrir (`visto_hasta = NULL`) a los que
   volvieron.
4. Resolver `provincia` por geometría contra `provincias`, con
   `provincia_origen = 'geom'`; si el punto no cae en ningún polígono, queda la
   declarada y `'declarada'` (o `'sin_resolver'` si tampoco hay).
5. Recalcular `tramo_servicio` para la categoría cargada.

Se sigue el molde exacto de `ingest/sources/segemar/carga.py` (`SQL_UPSERT` +
`SQL_TRAMO_*` + `obtener_conexion()` + commit/rollback/close).

`ingest/sources/cipet/FUENTE.md` antes que el código, con el spike: qué es CIPET,
por qué es catálogo y no `sources`, y los ocho hallazgos de arriba.

### 4. Ingreso — carpeta vigilada + scheduler

- Carpeta de entrada: `ingest/data/entradas/cipet/` (dentro de `ingest/data/`,
  que ya está en `.gitignore`), configurable con `CIPET_ENTRADA_DIR`.
- `job_cipet()` en `ingest/scheduler.py`, cada 60 min: toma los `*.kmz` de la
  carpeta, los carga, y mueve cada uno a `procesados/AAAA-MM-DD/`. Si un archivo
  falla, va a `fallidos/` y el job sigue con el resto.
- Late en `heartbeats` como el resto de los jobs, para que dejar de correr se
  note.
- **No se registra en `sources`**: no es una fuente de ingesta y no produce
  `events`. Es un vigilante de carpeta sobre un catálogo estático, y el
  documento tiene que decirlo con esas palabras para que nadie lo confunda
  después.

### 5. CLI — `ingest/cli.py`

Siguiendo el estilo de `cmd_volcanes_cargar` (línea 1212) y su
`set_defaults(func=…)` (línea 3393):

```
uv run cli.py servicios cargar [--archivo RUTA] [--dir RUTA] [--dry-run]
uv run cli.py servicios estado          # por categoría: filas, última carga, si hubo novedad
```

`servicios estado` es lo que contesta la pregunta que motivó todo: *¿el archivo
que me mandan a diario alguna vez cambia?*

### 6. Mostrar

**Mapa** (`web/components/mapa-cliente.tsx`, `web/app/api/mapa/servicios/route.ts`):

- Route handler nuevo que devuelve GeoJSON de puntos, con `?categoria=` y
  `?bbox=`, respetando `TOPE_RASGOS_MAPA` y `DECIMALES_MAPA = 5` de
  `web/lib/consultas.ts` (líneas ~686–730). No hace falta `ST_Simplify` ni
  `ST_LineMerge`: son puntos, no trazas. A 5 decimales las 4.893 filas son ~150 KB.
- Tres capas `circle` con toggle, **apagadas por defecto**: son 4.893 puntos y
  prendidas de arranque taparían los eventos, que es lo que el mapa viene a
  mostrar.
- Popup al clic: nombre, categoría, teléfono, localidad y la fecha de
  actualización del registro — **la fecha se muestra siempre**, porque un dato de
  2022 presentado sin fecha se lee como si fuera de hoy.

**Ficha del evento**: panel "Servicios cerca" con los más próximos por categoría
(distancia y teléfono), calculado con `ST_Distance` contra la geometría del
evento, con tope de distancia explícito y diciendo *"ninguno a menos de X km"*
cuando no hay — la ausencia se publica, no se deja el panel vacío.

## Verificación

```bash
cd ingest
uv run cli.py db migrate
uv run pytest tests/test_cipet.py 2>&1 | tail -20      # parser sobre muestras fijas
uv run cli.py servicios cargar --dir ~/Downloads       # 4.893 filas
uv run cli.py servicios estado
uv run cli.py servicios cargar --dir ~/Downloads       # 2ª vez: sin_novedad en las 3
```

Golden esperado tras la primera carga: `hospital` 1.338, `comisaria` 2.352,
`bomberos` 1.203, `descartadas` 0 en las tres. La segunda corrida sobre los
mismos archivos tiene que dar `sin_novedad = true` en las tres categorías y
`altas = cambios = bajas = 0`: si no, el hash canónico está mal y el problema es
el del hallazgo 2.

Después, en `web`: `pnpm dev`, prender las tres capas en el mapa y abrir la ficha
de un evento con geometría para ver el panel.

## Qué queda explícitamente afuera

- Cualquier cambio en `amenazas`, `core/probabilidad.py` o el motor de riesgo.
- Un indicador de consecuencia por tramo (sale de estas tablas cuando se pida).
- Geocodificar o corregir los registros con provincia contradictoria: se detectan
  y se publican, no se arreglan a mano.
