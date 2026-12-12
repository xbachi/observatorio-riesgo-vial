# Cómo reproducir la revisión

[Volver al informe](README.md)

Las pruebas usan datos ficticios. El cliente web, los conectores a partir del documento, los cálculos, las vistas, las revisiones, los disparadores de Postgres y el guardado del formulario se ejecutaron con el código del repositorio. La entrada externa de Rutas RA y de clima se sustituyó por documentos locales. Se probó la lógica de selección del motor con series de Prefectura y visibilidad insertadas en tablas de prueba. Se revisó el programador por código. No se conectaron proveedores ni se enviaron avisos.

Los guiones evolucionan con cada corrección y comprueban las nuevas garantías. Para consultar los resultados anteriores al cambio, usar la tabla de referencia y el informe de la auditoría.

## Resultados de referencia

| Prueba | Resultado en f66e74b |
|---|---|
| Migraciones en PostgreSQL 17 y PostGIS | 139 aplicadas, última 145 |
| Suite existente con `ops/demo.sql` y corredores sincronizados | 2.560 pasaron, 6 fallaron, 33 omitidas, 39 excluidas por configuración |
| Casos específicos de esta revisión | 30 ejecutados, 8 pasaron y 22 incumplieron el comportamiento propuesto |
| Web local con Next.js y Chromium | Se consultaron el feed, los dos modos del mapa, el listado y el detalle de amenazas, ficha del evento, fuentes, cobertura, revisión, métricas y resumen. Se guardó la respuesta desde el navegador |
| Controles SQL | Probados en la base vacía, la demo con un tramo antiguo y la base del recorrido |

Los seis fallos de la suite existente corresponden a tres pruebas de red que requieren mojones, una de intersección del polígono SMN y dos de rutas de Córdoba que faltan en la demo. La muestra solo incluye dos tramos. Hace falta la red de referencia para resolver esas seis comprobaciones. La suite por defecto excluye la marca `auditoria`. Los 22 fallos de aceptación incluyen variantes de una misma causa y criterios de producto que se proponen para revisión. No equivalen a 22 defectos independientes ni miden la precisión real.

## Preparación

Desde la raíz del proyecto con sus dependencias instaladas, usar PostgreSQL con PostGIS en un puerto local aislado y dos bases desechables recién creadas. Los ejemplos usan el puerto local 55432 y la autenticación local configurada en el equipo. Ajustar el puerto al entorno. Evitar cualquier proceso programado sobre esas bases.

```bash
export ENTORNO=development
export URL_CASOS=postgresql://127.0.0.1:55432/observatorio_auditoria
export URL_E2E=postgresql://127.0.0.1:55432/observatorio_e2e
cd ingest
DATABASE_URL="$URL_CASOS" .venv/bin/python cli.py db migrate
DATABASE_URL="$URL_E2E" .venv/bin/python cli.py db migrate
```

### 1. Casos de aceptación

Desde `ingest`, con la base sin red ni eventos. El archivo queda fuera de las pruebas habituales. Cada caso que inserta datos revierte sus filas. Las secuencias de identificadores pueden avanzar.

```bash
DATABASE_URL="$URL_CASOS" .venv/bin/python -m pytest -q --tb=short --show-capture=no ../docs/auditoria-logica/escenarios.py
```

Los controles incluyen un cierre dentro del trayecto, el segundo corte una vez vencido el silencio, un pronóstico sin corroboración, una corroboración del mismo fenómeno, una observación negativa de ventana completa, lluvia medida de 0 y 120 mm y procedencia conocida de clima. Las aserciones fallidas muestran la diferencia entre el comportamiento propuesto y el actual.

### 2. Recorrido de los documentos al navegador

Levantar la web en otra terminal desde la raíz con la misma variable `URL_E2E`. Usar el repositorio de datos real de la app conectado a la base sintética. El acceso sin autenticación de este ejemplo se limita a la interfaz local de desarrollo.

```bash
cd web
DATABASE_URL="${URL_E2E:?Definir URL_E2E}" ENTORNO=development OBSERVATORIO_SIN_AUTH=1 NEXT_TELEMETRY_DISABLED=1 pnpm dev -H 127.0.0.1 -p 36219
```

Desde `ingest`, ejecutar una vez sobre la base vacía. El recorrido deja filas para inspeccionarlas. Antes de editar comprueba que la API devuelve la marca aleatoria de la observación recién creada.

