# Revisión de uso del observatorio

Partimos de `5374781` y recorrimos la aplicación en Chromium con una guardia ficticia. La pregunta para cada pantalla fue qué puede ver, decidir o perder un operador en ese momento.

## Resultado comparado

| Comprobación | Antes | Después |
|---|---:|---:|
| Visitas con una excepción de JavaScript | 8 de 189 | 0 de 189 |
| Visitas con alguna incidencia de axe | 31 de 84 | 0 de 84 |
| Elementos señalados por axe, contando repeticiones por tema y pantalla | 107 | 0 |
| Partes accesibles en una búsqueda con 205 coincidencias | 200 | 205 |
| Ancho del mapa de partes en una pantalla de 390 px | 0 px | 374 px |

Las 189 visitas corresponden a 20 rutas y una segunda ficha de evento en nueve configuraciones. Se usaron ambos temas en 1366 × 800 y 390 × 844, otras cuatro dimensiones desde 320 × 600 hasta 1024 × 680 y un servidor vacío en 390 × 844. En este último se esperaban dos páginas 404 al pedir una amenaza y un documento inexistentes. La capa opcional de servicios de emergencia no estaba instalada. Los controles de axe cubren las cuatro combinaciones de tamaño y tema principales. No equivalen a certificar accesibilidad con lector de pantalla.

## Qué cambiaba una decisión o impedía terminar una tarea

| Tarea | Fallo reproducido | Corrección y prueba |
|---|---|---|
| Ubicar un parte | Dos campos vacíos creaban un punto en el golfo de Guinea. Editar las coordenadas después de ubicarlas enviaba la posición anterior. Retroceso en la descripción borraba puntos. | La edición invalida la posición anterior. Se comprueban coordenadas, tramos, vértices distintos y polígonos en cliente y servidor según corresponda. Retroceso sólo actúa en el lienzo. |
| Registrar un horario | Un ordenador en Madrid convertía la hora local del parte. La edición alteraba segundos de campos intactos. | Horas de Argentina visibles y enviadas con zona. Prueba en Madrid, con ventana futura, terminada y fecha inválida. El parche sólo incluye campos modificados. |
| Interpretar el mapa | En móvil desaparecía el mapa de partes. Un ancho de capa rechazado por MapLibre afectaba también la ficha y la carga. Los cierres oficiales aparecían como estimaciones. | Cambio entre lista y mapa sin perder filtros, selección y procedencia visibles. Se prueban las dos vistas y la geometría del lienzo. La portada nacional conserva los casos sin posición. |
| Consultar partes | Al llegar al límite se perdían filas. El filtro por día excluía casos del final de la jornada. Los filtros vacíos se confundían con un tablero sin datos. | Páginas de 50, desempate por identificador y hora argentina. Se comprueban los 205 identificadores en orden, búsquedas con guiones y acentos, fechas y navegación por teclado. |
| Interpretar el resumen | El contador cambiaba al hidratar con movimiento reducido y los recuentos podían incluir eventos futuros. | Valores desde el servidor, series con días faltantes en cero y accesos al conjunto correspondiente. |
| Consultar la evidencia | Una nota quedaba oculta en JSON. Copiar el hash fallaba si el navegador bloqueaba el portapapeles. | Nota, origen, operador, enlaces y referencias en los dos visores. Selección de texto como alternativa de copia. Los archivos de la carga manual conservan sólo nombre, tipo y tamaño. |
| Trabajar en dos turnos | Un refresco podía reemplazar el borrador o la versión revisada. Un fallo de red parecía un guardado. | Se conserva el borrador, se comprueban las versiones del origen y del destino y se espera la respuesta. Un cambio concurrente exige volver a revisar. Se ensayan 401, 409 y 503 sin reenvíos automáticos. |
| Navegar con teclado o poco espacio | Tablas sin foco, controles sin nombre, contraste insuficiente y enlaces demasiado juntos. | Encabezados, controles de fila accesibles, foco al cerrar y estados de carga, error y reintento. Los enlaces con identificadores inválidos se rechazan antes de consultar Postgres. |

## Repetición

