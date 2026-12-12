# Encontrar un cálculo informativo

## Qué puede hacer el experto

1. Abrir **Amenazas** y desplegar **Informativos por ruta**, o entrar por el desglose de cobertura del mapa. El horizonte es el mismo y la consulta comienza a escala nacional.
2. Elegir ruta y provincia. Los códigos completos distinguen RN 3 de RN 33 y RP 3. También se aceptan espacios, guion y ceros iniciales. Un kilómetro filtra las progresivas oficiales. Para consultar las aproximadas hace falta incluirlas expresamente. Si el valor coincide con el límite entre tramos, se muestra el que empieza en ese kilómetro.
3. Revisar la cantidad de sectores separados, la cobertura de las fuentes y los tramos sin aforo. El riesgo es un índice de prioridad. La estimación redondeada todavía necesita calibración con resultados de campo. Cada máximo permite abrir el cálculo del tramo que lo determina.
4. Abrir la cantidad de tramos de un grupo para ver el detalle en orden de kilómetro. Al volver del cálculo se conservan la ruta, provincia, kilómetro, grupo, página y horizonte. Si cambiaron los resultados, reiniciar desde el enlace que mantiene los filtros.

## Evidencia local del 12 de diciembre de 2026

Con el lote parcial de avisos y la red nacional, **Amenazas** incluía las 1.621 filas de resumen completas incluso con la sección plegada. Había 867 nombres de ruta. En 653 grupos había huecos de más de un metro entre progresivas y en 1.542 se usaban distancias aproximadas. Un rango de extremo a extremo creaba una continuidad que no estaba en los datos. En el listado de mayor prioridad también figuraban tramos de longitud variable como si todos fueran de 10 km. Los máximos de tránsito y exposición podían pertenecer a un tramo distinto al que aportaba el mayor riesgo.

El resumen por ruta, provincia, jurisdicción y tipo de progresiva produjo 1.674 grupos en 84 páginas de hasta 20 filas. Se recorrieron todas. Hubo 1.674 enlaces distintos al tramo de mayor estimación y la suma dio 12.218 tramos. La respuesta HTML sin comprimir de la sección abierta pasó de unos 3,6 MiB a 95 KiB en el mismo entorno local. El servidor sigue leyendo la ventana completa para los contadores nacionales.

La RP 6 tenía 209 tramos en 16 provincias. En Córdoba, 40 tramos y 19 sectores separados según el kilometraje de referencia. Se recuperó la segunda página al volver desde un cálculo en una pantalla de 390 px. El km 175,5 quedó sin coincidencia y el km 171,5 apareció al incluir explícitamente las progresivas aproximadas.

[El ensayo de navegador](informativos.py) reproduce dos RP 98, una RP 987, un sector discontinuo, valores máximos en distintos tramos, cambio de resultados durante la paginación, consulta por kilómetro y vuelta desde la ficha a 320 y 390 px. Se ejecuta en `bash ops/piloto-local.sh --verificar` sobre una base sintética. Las cifras de la red nacional son observaciones de la muestra y no se usan como umbrales de aprobación.
