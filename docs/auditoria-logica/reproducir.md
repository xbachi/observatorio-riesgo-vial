# Cómo reproducir la revisión

[Volver al informe](README.md)

## Verificar la serie completa en local

Desde la raíz, con los [requisitos del piloto](../../README.md#probar-la-guardia-en-local), `python3` con Playwright y su Chromium instalado. Para instalar el cliente de prueba sin tocar las dependencias de la aplicación se puede usar un entorno virtual aparte.

```bash
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install playwright
python3 -m playwright install chromium
bash ops/piloto-local.sh --verificar
```

El comando comprueba el puerto local, prepara la web de producción en un directorio temporal y usa cuatro bases en un PostgreSQL 17 con PostGIS descartable. No se conectan fuentes operativas, no se envían avisos ni se inicia el programador. Termina con código distinto de cero ante un fallo. El detalle de las etapas fallidas sale por la consola.

| Base | Prueba | Qué debe ocurrir |
|---|---|---|
| `observatorio_actualizacion` | [actualizacion.py](actualizacion.py) | Se aplican 139 migraciones hasta la 145, se reproducen respuestas antiguas, se aplican las migraciones restantes y se vuelve a intentar. La corrección reutiliza la evidencia. |
| `observatorio_auditoria` | [escenarios.py](escenarios.py) | 59 casos de aceptación. Incluye la vigencia, las contradicciones, las señales de clima y ríos, los avisos, el histórico y el seguimiento por tramo. |
| `observatorio_e2e` | [recorrido.py](recorrido.py), [turno.py](turno.py), [medir.sql](medir.sql), [proveedor.py](proveedor.py), [avisos.py](avisos.py), [informativos.py](informativos.py) y [puentes.py](puentes.py) | De los documentos locales de Rutas RA y de clima a la normalización, el motor, la API, la ficha y la respuesta. Un registro manual entre web y Python. Cero anticipos atribuibles a una observación sin hora. Dos CAP de la misma zona, selección por día y vuelta del cálculo con la ruta elegida. Rutas homónimas, huecos, máximos de riesgo y probabilidad y progresivas aproximadas. Parte de puente sin coordenadas y enlace al respaldo. |
| `observatorio_piloto` | Dos controles de integridad, [capas.py](capas.py), [portada.py](portada.py), [turno.py](turno.py) y [uso.py](uso.py) | 21 casos en 24 h, 20 ubicables, 12 capas, selección y filtros en 1440 × 920 y 390 × 844. Ediciones concurrentes, vencimientos, reintentos, historial y paginación con 23 avisos y 102 partes. El ensayo final añade 205 partes a la misma hora y comprueba la carga a 320 px, versiones y fallos de sesión. |

La prueba usa el código de ingestión desde el documento, las vistas y disparadores de Postgres, Next.js y Chromium. Las medidas hidrológicas y de visibilidad de los escenarios se insertan en tablas de prueba. Las demostraciones de interfaz y los ensayos de actualización usan datos controlados. La suite sobre la red nacional, la comprobación de proveedores y la recuperación de una copia de respaldo se ejecutan por separado. Ver los [resultados y límites](../plan-operacion.md#puesta-en-marcha).

El [ensayo de avisos](avisos.md) comprueba las horas, los impactos y la paginación de los cálculos. El [informe de uso](uso.md) incluye el recorrido adicional sin escrituras, las dimensiones y los resultados de accesibilidad.

## Resultados de referencia

| Prueba | Resultado en f66e74b |
|---|---|
| Migraciones en PostgreSQL 17 y PostGIS | 139 aplicadas, última 145 |
| Suite existente con `ops/demo.sql` y corredores sincronizados | 2.560 pasaron, 6 fallaron, 33 omitidas, 39 excluidas por configuración |
| Casos específicos de esta revisión | 30 ejecutados, 8 pasaron y 22 incumplieron el comportamiento propuesto |
| Web local con Next.js y Chromium | Se consultaron el feed, los dos modos del mapa, el listado y el detalle de amenazas, ficha del evento, fuentes, cobertura, revisión, métricas y resumen. Se guardó la respuesta desde el navegador |
| Controles SQL | Probados en la base vacía, la demo con un tramo antiguo y la base del recorrido |

Los seis fallos de la suite existente corresponden a tres pruebas de red que requieren mojones, una de intersección del polígono SMN y dos de rutas de Córdoba que faltan en la demo. La muestra solo incluye dos tramos. Hace falta la red de referencia para resolver esas seis comprobaciones. La suite por defecto excluye la marca `auditoria`. Los 22 fallos de aceptación incluyen variantes de una misma causa y criterios de producto que se proponen para revisión. No equivalen a 22 defectos independientes ni miden la precisión real.

## Ejecución por etapas para depurar

Desde la raíz del proyecto con sus dependencias instaladas, usar PostgreSQL con PostGIS en un puerto local aislado y dos bases desechables recién creadas. Los ejemplos usan el puerto local 55432 y la autenticación local configurada en el equipo. Ajustar el puerto al entorno. Evitar cualquier proceso programado sobre esas bases.

```bash
export ENTORNO=development PYTHON_DOTENV_DISABLED=1
export URL_CASOS=postgresql://127.0.0.1:55432/observatorio_auditoria
export URL_E2E=postgresql://127.0.0.1:55432/observatorio_e2e
cd ingest
uv sync --frozen
DATABASE_URL="$URL_CASOS" .venv/bin/python cli.py db migrate
DATABASE_URL="$URL_E2E" .venv/bin/python cli.py db migrate
```

### 1. Casos de aceptación

Desde `ingest`, con la base sin red ni eventos. El archivo queda fuera de las pruebas habituales. Cada caso que inserta datos revierte sus filas. Las secuencias de identificadores pueden avanzar.

```bash
DATABASE_URL="$URL_CASOS" .venv/bin/python -m pytest -q --tb=short --show-capture=no ../docs/auditoria-logica/escenarios.py
```

Los controles incluyen un cierre dentro del trayecto, el segundo corte una vez vencido el silencio, un pronóstico sin corroboración, una corroboración del mismo fenómeno, una observación negativa de ventana completa, lluvia medida de 0 y 120 mm y procedencia conocida de clima. Una diferencia con el resultado esperado hace fallar la prueba.

Las [pruebas de entregas](entregas.md) usan las mismas bases. El piloto ejecuta `tests/test_entregas.py` y comprueba la ficha de una fuente interrumpida por el proveedor.

### 2. Recorrido de los documentos al navegador

Levantar la web en otra terminal desde la raíz con la misma variable `URL_E2E`. Usar el repositorio de datos real de la app conectado a la base sintética. El acceso sin autenticación de este ejemplo se limita a la interfaz local de desarrollo.

```bash
cd web
export DATABASE_URL="${URL_E2E:?Definir URL_E2E}" ENTORNO=development OBSERVATORIO_SIN_AUTH=1 NEXT_TELEMETRY_DISABLED=1
corepack pnpm install --frozen-lockfile
corepack pnpm build
corepack pnpm start -H 127.0.0.1 -p 36219
```

Desde `ingest`, ejecutar una vez sobre la base vacía. El recorrido deja filas para inspeccionarlas. Antes de editar comprueba que la API devuelve la marca aleatoria de la observación recién creada.

```bash
DATABASE_URL="$URL_E2E" PYTHONPATH=. .venv/bin/python ../docs/auditoria-logica/recorrido.py
```

El guion crea dos tramos, una zona y una celda. Prueba duplicación, edición, cambio de parte, reaparición de un documento anterior, descarte, reingreso, tiempo agotado, JSON inválido y respuesta vacía. Usa `alertas.evaluar(enviar=False)`. Imprime el estado del evento, los tipos originales, los avisos, la API y el texto de la ficha. Las cantidades de horas pueden cambiar si la prueba atraviesa un cambio de hora.

### 3. Respuesta de un experto

Con el mismo servidor y la misma base, ejecutar una vez desde `ingest`. Usar el intérprete con Playwright para el primer paso y el entorno de ingestión para el segundo. El servidor debe conservar la incidencia creada en el paso anterior.

```bash
DATABASE_URL="$URL_E2E" python3 ../docs/auditoria-logica/turno.py recorrido
DATABASE_URL="$URL_E2E" PYTHONPATH=. .venv/bin/python ../docs/auditoria-logica/recorrido.py --respuesta
```

El navegador elige el aviso histórico de RN 9, registra responsable, decisión, tramo, fenómeno y evidencia sin hora conocida. Comprueba el historial y reabre el parte ante una novedad. Python vuelve a guardar la respuesta en una transacción que revierte al final. Verifica que hay un solo testimonio y que la falta de hora impide dar crédito al modelo. El detalle es un objeto JSON incluso al cambiar de canal.

### 4. Estado viejo y ausencia de avisos

Este ejemplo inserta una salida antigua de motor. Ejecutarlo exclusivamente en una base desechable y sin corridas concurrentes.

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

Comparar `/amenazas?ventana=24`, `/api/nucleo/amenazas?ventana=24`, `/api/nucleo/instantanea` y la vista `amenazas_vigentes`. La RN 99 debe quedar fuera de las consultas en vivo aunque siga en el histórico de `amenazas`. El número de avisos pendientes puede diferir del de tramos en vigilancia.

## Diagnóstico sobre una copia representativa

Usar [medir.sql](medir.sql) desde la raíz. El guion abre una transacción de solo lectura y limita cada consulta a 20 segundos. Las vistas y agregaciones pueden tener coste en una base grande. El ejemplo apunta a la base local del recorrido.

```bash
psql -X -d "${URL_E2E:?Definir URL_E2E}" -f docs/auditoria-logica/medir.sql
```

1. Compara el último intento, el último éxito técnico y la última observación. En fuentes de series, consultar la tabla específica. Un cero puede ser una respuesta válida.
2. Cuenta horas futuras con precipitación disponible por celda vinculada. No mide la cobertura de hidrología ni de las demás variables.
3. Distingue la fecha del último cambio, su horizonte original y las reevaluaciones. Agrupa la vigencia real por ventana.
4. Selecciona hasta cien cierres que necesitan inspección. Una observación enlazada puede ser solo una de varias. Comprobar el resto antes de declarar un falso cierre.
5. Contrasta cada tramo de los avisos de siete días, muestra causas de omisión y separa las excepciones del tramo líder. Un aviso parcial puede aparecer en más de un grupo.
6. Revisa la estructura de los testimonios, la fecha de inicio, el tramo confirmado y los posibles duplicados.
7. Cuenta los seguimientos abiertos, vencidos o cuya referencia cambió. Ninguna consulta corrige ni elimina filas.

## Alcance pendiente

La prueba de dos operadores reproduce conflictos de versión. Queda por medir la carga concurrente sostenida y el desempeño predictivo con una serie representativa de incidentes y ausencias confirmadas. Falta observar ciclos completos de cada conector con los accesos del entorno de destino y validar la guardia con especialistas. La prueba web bloquea las teselas de OpenStreetMap. No se evaluó la entrega de mensajes ni se desplegó la aplicación.
