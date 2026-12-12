# Del parte al seguimiento en el mapa

Partimos de `reducir-crecimiento` en f66e74b. Cada cambio está apilado sobre el anterior para revisar la serie en orden. La instalación supervisada se mantiene separada de la rama principal. Las migraciones se aplican antes del código que las usa. La [auditoría inicial](auditoria-logica/README.md) documenta el estado de partida y sus escenarios.

El [Instituto Geográfico Nacional](https://www.ign.gob.ar/odc-14-Portillo) describe la consulta de capas y el seguimiento de eventos de SINAME. Tomamos esas tareas como referencia para una operación centrada en la red vial, con el dato de origen, los cambios y la incertidumbre a la vista. Los datos del visor dependen de los conectores configurados en este proyecto.

| PR | Alcance | Comprobación para pasar al siguiente |
|---|---|---|
| 01 | Evidencia oficial, jurisdicción, discrepancias y recepción de partes | Una edición humana, un documento antiguo o dos partes incompatibles no certifican un cierre |
| 02 | Calidad de fuentes, clima, visibilidad e hidrología | Lluvia ausente y cero son distintos. Los pronósticos muestran su cobertura. Una señal de Prefectura entra por sí sola |
| 03 | Estado operativo compartido y evidencia vigente | Distinguir última evaluación, último cambio y pérdida de cobertura sin multiplicar el histórico |
| 04 | Episodios y alertas | Separar cortes distantes, corroborar por fenómeno, permitir novedades y retirar avisos superados |
| 05 | Resultado humano, evaluación y alcance temporal | Un testimonio por caso entre canales. Ningún anticipo fabricado. Los horarios de consulta se respetan |
| 06 | Consulta territorial y capas | Mismo corte temporal para mapa y lista, evidencia consultable, cobertura y límites explícitos |
| 07 | Portada y navegación | Mapa nacional y bandeja sincronizados por tiempo y zona, selección, filtros y actualización verificables |
| 08 | Ficha y seguimiento | Distinguir parte, cálculo y revisión. Registrar decisiones y evidencia con contexto, recuperar los pendientes |
| 09 | Pruebas de sistema y transición | Migración limpia y de actualización, pruebas del motor, web y navegación con datos controlados. Documentar los límites del piloto |
| 10 | Uso diario y recuperación de errores | [Revisión de uso](auditoria-logica/uso.md). Mapa y carga en móvil, partes paginados, borradores y dos guardias sobre el mismo aviso |
| 11 | Visores y lecturas de playas | Reabrir una capa guardada, recuperar un fallo, navegar sin WebGL y distinguir antigüedad y discrepancias |
| 12 | Entregas parciales, interrupciones y pausas del proveedor | La ficha distingue qué llegó y qué falta. Un cálculo conserva el motivo de la cobertura parcial |
| 13 | Avisos, impactos y cálculos informativos | [Rastrear un aviso](auditoria-logica/avisos.md) hasta los cálculos, la firma y las métricas. Separar un pronóstico de un impacto observado |
| 14 | Zonas del SMN y partes coincidentes | [Alcance de un aviso](auditoria-logica/zonas.md), rutas dentro del área y regreso desde el cálculo a la selección original |
| 15 | Informativos por ruta | [Consultar tramos](auditoria-logica/informativos.md) por provincia y kilómetro, diferenciar huecos y rastrear los dos máximos |
| 16 | Partes de autoridad y puentes | [Verificar el respaldo](auditoria-logica/puentes.md) por ruta, kilómetro y ventana, con y sin coordenadas |
| 17 | Frecuencia, verificación y evaluación histórica | [Revisar el tramo correcto](auditoria-logica/antecedentes.md), conservar firmas y descartar antecedentes espurios |
| 18 | Referencias en el mapa y navegación a la evidencia | [Abrir la observación](auditoria-logica/uso.md#comprobación-adicional-de-las-fichas) y consultar un tramo oficial aun sin coordenadas |
| 19 | Control previo y restauración | Comprobar el tipo de cada respuesta, leer todos los datos del respaldo y comparar la restauración aislada |
| 20 | [Guardia en línea](guardia-online.md) | Probar ingreso y cierre de sesión desde Internet, actualización de datos, permisos en una copia y respaldo en el equipo anfitrión |

## Condiciones de operación

La demo y las pruebas trabajan sobre bases aisladas. La guardia en línea recibe fuentes reales en una base propia, con acceso autenticado. La revisión de los avisos queda a cargo del especialista. Los envíos externos y el despacho automático están desactivados. Una prueba sintética valida una regla o una transición. La frecuencia de errores y el rendimiento predictivo requieren observaciones reales verificadas.

### PR 02 · Cómo interpretar la cobertura

- `ingestion_runs` distingue documentos recibidos, lotes esperados, registros útiles y repeticiones. `fuentes_nucleo` separa la salud del proceso del estado de los datos. El último dato nuevo de una serie se mide por el fin de la corrida que insertó registros. Las corridas anteriores a la migración 147 conservan su información original.
- En clima, TIEPRE, PNA, PNA web, ANA, INA, pronóstico del INA, caudales y FWI se exige una medición. En una fuente de eventos, una respuesta sin novedades puede ser válida. En la grilla de clima se controla también cada hora futura solicitada. Una respuesta con menos bloques de los pedidos se retiene para revisión para evitar asignar la lluvia a la celda equivocada.
- La vista larga combina fuentes con alcances distintos. Ver las horas válidas de cada variable en `procedencia.cobertura.clima`. La cobertura parcial se informa aunque un acumulado alcance el umbral. El punto de inicio es la hora de evaluación. A la mitad de una hora, una serie de 48 horas que incluye la hora en curso deja 47 marcas futuras.
- La antigüedad para la frecuencia histórica comienza con el primer antecedente vencido y admisible de cada tramo. Es tiempo transcurrido. Las interrupciones del proveedor dentro de ese plazo no se pueden reconstruir por tramo con los registros anteriores.
- Para un cálculo en vivo se descartan mediciones futuras, reanálisis de la grilla y emisiones o capturas posteriores al corte. Las fuentes que actualizan una misma clave en sitio pueden haber sobrescrito versiones anteriores. Una reconstrucción histórica completa exige conservar los crudos y sus versiones.

### PR 03 · Vigencia de un cálculo

La frecuencia actual de `job_amenazas` es 30 minutos. Se adoptó un margen operativo inicial de tres ciclos en `retencion.vigencia_motor_minutos`. Para las filas previas a la migración 148 se usa el menor valor entre 90 minutos desde su escritura y su horizonte original. Al activar la versión nueva, ejecutar un cálculo completo antes de habilitar el tablero operativo.

| Dato | Interpretación |
|---|---|
| `calculado_en` | Instante de la escritura histórica, incluido un registro periódico de control |
| `evaluado_en` | Último cálculo que incluyó ese tramo y esa ventana |
| `vigente_hasta` | Límite para usar la evaluación en vivo si no cambia la evidencia |
| `horizonte_hasta` | Fin del intervalo evaluado. El alcance real por variable puede ser menor |
| `sin_senal` o `retirada` | El cálculo dejó de aportar evidencia. Para establecer una reapertura hace falta otro parte |
| `evidencia_superada` | La evidencia se corrigió, venció o aguarda revisión. Consultar el parte original |

`motor_ventanas` registra cada ventana completa y `motor_alcances` conserva los conjuntos de tramos como rangos de identificadores. Dos corridas con igual alcance comparten los rangos. La vista `estado_actual_tramo` conserva el motivo de salida. `amenazas_vigentes` publica únicamente las estimaciones y cierres con respaldo operativo. La tabla `amenaza_vigente` es de uso interno para la compresión.

### PR 04 · Cuándo aparece o se retira un aviso

Un mismo tramo puede recibir un aviso por primera corroboración o por confirmación oficial sin subir de nivel. La corroboración exige aportes positivos habilitados, del mismo fenómeno y de raíces distintas. Dos canales de Prefectura comparten origen. La continuidad del episodio se comprueba por jurisdicción, provincia en rutas provinciales, intervalo y distancia. Un cierre identifica sus eventos y exige continuidad física. Para estimaciones se admite por defecto el desplazamiento de un tramo de diez kilómetros.

`alertas_omisiones` conserva la causa de la supresión. La vista `estado_tramos_alerta` verifica cada miembro del aviso y `alertas_con_respuesta` conserva el mensaje original con su respuesta y los IDs de los tramos aún vigentes. Si alguno sale, el aviso pasa a parcial. Una vez retirado o sustituido se consulta en el historial. El plazo administrativo para responder no prolonga una alarma en vivo. Se mantiene la configuración de emisión a 24 horas.

### PR 05 · Qué se puede medir

`registrar_respuesta_alerta` serializa las respuestas por aviso. Conserva una decisión editable, un testimonio y su historial de cambios. Las observaciones de grupos requieren elegir el tramo para atribuir un resultado. Si se desconoce la hora, el campo `observado_desde` permanece vacío. La marca técnica de alta permite encontrar la fila, pero queda fuera del cálculo. `testimonios_a_revisar` identifica antecedentes ambiguos sin destruirlos. Al actualizar, aplicar la migración 150 y pasar juntos a las versiones nuevas de la web e ingesta. Cambió el predicado de unicidad que usa la escritura de impactos.

Las corridas v2 separan estimaciones, avisos emitidos, entregas registradas, decisiones y observaciones situadas. El cálculo usa intervalos cerrados al inicio y abiertos al final. Para afirmar un anticipo, el inicio confirmado debe ser estrictamente posterior al cálculo y caer dentro del horizonte en el mismo tramo. El tiempo de gracia sólo aporta un diagnóstico. Los cierres impuestos por una autoridad, los resultados derivados del mismo hecho y las revisiones posteriores al cálculo salen de la evaluación predictiva. La contraprueba que admite reconstrucciones retroactivas tiene bloqueadas las tasas.

- La precisión se mide sobre estimaciones WATCH o superiores con ventana completa dentro del período. El seguimiento de incidentes admite una estimación anterior al período si todavía cubría su inicio. La evaluación lee el resultado verificado disponible al analizar el histórico. La fecha de carga de una verificación tardía puede ser posterior al incidente.
- Para la utilidad operativa interesa una restricción o algo más grave. Para Brier se evalúa la intransitabilidad, que sólo corresponde al corte total. Un cero exige observación verificada durante la ventana entera. Un lapso parcial, la ausencia de eventos o una consulta fallida quedan sin resolver. El resultado se refiere al subconjunto de estimaciones evaluables. No estima el comportamiento en la red sin observación.
- Las consultas por viaje conservan todas las ventanas que cubren el horario. `alcance_viaje` señala si cada una aplica. La decisión prioriza la más fina y cita cada cierre por su parte, una vez, con límites temporales reales. Un pico fuera de la franja puede requerir revisión. El motor todavía opera por ventanas fijas.
- La retrospectiva limita señales y evaluaciones a lo conocido en la fecha pedida. Para datos anteriores al registro de evaluaciones sólo puede reconstruirse el horizonte escrito. La geometría y los kilómetros corresponden al catálogo de tramos instalado.

La prueba `recorrido.py --respuesta` debe devolver el mismo identificador de impacto después de contestar desde ambos canales. `escenarios.py` incluye los 30 casos iniciales y otros seis controles de intervalos y atribución.

### PR 06 · Consulta territorial

`GET /api/nucleo/situacion` devuelve casos, totales, cobertura y puntos en una sola consulta a PostgreSQL. `ventana=0` muestra partes ya iniciados y revisiones pendientes. Busca respaldo oficial en la evaluación de 6 h. Las demás opciones son 6, 12, 24, 72 y 168 h. Una hora de inicio futura dentro de la ventana sigue siendo futura.

- Usar `provincia`, `zona` del SMN o `area=oeste,sur,este,norte` en grados WGS84. La provincia declarada tiene prioridad sobre la inferida. Un recorte espacial explícito necesita coordenadas. El total sin ubicación indica casos que sólo figuran en la lista. El catálogo en `/catalogo` da nombres e intervalos para centrar el mapa.
- `buscar` admite texto sin acentos y rutas completas, por ejemplo RN 3. También están `nivel`, `clase`, `fenomeno`, `orden`, `pagina` y `caso`. La página tiene 40 registros. Los puntos representan hasta 25.000 casos, incluidas otras páginas. Al seleccionar un punto, se responde con su página. Los identificadores de grupos de tramos describen el cálculo actual y sus integrantes pueden cambiar.
- Los cierres se cuentan por parte. Los cálculos de nivel WATCH o superior se agrupan si coinciden ruta, jurisdicción, provincia, progresivas, fenómeno, evidencia documental, estado y calidad. Además de la continuidad kilométrica se exige una distancia entre geometrías de hasta 1.500 m. El máximo del grupo identifica el tramo de referencia. Los puntos sobre tramos y polígonos son representativos.
- `/capas/{capa}?corte=…` conserva la hora devuelta por la consulta, con su zona y microsegundos. Enviar el valor codificado y renovar la consulta tras una hora. La hora acota las capturas. No congela entre solicitudes los registros que el proveedor corrige en sitio ni los catálogos. Las capas comparten el ámbito geográfico y se pueden consultar aunque la bandeja esté vacía. Informan límites de 4.000 elementos o 25.000 para rutas.

| Capa | Alcance de la lectura |
|---|---|
| `pna`, `rios`, `embalses` | Última lectura útil de siete días en las unidades publicadas. El cero de cada puerto es local |
| `estaciones` | Últimas observaciones de hasta doce horas |
| `pronostico` | Acumulado del horizonte, 6 h en la vista actual. Indica horas con lluvia informada. El motor evalúa picos móviles de 12 y 24 h |
| `focos`, `sismos` | Detecciones en las horas previas, 24 h para la vista actual |
| `fwi`, `smn` | Índice de hoy y avisos por zona desde hoy hasta el tercer día siguiente, en hora argentina |
| `pasos` | Último documento procesable. Las novedades de más de tres días se marcan antiguas |
| `rutas`, `volcanes` | Catálogos instalados. El nivel al cargar un volcán sólo da contexto |

En una instalación nueva la referencia kilométrica predeterminada usa la edición 2025 del [SIG Vial de Vialidad Nacional](https://www.argentina.gob.ar/transporte/vialidad-nacional/sig-vial). Se conserva la edición de las bases anteriores. En el ensayo del 12/12/2026 se cargaron 27.519 postes, 3.706 tramos nacionales y 16.870 provinciales. De los 20.576 tramos, 446 carecían de geometría. FUENTE: Instituto Geográfico Nacional de la República Argentina, [servicios OGC](https://www.ign.gob.ar/NuestrasActividades/InformacionGeoespacial/ServiciosOGC), provincias y rutas provinciales descargadas el 12/12/2026. Estos conteos dependen del catálogo instalado.

`ops/piloto.sql` requiere una base local vacía llamada `observatorio_piloto` y desactiva los conectores en esa base. Para la prueba HTTP cargar primero las provincias con sus subdivisiones y el catálogo de zonas SMN. Ejecutar `docs/auditoria-logica/capas.py` sobre la web recién iniciada con el piloto, dentro de la primera hora. Todas sus incidencias y mediciones son simuladas.

### PR 07 · Empezar una guardia

1. Abrí `/`. Revisá la hora argentina de consulta y el estado de cobertura. **Ahora** indica partes iniciados y revisiones. Las demás opciones incluyen lo anunciado o estimado dentro del plazo. Un cierre futuro se marca programado.
2. Elegí una provincia o buscá una zona por nombre o código del SMN. Desplazar el mapa conserva los filtros. **Filtrar por vista** aplica un rectángulo a la consulta. La bandeja conserva los casos sin punto hasta que se elija un criterio que requiere geometría. **Fuera de vista** permite volver a encuadrarlos.
3. Elegí un caso desde la lista o un marcador. Un número en el mapa reúne casos cercanos. La ficha permite consultar el parte y las fuentes o la evidencia del cálculo. El enlace conserva filtros, selección y capas. Al compartirlo se consulta el estado vigente al abrirlo. Para ver antecedentes está `/feed`. Los enlaces anteriores que indican estado, fecha, evento u otro filtro de partes abren ese listado.
4. En **Capas** activá las series que quieras comparar. Abrir la lista permite consultar fuente, fecha, unidades y campos ausentes. El pronóstico de lluvia suma todo el horizonte. Revisá las horas disponibles antes de compararlo con los picos del motor. El SMN permite recorrer cuatro días de avisos y pasar a los casos de la zona.
5. Cada minuto, con la pestaña visible, se renueva la consulta. Si la actualización falla se advierte que se conserva la anterior. Al cambiar de zona, un fallo evita presentar como válidos los resultados del filtro anterior. Una alerta o una decisión operativa requieren verificación humana.

**Cartografía.** Las líneas de fondo son generalizadas. La red analizada está en la capa Red vial. La portada usa proyección cilíndrica equidistante con escala aproximada en el centro y un fondo local generado de [Natural Earth](https://www.naturalearthdata.com/about/terms-of-use/). Para regenerarlo, colocar los ocho GeoJSON de escala 1:10m de [Natural Earth Vector](https://github.com/nvkelso/natural-earth-vector/tree/master/geojson) en un directorio y ejecutar `ingest/.venv/bin/python ops/cartografia.py DIRECTORIO`. El script valida la edición de cada capa. El mapa de detalle en `/mapa` conserva la base OpenStreetMap.

**Transferencia.** La API sigue respondiendo JSON. El visor admite también `application/gzip` para documentos grandes y envía `X-Version-Capa` al actualizar una capa conocida. Si coinciden las filas completas se devuelve la hora nueva y `sin_cambios`. La revisión sigue consultando PostgreSQL. Ningún almacenamiento HTTP persiste esos resultados.

**Comprobación.** En `web`, ejecutar `node --experimental-strip-types scripts/verificar-territorio.mjs` con Node 22. Una base piloto recién cargada y con el servidor en el puerto 36220 permite ejecutar `python3 docs/auditoria-logica/portada.py --puerto 36220` con Playwright y Chromium en el entorno de pruebas. Recorre escritorio y móvil, simula indisponibilidad de la API y prueba el regreso desde una ficha.

### PR 08 · Decidir y entregar el turno

- **Parte.** Abrí el documento, sus fuentes y sus cambios desde la bandeja. Cuando los partes discrepan, la revisión queda visible hasta resolver la discrepancia en la evidencia. La firma de un operador se conserva aparte. Una publicación posterior puede requerir reabrir el caso.
- **Estimación.** En casos agrupados elegí el tramo. El enlace de vuelta conserva la consulta y ese tramo. Contrastá hora de evaluación, fin del horizonte y límite de vigencia. Si solo hay 24 de 72 horas disponibles para lluvia, las 48 horas restantes están sin medir. Revisá las otras variables por separado y consultá la hora del último dato útil en **Fuentes**.
- **Seguimiento.** Anotá el responsable, qué debe comprobar y, si corresponde, una fecha de próxima revisión en hora argentina. `/seguimiento` permite buscar y filtrar por abiertos, plazo cumplido, cambios o cerrados. Cada anotación conserva la referencia que se estaba examinando. Un parte sigue su identificador y una estimación se sigue por tramo y horizonte, aunque cambie el número del cálculo. El cierre y la reapertura del seguimiento dejan historial. No afectan la transitabilidad.
- **Alertas.** Registrá la decisión y, cuando se conozca el resultado en ruta, el tramo exacto, la fuente y el horario de la observación. Marcá inicio confirmado solo si hay evidencia del comienzo. Se admiten hora desconocida y correcciones. La bitácora del caso y el testimonio de campo tienen funciones distintas.
- **Revisión.** Verificá cada par de hecho y tramo. La muestra incluye casos sin alerta vinculada dentro del catálogo para buscar omisiones. Los hechos ausentes del catálogo quedan fuera. Usá **Métricas** para revisar muestra, exclusiones y versión de la última evaluación guardada. El intervalo entre un aviso y la primera constancia documental es una medida distinta del anticipo de un impacto verificado.

**Concurrencia y alcance.** La migración 152 valida la versión vista al guardar. Si otra guardia se adelantó, consultá el historial y conciliá el contenido. El nombre del responsable es declarado por quien opera la sesión compartida. Hace falta identidad individual antes de usarlo como acreditación de autoría. Ningún cambio programa un envío o un despacho.

**Comprobación.** Los escenarios SQL y Python comprueban apertura, vencimiento, cierre, reapertura, cambio de referencia, conflictos entre operadores, verificación por tramo y separación entre aviso, constancia e impacto. El recorrido web incluye volver a la RN 33 en el segundo tramo y corregir una observación sin duplicar la evidencia.


### PR 09 · Pruebas y preparación del piloto

[Portada de escritorio](operacion/portada.jpg) · [Vista móvil](operacion/movil.jpg) · [Cómo repetir los ensayos](auditoria-logica/reproducir.md)

Las capturas corresponden a la simulación `ops/piloto.sql` en Chromium. En la primera hora aparecen 21 casos en la vista nacional de 24 h. Hay 20 ubicables, dos cierres informados, siete estimaciones y dos casos pendientes de revisión. Las categorías pueden superponerse. En **Ahora** desaparece el cierre programado de la RN 3. En **Santa Fe** se distinguen el conflicto de RN 9 y el cálculo de RN 33 que reúne dos tramos. En **Capas** se pueden contrastar con observaciones cercanas. Las mediciones y los hechos de esa sesión son ficticios.

```bash
# Abrir la sesión local aislada. Para salir, Ctrl+C.
bash ops/piloto-local.sh

# En lugar de mantener la interfaz abierta, ejecutar las comprobaciones y salir.
bash ops/piloto-local.sh --verificar
```

El piloto de un comando reconstruye los límites provinciales desde el mapa esquemático de Natural Earth, con claves `demo-` exclusivas de esa base. El ensayo aparte con cartografía oficial usa las 24 provincias subdivididas del IGN y las 168 zonas del catálogo de SMN. No trasladar ninguna tabla de la simulación a un entorno operativo.

**Resultado local del 12/12/2026.** La suite sobre la base de referencia pasó 2.660 pruebas de aplicación y 38 de auditoría de datos. Se omitió una prueba de cada grupo por faltar hechos con fecha e impactos cerrados. Esas dos se ejecutaron después sobre la simulación con el resultado esperado. Pasaron también los 53 escenarios independientes de aceptación, el ensayo de actualización, la prueba de proyección con 25.000 puntos en cinco tamaños y los recorridos con Chromium. Las cantidades corresponden a esta versión y a estas bases. No indican la precisión del pronóstico.

#### Puesta en marcha

1. **Conservar el punto de partida.** Detener las escrituras mientras se hace la transición. Registrar la revisión de la web, el motor, la edición de la red y la configuración. Crear y verificar una copia con `ops/backup-observatorio.sh` y `ops/verify-backup.sh`. Ensayar `ops/restore-backup.sh` sobre una base de nombre nuevo `restore_…`. Comparar migraciones, tramos, partes y testimonios antes de continuar.
2. **Ensayar sobre la copia.** Integrar la serie en orden. Desde `ingest`, ejecutar `uv sync --frozen`, `uv run cli.py db migrate` y `uv run cli.py db migrate --check`. Se pasa de 139 migraciones, última 145, a 146, última 152. La 150 recupera el vínculo de los testimonios. Examinar los ambiguos en `testimonios_a_revisar` antes de medir desempeño. Mantener el motor y la web en la misma revisión. Los lectores antiguos pueden interpretar mal la vigencia.
3. **Comprobar la geografía.** En una base existente conservar origen, claves, edición y longitud de los tramos. Cambiar una red exige evaluar por separado los enlaces con eventos, exposición, celdas, zonas y amenazas. La comparación de la red IGN con su propia capa permite detectar huecos de procesamiento. Para validar la posición hace falta una referencia independiente.
4. **Comprobar recepción.** Verificar permisos de uso, credenciales, documento más reciente y respuesta útil de cada conector requerido. Inspeccionar **Fuentes** y **Cobertura**. Revisar la extensión temporal de la lluvia y los faltantes, la hora y unidad de mediciones y los casos sin ubicación. Un proveedor con errores o una región sin datos exigen anotarlo al pasar la guardia.
5. **Habilitar la revisión humana.** Con datos del entorno de prueba, ejecutar `uv run cli.py amenazas calcular` y `uv run cli.py alertas evaluar --sin-webhook`. La primera evaluación completa actualiza la vigencia. El segundo comando registra avisos locales. Verificar las consultas de [medir.sql](auditoria-logica/medir.sql), el contraste entre **Ahora** y **24 h**, una corrección, una abstención por cobertura y la apertura y el cierre de un seguimiento. Revisar los distintos tramos de los avisos parciales. Mantener los envíos externos deshabilitados.
6. **Control previo.** Con la aplicación autenticada y la copia de referencia, ejecutar `bash ops/release-check.sh`. Verificar el código de salida, los pasos omitidos de pytest y los 19 HTTP 200 y sus tipos de contenido. El proceso de compilación vuelve a escribir `web/.next`. Usar una copia separada para el servidor de pruebas. Si los recuentos, la vigencia o el historial discrepan, conservar los datos de diagnóstico y corregir antes de cambiar el tráfico.

**Vuelta atrás.** Si falla el cambio, detener los escritores nuevos, conservar el estado fallido para conciliar decisiones y volver a la revisión anterior apuntando a una restauración verificada del respaldo previo. Reconciliar las revisiones registradas desde la copia antes de reabrir la guardia. Evitar deshacer la migración de testimonios a mano. El ensayo local recuperó tanto una base actualizada como la base cartográfica de referencia.

#### Referencia nacional

Secuencia orientativa para una **base recién creada y migrada**, desde `ingest`, con acceso a los proveedores. Los pasos de red y catálogo pueden tardar varios minutos. Conservá el comprobante de cada edición. Estas capas sirven para relacionar documentos con el territorio. Por sí solas no aportan los incidentes ni el pronóstico.

```bash
uv run cli.py corredores sync
uv run cli.py catalogos cargar
uv run cli.py mojones cargar --origen dnv_2025
uv run cli.py red-vial cargar --provinciales-de ign
uv run cli.py provincias cargar
uv run python -m sources.smn.zonas
uv run python -m sources.red_vial.tmda cargar --anio 2025
uv run python -m sources.red_vial.sigvial cargar
uv run cli.py subcuencas cargar
# Comparación para auditoría
uv run cli.py red-vial ign-sombra --cargar --comparar
```

El 12/12/2026 se recibieron 1.381 secciones de [tránsito medio diario anual](../ingest/sources/red_vial/TMDA.md) de SIG Vial. Se asignaron a 3.636 de 3.706 tramos nacionales. Quedaron sin aforo 70 nacionales y 16.870 provinciales. La exposición permanece desconocida donde falta un aforo comparable. El catálogo de precipitación media areal del INA aportó 274 polígonos y 11.460 pares sobre 9.065 tramos. Son recuentos de cobertura geográfica.

**Límites de la prueba externa.** En una instalación de ensayo se procesaron dos documentos públicos de alertas CAP del SMN. El índice web de Prefectura agotó el tiempo de respuesta y la consulta al reporte de Mendoza devolvió HTTP 403. No se validó el acceso autenticado a SINAME. Revisar los [permisos de las fuentes](licencias_fuentes.md) antes de usarlas o redistribuir contenido. La disponibilidad debe volver a medirse en el entorno de destino.

**Antes de automatizar.** En un período definido por el equipo de guardia, conservar pronósticos fechados y contrastarlos con resultados independientes por tramo, fenómeno y ventana. Incluir tramos sin aviso y ausencias de impacto verificadas durante toda la ventana. Reportar el tamaño de muestra, sus exclusiones, falsas alarmas, omisiones, anticipación de inicios confirmados y calibración cuando haya evidencia suficiente. Separar las versiones de reglas y reservar un período posterior para validación. Acordar con los especialistas los umbrales de aceptación y la identidad de cada operador antes de habilitar acciones externas.

### PR 10 · Revisar el uso diario

El [informe de uso](auditoria-logica/uso.md) documenta los fallos, sus pruebas y los límites de la revisión. El piloto incorpora el registro en Argentina desde otra zona horaria, la consulta del documento, la edición con fallos de red, la coincidencia entre páginas y la recuperación del borrador cuando cambia el aviso.

### PR 11 · Capas y lecturas auxiliares

El panel 3D permite verificar qué quedó guardado, qué está visible y qué falló al dibujar. El borrado pide confirmar el nombre de la capa compartida. En una estación sin WebGL2 se mantienen la ficha, la lista, la portada nacional y la carga por datos de ubicación. En Playas, el operador puede buscar por lugar y separar lecturas recientes, antiguas, ausentes y pendientes de verificación.

### PR 12 · Entregas incompletas

La [prueba de recepción](auditoria-logica/entregas.md) sigue el lote desde el índice hasta la ficha de fuente y la evaluación por tramo. Los campos nuevos viven en `detalle_cobertura`. Las corridas históricas conservan sus contadores originales. El detalle se completa en las siguientes entregas y cálculos.

### PR 13 · Del aviso meteorológico a los tramos

Las migraciones 153–155 y las reglas de probabilidad v11 distinguen lluvia, tormenta y crecida del agua constatada sobre la calzada. Se conservan los crudos, las claves, las versiones del evento y las firmas. Después de migrar, comprobar la reclasificación de los casos inequívocos y actualizar los cálculos antes de interpretar una ventana. Las evaluaciones anteriores conservan la versión de reglas que las generó.

En **Métricas**, abrir los partes con horas de emisión inconsistentes. En **Cálculos vinculados al parte**, elegir la ruta, el horizonte y el estado de vigencia. El detalle conserva los filtros al volver. El alcance y las pruebas están en [Avisos](auditoria-logica/avisos.md).

### PR 14 · Consultar el alcance de un aviso

La migración 156 incorpora las áreas CAP a la portada y a la capa del SMN. En **Situación**, buscar una zona o una ruta, abrir el contorno, revisar los documentos coincidentes y consultar los cálculos por ruta. La **Revisión** sigue siendo individual. La [prueba de zonas](auditoria-logica/zonas.md) distingue qué parte de la ubicación proviene del catálogo y qué parte es una referencia visual.

### PR 15 · Informativos por ruta

El [listado de cálculos](auditoria-logica/informativos.md) separa los sectores discontinuos, conserva provincia y progresiva y se puede recorrer por páginas. Permite distinguir el tramo que aporta la mayor estimación del que aporta el mayor riesgo. La exposición y el aforo mostrados con el riesgo corresponden al mismo tramo.

### PR 16 · Evidencia localizada

La migración 157 permite distinguir una señal de la ruta vecina de un hecho en el tramo. En el cálculo hídrico, revisar la fuente y el número de la observación que justifica mantener o levantar la atenuación por puente.

### PR 17 · Revisión de consecuencias

La migración 158 y las reglas 13 aplican la ubicación del hecho al historial. Un parte corregido invalida la versión que se iba a firmar. La ficha distingue los kilómetros cubiertos por cada verificación.

### PR 18 · Ubicación y procedencia en la ficha

La migración 159 agrega una referencia derivada de la red al mapa y a la ficha sin alterar el documento. El recorrido de pantallas se adapta a los identificadores de la base de ensayo.

### PR 19 · Control de la entrega

Una redirección al inicio de sesión, una respuesta HTML en una API o un servidor con error dejan el control en rojo. Sin servidor o en modo rápido, el control queda incompleto. La [verificación de copias](BACKUP.md#verificar) detecta datos truncados aunque el índice se lea correctamente.

## Comprobación integrada del 12 de diciembre de 2026

| Prueba | Resultado local |
|---|---|
| `bash ops/release-check.sh` con PostgreSQL 17 y servidor autenticado | 2.733 pruebas de aplicación y 39 de auditoría de datos, sin omisiones. Migraciones, compilación, lint y conservación de 25.000 puntos en cinco tamaños. 14 páginas HTML y 5 consultas JSON respondieron HTTP 200 |
| `bash ops/piloto-local.sh --verificar` | Actualización desde 145 y base nueva hasta 159, 59 escenarios de aceptación, pruebas de entrega y recorridos de operación con datos simulados |
| [Recorrido en Chromium](auditoria-logica/uso.md) | 168 visitas al piloto y 21 sin datos. Cero fallos inesperados. 84 controles de axe sobre el piloto y 30 adicionales sobre zonas, informativos y la ficha de puente sin infracciones detectadas |
| [Restauración aislada](BACKUP.md) | 1.315 entradas en el índice. Coincidieron los recuentos y las huellas de comparación de 20.576 tramos, 123 puentes, 230 crudos, 230 observaciones, 230 eventos, 183.278 cálculos históricos y 546.138 vínculos de evidencia. La consulta de 24 h devolvió los mismos 150 casos y 55 coincidencias en las dos bases |
| `python3 docs/auditoria-logica/control_previo.py` | Seis escenarios con procesos simulados. Aprobación completa, falta de conexión, redirección al login, error del servidor, HTML en una API y modo rápido |

Las pruebas del respaldo requieren un cliente que lea el formato de PostgreSQL 17. En el entorno de ensayo se indicó la herramienta 17 de forma temporal porque el cliente 16 del sistema rechazaba la cabecera. La copia y la restauración se hicieron en bases desechables. Para probar el tablero con ejemplos, usar [el piloto local](../README.md#probar-la-guardia-en-local).

La serie está preparada para revisión en orden. La prueba de una fuente parcial, las simulaciones y la restauración no certifican la precisión predictiva. Siguen pendientes la validación con datos de campo independientes y la prueba de las fuentes autenticadas en el entorno de destino. Las decisiones siguen a cargo del especialista.


### PR 20 · Ensayo con datos reales y acceso HTTPS

El 12/12/2026 se activó un [perfil de guardia supervisada](guardia-online.md) con base propia. El primer ciclo y la siguiente actualización programada conservaron 305 documentos CAP del SMN. Hubo 292 observaciones válidas en cuanto al intervalo y 13 XML con vencimiento anterior al inicio. Esos 13 se conservan en la cola de revisión de lectura. En 288 de las 292 observaciones, la emisión declarada era posterior a la captura. La fecha original queda visible en Partes y se excluye de la métrica de anticipación. Las próximas entregas pueden cambiar estos recuentos.

En la primera ejecución del motor se habían atribuido cierres de pasos a rutas vecinas sólo por proximidad. La migración 160 conserva los partes, pero exige una ruta identificada o continuidad terrestre documentada para usar el cruce en el cálculo por geometría. Con las reglas 14 quedaron retirados diez avisos del primer cálculo y dos siguieron vigentes. La auditoría conserva los registros anteriores. El resultado depende del catálogo de pasos disponible. Los accesos con continuidad desconocida requieren revisión del especialista.

El control desde la dirección pública incluyó inicio y cierre de sesión desde Chromium, rechazo de la API sin sesión, las 14 páginas, 5 consultas JSON, la ficha, el mapa y los filtros de tiempo y provincia en móvil. El alta manual y la recuperación del seguimiento se probaron en la restauración aislada con el rol de la web. El acceso al tablero acredita conectividad y funcionamiento de la sesión. La precisión predictiva sigue pendiente de validación con evidencia independiente.
