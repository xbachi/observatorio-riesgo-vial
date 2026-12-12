# Auditoría del Observatorio de Riesgo Vial

Informe de referencia anterior a las correcciones. Las líneas citadas corresponden a la revisión indicada. [Ver plan y estado posterior](../plan-operacion.md).

12 de diciembre de 2026 · Rama `reducir-crecimiento` · Revisión `f66e74b` · Reglas v6

**Recomiendo usar el tablero en un piloto de revisión humana con verificación de los partes originales.** Hoy una edición del operador puede convertirse en un supuesto cierre oficial, un dato viejo puede presentarse como vigente y una señal válida puede quedar fuera del cálculo. Priorizaría corregir esas tres cosas antes de ajustar pesos, sumar fuentes o automatizar decisiones.

La evidencia procede de pruebas locales con PostgreSQL 17 y PostGIS, de la aplicación Next.js y de la lectura del código. Los incidentes y las mediciones son simulados. **Queda por medir la frecuencia de estos problemas en la operación real.** La revisión no modifica el motor, la web ni las reglas.

- [Cómo repetir los experimentos y qué resultados esperar](reproducir.md)
- [Casos de aceptación, 30 iniciales y 53 en la serie completa](escenarios.py) · [Recorrido desde la ingesta hasta la respuesta](recorrido.py) · [Seis controles SQL de solo lectura](medir.sql)

## Qué le pasaría a un operador

| Paso de la prueba con RN9, km 335 | Qué quedó registrado | Qué podría concluir el operador |
|---|---|---|
| Rutas RA publica corte parcial dos veces | Un solo parte y un evento parcial, sin cierre forzado | La repetición consecutiva se deduplicó correctamente |
| El operador cambia el tipo a total | El único parte sigue diciendo parcial. El motor fuerza CRITICAL y 1,00. La ficha dice que lo confirmó una autoridad | Puede atribuir a Vialidad lo que decidió otro operador |
| La fuente publica total | La API conserva el mismo identificador de amenaza y la evidencia anterior | Falta saber cuándo apareció por primera vez un respaldo real |
| La fuente vuelve a entregar el documento parcial original, sin fecha de edición | Se clasifica como repetido. Continúa el total | El operador desconoce la discrepancia y si hubo retroceso de la fuente |
| El operador descarta el evento y se recalcula | El evento queda desmentido, el tramo baja a INFO y la API devuelve cero amenazas. El aviso continúa vigente | Dos pantallas dan respuestas distintas sobre el mismo corte |
| Llega otro parte de cierre para el mismo identificador | Se guarda la observación, el evento permanece desmentido y no vuelve a la lista de amenazas | Una incidencia posterior puede quedar sin revisar |
| El operador elige «Demoré la salida» y «Corte total» y se repite por Python | Una alerta, dos impactos en la prueba de doble escritura | El análisis histórico puede contar dos veces un caso |

La protección de un veredicto humano y la conservación del historial son intencionadas. Una observación nueva que discrepa debería abrir una revisión sin borrar el veredicto anterior. Un aviso retirado puede seguir pendiente de respuesta histórica, con esa condición visible.

## Primer cambio que implementaría

Unificaría lo que reciben el mapa, el listado y el detalle para cada combinación de tramo y ventana. El primer caso de aceptación sería el corte parcial de RN9 editado manualmente. El resultado tiene que conservar el parte parcial, marcar la edición como humana, pedir revisión y evitar la etiqueta de cierre oficial. La prueba termina cuando al retirar el caso desaparece de todas las vistas operativas y se puede consultar el historial.

| Campo que necesita el experto | Dato que debe conservar el sistema |
|---|---|
| Ubicación | Identificador del tramo, jurisdicción, provincia, rango de km, sentido y método de localización |
| Momento | Publicación, captura, emisión del pronóstico, inicio y fin del fenómeno, corte de conocimiento y hora de evaluación |
| Evidencia | Fuente y linaje, documento, observación o muestra, revisión, edición humana y contradicciones |
| Alcance | Fenómeno, ventana solicitada, horas válidas, huecos, estaciones o celdas y distancia al tramo |
| Resultado | Tipo de afirmación, nivel, aportes, versión de reglas, exposición y motivo del cambio o de la abstención |
| Seguimiento | Episodio, estado operativo, aviso asociado, responsable, próxima revisión y testimonio independiente |

## Qué calcula el motor

