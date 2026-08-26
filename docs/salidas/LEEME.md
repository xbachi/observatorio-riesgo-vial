# Salidas generadas

Documentos para leer fuera del repo. Se regeneran desde el HTML de al lado; el
HTML es la fuente, el PDF es el derivado.

## `faltante-siname.pdf`

Qué sigue dependiendo de la credencial `SINAME_USUARIO`/`SINAME_PASSWORD`: qué
dato es cada fuente, de dónde sale hoy y si tiene sustituto público. Estado al
2026-08-18.

Regenerar después de editar el HTML:

```bash
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
  --headless --disable-gpu --no-pdf-header-footer \
  --print-to-pdf="docs/salidas/faltante-siname.pdf" \
  "file://$PWD/docs/salidas/faltante-siname.html"
```

Se usa Chrome y no una librería de PDF a propósito: Chrome ya está en la máquina
y `CLAUDE.md` pide preguntar antes de agregar dependencias.

**Los números del documento no se editan a mano.** Salen de comandos
reproducibles —`cli.py smn comparar`, `cli.py red-vial ign-sombra`,
`cli.py cobertura`— y de consultas contra la base. Si alguno se desactualiza, se
vuelve a medir; no se ajusta el texto.

## `observatorio-estado-2026-08-25.pdf`

Qué es el sistema, qué hace, dónde está parado, qué ya está resuelto y qué falta.
Escrito para una reunión con una empresa de software: lo leen comerciales y
técnicos juntos, así que el ejecutivo va adelante y el detalle en anexos.
12 páginas, 5 gráficos SVG inline. Estado al 2026-08-25.

Regenerar después de editar el HTML:

```bash
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
  --headless --disable-gpu --no-pdf-header-footer \
  --print-to-pdf="docs/salidas/observatorio-estado-2026-08-25.pdf" \
  "file://$PWD/docs/salidas/observatorio-estado-2026-08-25.html"
```

**Los números salen de `docs/salidas/medir_estado.py`**, que imprime en JSON cada
cifra que el documento cita:

```bash
cd ingest && uv run python ../docs/salidas/medir_estado.py          # JSON
cd ingest && uv run python ../docs/salidas/medir_estado.py --tabla  # legible
```

Las tres cifras que NO salen de ahí tienen su comando al lado en el propio
documento: `cli.py cobertura`, `cli.py backtest correr --no-guardar` y
`docs/PROXIMOS-PASOS.md` §5 (las 271 estaciones del INA).

⚠️ Los gráficos son **SVG escritos a mano con los valores adentro**: si se
regenera el documento con datos nuevos, hay que rehacer las barras, no sólo el
texto. Las alturas de `medir_estado.py` no se inyectan solas.
