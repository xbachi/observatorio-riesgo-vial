# Qué pasó en cada tramo

## Fallos reproducidos

- En una red de ensayo, un único corte vencido de la RN 9 en el km 340, cerca de una intersección, sumaba antecedentes e impactos en cuatro tramos. Alcanzaba también a la RN 9 entre el 330 y el 340, la RP 9 y la RN 3. Al quitar el punto, se conservaba el impacto en el tramo correcto pero desaparecía la frecuencia histórica.
- El ensayo de **Revisión** admitía firmar un mismo parte de Rosario en la RN 9 de Santa Fe y de Tucumán. La existencia de una fila antigua en otra vía también podía impedir que la siguiente ejecución agregara una observación en la vía correcta.
- Al firmar varios fenómenos del mismo tramo, cada fila recibía una hora distinta. La ficha podía mostrar varias firmas de una misma acción. Si cambiaba el texto del parte, el formulario seguía tomando como válida la versión anterior.

## Criterio y operación

Aplicar la migración 158 después de la 157 y recalcular las ventanas con las reglas 13. El próximo registro incremental de impactos recupera los pares faltantes entre los hechos que considera. Los procesos con una fecha de inicio solo recorren el período indicado. Para revisar filas antiguas, consultar `impactos`. El catálogo, la evaluación y la cola omiten las consecuencias automáticas mal ubicadas. La tabla original conserva las filas y las personas mantienen sus verificaciones anteriores. Los informes oficiales externos sin identificador de evento, los controles negativos y los testimonios de campo tienen tratamiento propio.

**Revisión** identifica la provincia, el tramo y los kilómetros. Si se edita el parte con el formulario abierto, pulsar **Actualizar versión** y contrastar el nuevo texto antes de confirmar el borrador. Una firma corresponde a los fenómenos ya iniciados de ese tramo. La ficha muestra el alcance. Los registros históricos que abarcan varios tramos conservan el recuento y las rutas.

La proximidad geométrica sigue siendo útil para señales indirectas y para descartar controles negativos inciertos. Una afectación cercana hace dudar de que el paso haya sido normal. Solo un hecho atribuido al tramo aporta a su propia frecuencia. Para partes sin ruta se conserva el radio espacial, incluido el recupero de pasos fronterizos. Los formularios históricos de SINAME sin código de vía siguen localizándose por radio. No se puede deducir una ruta inequívoca de esos casos. En las búsquedas de informativos, el límite de dos tramos pertenece al que comienza en él.

## Verificación

Las pruebas de [atribución](../../ingest/tests/test_atribucion_vial.py) cubren cruces, homónimos, sufijos, rangos invertidos, AU/RN, firmas, reubicaciones y reparación incremental. [turno.py](turno.py) reproduce el caso de Rosario y el cambio en otra sesión con Chromium. [escenarios.py](escenarios.py) comprueba un parte que sí abarca dos tramos, dos fenómenos en uno y una fila futura.

En la red local de 20.576 tramos, el 12 de diciembre de 2026 se ejecutaron cinco horizontes con las reglas 13 y los 230 XML de la [entrega del SMN](entregas.md). Las 61.092 evaluaciones con resultado correspondían a 13.039 tramos distintos y tenían 182.039 vínculos con evidencia. Todas eran informativas con cobertura parcial. El ensayo valida el recorrido de datos. Para calcular la precisión todavía hacen falta resultados de campo independientes y fechados.