1. El programador selecciona las fuentes activas implementadas. En una base recién migrada había 48 fuentes, 44 activas, 43 de ellas en el registro de conectores y una manual. Es configuración inicial. El estado operativo se mide aparte. [Programación](../../ingest/scheduler.py#L103) · [Registro](../../ingest/core/registro.py)
2. La ingesta guarda el documento y lo transforma en observaciones o series especializadas. Los partes se consolidan en eventos con revisiones. El clima usa celdas y muestras horarias. Los cruces espaciales los vinculan a la red vial. [Ingesta](../../ingest/core/runner.py#L557) · [Consolidación](../../ingest/core/dedup.py#L1470) · [Clima](../../ingest/sources/clima/fuente.py#L366)
3. Cada 30 minutos se programa el cálculo para 6, 12, 24, 72 y 168 horas. Un cierre de autoridad puede forzar 1,00. Para el resto se toma el aporte máximo de cada fenómeno, se aplican factores de corroboración y ajustes y se combinan los fenómenos mediante `1 − producto(1 − aporte)`, con techo 0,99. Los niveles cambian en 0,40, 0,65 y 0,85. El riesgo utiliza además exposición y vulnerabilidad para ordenar. [Cálculo](../../ingest/core/probabilidad.py#L580) · [Reglas](../../ingest/config/reglas_probabilidad.yaml#L80)
4. Se guardan los cambios significativos y registros periódicos. Una evaluación puede no añadir filas. Los avisos se producen en otro proceso, por defecto solo a 24 h, con filtros de ascenso, corroboración, agrupación y silencio. [Programador](../../ingest/scheduler.py#L949) · [Política de avisos](../../ingest/config/alertas.yaml#L22)
5. El tablero muestra eventos, amenazas y avisos. La respuesta humana registra una decisión y, opcionalmente, un impacto. El análisis retrospectivo usa las amenazas y el catálogo de impactos. [Respuesta](../../web/lib/consultas.ts#L3347) · [Evaluación](../../ingest/core/backtest.py#L426)

**Conservaría** los documentos originales, las revisiones fechadas, el desglose por fenómeno, los datos de exposición ausentes como desconocidos, la muestra de casos sin alerta y el bloqueo de tasas cuando falta evidencia. El valor 0,65 es hoy un umbral de reglas. Interpretarlo como 65 de cada 100 tramos afectados exigiría validar el modelo con resultados independientes. El supuesto de independencia entre fenómenos también requiere validación, especialmente cuando una tormenta genera lluvia, crecida y reportes del mismo episodio.

## P0 · Corregir antes de confiar en la pantalla

Los resultados marcados **reproducido** provienen de ejecuciones locales. Los marcados **código** describen un camino identificado por lectura. Los cambios y criterios de aceptación son propuestas.

### 1. Exigir evidencia para atribuir un cierre

**Reproducido.** El motor combina el tipo actual del evento con el conjunto histórico de fuentes. La fuente oficial puede haber dicho otra cosa. La edición manual del tipo bastó para disparar el cierre. En otra prueba, dos partes oficiales simultáneos de corte parcial y total generaron contradicciones en ambos eventos y aun así el cierre salió forzado. El sistema reconoce el desacuerdo en la consolidación y lo pierde al comunicar la certeza.

**Cambio.** Exigir una observación oficial concreta, vigente y compatible con el tipo, la vía, el tramo y el horario. Vincular su identificador, documento y revisión al resultado. Identificar las ediciones humanas como tales. Mostrar los conflictos arriba de la ficha y mantenerlos entre los casos prioritarios pendientes de verificación. Ante un cierre futuro, indicar «anunciado» con su horario.

**Aceptación.** Toda tarjeta «confirmado por autoridad» abre el parte que efectivamente lo afirma. Los casos con respaldo exclusivamente manual o con autoridades en conflicto muestran la discrepancia.

[Origen de las fuentes](../../ingest/core/probabilidad.py#L3620) · [Regla de cierre](../../ingest/core/probabilidad.py#L1100) · [Edición](../../web/lib/nucleo/consultas-nucleo.ts#L502) · [Texto de la ficha](../../web/app/(nucleo)/amenazas/[id]/page.tsx#L168)

### 2. Unificar la vigencia y distinguir pérdida de datos de una mejora

**Reproducido.** Una amenaza sintética de 24 h calculada hacía 36 h seguía en la lista, la API y los datos del mapa. El tablero contaba los tres tramos como observados y mostraba un cálculo reciente por la actividad de otros tramos. La vista usada para otras ventanas de la ficha excluía esa fila. En otra ejecución, un aviso seguía vigente tras la retractación y el recálculo. La fuente de datos del mapa de predicciones incluyó el cierre forzado bajo una leyenda que presenta todo el conjunto como inferencia.

**Causa.** La tabla `amenaza_vigente` guarda la última escritura. La vista `amenazas_vigentes` usa un corte de 24 h. La vigencia del aviso depende de `expira_en`, con 12 h de gracia. El panel calcula la última corrida a partir de cambios. El registro `motor_corridas` es global. Al salir del cálculo una amenaza puede quedar en INFO con valor cero y cobertura nula. Esa transición por sí sola no acredita una reapertura.

**Cambio.** Una consulta común para mapa, lista, ficha y API debe devolver última evaluación efectiva del tramo y ventana, último cambio, vigencia de la evidencia, estado y motivo de salida. Conservar el histórico comprimido. Registrar por corrida el alcance y las omisiones. Separar `vigente`, `reemplazado`, `retirado`, `desactualizado` y `sin información suficiente`. La respuesta al aviso puede seguir abierta. Evitar filtrar solo por `hasta` porque el registro periódico es de 12 h y llega a 48 h en INFO, incluso para horizontes más cortos.

**Aceptación.** Una fuente que deja de informar produce incertidumbre visible. La recarga del tablero y la API coinciden tras una retractación. Un cambio de evidencia que conserva el nivel actualiza la explicación. Una corrida sin cambios acredita qué tramos evaluó.

[Salida de cálculo](../../ingest/core/probabilidad.py#L7071) · [Persistencia](../../ingest/core/probabilidad.py#L7562) · [Tabla](../../db/migrations/129_amenaza_vigente.sql) · [Vista](../../db/migrations/116_amenazas_senales_nombres.sql) · [Avisos](../../db/migrations/070_alertas_expira_en.sql#L128) · [Consulta web](../../web/lib/consultas.ts#L1448) · [Resumen](../../web/lib/consultas.ts#L1695)

### 3. Medir datos útiles por fuente, zona, variable y horizonte

**Reproducido.** Un fallo de conexión dio `error` y un JSON roto dio `parcial`. Una descarga de clima sin documentos dio `ok` y renovó `ultima_corrida_ok`. En sentido inverso, con 57 muestras recién guardadas el panel decía «OK sin dato nuevo» porque miraba `observations`. Una fuente que nunca había corrido recibió esa misma etiqueta.

| Horas solicitadas | Muestras futuras de lluvia en la prueba | Resultado | Cobertura degradada |
|---|---:|---|---|
| 24 | 24 | INFO · 0,30 | No |
| 72 | 47 | INFO · 0,30 | No |
| 168 | 47 | INFO · 0,30 | No |

El caso usó una celda con 180 mm pronosticados en 12 h. La descarga cubre 48 h contando la hora en curso. El resto del horizonte largo puede contar con hidrología. La falta de cobertura observada corresponde a lluvia. Una muestra sin precipitación se convirtió en cero y una emisión futura cambió de 0 a 120 mm una consulta con hora de corte anterior.

**Cambio.** Definir el criterio de éxito útil por conector. Guardar lotes esperados y recibidos, hora del último dato útil, máximos de publicación y captura, celdas y horas válidas por variable. Separar una consulta completa sin novedades de una descarga truncada o vacía. Mantener nulos, excluir emisiones y capturas posteriores al corte y reservar el reanálisis para evaluación histórica. Mostrar el último horizonte efectivamente cubierto por fenómeno.

**Aceptación.** El experto ve «Lluvia 47 de 168 h, resto sin pronóstico» y «sin dato» donde corresponda. El reintento sin datos no rejuvenece la última medición. La repetición histórica con el mismo corte devuelve el mismo resultado.

[Descarga y cuota](../../ingest/sources/clima/fuente.py#L296) · [Salud](../../db/migrations/112_nucleo_vistas.sql#L485) · [Horas y nulos](../../ingest/core/probabilidad.py#L4474) · [Cobertura](../../ingest/core/probabilidad.py#L6584)

### 4. Evitar señales omitidas o atribuidas a otro lugar

| Prueba reproducida | Resultado | Corrección y criterio |
|---|---|---|
| Prefectura como única señal | Con nivel 4,6 y umbrales 4 y 4,5, la función del tramo da WATCH 0,55. La corrida evalúa cero tramos | Generar candidatos desde todas las señales activas que pueden aportar por sí solas. Incluir Prefectura y visibilidad. Separar las señales experimentales |
| Prefectura y tiempo | Una medición de una hora en el futuro prevaleció sobre la actual. El aporte carece de fuente para evaluar su salud | Limitar el tiempo de conocimiento, conservar el canal real y el linaje común de Prefectura |
| Visibilidad | Una lectura de 300 m siguió activa después de otra de 10.000 m en la misma estación | Elegir primero la última lectura admisible y luego aplicar el umbral |
| RN9 y RP9 en un cruce | El cierre de RN9 forzó también RP9 en las cinco ventanas | Respetar jurisdicción, provincia en rutas provinciales y continuidad espacial. Admitir equivalencias entre autopista y ruta mediante vínculos explícitos |
| Historia con un parte desmentido por incorrecto | Sumó 0,10 a la tasa base de 24 h en la muestra de diez días | Excluir desmentidos y duplicados. Medir el tiempo observado por tramo y exigir historia suficiente |

[Candidatos](../../ingest/core/probabilidad.py#L6962) · [Prefectura](../../ingest/core/probabilidad.py#L5786) · [Fuentes por señal](../../ingest/core/probabilidad.py#L6486) · [Visibilidad](../../ingest/core/probabilidad.py#L4825) · [Jurisdicción](../../ingest/core/probabilidad.py#L1010) · [Historia](../../ingest/core/probabilidad.py#L6184)

### 5. Conservar la secuencia de cambios

**Reproducido.** Al volver de B a un documento A idéntico al original, el hash encontrado evita la extracción. Se pierde la diferencia entre A → A y A → B → A. La prueba omitió deliberadamente la fecha de edición del proveedor. Con ese dato ausente se desconoce si volvió a parcial o si el proveedor sirvió una copia vieja.

**Cambio.** Deduplicar el contenido físico y registrar cada recepción con su instante, origen e identificador. Comparar con la última versión aplicada a cada elemento. Si la publicación retrocede o es ambigua, abrir revisión. Si es posterior, aplicarla. Enlazar la corrección humana a la versión que se juzgó.

[Hash y repetición](../../ingest/core/runner.py#L607) · [Reafirmación](../../ingest/core/dedup.py#L1878) · [Desmentidos](../../ingest/core/dedup.py#L1289)

## P1 · Conseguir que los avisos y la revisión sean útiles

### Episodios y corroboración

**Reproducido.** Dos cortes en RN9, km 100 y 600, separados por una hora produjeron un solo aviso. A siete horas de distancia sí salieron los dos. Dos RP2 de provincias distintas se fusionaron. Un WATCH por pronóstico de lluvia pasó el filtro al añadir una observación de crecida ajena al fenómeno, incluso con una señal experimental en sombra. Un WATCH inicialmente silenciado que después recibió confirmación real quedó sin aviso porque no subió de nivel.

**Cambio.** Identificar episodios por vía, jurisdicción, continuidad geográfica, fenómeno y solape temporal. Mantener el silencio frente a repeticiones del mismo episodio. Publicar las novedades materiales, incluida la primera corroboración y las retractaciones. Evaluar los roles por fenómeno con contribuciones positivas, procedencia independiente y señales habilitadas. Para los casos graves mantener visible el motivo de cualquier supresión.

[Agrupación](../../ingest/core/alertas.py#L250) · [Silencio](../../ingest/core/alertas.py#L370) · [Corroboración](../../ingest/core/alertas.py#L895) · [Ascensos](../../ingest/core/alertas.py#L1028) · [Agrupación web](../../web/lib/amenazas.ts#L710)

### Lista, mapa y trabajo pendiente

- **Reproducido.** En la prueba con la demo la pantalla mostró «ningún tramo cruza el umbral» junto a tramos WATCH, WARNING y un cierre. Los criterios de emisión permiten que haya amenazas sin aviso. Con 7 días seleccionados seguía apareciendo el aviso de 24 h. Al registrar un impacto firmado persistió el texto general que decía que no había verdad de campo. La cola vacía de revisión mostraba «0 fuentes» sin datos frescos mientras el mapa indicaba 43.
- **Código.** El tablero pide 15 avisos, incluye respondidos y muestra el total sin paginar el resto en ese bloque. El mapa recibe como máximo 1.500 amenazas de 24 h, muestra el tamaño del conjunto recibido y omite las geometrías nulas al dibujar. El refresco periódico captura los errores sin mostrar ese fallo. La priorización existente separa los casos sin aforo y preserva su incertidumbre. Mantendría esa información y una vía directa a los casos críticos sin aforo.
- **Cambio.** Filtros compartidos de tiempo, vía, provincia, estado, fenómeno y evidencia. Contadores separados de tramos afectados, avisos emitidos, entregas, casos pendientes y casos sin ubicación fiable. Explicitar fechas de corte, límites, errores de actualización y resultados omitidos. Enlazar cada contador a todos sus casos.

[Panel](../../web/app/(nucleo)/amenazas/page.tsx#L91) · [API](../../web/lib/nucleo/consultas-nucleo.ts#L241) · [Mapa](../../web/components/nucleo/eventos/pantalla-mapa.tsx#L133) · [Refresco](../../web/data/repositorio-db.ts#L143) · [Revisión](../../web/app/(nucleo)/revision/page.tsx#L76)

### El resultado humano necesita identidad y hora propias

**Reproducido.** La web guardó `impactos.detalle` como cadena JSON. Consultar `detalle->>'alerta_id'` devolvió nulo. La hora de inicio copiada desde el aviso perdió 806 microsegundos en la segunda ejecución. Al guardar la misma respuesta con Python la clave de unicidad ya difería. El cómputo pasó de 0 anticipados sobre 1 impacto a 1 sobre 2. La segunda escritura se revirtió. En el caso aislado de Python se contó 1 de 1 porque la condición admite igualdad entre cálculo e inicio del impacto. La tasa formal quedó bloqueada por falta de evidencia.

**Código.** El formulario pide la consecuencia, pero no la hora real ni el tramo observado. Se asigna el tramo líder y el primer fenómeno en orden alfabético si hay varios. Las dos escrituras web se ejecutan sin una transacción común. Una segunda corrección del detalle puede concatenar valores incompatibles.

**Cambio.** Una única operación transaccional e idempotente para web y Python. Usar una clave estable para el testimonio, guardar el detalle como objeto, derivar las fechas técnicas en SQL y solicitar el tramo, el intervalo efectivamente observado, la consecuencia, la evidencia y el responsable. Permitir «hora desconocida» y «pendiente de comprobar». Mantener separada la decisión del operador. Revisar los duplicados existentes sin fusionarlos automáticamente.

[Escritura web](../../web/lib/consultas.ts#L3347) · [Escritura Python](../../ingest/core/alertas.py#L1233) · [Anticipación](../../ingest/core/backtest.py#L1554)

### Evaluar la predicción, el aviso y la decisión por separado

- **Reproducido.** La misma consulta retrospectiva pasó de 100 % a 0 % de tramos nunca observados al insertar una señal posterior al corte. El historial de cobertura consulta un indicador acumulado. El cálculo de desenlace dio por resuelta una ventana de 24 h sin impacto a partir de una hora observada, incluso si esa hora cayó entre cuatro y tres horas antes de la ventana.
- **Código.** La evaluación histórica parte de amenazas WATCH o superiores. La cola de revisión llama «alertado» al solape con WARNING o CRITICAL. Ninguno de esos filtros prueba entrega. Hay métricas antiguas que conservan revisiones posteriores al cálculo y otras como anticipación en horas, error espacial y Brier que aplican un filtro más estricto. La página Métricas describe principalmente la anticipación de las fuentes.
- **Propuesta.** Definir antes del piloto el desenlace por tramo y ventana. Separar hechos ya reportados, cierres programados y predicciones propias. Para anticipación exigir tiempo observado fiable y estrictamente posterior al cálculo. Aplicar el corte de conocimiento a datos, revisiones y cobertura. Para un negativo exigir que los intervalos verificados cubran el período evaluado. El resto queda sin resolver. Reservar la tolerancia de emparejamiento para localizar episodios compatibles. Versionar métricas para conservar comparabilidad.
- **Muestreo.** Conservar la cola aleatoria y añadir comprobaciones independientes de tramos sin señal ni evento, estratificadas por región, fenómeno y horizonte. La cola actual parte de impactos automáticos conocidos. Anotar la probabilidad de selección para corregir el sesgo y agrupar por episodio al separar entrenamiento y evaluación.

[Consulta histórica](../../ingest/core/consulta_ruta.py#L495) · [Desenlaces](../../ingest/core/backtest.py#L961) · [Revisiones](../../ingest/core/backtest.py#L1636) · [Muestreo](../../web/lib/consultas.ts#L2907)

## Cómo debería trabajar el experto

**Primera pantalla.** Una bandeja de casos por prioridad con las novedades desde la última revisión. Primero los cierres vigentes y los conflictos graves. Después las previsiones relevantes por proximidad, severidad, exposición y antigüedad. En paralelo, una lista de zonas sin cobertura suficiente. Cualquier episodio debe abrirse desde la lista o el mapa conservando los filtros.

**Ejemplo de ficha propuesta con datos de la prueba**

| Pregunta | Respuesta visible |
|---|---|
| ¿Dónde y cuándo? | RN9, km 330–340, Santa Fe. Parte ubicado en km 335. Inicio y fin sin declarar |
| ¿Qué se sabe? | Rutas RA indica corte parcial. El operador cambió el tipo a total. Falta respaldo oficial del total |
| ¿Qué cambió? | Mostrar ambas versiones, sus horas de recepción, el documento original y la edición con autor |
| ¿Qué falta? | Verificar alcance y horario. Mostrar qué fuentes cubren el tramo y la edad de cada dato |
| ¿Qué hago ahora? | Abrir parte, pedir verificación, asignar responsable y fijar revisión. Conservar la discrepancia abierta |
| ¿Qué ocurrió después? | Registrar decisión, resultado observado, tramo, intervalo, evidencia y grado de certeza por separado |

Para un pronóstico, añadir una línea temporal de cobertura, hora e intensidad del pico, distancia a la estación, señales que apoyan o contradicen la estimación y versión de las reglas. Las señales en sombra se consultan aparte. Si el tramo carece de aforo, indicar «exposición desconocida». Si se muestran cifras sin calibrar, rotularlas como puntuaciones de priorización.

## Orden de trabajo y criterio para avanzar

| Etapa | Entrega verificable | Condición de salida propuesta |
|---|---|---|
| 1. Integridad | Contrato de datos por fuente, tiempo de corte y trazabilidad del cierre, identidad espacial | Pasan los casos P0 acordados. Cada cierre confirmado tiene parte válido y cada hueco de cobertura es visible |
| 2. Estado y pantalla | Una proyección vigente, episodios, ficha y respuesta humana compartida | Mapa, lista y API coinciden con los mismos filtros. Corregir y repetir un caso no duplica impactos. Se pueden recuperar todos los pendientes |
| 3. Piloto supervisado | Revisar en paralelo una muestra de RN9 y RN33 y casos de control de otras provincias sin recortar la cobertura nacional | El experto puede justificar su decisión, identificar datos ausentes y reconstruir qué sabía a esa hora |
| 4. Validación | Comparar en fechas posteriores contra dos referencias simples, el último parte oficial disponible y la persistencia del estado anterior | Mostrar recuentos, incertidumbre y casos sin resolver por región, fenómeno y horizonte. Acordar con el experto la tolerancia a omisiones y falsas alarmas antes de evaluar |

**Indicadores del piloto.** Horas válidas sobre horas esperadas por variable, demora desde publicación hasta pantalla, cierres con respaldo comprobable, discrepancias entre vistas, episodios duplicados, tiempo hasta revisión y porcentaje de casos resueltos con evidencia. Para la predicción, medir aciertos, falsas alarmas, omisiones, anticipación y calibración sobre casos con desenlace verificable y cobertura suficiente. Para los avisos, medir emisión, entrega y respuesta. Para la decisión humana, medir utilidad reportada y tiempo de resolución. Publicar siempre denominador y cobertura.

### Hallazgo secundario para la fase posterior

En una consulta de una hora, un cierre dentro de dos horas y otro dentro de 48 horas bloquearon el viaje en pruebas separadas. Un cierre durante el trayecto apareció en cinco razones. El consumidor procesa todas las ventanas que cubren el viaje y espera campos diferentes de los que entrega la consulta. Faltan vínculos al evento y la vigencia puede superar la llegada. Para una fase posterior conviene comprobar el solape real por tramo, preservar la evidencia y agrupar por episodio. Elegir solo la ventana más corta tampoco resuelve el caso de las dos horas. La automatización queda fuera de esta fase.

[Consulta](../../ingest/core/consulta_ruta.py#L517) · [Razones](../../ingest/core/decision.py#L536) · [Vigencia](../../ingest/core/decision.py#L745) · [Decisión](../../ingest/core/decision.py#L810)
