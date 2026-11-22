# Reducir el crecimiento de `amenazas`

## Por qué
`amenazas` crecía ~300 MB/día: 97 % de las filas son `INFO` y ~75 % de lo escrito era el latido de 12 h
(copias idénticas de un "no pasa nada"). El backtest (`core/backtest.py`) lee solo estados WATCH+ y no lee
`senales`, así que nada de esto lo afecta.

## Cambios
1. **Latido diferenciado** (`retencion.heartbeat_horas_info: 48`, reglas v6). WATCH+ sigue en 12 h. Cambios de
   estado, de probabilidad (`delta_minimo`), de riesgo, composición o cobertura se escriben igual, sin esperar.
   `motor_corridas` (migración 144) guarda una fila por corrida (evaluadas / escritas / versión): prueba de que
   el motor miró aunque no escribiera.
2. **INFO recortados al escribir** (`compactar_info`): se guardan las claves de `senales` y su lista `senales`
   (de ahí salen `senales_nombres` y `solo_medicion` por trigger), los `detalles` de `clima_lluvia` (los lee
   `verificacion_senales`, que no filtra por estado) y `procedencia = '{}'`. No se recorta WATCH+ ni las filas
   de cierre. `composicion` (la compara el gate) y `riesgo_detalle` no se tocan.
3. **lz4** en `senales`, `procedencia`, `riesgo_detalle` y `amenaza_evidencia.detalle` (migración 145): solo
   afecta a filas nuevas; no reescribe nada.

## Ahorro estimado (a confirmar midiendo)
- Latido: ~75 % de las filas INFO escritas desaparece en estado estable (12 h -> 48 h = 4x menos latidos):
  del orden de -55 % a -60 % de filas/día.
- Recorte de INFO: de ~1,4 kB de `senales` + `procedencia` a unos pocos cientos de bytes por fila restante.
- lz4: mejora de CPU, poco de tamaño; no cuenta para el total.
- Conjunto esperado: de ~300 MB/día a ~80-100 MB/día. Medir con `pg_total_relation_size('amenazas')` antes y
  después de 3 días.

## Riesgos
- `amenaza_vigente.calculado_en` de un INFO puede tener hasta 48 h: las pantallas que usen "antigüedad" como
  señal de que el motor corrió deben mirar `motor_corridas`.
- El detalle `/amenazas/[id]` de un INFO reciente ya no muestra la explicación completa (igual que tras la purga).
- `amenaza_evidencia` de INFO se sigue escribiendo (purga a 30 días): candidato a un siguiente paso.
