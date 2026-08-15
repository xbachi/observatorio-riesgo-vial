# Aparcaderos de camiones — `aparcaderos`

Playas y retenes con capacidad y ocupación, del portal GIS del Ministerio de Seguridad
(SINAME, autenticado con `ClienteSiname`). Verificado el 2026-08-15.
Contexto completo en `docs/aparcamientos_camiones.md`.

## Un aparcamiento no es un evento

Un corte es un hecho que pasa en un lugar y en un momento. Un aparcamiento es **capacidad de
absorción**: cuánta cola puede aguantar el sistema antes de desbordar. Por eso esta fuente no
genera `observations` ni `events` — escribe en la tabla propia `aparcaderos` (migración `020_`),
igual que `weather_samples` con el clima.

Todas las playas de Mendoza están sobre la **RN7**, el corredor a Cristo Redentor: son la fila
de espera cuando el paso cierra. Una playa al 100 % con el paso cerrado no es un dato de
estacionamiento, es la medida de la cola.

## Las dos capas

| Capa | URL | Filas |
|---|---|---|
| Mendoza | `Hosted/Aparcamiento_Mendoza/FeatureServer/0` | 12 playas |
| Neuquén | `Hosted/Aparcamiento_Plan_Invierno_Neuqu%C3%A9n/FeatureServer/0` | 9 retenes |

**El nombre del servicio de Neuquén lleva `é` y hay que mandarlo percent-encoded**
(`Neuqu%C3%A9n`); sin encodear el portal contesta `404 Service not found`.

Los esquemas **no son iguales**:

| | Mendoza | Neuquén |
|---|---|---|
| ubicación (ruta, km, localidad) | campo `layer` | campo **`ubicación`** (con tilde) |
| qué hay en `layer` | la ubicación | el nombre del shapefile de origen (`Ret`, `Ruta 22 Zapala`) |
| `actualizado` | epoch ms | **`NULL` en las 9** → se cae a `last_edited_date` |
| capacidad / aparcados | reales | **0 y 0 en las 9** |

Neuquén hoy sirve sólo como listado de ubicaciones (Pino Hachado, Zapala, Las Lajas, Piedra
del Águila…).

## `actualizado` NO es `capturado_en`

Es lo más importante de esta fuente y por eso son dos columnas distintas:

- **`actualizado`** — la marca que publica la fuente.
- **`capturado_en`** — cuándo lo bajamos nosotros.

**Los datos vienen viejos.** El día del relevamiento el dato más fresco de toda la tabla era del
**2025-06-15** (14 meses) y varios de agosto 2024; los 9 de Neuquén son de mayo 2024. La capa se
alimenta durante los **operativos invernales**, no de forma continua.

**El dashboard tiene que mostrar `actualizado` junto al porcentaje de ocupación.** Un 0 % de hace
catorce meses no es "hay lugar", es "no sabemos". Sin esa fecha al lado, el número miente.

Se ingiere igual, con frecuencia baja (60 min): cuando hay operativo —que es justo cuando el dato
importa— la capa se mueve.

## Otras rarezas del dato

**`libre` no cierra.** Hay filas con `capacidad=250`, `aparcados=250` y `libre=95`. Se guarda tal
cual la publica la fuente, sin corregir. **Para ocupación usar `ocupacion_pct`**, que es una
columna generada a partir de `aparcados/capacidad`.

**La capa no coincide con el parte operativo.** El parte de la Subjefatura Vial Zona Este reporta
capacidades y ocupaciones distintas de las de la capa (ver `docs/aparcamientos_camiones.md`):
circula por otro canal (documento, WhatsApp) y no siempre se refleja acá. **Pendiente a resolver
con la fuente**: preguntar por qué canal se publica y si hay forma de recibirlo estructurado —
sería la diferencia entre un dato de ayer y uno de catorce meses.

## Ruta, km y geometría

`ruta` y `km` se parsean del texto de ubicación con `core.geo.normalizar_ruta` y
`core.texto.kms_en_texto`. **Regla dura del proyecto: los km salen del texto o no salen** — nunca
se infieren.

`normalizar_ruta` nunca devuelve `None`: si el texto no tiene una ruta reconocible cae a un
fallback que devuelve el texto entero en mayúsculas (`"R40 - Avenida 7 Lagos…"` →
`"R40-AVENIDA7LAGOS…"`). Eso ensuciaría la columna, así que se filtra con
`^(RN|RP|AU)\d{1,3}[A-Z]?$`. Resultado real: 18 de 21 filas quedan con ruta y 13 con km.

**Geometría**: las dos capas traen punto propio y es el que se usa. `geom_por_ruta_km` queda como
respaldo por si algún día falta el punto; cuando actúa, marca `geom_derivada = true`.

**Provincia**: sale del texto, no de la capa. La capa se llama "Mendoza" pero la playa
`Est. Serv. Allub` está en `"RN7 - Desaguadero, San Luis"`: asumir la provincia de la capa la
ubicaría mal.

## Reglas de inteligencia que habilita (todavía no implementadas)

- Ocupación > 80 % en playas de la RN7 + Cristo Redentor cerrado → amenaza de saturación.
- Todas las playas de un corredor llenas → los camiones que salgan hoy no van a tener dónde parar.

## Legal

Atribuir "Ministerio de Seguridad de la Nación". Capa interna del portal, acceso con usuario
institucional.
