# Spike — ¿pySTEPS para nowcasting de lluvia (0–2 h)?

**Veredicto: no viable hoy.** No por la librería (que sí se podría instalar como dependencia pura de
`ingest/`, aunque con fricción real de compilación), sino porque **no existe ningún dato de entrada
accesible**: el radar del SMN/SINARAME no publica un feed programático, sólo un visor web detrás de
Cloudflare, y las dos alternativas satelitales o llegan demasiado tarde (IMERG, 4 h) o no son radar
y exigen escribir el importer desde cero (GOES-19). Sin secuencia de campos cada 5–10 min, pySTEPS
no tiene qué extrapolar.

## 1. ¿Puede correr como librería Python pura en `ingest/`?

Con fricción, pero sí — no arrastra Docker ni servicio propio:

- **Sin ruedas (wheels) para ningún SO.** PyPI sólo publica el `sdist`
  (`pysteps-1.21.5.tar.gz`, 687 KB); no hay `.whl` para macOS arm64 ni para ningún otro target
  ([pypi.org/project/pysteps](https://pypi.org/project/pysteps/)). Tampoco hay build nativo
  `osx-arm64` en conda-forge — sólo `osx-64` corrido bajo Rosetta 2
  ([conda-forge.org/blog/2020/10/29/macos-arm64](https://conda-forge.org/blog/2020/10/29/macos-arm64/),
  [anaconda.org/conda-forge/pysteps](https://anaconda.org/conda-forge/pysteps)) — y el proyecto no usa
  conda, así que esa vía no aplica.
- **Extensiones Cython con OpenMP.** El `sdist` compila en la instalación. En macOS, Clang de Apple
  no soporta OpenMP: la documentación oficial pide instalar `gcc` vía Homebrew y exportar `CC`/`CXX`
  antes de `pip install`
  ([pysteps.readthedocs.io/.../install_pysteps.html](https://pysteps.readthedocs.io/en/stable/user_guide/install_pysteps.html)).
  Es una dependencia de sistema nueva (Homebrew ya se usa para Postgres+PostGIS, así que no es un
  precedente extraño, pero sí un paso de build adicional a mantener y a repetir en cualquier máquina
  nueva).
- **Dependencias reales**: `numpy`, `scipy`, `matplotlib`, `pyproj`, `opencv`, `pillow`, `netCDF4`,
  `jsonschema` como core; `dask`, `pyfftw`, `cartopy`, `gdal`, `h5py`, `rasterio`, `scikit-learn`
  como opcionales. No es GDAL/cartopy obligatorio (van aparte, para importers específicos), pero sí
  arrastra buena parte del stack científico estándar (`opencv`, `netCDF4`, `scipy`) que hoy `ingest/`
  no tiene — comparar contra `ingest/pyproject.toml:6-19`, que hoy es deliberadamente liviano
  (`httpx`, `selectolax`, `pdfplumber`, `shapely`, `pydantic`, `psycopg`, sin nada compilado pesado).
  Python soportado 3.11–3.13, compatible con el `requires-python = ">=3.12"` del proyecto.
- Con esas dos salvedades (compilación con GCC, stack científico nuevo) **sí** se puede correr como
  script `uv run` sin Docker, sin cola, sin servicio propio — no viola la regla dura de `CLAUDE.md`
  ("sin Docker, sin Redis/Celery, sin API intermedia").

## 2. ¿Hay dato de entrada? — esto es lo que decide todo

### SMN / SINARAME (radar propio del país)

- El repo ya documentó que **`www.smn.gob.ar/*` y `alertas.smn.gob.ar` devuelven HTTP 403** (challenge
  de Cloudflare) y que la API no oficial `ws.smn.gob.ar` está caída (404/503) —
  `docs/fuentes_candidatas.md:72-77`. Verificado de nuevo en el spike: el visor de radar
  (`https://ws2.smn.gob.ar/radar`, espejo de `https://www.smn.gob.ar/radar`) es **sólo un visor
  interactivo de imágenes** (selector de 25+ radares, mosaicos, sin ningún endpoint de datos
  georreferenciados documentado en el HTML/JS visible). El dominio propio de INTA
  (`radar.inta.gob.ar`, 3 radares en Pergamino/Anguil/Paraná) hoy **redirige 301 al mismo visor de
  SMN** — ya no existe portal separado de INTA.
- **Corrección a la premisa del plan**: el caso "**SMN radar (401)**" que el plan daba por documentado
  **no es literalmente el radar**. Es el origen de datos de la fuente `smn_acp` ("avisos a muy corto
  plazo", polígonos **dibujados sobre radar por un pronosticador**, no el campo de reflectividad
  crudo) — `ingest/sources/smn_acp/FUENTE.md:60-70`: `api-test.smn.gob.ar/v1/warning/shortterm`
  contestó 200 una vez y 401 en todas las llamadas siguientes. Es un producto vecino y relacionado,
  pero no equivale a "ya probamos el radar y da 401". La situación real del radar es **peor**: no hay
  ni siquiera un endpoint documentado al que pegarle y que rebote con 401 — no existe API pública,
  sólo el visor Cloudflare.
- SINARAME tiene 19 radares (11 RMA + INTA + otros), en operación real
  ([argentina.gob.ar/obras-publicas/hidricas/institucional/sinarame](https://www.argentina.gob.ar/obras-publicas/hidricas/institucional/sinarame)),
  pero **no hay portal de datos abiertos, ni convenio de acceso académico documentado públicamente**
  para bajar los campos crudos (HDF5/netCDF) fuera de gestiones institucionales directas con SMN/INTA.

### Satélite — la única vía con algo de acceso real

| Fuente | ¿Existe / accesible? | Latencia | Resolución | ¿Sirve para 0–2 h? |
|---|---|---|---|---|
| **GOES-19 (GOES-East) ABI, producto RRQPEF** (rain rate, NOAA en S3, sin credenciales) | Sí, público, `netCDF4`, bucket `noaa-goes19` en AWS S3 ([registry.opendata.aws/noaa-goes](https://registry.opendata.aws/noaa-goes/)) | Full disk cada 5–15 min según modo de escaneo, más el tiempo de subida a S3 — del orden de **10–20 min** entre escaneo y archivo disponible ([open-data-docs/noaa-goes16](https://github.com/awslabs/open-data-docs/blob/main/docs/noaa/noaa-goes16/README.md)) | ~2 km en el nadir, más grueso sobre Argentina (fuera de nadir, el disco completo cubre el país) | Al límite, pero **no hay importer de pySTEPS para GOES/ABI** — la lista oficial de `pysteps.io.importers` sólo cubre BoM, FMI, KNMI, MeteoSwiss, MRMS (NSSL), OPERA, DWD, SAF-CRRI ([pysteps.readthedocs.io/.../io.html](https://pysteps.readthedocs.io/en/stable/pysteps_reference/io.html)) — Argentina y GOES **no están**. Habría que escribir el importer entero, y es estimación de lluvia por temperatura de brillo de nube, no reflectividad real: calidad muy inferior a radar para nowcasting fino. |
| **GPM/IMERG (NASA)** | Sí, público (Early Run) | **Early Run: ~4 horas de latencia**, no minutos ([gpm.nasa.gov/data/imerg](https://gpm.nasa.gov/data/imerg)) | 0,1° (~10 km) cada 30 min | **No.** 4 h de retraso sobre una ventana de pronóstico de 0–2 h descarta el producto de entrada: para cuando llega el dato, la ventana entera ya pasó. |

Ninguna opción cumple simultáneamente "georreferenciado + actualización cada 5–10 min + sin credenciales
+ importer disponible o barato de escribir + calidad de radar". GOES es la menos mala pero no es radar
y exige desarrollo propio del importer sin garantía de que el resultado (nowcast sobre estimación
satelital gruesa) mejore lo que ya cubre `smn_acp` (avisos a 1–3 h dibujados por un humano sobre el
mismo radar al que nosotros no llegamos) — `ingest/sources/smn_acp/FUENTE.md:1-3`.

## 3. Costo de mantenimiento honesto (si se consiguiera el dato)

Asumiendo que aparece una vía de radar/satélite viable:

- **Ingesta**: cliente HTTP para bajar N campos recientes (radar: cada 5–10 min; GOES: cada
  10–20 min), manejo de reintentos y de "archivo no listo todavía" (mismo patrón ya usado con
  `smn` — `docs/fuentes_candidatas.md:52`).
- **Reproyección**: la grilla nativa del radar/satélite no coincide con la grilla de 0,35° de
  `weather_samples` (migraciones 025/040/042) ni con `red_vial`; hay que reproyectar (`pyproj`) y
  remuestrear a algo consumible por el motor — trabajo real, no trivial, y un punto más de
  divergencia entre "medición" (capa que `CLAUDE.md` ya distingue de "inferencia propia").
- **Corrida del nowcast**: pySTEPS con métodos deterministas (extrapolación simple) corre en
  segundos sobre una región chica; los ensembles probabilísticos (S-PROG, STEPS) son más caros
  (decenas de segundos a minutos según tamaño de grilla y cantidad de miembros) — habría que medirlo
  con datos reales, no hay banco de pruebas hoy.
- **Persistencia**: una tabla nueva (algo como `nowcast_lluvia`) con la misma disciplina bitemporal
  que ya exige el proyecto (`capturado_en`, no `now()`, igual que `weather_samples`) — no es gratis,
  es otro flujo a mantener bajo las mismas reglas de `reprocess`.
- **Qué se rompe**: el radar/satélite de origen cambia de formato sin aviso (ya pasó con `ws.smn.gob.ar`
  y con el ETL de `smn_acp` — `ingest/sources/smn_acp/FUENTE.md:303-339` documenta varias fragilidades
  del vecino más cercano que sí se implementó); un import roto no da error limpio, da campos vacíos o
  mal georreferenciados que silenciosamente degradan el nowcast. Con una sola fuente de radar (no hay
  "segundo ojo" posible para nowcast) no hay forma de detectar esa degradación por contraste, a
  diferencia de como sí se hizo con `ina_pluviometros` como segundo ojo de `smn` (commit `7f60b5f`).

Estimación gruesa: 20–35 h de trabajo nuevo (ingesta + reproyección + corrida + persistencia + tests),
comparable o mayor al esfuerzo de las fuentes ya implementadas, **antes de saber si el dato de origen
existe** — hoy ese "antes" nunca se resuelve.

## 4. Veredicto y recomendación

**No viable hoy.** El bloqueante no es la librería (instalable, con fricción de compilación en
macOS) ni el presupuesto de horas: es que **no hay ningún feed de radar accesible** en Argentina
(SMN/SINARAME sólo expone un visor de imágenes detrás de Cloudflare, sin API; INTA ya no tiene portal
propio) y las dos alternativas satelitales fallan por razones distintas — IMERG llega 4 h tarde,
GOES no es radar, no tiene importer en pySTEPS, y su calidad para nowcasting fino es dudosa frente al
`smn_acp` que el proyecto ya tiene (avisos a 1–3 h dibujados sobre el mismo radar).

**Viable si se consigue X**: un acceso institucional real a los campos crudos de SINARAME/RMA
(HDF5/netCDF con reflectividad, actualizado cada 5–10 min, vía convenio con SMN o INTA — no hay ruta
de autoservicio pública). Eso es una gestión institucional, no una tarea de ingeniería, y no depende
de este proyecto resolverla.

**Recomendación**: cerrar esta tarea (no abrirla como backlog activo). No hay ninguna acción de
ingeniería pendiente que la desbloquee — sólo una gestión externa fuera del control del equipo. Si en
algún momento SMN/INTA abre un feed de radar o si aparece un mejor producto satelital con importer en
pySTEPS y latencia real bajo 15–20 min, recién ahí vale re-evaluar. Mientras tanto, `smn_acp` (avisos
a 1–3 h, ya implementado) sigue siendo el techo real de anticipación de lluvia del observatorio.

## Fuentes citadas

- Repo: `ingest/sources/smn_acp/FUENTE.md:1-3,49-70,303-339`, `docs/fuentes_candidatas.md:52,72-77`,
  `ingest/pyproject.toml:5-19`, `docs/handoff-2026-08-16.md:88-91`.
- [pypi.org/project/pysteps](https://pypi.org/project/pysteps/)
- [pysteps.readthedocs.io — Installing pysteps](https://pysteps.readthedocs.io/en/stable/user_guide/install_pysteps.html)
- [pysteps.readthedocs.io — io reference (importers)](https://pysteps.readthedocs.io/en/stable/pysteps_reference/io.html)
- [conda-forge.org/blog/2020/10/29/macos-arm64](https://conda-forge.org/blog/2020/10/29/macos-arm64/) · [anaconda.org/conda-forge/pysteps](https://anaconda.org/conda-forge/pysteps)
- [www.smn.gob.ar/radar](https://www.smn.gob.ar/radar) / [ws2.smn.gob.ar/radar](https://ws2.smn.gob.ar/radar)
- [argentina.gob.ar — SINARAME](https://www.argentina.gob.ar/obras-publicas/hidricas/institucional/sinarame)
- [registry.opendata.aws/noaa-goes](https://registry.opendata.aws/noaa-goes/) · [open-data-docs/noaa-goes16](https://github.com/awslabs/open-data-docs/blob/main/docs/noaa/noaa-goes16/README.md)
- [gpm.nasa.gov/data/imerg](https://gpm.nasa.gov/data/imerg)
