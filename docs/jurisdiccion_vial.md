# Jurisdicción de una ruta — qué se resolvió y qué no

Relevamiento del 2026-08-24, después de limpiar `events.jurisdiccion` /
`observations.jurisdiccion` con `core/geo.jurisdiccion_de_ruta`.

## 1. Estado

| | `events` | `observations` |
|---|---|---|
| nacional | 349 | 6.482 |
| provincial | 293 | 5.620 |
| **NULL (abstención)** | **83** | **892** |
| basura (localidad/organismo) | 0 | 0 |

El 91,1 % de las observaciones con ruta quedó resuelto por el prefijo. Lo que
sigue es el 8,9 % restante.

## 2. Los 892 pendientes NO son autopistas

Ésa era la hipótesis con la que se arrancó el relevamiento y es falsa. Medido:

| familia | filas | valores | qué es |
|---|---|---|---|
| `AU*` autopista | 397 | 18 | lo que se buscaba |
| **calle o avenida** | **278** | 14 | **no es una ruta** |
| **número pelado** | **135** | 3 | **parseo fallido** (`115`, `41`, `1`) |
| ruta chilena (`Q-45`) | 49 | 1 | fuera de jurisdicción argentina |
| `Ruta N` sin prefijo | 32 | 15 | ambigüedad honesta |
| otro | 1 | 1 | |

**413 de 892 (46 %) no tienen jurisdicción vial porque no son rutas
argentinas.** `AV.DELLIBERTADOR`, `AV.9DEJULIO`, `GRAL.PAZ`, `ALTE.BROWN`,
`AV.HIPÓLITOYRIGOYEN` son calles urbanas.

### 2.1 Quién las fabricó

No las cargó nadie mal: las produjo `core/geo.normalizar_ruta`. Su fallback,
cuando el regex no matchea, **devuelve el texto mayusculizado y sin espacios**
como si fuera una ruta. De ahí los pegoteados (`AV.ANTARTIDAARGENTINA`,
`AUTOPISTAJ.ALLENDEPOSSE`, `FRAYMANUELDETORRES`, `CAMINOING.HUMET`).

Es el mismo mecanismo que `sources/siname_eventos` ya tiene documentado como
trampa conocida, y por eso ahí replica el regex sólo para *detectar si hay
mención* antes de llamar a `normalizar_ruta`.

### 2.2 Medido: el daño a la deduplicación es CERO

La hipótesis era que una ruta fabricada podía agrupar observaciones que no van
juntas, porque `ruta` es clave de dedup (misma ruta + solape km ±15).
**No pasa.** Los 16 eventos sostenidos por rutas contaminadas:

```
ev  63964 AV.DELLIBERTADOR        n=47  provincias=1  localidades=1  fuentes=1
ev  64002 AV.ANTARTIDAARGENTINA   n=47  provincias=1  localidades=1  fuentes=1
ev 174310 AUTOPISTAJ.ALLENDEPOSSE n=37  provincias=1  localidades=1  fuentes=1
ev 181900 AV.LIBERTADORSANMARTÍN  n=36  provincias=1  localidades=1  fuentes=1
ev 174313 115                     n=31  provincias=0  localidades=1  fuentes=1
...
```

**Cero mezcla**: los 16 tienen una sola provincia, una sola localidad y una sola
fuente. Agrupar 47 observaciones de la misma fuente sobre la misma avenida y la
misma localidad no es un error de identidad; es lo que corresponde.

**Por lo tanto no se cambia `normalizar_ruta`.** Es un riesgo **latente**, no un
bug activo: el día que dos fuentes usen el mismo nombre de calle en provincias
distintas, sí va a fusionar. Pero cambiar el fallback de un normalizador que
tocan todas las fuentes, para arreglar un daño medido en cero, es exactamente el
tipo de refactor que rompe otra cosa. Queda anotado y medido.

## 3. Fuentes relevadas para las `AU` — ninguna sirve

### 3.1 `red_vial` (lo que ya tenemos)

Tiene columna `jurisdiccion` (3.618 nacional / 16.727 provincial) y resuelve
formatos raros: `A002`–`A015`, `1S40`, `1V09`, `24CA`, `V143`, todas nacionales.
De hecho ya resolvió nuestros `A005`/`1V09`.

Pero: **1.071 rutas y ninguna `AU`**. El join exacto contra las 52 rutas
pendientes da **cero**. Y sólo tiene 85 `RN` distintas, así que **su ausencia no
refuta nada** — `RN27` y `RN288` tampoco están.

### 3.2 `ign:vial_nacional` (WFS público del IGN, dato de la DNV)

Probada en vivo: 2.738 tramos muestreados, **156 `rtn` distintos**, campo
`fdc = 'Dirección Nacional de Vialidad'`.

**No resuelve las `AU`, y la razón importa**: la capa **no tiene ninguna
designación `AU`**. Sus `rtn` con letras son del tipo `1V09`, `24CA`, `2S40`,
`143-188`.

Los seis números de nuestras autopistas (1, 3, 7, 9, 36, 158) **sí existen** como
`rtn` nacional. **Eso no prueba nada** y es la trampa: la `AU1` es la
Buenos Aires–La Plata, que no es la RN1. Concluir "el número existe como
nacional, entonces la AU es nacional" es exactamente la inferencia que produjo
los 4 errores de jurisdicción del set gold histórico
(`docs/auditoria_2026-08-24.md` §1.2).

Queda una pista sin verificar: el campo `typ` tiene tres valores (40: 2.320 ·
41: 297 · 47: 121) y podría codificar la clase de calzada. **Es hipótesis sin
verificar**: no se encontró la documentación de esos códigos.

### 3.3 No relevadas

`ign:vial_provincial` y `ign:red_provincial` existen en el GetCapabilities y no
se probaron. Ninguna promete autopistas concesionadas del AMBA, que es donde
está el grueso de las `AU`.

## 4. Conclusión

**No se encontró fuente para la jurisdicción de las autopistas.** Las 397 filas
`AU*` siguen en abstención, que es la falla segura: una `AU` puede ser nacional,
provincial o concesionada, y elegir una sería inventarla.

Lo que sí quedó: **413 filas donde `ruta` no contiene una ruta**, con su
mecanismo identificado, su daño medido en cero y la decisión de no tocarlo
escrita con su motivo.
