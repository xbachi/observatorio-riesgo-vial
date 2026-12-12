# Del polígono del SMN a la ruta

## Qué queda visible

La portada cuenta casos. **Partes** y **Revisión** mantienen una fila y una decisión por parte. Abrir una tarjeta coincidente permite consultar cada parte y su documento, incluido el segundo si se entró por enlace directo. Una intervención, una firma o un seguimiento vuelve a separar los casos. La coincidencia visual tampoco agrega fuentes independientes al motor.

**Situación** muestra el contorno completo, una marca de referencia dentro de la consulta y las rutas cuya traza atraviesa el sector seleccionado. Un borde en común o un tramo que solo entra en el radio de proximidad del motor quedan fuera de esa lista. Una zona puede cruzar una provincia. La provincia de la marca orienta al operador, sin adjudicar al SMN una provincia que el aviso no declaró. Con filtro provincial, la búsqueda de rutas usa la provincia asignada al tramo por la red. Un filtro por provincia o ruta **informada** en Partes sigue consultando los campos declarados.

En la capa **Alertas del SMN**, los cuatro días son días civiles argentinos y el filtro de avisos responde al día elegido. La portada trabaja con horizontes móviles. La falta de aviso en una zona no descarta un riesgo. Un lote parcial, un contorno sin coincidencia o la falta de coordenadas pueden limitar la lectura. La cobertura muestra los cálculos informativos. El acceso desde allí lleva al resumen nacional de ese horizonte.

## Qué se comprobó el 12 de diciembre de 2026

Se reprodujeron los XML de la [entrega parcial](entregas.md) en una instancia local con PostGIS, cartografía provincial, catálogo del SMN y 20.576 tramos. Las cifras dependen del momento de consulta y de ese lote incompleto.

| Comprobación | Resultado |
| --- | --- |
| 230 documentos en siete días | 170 casos y 60 coincidencias. Se conservan las 230 referencias |
| 205 partes dentro de las 24 horas del ensayo | 150 casos y 55 coincidencias |
| Catálogo con 168 zonas | 81 zonas distintas en los 230 documentos. El canal CAP antes quedaba fuera de la capa |
| Zona 825 | Tres casos de Victorica. Al combinar la zona con Córdoba, ninguno |
| Búsqueda RN 143 | 13 casos con traza dentro de sus áreas. El parte consultado desde Victorica permitía revisar siete cálculos de esa ruta |
| Ida y vuelta a 390 px | Se conservaron parte, zona, horizonte y ruta al abrir un cálculo y regresar |

## Por qué cambiaron los enlaces de Pigüé

Cinco XML de la zona 779 unían dos anillos cerrados del polígono en una sola secuencia. El segmento adicional llegaba a una traza dentro del hueco. Una reparación genérica con `ST_MakeValid` alteraba la superficie. La migración 156 conserva el XML y el contorno recibido, verifica los dos cierres y exige que el resultado válido coincida topológicamente con una única zona del catálogo a la precisión de las coordenadas del CAP. La forma resultante mantiene el hueco. Si faltan esas condiciones, una nueva observación CAP con polígono inválido conserva su evidencia sin asignación geométrica.

Cada uno de los cinco avisos cambió de 160 a 159 tramos vinculados. La RP 60 de Buenos Aires, km 170–180, quedaba a 2.137 m de la zona válida frente a un radio de 2.000 m. Al volver a calcular 24 horas con reglas v11, solo ese tramo requirió un resultado nuevo. El valor pasó de 9,4 % a 3,1 % y permaneció informativo. Las cinco referencias seguían en el cálculo anterior y desaparecieron de la evaluación vigente. Esta comparación verifica qué usó el cálculo. La calibración requiere resultados independientes de campo.

El saneamiento histórico solo alcanza eventos automáticos simples con una observación CAP y geometrías idénticas. Respeta las unificaciones, los cambios humanos, el seguimiento y las firmas. Los casos históricos protegidos con un CAP activo y contorno inválido requieren revisión individual. La ficha lo señala. `observations.contorno_cap_original` guarda la representación recibida y `zona_recuperada_smn` identifica el catálogo empleado. Si la zona está ausente con original inválido, se descartó la geometría. **Volver a calcular las ventanas después de migrar**. Las evaluaciones y sus horas históricas se conservan.

## Criterios de coincidencia

- Para asignar un nombre de zona se exige un candidato único con punto interior, diferencia relativa de área de hasta 0,00001 y distancia discreta de Hausdorff entre bordes de hasta 0,000001 grados. En la muestra varios vértices tenían distinta precisión. Una coincidencia ambigua deja el aviso sin nombre de zona. La recuperación de anillos exige además igualdad de superficies en la grilla de seis decimales.
- Para reunir dos tarjetas deben coincidir el contorno, el tipo, la severidad, la confianza, la probabilidad, la vigencia, la ubicación, la causa, el texto y el minuto de publicación de ambos CAP. Se descarta únicamente la hora redundante del prefijo de emisión para comparar el texto. Las fuentes y revisiones permanecen independientes.
- Las pruebas [escenarios.py](escenarios.py), [actualizacion.py](actualizacion.py) y [avisos.py](avisos.py) cubren un hueco, una forma irrecuperable, una zona ambigua, una firma protegida, una ruta fuera del área, navegación sin marcadores y vuelta desde la ficha. Para ejecutarlas en bases locales temporales, usar `bash ops/piloto-local.sh --verificar`.
