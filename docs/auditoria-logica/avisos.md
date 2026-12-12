# Qué prueba un aviso meteorológico

## Hallazgo del 12 de diciembre de 2026

Los 230 XML de la [entrega incompleta del SMN](entregas.md) describían tormentas. Al leer una referencia a milímetros o acumulados, el extractor les había asignado `agua_sobre_calzada`. Así aparecían en el mapa y, al vencer, podían entrar en el historial por tramo y en la derivación automática de consecuencias. El horario de emisión declarado era posterior al momento en que se guardó cada XML. El sistema contaba esos horarios en la métrica de anticipación.

Se ensayaron dos caminos en bases locales independientes. En la copia histórica, la migración produjo 230 revisiones de reproceso y conservó las 230 altas. Al repetir la ingesta con el extractor nuevo y el mismo material, se guardaron 230 tormentas y ningún parte de agua en la calzada. Los cálculos de 24 horas con reglas v11 dieron 12.218 resultados informativos con cobertura parcial. El ensayo no mide la precisión del modelo. Solo se reprodujo una fuente meteorológica incompleta, sin observaciones de campo independientes.

## Qué puede verificar el equipo

1. **Situación y Partes.** Abrir un aviso. El encabezado identifica lluvia, tormenta o crecida y separa el fenómeno de los daños en la ruta. El documento original conserva el texto, la hora y la geometría declarados.
2. **Horas.** Contrastar emisión, recepción y vigencia. Una emisión posterior a la recepción lleva una advertencia. Las fechas conservan los valores del proveedor. Una ventana futura válida sigue siendo un pronóstico admisible.
3. **Métricas.** Revisar las observaciones excluidas mediante el enlace del mismo período. Se cuenta cada observación con una hora inconsistente. El listado agrupa por parte, por lo que varios documentos de un caso pueden producir una sola fila. Una observación posterior válida puede aportar el primer horario admisible. El indicador mide ventaja documental.
4. **Cálculos vinculados.** Consultar también los informativos. Hay ocho resultados por página, primero los vigentes, y filtros de ruta, horizonte y vigencia. Al volver del cálculo se restituye la página. Si cambió el conjunto, se pide volver al inicio. En una tormenta de La Pampa se comprobaron 156 identificadores distintos en 20 páginas y siete resultados en RN 143. El filtro por emisión recorrió 230 partes en cinco páginas.
5. **Verificación.** La revisión del parte y la verificación de una consecuencia en un tramo son acciones distintas. Un anuncio que vence sin constatación queda fuera del catálogo automático. Las firmas previas y los testimonios de campo se conservan.

## Alcance de las reglas

- SMN por códigos 37 y 41, CAP, avisos de corto plazo y boletines del SHN. El código de corto plazo está preservado para reproceso. El orden de resolución de las ráfagas se mantiene. El rol de una señal sigue dependiendo de su ventana. Agrupar una tormenta con la lluvia evita sumar dos señales de la misma familia y no aporta un valor medido en mm.
- La corrección histórica requiere una clasificación mecánica inequívoca. Conserva casos editados, unificados, con revisión abierta, evidencia mixta, causa ambigua o firma. Los documentos crudos nunca se sobrescriben. Un pronóstico reportado, incluso si su origen es oficial, no demuestra que después haya ocurrido un corte.
- Los conectores de partes viales con una afirmación de agua en la vía y los hechos de SINAME con daño de transporte explícito conservan su tratamiento. Los avisos meteorológicos siguen nutriendo las estimaciones. El vencimiento por sí solo no crea una muestra de impacto, de ausencia de impacto ni un antecedente de disrupción.
- Los cálculos pasados conservan su versión y sus referencias a revisiones. Todo cambio de versión requiere recalcular las ventanas antes de usar la vista operativa. Una entrega incompleta sigue identificada después de corregir los tipos.

## Ensayo reproducible

`bash ops/piloto-local.sh --verificar` cubre una actualización desde el esquema 145, el CAP local, la consulta del aviso, la hora inconsistente, las métricas y el cambio de página con una respuesta 503 simulada. [avisos.py](avisos.py) usa una base temporal protegida y diez cálculos informativos. [test_avisos_meteorologicos.py](../../ingest/tests/test_avisos_meteorologicos.py) separa impactos, firmas, frecuencia y hora de recepción en transacciones revertidas. La prueba de firmas del catálogo crea su propio tramo para ejecutarse también en una base sin historia.
