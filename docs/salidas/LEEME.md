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
