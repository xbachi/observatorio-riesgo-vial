# Fuente: Vialidad Nacional — Estado de Rutas

**Veredicto: IMPLEMENTAR.** Clave: `vialidad_nacional`. Categoría de confianza: `oficial`.

Fecha de investigación y verificación: 2026-08-15 (`curl -sSL`, HTTP 200, 205.432 bytes).

## URL

La página pública `https://www.argentina.gob.ar/transporte/vialidad-nacional/estado-de-rutas`
no trae la tabla en el HTML: la arma en el navegador con el widget **ponchoTable**, que lee una
**Google Sheet pública**.

```
idSpread   = 17AqjqeNvM4nG6cOUsUFKFaKXMiNmztYfzHIxeM9FcXk
hojaNombre = tablavisible
```

Se ingiere el CSV directo, **sin API key y sin OAuth** (la hoja es pública):

```
https://docs.google.com/spreadsheets/d/17AqjqeNvM4nG6cOUsUFKFaKXMiNmztYfzHIxeM9FcXk/gviz/tq?tqx=out:csv&sheet=tablavisible
```

**Un solo request por corrida** devuelve el país entero. Es la fuente oficial más barata del proyecto:
1 GET, sin cuota, sin login.

## Formato del CSV

- **Fila 1**: claves de columna (las que usa el código).
- **Fila 2**: títulos legibles para el humano (se descartan).
- **Fila 3 en adelante**: datos, un tramo por fila.
- Hay ~16 columnas vacías al final de cada fila (artefacto del gviz). Se ignoran.
- Encoding UTF-8. Las columnas se leen **por clave**, nunca por posición.

| Clave (fila 1) | Título (fila 2) | Contenido |
|---|---|---|
| `filtro-provincia` | Provincia | `Buenos Aires`, `Santa Fe`, … |
| `filtro-ruta` | Ruta | número o designación pelada: `3`, `145`, `A012`, `1S40` |
| `filtro-tramo` | Tramo | `CABA - Cañuelas`, `Emp. RN N° 33 - Emp. RN N° 22` |
| `estado` | Estado | **HTML**: `<span class='label bg-verdin'>HABILITADA</span>` |
| `calzada` | Calzada | `PAVIMENTO`, `RIPIO`, … |
| `extension` | Km | **longitud del tramo en km, NO progresiva**. Inútil como `km_desde`/`km_hasta`. |
| `conoce-mas` | Conocé más | HTML con link al tarifario de peajes. Se descarta. |
| `observaciones` | Observaciones | **texto libre**, a veces vacío, a veces varios párrafos |
| `actualizado` | Actualizado | `14/8/2026 09:00` — hora ART, formato `d/m/yyyy HH:MM` |

## Conteos verificados (corrida 2026-08-15)

- **660 tramos** (las notas previas hablaban de 682; el sheet varía día a día).
- `estado`: **HABILITADA 646**, **CORTE TOTAL 8**, **RESTRINGIDA 4**, **CORTE PARCIAL 2**.
- Provincias de interés: **Buenos Aires 68**, **Santa Fe 39**, **Córdoba 38**, **La Pampa 38**
  (23 provincias en total, 660 tramos).
- `actualizado` más frecuente: `14/8/2026 09:00` (127 tramos), `15/8/2026 08:00` (46).

## Frecuencia

Actualización **~diaria alrededor de las 09:00 ART**, por tramo (cada distrito carga lo suyo, así que
conviven varias marcas de `actualizado` en el mismo sheet). Un tramo puede quedar días sin tocar.
`frecuencia_minutos` = 30 en `sources` (el request es gratis; el `contenido_hash` del runner evita
reprocesar cuando el sheet no cambió).

## Filtro por provincia

El sheet cubre las 23 provincias. Para no llenar `events` con cortes de Mendoza o Santa Cruz que no
tocan ningún corredor, se filtra por las provincias de interés (constante `PROVINCIAS_INTERES` en
`fuente.py`):

```
Buenos Aires, Santa Fe, Córdoba, La Pampa
```

El `DocumentoCrudo` guarda **el CSV completo del país** (nunca se filtra el crudo): ampliar la lista
y correr `cli.py reprocess --raw-document <id>` recupera los tramos descartados sin volver a bajar nada.

## Reglas de extracción

### Paso 1 — reglas (`extraido_por='regla'`, `confianza_extraccion=0.9`)

Sólo se generan observaciones para tramos con **estado ≠ HABILITADA**:

| `estado` | `tipo` | `severidad` |
|---|---|---|
| `CORTE TOTAL` | `corte_total` | `alta` |
| `CORTE PARCIAL` | `corte_parcial` | `media` |
| `RESTRINGIDA` | `restriccion_vehicular` | `media` |
| cualquier otro valor no vacío | `otro` | `baja` (+ log `WARNING`, es un valor nuevo del vocabulario) |
| `HABILITADA` / vacío | — | no genera observación |

Mapeo de campos:

