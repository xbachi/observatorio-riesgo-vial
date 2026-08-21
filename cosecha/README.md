# cosecha — cortes de ruta históricos desde la web abierta

Dataset de **cierres de pasos fronterizos argentinos** reconstruido a partir de capturas de la Wayback Machine
de `argentina.gob.ar/seguridad/pasosinternacionales/detalle/*` (2021–2026). Es lo único de la web abierta que,
sondeado fuente por fuente (`RECONOCIMIENTO.md`), cumple las tres reglas del proyecto: URL por fila, cita literal
por fila, nada inferido.

**No es una fuente del observatorio ni evidencia para el motor.** Vive en el esquema `cosecha` de Postgres, aparte.

## Reproducir

```bash
cd cosecha/src
uv run --project .. python cdx_pasos.py       # inventario de capturas → data/capturas_pasos.json
uv run --project .. python wayback_pasos.py   # baja cada captura (cache en data/crudo/) → data/observaciones_pasos.csv
uv run --project .. python eventos_pasos.py   # períodos de cierre → data/eventos.csv
uv run --project .. python cargar_db.py       # esquema cosecha.* en Postgres (DATABASE_URL o localhost:5433/observatorio)
uv run --project .. python sesgo.py           # SESGO.md
cd .. && uv run --with pytest pytest -q tests # conversión ART→UTC
```

Cliente HTTP: UA identificable, `robots.txt` por host, 1 request/segundo agregado (`src/comun.py`).

## Qué hay en cada archivo

- `data/observaciones_pasos.csv`: una fila por captura de Wayback. Es el dato primario; todo lo demás se deriva de acá.
  `cita_textual` es la línea literal del HTML (`var estadoPrioridad = "CERRADO"` o la etiqueta `Cerrado | Actualizado hace …`).
- `data/eventos.csv`: una fila por período continuo en que un paso aparece no habilitado. `inicio_utc`/`fin_utc` son
  timestamps de captura, no del hecho; `incertidumbre_inicio_h`/`incertidumbre_fin_h` dicen cuánto podían moverse.
  `fuente_urls` lista todas las capturas del período. `fuente_actualizado_utc` es lo que la propia página decía sobre
  su última actualización (campo publicado, convertido de ART a UTC con `src/tiempo.py`).
- `db/cosecha.sql`: esquema. `CHECK` que impide `duracion_h` sin `fin_utc` y filas sin cita o URL.

## Qué NO se puede concluir de estos datos

1. **Nada sobre rutas interiores.** Sólo pasos fronterizos. No hay una sola fila de RN/RP.
2. **Nada sobre tendencia temporal.** Las capturas por año varían más de 10× (2023 concentra la mitad); los eventos siguen al archivo.
3. **Ninguna duración con precisión horaria.** La mediana del intervalo entre capturas del mismo paso es de semanas.
   Un cierre de 3 días entre dos capturas separadas por 20 días mide "20 días".
4. **Ninguna causa.** La página no la publica; `causa = desconocido` en toda fila.
5. **Ningún percentil por celda.** Ver `SESGO.md` §5: ninguna celda (causa × provincia × trimestre) llega a n = 20.
6. **Los cierres cortos no existen acá.** Cualquier cierre menor que el intervalo entre capturas es invisible, así que la
   distribución de duraciones está truncada por abajo y la mediana es una sobreestimación.

## Fuentes evaluadas y descartadas

`RECONOCIMIENTO.md`. En particular: DNV (tabla cargada por JS desde una Google Sheet no archivada), DesInventar
(365 fichas viales 1970–2015 con duración en días, **sin URL ni cita**: no entra por la regla 1), prensa (sin histórico
accesible, sin reaperturas), Chile (sólo estado actual), X (sin acceso legítimo).
