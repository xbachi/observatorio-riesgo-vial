# Las 14 capas del Google Earth: qué entró, qué no, y por qué

**Fecha del veredicto: 2026-08-20.** Este documento existe para que el **no**
quede escrito. Una capa descartada sin motivo se vuelve a evaluar cada seis
meses; una descartada con el motivo al lado, no.

El usuario armó en Google Earth un tablero con 14 capas. **No se embebe Google
Earth**: el mapa de la app ya es MapLibre y todo el valor de esos archivos está
en los datos, no en el visor. Los archivos se leyeron con `zipfile` +
`ElementTree` —el mismo parser de `sources/cipet/kmz.py`, sin dependencias
nuevas— y cada capa se clasificó en una de las tres capas del modelo (medición /
hecho reportado / inferencia) o quedó afuera.

Los KML **no se leen en producción**: son archivos de escritorio, no servicios
con contrato. Los scripts de `ingest/scripts/` los convierten una vez y lo que
va al repo es el JSON congelado.

## El veredicto, capa por capa

| Archivo | Qué trae | Veredicto |
|---|---|---|
| **Monitoreo Cuenca del Plata.kmz** | 195 puntos: cada uno es una estación hidrométrica **con el link a donde publica** | **SÍ**, y fue el archivo valioso. Salieron dos fuentes nuevas (`pna_web`, `dmh_py`) y un catálogo de 98 estaciones de terceros |
| **puentes ffcc.kml** | No es ferroviaria: capa IGN de **cruces de agua**, 5.764 puntos (4.080 puentes, 1.520 vados, 67 diques, 7 badenes) con `ESTADO` y `OBSTACULO` | **SÍ, como catálogo de contexto** (`cruces_agua`, migración 118). 347 tramos tienen un vado a ≤500 m |
| **puntos_de_puertos_y_muelles_BB005.kml** | 160 puertos y muelles del IGN | **SÍ, catálogo de contexto** (`puertos_ign`). Distinto de `puertos_pna`, que son hidrómetros |
| **retenes neuquen.kmz** (8) · **camiones paradas PI Cristo Redentor.kml** (5) | Curaduría manual: retenes de nieve del Neuquén, paradas y aduana de la RN7 | **SÍ, catálogo de contexto curado** (`puntos_operativos`, `origen = 'curado'`) |
| **red_vial_nacional.kml** · **red_vial_provincial.kml** | **Sólo Córdoba**: 19 regionales de Vialidad Córdoba, códigos `S336`, estado pavimentada/no, consorcios camineros | **DIFERIDO**, no descartado. Es la primera traza provincial oficial de las 20 que faltan, pero cargarla obliga a arreglar antes la identidad `(ruta, km_desde)` de `red_vial`. Anotado en `docs/independencia_siname.md` §4 |
| **rutas nacionales.kmz** (272) · **rutas privinciales.kmz** (22.316) · **caminos terciarios ARG.kmz** (117.127) | Red vial del IGN, sin nombre de ruta en provinciales y terciarios | **NO**: ya está resuelto por `red-vial ign-sombra` contra el **WFS público** del IGN (99,4 % de nuestros tramos a ≤100 m). Un dump estático de lo mismo es peor que el servicio: no se actualiza y no se puede reconsultar |
| **Datos Parques Industriales.kml** (564, triplicados por carpeta) | Destinos de carga | **NO**: es demanda y clientes, explícitamente fuera de alcance (CLAUDE.md) |
| **Barrios populares RENABAP 2022** (5.687 polígonos) | Social, no vial | **NO** |
| **Eventos Tornadicos arg2024.kmz** (232) | Anecdotario con links a YouTube, **sin fecha estructurada** (incluye un evento de 1816) | **NO como dato.** Sin fecha ni intensidad no sirve para un prior climatológico, y usarlo igual sería fabricar una tasa base |
| **Zapala-Pino Hachado NQN.kmz** | Indicaciones de Google Maps | **NO**: RN22 y RN242 ya están en `red_vial` |
| bomberos / comisarías / hospitales (CIPET) | | **Ya cargado** como `servicios_emergencia` (migración 110) |

## Lo que salió del archivo bueno

`Monitoreo Cuenca del Plata.kmz` tenía 195 puntos de 11 operadores. El valor no
eran las coordenadas: era **el link**. Cada punto decía dónde publica esa
estación, y eso convirtió una pregunta abierta ("¿quién más mide el río aguas
arriba?") en una lista verificable.

**Dos endpoints se verificaron y se volvieron fuente:**

- `pna_web` — la altura de los ríos por el sitio público de Prefectura. Cierra
  la última dependencia evitable de la credencial SINAME y trae **un año de
  historia** donde la capa SINAME trae el último valor. Ver
  `ingest/sources/pna_web/FUENTE.md`.
- `dmh_py` — el nivel del Paraguay y del Paraná publicado por Paraguay, **aguas
  arriba** de Formosa y Corrientes. Ver `ingest/sources/dmh_py/FUENTE.md`.

**Las otras 79 estaciones entraron como catálogo, no como fuente.** COPEL,
COREBE, UNL-FICH, SENAMHI Bolivia, Pilcomayo.net, Gestión de Riesgo Santa Fe y
las tres redes pluviométricas provinciales publican en un **portal**, no en un
endpoint por estación: UNL devuelve 404 y COREBE y Pilcomayo tienen una sola URL
para toda su red. Scrapearlas hoy sería adivinar.

Entran a `estaciones_hidro` con su `url_publicacion` y sin ingesta. Eso no es
media medida: es la diferencia entre un hueco **declarado** y un hueco
invisible. Cada una se vuelve fuente el día que alguien verifique su endpoint,
como se hizo con PNA y DMH.

## La regla que ordenó todo esto

Un archivo de Google Earth no distingue entre una medición, un hecho y una
opinión: son todos puntos amarillos. El modelo sí los distingue, y esa
clasificación es lo único que hace que la métrica de anticipación signifique
algo. Por eso ninguna capa entró "para tenerla":

- **Medición** → `alturas_pna`, `niveles_rio`, `estaciones_hidro`.
- **Contexto operativo** → `cruces_agua`, `puertos_ign`, `puntos_operativos`.
  **No entran al motor.** Contestan qué hay sobre un tramo, no la probabilidad
  de que se corte.
- **Nada** → lo que no es ninguna de las dos.

Y el caso más claro de por qué: los 232 eventos tornádicos. Es exactamente el
tipo de archivo que uno quiere usar —fenómeno severo, cobertura nacional— y no
tiene fecha estructurada. Un prior climatológico construido sobre eso sería un
número con el aspecto de una medición y el contenido de una anécdota.