- `ruta` = `normalizar_ruta("RN" + filtro-ruta)` → `3` ⇒ `RN3`, `A012` ⇒ `RNA012`.
- `jurisdiccion` = `'nacional'` (siempre: es la red nacional).
- `provincia` = `filtro-provincia`; `localidad` = `filtro-tramo`.
- `descripcion_original` = `"<tramo> — <estado>: <observaciones>"`.
- `vigencia_desde` = `actualizado` parseado como ART (`d/m/Y H:M`); `vigencia_hasta` = `None`.
- `id_externo` = `"<provincia>|<ruta>|<tramo>"` (el sheet no trae id propio; esta tripla es estable).
- `geom` = `None`. **El sheet no da coordenadas y no se geocodifica.**

### Kilómetros y sentido

**No hay km de progresiva en ninguna columna** (`extension` es la longitud del tramo, no el km).
Los km se sacan sólo de `observaciones`, con regex conservadora:

- rango: `km 95 al km 107`, `kilómetro 40 a 55` ⇒ `km_desde=95`, `km_hasta=107`
- suelto: `kilómetro 692` ⇒ `km_desde = km_hasta = 692`
- **si no aparece ningún km, ambos quedan en `None`.** Nunca se infiere (ver `CLAUDE.md`).

`sentido`: regex `SENTIDO (ASCENDENTE|DESCENDENTE|AMBOS)` sobre `observaciones`; si no aparece,
`desconocido`.

### Paso 2 — LLM (Sonnet `claude-sonnet-4-6`, prompt `prompts/extraer_evento.md`)

Se usa **sólo sobre el campo `observaciones`** y sólo cuando tiene texto libre de más de
`MIN_CHARS_LLM` (40) caracteres. Dos usos:

1. **Enriquecer** las observaciones de reglas (tramos no HABILITADA): completa `causa`, `km_desde`,
   `km_hasta`, `sentido` y `vigencia_hasta` si el texto los trae. El resultado del LLM **no pisa** lo
   que la regla ya extrajo: sólo rellena campos que quedaron en `None` (o `sentido = desconocido`).
   Si aportó algo ⇒ `extraido_por='llm'` y `modelo_llm='claude-sonnet-4-6'`.
2. **Confirmar eventos escondidos en tramos HABILITADA**: si `observaciones` menciona palabras clave
   fuertes (`corte`, `intransitable`, `anegad`, `restricci`, `desvío`/`desvio`, `obra`) se le pregunta
   al LLM. Sólo si el LLM devuelve al menos una observación se genera una observación
   `obra` (si el LLM dice `obra`) u `otro`, con `extraido_por='llm'`.
   **`banquina` NO es palabra clave** (aparece en casi todos los tramos de Santa Fe como
   "corte de pasto en banquinas", que no es un evento vial).
   Frases excluidas explícitamente aunque contengan una clave: `corte de pasto`, `corte de malezas`,
   `corte de yuyos` (mantenimiento de rutina, 11 tramos de Santa Fe el 2026-08-15).

Detalles operativos:

- **Sin `ANTHROPIC_API_KEY` el paso 2 se saltea entero** con un `WARNING` (una sola vez por corrida) y
  la corrida sigue en verde con las observaciones de reglas. En ese caso **los tramos HABILITADA con
  palabras clave se ignoran**: no hay forma de confirmarlos y no se inventan eventos.
- En `--dry-run` no se llama a Sonnet (lo corta `ClienteLLM`); el runner propaga el flag a
  `fuente.llm.dry_run`.
- Los textos de `observaciones` se **cachean por texto** dentro de la corrida: el mismo párrafo
  repetido en N tramos (pasa seguido) cuesta una sola llamada.
- Tope duro `MAX_LLAMADAS_SONNET_POR_DOC` (15) por documento, para que un sheet raro no dispare un
  gasto inesperado.
- El costo se acumula en `fuente.llm.costo_acumulado_usd`, que el runner ya suma a
  `ingestion_runs.costo_llm_usd` al cerrar la corrida.
- Un `ExtraccionFallida` (JSON inválido tras el reintento) se loguea como `WARNING` y no tira la
  corrida: se conserva la observación de reglas.

## Fragilidad

**Baja-media.**

- La hoja es pública y sin key; si algún día la cierran, el gviz devuelve HTML de login en vez de CSV
  (se detecta porque la fila 1 no trae `filtro-provincia`, y se levanta error).
- El `id` del spreadsheet está hardcodeado en el JS de la página; si lo cambian hay que actualizar
  `ID_SPREADSHEET` en `fuente.py`.
- `estado` viene **envuelto en HTML** (`<span class='label bg-verdin'>`): se limpian los tags con
  regex antes de comparar. Si agregan un valor nuevo al vocabulario, cae en `otro` con `WARNING`
  (no se pierde el evento).
- Las columnas se leen por clave: agregar o reordenar columnas no rompe el parser.

## Cobertura vs. corredores

- `c1` Rosario–Córdoba RN9: **cubierta** (tramos de RN9 en Santa Fe y Córdoba, más A012 y RN34).
- `c2` Rosario–Bahía Blanca RN33/RN35: **cubierta** (RN33 Santa Fe y Buenos Aires, RN35 La Pampa).
- `c3` Accesos AMBA: **parcial** — los accesos concesionados no son red nacional pura; la RN3, RN9 y
  RN205 aparecen desde CABA/Cañuelas, pero el estado del acceso urbano no.