```bash
DATABASE_URL="$URL_E2E" PYTHONPATH=. .venv/bin/python ../docs/auditoria-logica/recorrido.py
```

El guion crea dos tramos, una zona y una celda. Prueba duplicación, edición, cambio de parte, reaparición de un documento anterior, descarte, reingreso, tiempo agotado, JSON inválido y respuesta vacía. Usa `alertas.evaluar(enviar=False)`. Imprime el estado del evento, los tipos originales, los avisos, la API y el texto de la ficha. Las cantidades de horas pueden cambiar si la prueba atraviesa un cambio de hora.

### 3. Respuesta de un experto

En la aplicación local abrir `/amenazas?ventana=24`. En el aviso RN9 elegir «Demoré la salida», esperar la confirmación y elegir «Corte total». Es una respuesta ficticia para verificar el guardado. Recargar y comprobar los contadores. Antes de que transcurra una hora desde el recorrido, ejecutar desde `ingest` lo siguiente.

```bash
DATABASE_URL="$URL_E2E" PYTHONPATH=. .venv/bin/python ../docs/auditoria-logica/recorrido.py --respuesta
```

El control lee el resultado web, vuelve a guardar por Python y ejecuta el análisis histórico en la misma transacción. Revierte ese segundo guardado. En dos ejecuciones la hora se truncó en 526 y 806 microsegundos. Si el instante original cae en un milisegundo exacto puede no haber duplicación. La prueba cubre la diferencia de canales. No se debe usar esta muestra para calcular tasas.

### 4. Estado viejo y ausencia de avisos

Para probar el retraso de un tramo, este ejemplo inserta solo una salida antigua de motor. Ejecutarlo exclusivamente en una base de prueba. Sobre la demo recién creada también reproduce la frase de ausencia de alertas junto a tramos WATCH y WARNING. Sobre el recorrido completo ya hay un aviso RN9.

```sql
WITH tramo AS (
  INSERT INTO red_vial (ruta,km_desde,km_hasta,provincia,origen,geom)
  VALUES ('RN99',120,130,'Santa Fe','prueba','SRID=4326;LINESTRING(-61 -33,-61.1 -33)')
  RETURNING id
)
INSERT INTO amenazas (tramo_id,ventana_horas,calculado_en,desde,hasta,estado,
                      probabilidad,forzada_por_cierre,version_reglas)
SELECT id,24,now()-interval '36 h',now()-interval '36 h',now()-interval '12 h',
       'CRITICAL',1,true,'prueba' FROM tramo;
```

Comparar `/amenazas?ventana=24`, `/api/nucleo/amenazas?ventana=24`, `/api/nucleo/instantanea` y la vista `amenazas_vigentes`. La prueba simula una fila que quedó atrás. No determina cuántos tramos reales tienen ese problema.

## Diagnóstico sobre una copia representativa

Usar [medir.sql](medir.sql) desde la raíz. El guion abre una transacción de solo lectura y limita cada consulta a 20 segundos. Las vistas y agregaciones pueden tener coste en una base grande. El ejemplo apunta a la base local del recorrido.

```bash
psql -X -d "${URL_E2E:?Definir URL_E2E}" -f docs/auditoria-logica/medir.sql
```

1. Compara el último intento, el último éxito técnico y la última observación. En fuentes de series, consultar la tabla específica. Un cero puede ser una respuesta válida.
2. Cuenta horas futuras con precipitación disponible por celda vinculada. No mide la cobertura de hidrología ni de las demás variables.
3. Contrasta las últimas corridas globales con la edad del último cambio por tramo. Un período sin escrituras requiere revisar el registro de evaluaciones.
4. Selecciona hasta cien cierres que necesitan inspección. Una observación enlazada puede ser solo una de varias. Comprobar el resto antes de declarar un falso cierre.
5. Contrasta avisos vigentes con el tramo líder. Cuando un aviso agrupa varios tramos hay que comprobarlos todos.
6. Revisa la estructura de los testimonios y las coincidencias temporales. Ninguna consulta corrige ni elimina filas.

## Alcance pendiente

Faltan una copia representativa con historial y datos de referencia, la observación de ciclos reales de cada conector, las pruebas de volumen y concurrencia y una evaluación con expertos. El navegador se probó en local, con solicitudes externas bloqueadas. No se evaluó la disponibilidad de teselas externas, la entrega de mensajes o una operación nacional en vivo.
