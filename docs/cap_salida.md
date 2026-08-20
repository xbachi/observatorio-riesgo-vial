# CAP 1.2 de salida — la alerta en el formato que un organismo sabe leer

> Estado al 2026-08-20. Implementado en `ingest/core/cap.py`
> (`serializar_alerta_cap`), se usa con `cli.py alertas cap --alerta N`.
> Validado contra el XSD de OASIS (`CAP-v1.2.xsd`) con `xmllint --schema`.

## Qué es y qué no es

Es un **serializador puro**: toma el cuerpo que `core/alertas.cuerpo_de_alerta`
ya congela en `alertas.cuerpo` (migración 060) y lo emite como XML CAP 1.2.
No hay tabla nueva, no hay columna nueva, no hay migración, y **no agrega ni una
afirmación al modelo**. Es una proyección de algo que ya está guardado.

Eso vuelve al XML regenerable: la misma alerta produce siempre el mismo CAP,
hoy y dentro de un año.

## Por qué no hay ruta web

El plan original contemplaba `web/app/api/alertas/[id]/cap/route.ts`. Se
descartó, y las dos salidas posibles eran peores:

- **Reimplementar el mapeo en TypeScript** deja dos definiciones del mismo
  estándar en el repo, con la garantía de que alguna quede vieja. El mapeo no es
  trivial —`msgType`, `certainty`, el orden normativo de los hijos— y una copia
  divergente emite CAP que valida y dice otra cosa.
- **Guardar el XML en una columna `alertas.cuerpo_cap`** y que la ruta lo sirva
  es tener dos copias de la misma verdad. Si el mapeo cambia, las filas viejas
  quedan con el XML anterior y no hay forma de saber cuál corresponde a qué.

Así que el CAP sale por CLI, a stdout o a un archivo. Si algún día hay que
publicarlo por HTTP, la forma correcta es que la ruta llame al mismo
serializador de Python (por ejemplo dejando los `.xml` en un directorio), no que
lo reescriba.

## El mapeo, campo por campo

| CAP | De dónde sale | Decisión |
| --- | --- | --- |
| `identifier` | `cap.prefijo_identifier` + id de la alerta | `observatorio:2266` |
| `sender` | `config/alertas.yaml → cap.sender` | |
| `sent` | `cuerpo.emitida_en` | normalizado a `xs:dateTime` (ver abajo) |
| `status` | `Actual`, o `Test` con `--prueba` | un CAP de prueba marcado `Actual` hace que el receptor actúe sobre algo que nunca ocurrió |
| `msgType` | `estado_previo` vs `estado` | `Alert` si no hay previo · `Update` si sube o se mantiene · **`Cancel` si baja** |
| `scope` | fijo | **`Private` siempre**: un observatorio interno no emite avisos destinados a difusión general |
| `references` | alerta anterior de la misma `clave` de episodio | sin esto, tres avisos del mismo temporal llegan como tres alertas sueltas |
| `info/language` | fijo | `es-AR` |
| `info/category` | `CATEGORIA_POR_FENOMENO` | lo desconocido cae en **`Other`**, no en `Met`: adivinar la categoría es inferir |
| `info/event` | `cuerpo.fenomenos` | |
| `info/urgency` | ventana (6→`Immediate`, 12/24/72→`Expected`, 168→`Future`) | |
| `info/severity` | estado (`CRITICAL`→`Extreme`, `WATCH`→`Severe`, resto `Moderate`) | |
| `info/certainty` | ver abajo | |
| `info/onset` / `expires` | `cuerpo.desde` / `cuerpo.expira_en` | |
| `info/headline` | `cuerpo.titulo` | |
| `info/description` | `texto_de_alerta(cuerpo)` | **el mismo texto que ve el operador** en el CLI y el webhook: dos redacciones de la misma alerta garantizan que una quede vieja |
| `info/parameter` | `corroborada`, `probabilidad_max`, `riesgo_max`, `version_reglas`, `ventana_horas`, `leyenda`, `verificado_por` | lo nuestro va como parámetro, no disfrazado de campo del estándar |
| `area/areaDesc` | `{ruta} km {desde}–{hasta}` | |
| `area/polygon` | envolvente de los tramos de `red_vial` del grupo | **lat,lon** (ver abajo) |
| `area/geocode` | `valueName=tramo_id` por tramo | la unidad espacial estable: los km de un CAP suelto no identifican nada |

## Las tres cosas que no se pueden aflojar

**`certainty = Observed` significa que alguien lo vio.** Sólo lo da un cierre
confirmado por autoridad vial. Un 0,95 del modelo sigue siendo `Likely`, por
alto que sea. Es la misma distinción que separa las tres capas del sistema, y
mapear una probabilidad alta a `Observed` la borra en el único lugar donde el
receptor no puede verificarla. `probabilidad_max` en `NULL` da `Unknown`, no
`Unlikely`: nadie la informó, no es que sea improbable.

**El polígono va en lat,lon.** CAP publica `"lat,lon lat,lon …"` y todo el resto
del proyecto (GeoJSON, PostGIS, el parámetro `poligono`) va en lon,lat. Un par
sin invertir cae en el océano Índico y **no produce ningún error**: el aviso
simplemente describe un área que no existe. Es el mismo error que
`poligono_cap_a_geojson` deshace al leer CAP ajeno, y hay un test de ida y
vuelta entre las dos funciones justamente por eso. Con menos de 3 puntos no se
emite `polygon` (fail-closed, igual que el parser); el `areaDesc` queda igual,
así que el aviso nunca se queda sin ubicación textual.

Es una **envolvente**, no la traza: la caja afirma "el aviso cae acá adentro",
que es lo que sabemos. Dibujar una polilínea de la calzada sería publicar una
precisión que el agrupamiento por km no tiene.

**Las fechas se reparsean.** El cuerpo que llega de `alertas.cuerpo` (jsonb)
trae las fechas como texto, y Postgres las serializa con espacio en vez de `T`
(`2026-08-20 16:12:12.921442+00:00`). Eso **no** es `xs:dateTime` y el XSD lo
rechaza — se encontró validando una alerta real, no en la teoría. `_iso`
reparsea y reemite, así que el XML sale igual venga el cuerpo del motor o de la
base. Una fecha sin zona levanta `ValueError` en vez de emitir una hora que el
receptor interpretaría en la suya.

## Cómo se usa

```bash
cd ingest
uv run cli.py alertas cap --alerta 2266                 # a stdout
uv run cli.py alertas cap --alerta 2266 --salida a.xml  # a un archivo
uv run cli.py alertas cap --alerta 2266 --prueba        # status=Test

# validar contra el esquema de OASIS
curl -sSL -o CAP-v1.2.xsd https://docs.oasis-open.org/emergency/cap/v1.2/CAP-v1.2.xsd
xmllint --noout --schema CAP-v1.2.xsd a.xml
```

## Lo que queda afuera

- **CAP de entrada** ya existe y es otra cosa: `sources/smn_cap` y `sources/shn`
  parsean CAP ajeno con los helpers de la mitad de arriba de `core/cap.py`. No
  se unificaron ni se refactorizó el modelo para parecerse a CAP.
- **Emisión automática**: hoy el CAP se genera a pedido. Dejar un `.xml` por
  alerta al lado del webhook es una línea en `evaluar`, pero mientras no haya
  un receptor que los consuma sería producir archivos que nadie lee.
