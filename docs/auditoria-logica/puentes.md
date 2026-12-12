# Qué respalda una confirmación vial

## Cómo revisar el cálculo

En **Amenazas**, abrir el detalle de lluvia o crecida y buscar **Moduladores**. Cuando hay un puente con límite de peso, la regla reduce el aporte hídrico. Para dejar de reducirlo hace falta un parte de una autoridad vial sobre una afectación compatible en ese tramo y en la ventana evaluada. El enlace muestra el evento y el identificador de la observación. En cálculos anteriores puede faltar esa referencia.

Un aviso programado de corte total conserva su efecto en las ventanas en las que rige. Una predicción de agua o de cierre no confirma el hecho. La regla de puentes tampoco toma un anuncio como evidencia de agua. Se conserva el tratamiento de los partes de vialidad sin naturaleza declarada que cumplen las demás condiciones. Un parte recién recibido de una fuente distinta no renueva el respaldo de la autoridad original.

## Pruebas sobre una copia local

El 12 de diciembre de 2026 se cargaron 123 registros del [listado de puentes limitados de Vialidad Nacional de octubre](https://www.argentina.gob.ar/sites/default/files/2023/01/puentes_limitados_octubre2026.pdf). Se pudieron ubicar 114. La consulta anterior asociaba 224 tramos, entre ellos 116 de otras rutas. Por ejemplo, un puente de RN 143 en el km 515,99 afectaba a RN 144 entre el 660 y el 670. La consulta actual vincula los mismos 114 puentes a 90 tramos. En un tramo puede haber varios puentes. El listado cubre restricciones de peso y deja fuera otros cruces.

Con lluvia intensa simulada y una mención de agua, el motor daba 0,660 incluso sin parte, en otra ruta, con conflicto o en revisión. En la misma prueba con la regla 12 da 0,198. Con un parte válido sigue dando 0,660. Son salidas de una prueba de reglas. La precisión se mide aparte con sucesos observados.

## Reproducción

Aplicar la migración 157 antes de actualizar la web y el motor. Recalcular las ventanas tras la actualización. Se preservan las corridas anteriores. El radio de proximidad sigue aportando contexto atenuado cuando el aviso pertenece a otra vía. Para una misma ruta con progresiva oficial se usa el intervalo de la grilla. El km 340 corresponde al tramo 340–350.

- `ingest/tests/test_respaldo_partes.py` comprueba kilómetro, fecha, atribución, autoridad y fuentes fronterizas. `ingest/tests/test_probabilidad.py` comprueba el efecto de cada exclusión sobre el resultado.
- `bash ops/piloto-local.sh --verificar` ejecuta un cierre sin coordenadas en el límite de dos tramos. En la base de ensayo, `puentes.py` llama al motor y abre en Chromium el parte que permitió levantar la atenuación, incluso en un cálculo informativo compactado.
