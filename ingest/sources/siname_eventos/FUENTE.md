# FUENTE: `siname_eventos` — Formulario de Eventos SINAME v2, Transporte

Dos piezas en esta carpeta, y NO son la misma clase de dato:

| | `fuente.py` (capa 1) | `impactos.py` (capa 2) |
|---|---|---|
| qué es | hecho reportado, EN CURSO | verdad de campo, HISTÓRICO ya cerrado |
| corre | cada `frecuencia_minutos` (scheduler) | backfill puntual, a demanda |
| escribe | `observations` → `events` | `impactos` (migración 043) |
| filtro de `status` | sólo NO terminado | sólo `fhinicio` Y `fhfin` presentes (cerrado) |

## Endpoint

```
https://gis.minseg.gob.ar/server/rest/services/Hosted/
service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer/0
```

**Misma capa que `snmf`** (`Formulario_de_Eventos_SINAME_Xv2X`, ver
`sources/snmf/incendios.py` y `sources/snmf/FUENTE.md`): `snmf` lee
`nivel1='Incendio'`, esto lee `nivel1='Transporte' OR danio_transporte IS
NOT NULL` — el complemento vial del mismo formulario. Mismas credenciales
(`ClienteSiname`, ver `sources/siname/FUENTE.md` para las reglas de uso del
permiso institucional).

## Contrato verificado 2026-08-17 (spike en vivo, `ClienteSiname`)

- **Eventos de Transporte** (`nivel1='Transporte' OR danio_transporte IS NOT
  NULL`) en los últimos 12 meses: **34**. En los últimos 30 días: **0**.
  Histórico completo (sin ventana): **176**.
- `status` de esos 34: `Terminado` (32), `Extinguido` (2). **Ninguno** no
  terminado.