Desde la raíz, `bash ops/piloto-local.sh --verificar` prepara bases locales desechables, comprueba el motor y ejecuta [uso.py](uso.py) después de [turno.py](turno.py). Estas dos pruebas escriben únicamente sobre los escenarios indicados en [reproducir.md](reproducir.md). Se cierran y descartan las bases al terminar.

Para la revisión de sólo lectura, iniciar otro piloto con `bash ops/piloto-local.sh`. Con las dependencias de `web` instaladas mediante pnpm, ejecutar `python3 docs/auditoria-logica/pantallas.py` en otra terminal. Para las 21 visitas restantes usar `python3 docs/auditoria-logica/pantallas.py --vacia --puerto 36219` contra un segundo servidor de prueba con sólo las migraciones. El script admite `--axe` para indicar la ruta local a `axe.min.js`.

Se bloquearon las descargas HTTPS del navegador de prueba. Esto deja fuera la disponibilidad de los mapas remotos y de las fuentes activas. La simulación comprueba el recorrido, las versiones y la coherencia de lo mostrado. La precisión de los pronósticos requiere observaciones independientes fechadas y suficiente cobertura para cada fenómeno, región y ventana.

## Visores y playas

[uso_capas.py](uso_capas.py) amplía la verificación sobre la misma base de piloto. Se trabaja con archivos generados en memoria, seis lecturas ficticias y un segundo Chromium con WebGL deshabilitado.

- **Capa guardada.** La primera pulsación a veces enviaba el valor anterior. Se comprueba el valor persistido y el que se lee al volver. Una capa oculta no descarga sus geometrías. Si falla el dibujo, se puede reintentar sin volver a importar.
- **Archivo.** Una subida repetida se identifica por contenido. Los puntos incompletos y las líneas sin longitud quedan fuera del dibujo. El panel exige confirmar antes de borrar una capa compartida.
- **Sin WebGL.** El error de inicialización hacía caer toda la pantalla y el aviso general culpaba a la base. El fallo queda en el mapa y se indican las alternativas disponibles.
- **Playas.** La antigüedad procede de `actualizado`, nunca de la última descarga. El umbral existente es de siete días. Las cifras de origen se conservan incluso si la cantidad de plazas libres no coincide con la diferencia entre capacidad y ocupación. Una fecha futura o ausente no demuestra disponibilidad. Se ensayan los filtros en una lista móvil y la tabla en escritorio.

El archivo de prueba que se elimina es exclusivamente el generado por el ensayo. La capa opcional de servicios no se necesita para ejecutar el piloto.


## Comprobación adicional de las fichas

El 12 de diciembre de 2026 se volvió a probar el tablero después de que las secuencias de la base avanzaran en transacciones revertidas. Cinco direcciones de ensayo suponían que las primeras filas seguían teniendo identificadores 1 y 2. El [recorrido](pantallas.py) obtiene ahora el cierre de Uspallata, el conflicto de Rosario, el documento, la fuente y el cálculo de las API del propio piloto. La base vacía conserva su lista de fichas ausentes esperadas.

El mapa de un parte con cálculos mezclaba una explicación sin etiqueta con los pares de datos de una lista de definiciones. Se corrigió el marcado de esa lista y se indica el número de tramos vigentes visibles en la página, agrupando los horizontes de una misma traza.

La migración 159 permite consultar una **referencia por kilómetro** aunque todavía no se haya calculado una amenaza. El tablero indica que la marca es una referencia del tramo. La ficha muestra la traza de la red, manteniendo vacía la geometría del documento. Los kilómetros aproximados de la red provincial quedan fuera de esta localización. El alcance en un tramo no prueba que cada metro esté afectado.

Desde el cálculo se puede ir a la observación numerada del parte. El navegador la enfoca aunque los datos aparezcan después de abrir la página. Una observación existente sin crudo adjunto se identifica como tal. Si se retiró la observación, la ficha conserva la referencia histórica del cálculo. El [ensayo del puente](puentes.py) comprueba el identificador, la visibilidad y el foco, la referencia vial, la falta del documento y la integridad del evento original.
