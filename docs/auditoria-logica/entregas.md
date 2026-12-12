# Cuando el proveedor no entrega el lote completo

## Incidente y reproducción del 12 de diciembre de 2026

El índice público del SMN anunció 319 enlaces. En una base de ensayo entraron 230 XML y el servidor empezó a responder HTTP 429. Al interrumpir la ejecución, el proceso guardó `ok` y escribió «nuevos bajados: 319». La nota contaba candidatos. Las tablas de documentos, observaciones y eventos tenían 230 filas cada una. La corrida original se conservó como estaba.

Se repitió la descarga sobre otra base, sin más consultas al SMN. Se usaron los 230 XML recibidos y un índice reconstruido con 89 enlaces de prueba adicionales. El proveedor simulado respondió 429 con `Retry-After` de una hora en el pedido 231. Fue la última petición del lote.

| Punto de control | Resultado de la repetición |
|---|---|
| Proceso y ficha de fuente | Entrega parcial, pausa solicitada, 230 de 319 recibidos, 1 fallido, 88 pendientes |
| Evaluación de 24 h | 13.039 de 20.576 tramos evaluados. Los 12.218 con señal conservaron el motivo `entrega_parcial` |
| Consulta en Chromium, 390 px | El mapa informa 12.218 tramos con datos parciales. La ficha del cálculo identifica `smn_cap` y la entrega incompleta |

La reconstrucción reproduce la cantidad anunciada y una interrupción controlada. Se desconoce el contenido de los archivos que faltaron. Los registros de evidencia de los cinco horizontes pueden referirse a un mismo documento. Estos recuentos no miden aciertos, incidentes viales ni independencia entre avisos.

## Qué comprobar en guardia

- Revisar la entrega y los tiempos de la fuente. El total de documentos previstos cuenta enlaces únicos nuevos de los índices leídos. Los ya guardados, duplicados y marcadores válidos de índice vacío quedan fuera de ese total. Con un índice caído se desconoce el total completo.
- «Descargas fallidas» cuenta documentos pedidos sin éxito. «Por descargar» incluye lo pendiente cuando se interrumpió el proceso. Los documentos recibidos pueden tener un fallo de lectura o carecer de observaciones aprovechables.
- La pausa de servidor acepta segundos y fecha HTTP. Los clientes por lote configurados para detenerse con 429 suspenden la entrega. Con una espera explícita, tanto la ejecución manual de esa fuente como el proceso periódico respetan la pausa registrada. Sin fecha del proveedor se conserva la cadencia configurada. Una pausa de otra fuente es independiente.
- Las corridas interrumpidas con `KeyboardInterrupt` o `SystemExit` quedan parciales si se confirmó algún documento y con error en otro caso. La transacción a medias se revierte. Ante pérdida de conexión o terminación forzada sin ejecutar el cierre, mirar «Sin cerrar». La prueba en seco sin consumo no deja una corrida. Si consumió LLM, el registro de costo conserva el estado.
- Los registros anteriores se leen sin reconstruir cifras que se desconocen. Una corrida incompleta evita el cierre de eventos por ausencia. La marca de cobertura viaja al cálculo sin cambiar el nivel asignado por las reglas.

## Alcance del barrido

Se revisaron los generadores de `sources/*/fuente.py` que capturaban errores sin propagarlos. Se encontraron 11 módulos con ese patrón.

| Fuentes | Tratamiento |
|---|---|
| `smn_cap`, `shn` | Índices y documentos por separado. XML ilegible, fallo de transporte y aviso vacío tienen resultados distintos. Los avisos de corto plazo se piden antes del lote general |
| `ana`, `dmh_py`, `ina_pronostico`, `pna_web` histórico, `aparcaderos` | La falta de una estación, serie, puerto o capa queda registrada aunque los demás respondan |
| `medios` | Los índices fallidos afectan la entrega. Se mantienen los otros medios, que tienen proveedores independientes |
| `smn_acp` | Una pausa o un fallo de acceso al consultar los metadatos detiene la siguiente petición. La fecha opcional ausente permite continuar |
| `tomtom`, `vialidad_nacional` | El conteo preliminar es informativo. El procesamiento posterior valida el documento. Se controla adicionalmente el recorte por cuota en TomTom |

Se revisaron además los cinco conectores de ingesta con reserva explícita de llamadas (`tomtom`, `clima`, `inundacion`, `clima_ensemble` y `calidad_aire`). Se distingue una consulta condicional que no se necesitaba de una cuota agotada. En SINAME, tanto al obtener el token como al pedir una capa, los errores de red, formato y proveedor se distinguen de credenciales rechazadas. `fwi` solo cambia a la vía autenticada ante un problema de acceso. Los comandos de carga histórica y elevación fuera del proceso de ingesta conservan su política de reintentos.

## Cómo repetir la prueba

Desde la raíz, `bash ops/piloto-local.sh --verificar` ejecuta [las pruebas de interrupciones y pausas](../../ingest/tests/test_entregas.py). Después del recorrido de guardia en `observatorio_e2e`, [proveedor.py](proveedor.py) entrega una muestra CAP local, un enlace repetido, un 429 y un documento pendiente. [turno.py](turno.py) comprueba los datos visibles a 390 y 1.366 px. No se necesitan credenciales de los organismos ni acceso a sus redes para este ensayo.