- `status` observado en TODO el histórico (24 meses, cualquier `nivel1`):
  `Extinguido` (1611), `Terminado` (754), `Activo` (4), `Controlado` (1),
  `Contenido` (1). Coincide con `docs/siname.md` apéndice 2 ("6 eventos no
  terminados en todo el sistema").
- `nivel2` de los 34 casos de 12 meses: `Accidente Vial` (10), `Tormenta
  Severa` (15, entran por `danio_transporte`, no por `nivel1`), `Accidente
  Ferroviario` (2), `Accidente Fluvial` (1), `Avalancha` (1, ídem), `Colapso
  Sistema Vial` (1), `Incendio Industrial` (1, ídem), `Incendio Urbano` (1,
  ídem), `Vientos Intensos` (1), `Viento Zonda` (1).
- `id_evento`: **0 de >21.500 filas** en TODO el histórico lo tiene poblado
  (`returnCountOnly` verificado). `codigo_evento`: NULL en 21.044 de ~21.518
  (poblado sólo en ~474 filas recientes).
- Geometría presente en el 100 % de los 34 casos medidos.

## Por qué existe

`docs/catalogo_siname.md` la marcaba "candidata → segunda lectura con
`nivel1='Transporte' OR danio_transporte IS NOT NULL`". Es un parte OFICIAL
(Defensa Civil, GNA, policías provinciales, bomberos) de eventos de
transporte y de daño vial colateral de otros fenómenos (tormentas,
avalanchas) que ninguna otra fuente del observatorio trae con ese nivel de
detalle (heridos, fallecidos, aislados, organismo informante).

## Qué NO es

- **No es tiempo real.** Es un formulario Survey123 cargado a mano; la
  latencia y la exhaustividad dependen de quién lo carga.
- **No reemplaza a `rutas_ra` ni a `dnv_obras`.** Esas dos son las fuentes de
  estado vial de rutina. Ésta aporta el evento GRAVE y RARO con datos de
  afectación humana que las otras no publican.
- **En la práctica, casi nunca trae nada.** El filtro `status` no terminado
  (necesario para no reingestar accidentes ya resueltos hace semanas como si
  fueran cortes vigentes) deja la ventana de descarga casi siempre vacía —
  medido arriba. Es la decisión correcta, documentada dos veces (acá y en el
  docstring del módulo) para que nadie la lea como una fuente rota.

## Mapeo

### `nivel2` → `tipo_evento` (capa 1, `MAPEO_NIVEL2_TIPO`)

| `nivel2` | `tipo_evento` |
|---|---|
| Colapso Sistema Vial | `corte_total` |
| Corte de Ruta | `corte_total` |
| Accidente Vial | `accidente` |
| cualquier otro (Accidente Ferroviario/Fluvial, Tormenta Severa, Avalancha, Vientos Intensos, Viento Zonda, Incendio Urbano/Industrial…) | `otro`, con `causa=nivel2` |

Regla dura del handoff: nunca se inventan valores nuevos del enum
`tipo_evento` (nada de `sismo`, `volcan`, `remocion_masa`).

### `nivel2`/`danio_transporte` → `consecuencia_impacto` (capa 2, `consecuencia_de`)

| condición | `consecuencia` |
|---|---|
| `nivel2` ∈ {Colapso Sistema Vial, Corte de Ruta} | `corte_total` |
| `danio_transporte` declara interrupción del sistema VIAL | `corte_total` |
| `restringido` | **no implementado** — sin campo estructurado que lo distinga de `precaucion` (ver `impactos.py::consecuencia_de`) |
| resto | `precaucion` |

### `latitud`/`longitud` — INVERTIDOS en las columnas (verificado)

Comparando la geometría (siempre `[lon, lat]` correcto) contra las columnas
`latitud`/`longitud` de la misma fila, en los 34 eventos de Transporte de 12
meses:

| lugar | geometría `[lon, lat]` | `properties.latitud` | `properties.longitud` |
|---|---|---|---|
| Campana, Bs. As. | `[-58.905, -34.255]` | `-58.905` (=lon) | `-34.255` (=lat) |
| San C. de Bariloche | `[-71.326, -41.131]` | `-71.326` (=lon) | `-41.131` (=lat) |
| Río Segundo, Córdoba | `[-63.865, -31.666]` | `-63.865` (=lon) | `-31.666` (=lat) |

`properties.latitud` trae la LONGITUD real y viceversa, consistente en los
tres casos de provincias distintas verificados. Es un defecto del widget de
mapa del formulario Survey123 (no documentado por el Ministerio en ningún
lado), no un error de esta fuente. `punto_de()` usa la geometría siempre que
está presente (100 % de los casos medidos) y compensa el intercambio si tiene
que caer a las columnas.

## Frecuencia y presupuesto

60 min, sin corredores (capa nacional, `itera_corredores = False`). Una sola
query por corrida, `returnGeometry=true`, sin paginación relevante (34
filas/año en el peor caso del filtro amplio; con el filtro de `status` casi
siempre 0). Presupuesto de disco irrelevante frente a cualquier otra fuente
del observatorio.

## Limitaciones

- **`status` no es confiable como "en vivo".** Sólo 6 de >21.500 filas están
  no-terminadas en TODO el sistema, y en Transporte específicamente, 0 de 34
  en el último año. La fuente puede pasar meses sin traer nada.
- **`id_evento` no sirve como identidad.** Está vacío en toda la muestra
  relevada; se usa `globalid` (GUID de ArcGIS) como `id_externo`, igual que
  `snmf`.
- **`ruta`/`km` sólo si el texto libre los menciona explícitamente**, y en la
  mayoría de los casos relevados no lo hacen (ubican por `lugar`/`departamento`,
  no por progresiva).
- **La capa 2 (`impactos.py`) no enlaza `hecho_id`.** Los eventos históricos
  del SINAME no son necesariamente un `events.id` del observatorio (pueden no
  haber sido nunca reportados por ninguna otra fuente nuestra): `hecho_id`
  queda en `NULL`, y el dedup se hace por `(tramo_id, desde, magnitud_fuente,
  detalle->>'id_evento')` en vez de por la clave habitual `(hecho_id,
  tramo_id, fenomeno)`. Dos decisiones de modelado quedan explícitamente
  marcadas para el usuario en el docstring de `impactos.py`: el valor de
  `origen` (`corroborado`, con la alternativa `'parte_oficial'` reservada
  como migración 092) y el valor nuevo `fenomeno = 'vial'` (la columna no es
  enum, no hace falta migración, pero es una decisión de modelado nueva).

## Muestras

`muestras/eventos_transporte_20260817.json`: 20 features reales (recortadas a
los campos que usa el mapeo), bajadas con `ClienteSiname` el 2026-08-17 sobre
los últimos 12 meses de `nivel1='Transporte' OR danio_transporte IS NOT
NULL`. Se usan sólo para los tests de parseo (`tests/test_siname_eventos.py`).

## Licencia

Mismo régimen que el resto de las fuentes del portal SINAME (ver
`sources/siname/FUENTE.md`): acceso institucional otorgado "para el fin por
el que se otorgó" (Res. 225/2023, Art. 8), **no** una licencia de reuso
comercial ni de redistribución. `sources.reuso_comercial` /
`sources.redistribucion` = `'requiere_autorizacion'` (migración 091, mismo
criterio que `smn_alertas`, `smn_acp`, `rutas_ra`, `pasos_gna`, `fwi`, `snmf`,
`aparcaderos` en la migración 085). `requiere_atribucion = true`. ⚑ Antes de
publicar cualquier derivado de esta fuente (incluida la muestra de
`muestras/`) fuera del observatorio interno, confirmar el alcance exacto del
permiso — que la capa responda con token no equivale a licencia de reuso.
