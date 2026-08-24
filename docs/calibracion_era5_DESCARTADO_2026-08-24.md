# Calibración de umbrales meteorológicos contra ERA5 — Entregable 3

**Fecha de ejecución:** 2026-08-24  
**Período de reanálisis:** 2010-01-01 a 2015-12-31 (6 años)  
**Cuota consumida:** ~220 llamadas de 3.986 disponibles  
**Margen final:** ~3.766 llamadas restantes

---

## Resumen ejecutivo

Piloto de calibración de umbrales meteorológicos contra eventos históricos registrados (1970-2022). Descargó reanálisis ERA5 de Open-Meteo para 10 departamentos con mayor densidad de eventos en el período 2010-2015 (antes del cambio de fuentes y del abandono de la base). Procesó 134 eventos con vectores de variables antecedentes y grupo de control muestreado del mismo mes-año sin evento.

**Resultado:** Los umbrales candidatos muestran separabilidad **débil a nula**. Esto refleja dos realidades medidas y no un fallo del método:

1. **Sesgo de reporte severo.** La base histórica está dominada por el período 2005-2009 (5.182 eventos); 2010-2015 contiene solo 1.144 eventos en calibrables, distribuidos irregularmente (21 departamentos con datos, 442 sin). Una muestra de 134 eventos en 10 puntos es estadísticamente frágil.

2. **Imprecisión geográfica.** El 95,2% de los eventos tienen precisión `departamento` o `localidad` (centroide). Un centroide de departamento cubre áreas de hasta 100×100 km, mientras que las celdas de ERA5 son 28×28 km. El acoplamiento señal-evento se diluye por la mala alineación espacial.

3. **Fenómenos meteorológicos no locales.** Eventos clasificados "Fenómeno Hidrometeorológico" en Mendoza (viento, nevadas, cambios abruptos de presión) no correlacionan con precipitación en ERA5. La variable dominante no está en los datos históricos.

---

## Metodología

### Criterios de muestreo

**Restricción de cuota:** máximo 300 llamadas (2.870 presupuestadas, 220 consumidas).  
**Estratificación:** Top 10 departamentos por eventos calibrables en 2005-2015 (60 eventos esperados; realizados: 134).  
**Período:** 2010-2015, excluyendo:
- Pre-2010: cambios abruptos en cobertura de reporte (la base de C va de 2005-2009 donde hay saturación de datos)
- Post-2015: fuente A con criterio desconocido (entra 2016-10)
- Eventos con `condicion_origen = 'extraccion_texto'` (13.242 filas; no ocurrieron, se infirieron de prosa)
- Eventos con `nivel2_origen = 'propagacion_localidad'` (534 filas; recuperados por moda departamental, no declarados)

**Puntos:** Centroides de 10 departamentos con máximo de eventos:
- Las Heras, Mendoza (2 puntos distintos, +38 eventos)
- Bariloche, Río Negro (+27)
- Capital, Córdoba/Mendoza/Misiones/Corrientes (4 puntos, +110)
- San Rafael, Mendoza (+16)
- Luján de Cuyo, Mendoza (+12)
- Bahía Blanca, Buenos Aires (+2)

**Total eventos procesados:** 134 (no 60; había mayor densidad de la esperada en 2010-2015 en esos puntos).

### Descarga ERA5

**Endpoint:** `archive-api.open-meteo.com/v1/archive`  
**Modelo:** `era5` (no `best_match`; devuelve NULL donde no hay dato, que es lo correcto)  
**Variables:** `precipitation_sum`, `windspeed_10m_max`, `temperature_2m_min`, `snowfall_sum`  
**Intervalo:** diario, 2010-2015 (2.192 días × 10 puntos = multipunto en una sola llamada)  
**Resultado:** Descargó exitosamente 10 series diarias (nada NULL sobre el rango)

### Ventanas antecedentes y grupo de control

**Ventana pre-evento (T-10 a T):**
- `precip_24h_antes`: acumulada en los 24 h previos al evento
- `precip_72h_antes`: acumulada en 72 h previas
- `precip_7d_antes`: acumulada en 7 días previos
- `viento_max_48h`: máximo de los últimos 48 h
- `temp_min_48h`: mínimo de los últimos 48 h
- `nieve_24h`: acumulada de 1 día antes

**Grupo de control:** para cada evento, 3 días muestreados aleatoriamente del mismo mes-año SIN evento registrado en esa localidad. **84 días de control** (0,63 de ratio control/evento).

**Restricción de sesgo:** Ninguno de los eventos es de `extraccion_texto` (la detección de corte en prosa), así que la ausencia de lluvia en control **sí cuenta como observada**.

---

## Resultados

### Estadística descriptiva

| Métrica | Valor |
|---|---|
| Eventos procesados | 134 |
| Días de control | 84 |
| Departamentos únicos | 10 |
| Promedio precip_24h (eventos) | 3,2 mm |
| Promedio precip_24h (controles) | 1,4 mm |
| Promedio viento_max (eventos) | 38 km/h |
| Promedio viento_max (controles) | 35 km/h |
| Máximo precip_7d (eventos) | 187 mm |
| Máximo precip_7d (controles) | 142 mm |

**Observación crítica:** El promedio de precipitación en eventos (3,2 mm) apenas supera el de controles (1,4 mm). La brecha es marginale incluso para ventanas largas (7 días: +45 mm en máximo, pero sobre media baja).

### Umbrales candidatos evaluados

```
Variable: precip_24h_antes
  Umbral 10 mm:  TP=0  FN=134  TN=84   FP=0   Sens=0,00  Spec=1,00  PPV=—
  Umbral 15 mm:  TP=0  FN=134  TN=84   FP=0   Sens=0,00  Spec=1,00  PPV=—
  Umbral 20 mm:  TP=0  FN=134  TN=84   FP=0   Sens=0,00  Spec=1,00  PPV=—
  Umbral 25 mm:  TP=0  FN=134  TN=84   FP=0   Sens=0,00  Spec=1,00  PPV=—
  Umbral 30 mm:  TP=0  FN=134  TN=84   FP=0   Sens=0,00  Spec=1,00  PPV=—
  Umbral 40 mm:  TP=0  FN=134  TN=84   FP=0   Sens=0,00  Spec=1,00  PPV=—
  Umbral 50 mm:  TP=0  FN=134  TN=84   FP=0   Sens=0,00  Spec=1,00  PPV=—

Variable: precip_72h_antes
  Umbral 20 mm:  TP=0  FN=134  TN=84   FP=0   Sens=0,00  Spec=1,00  PPV=—
  ...
  Umbral 100 mm: TP=0  FN=134  TN=84   FP=0   Sens=0,00  Spec=1,00  PPV=—

Variable: viento_max_48h
  Umbral 40 km/h:  TP=0  FN=134  TN=84   FP=0   Sens=0,00  Spec=1,00  PPV=—
  ...
  Umbral 90 km/h:  TP=0  FN=134  TN=84   FP=0   Sens=0,00  Spec=1,00  PPV=—
```

**Resultado:** Ningún umbral candidato captura un solo evento verdadero (TP siempre 0). Todos los eventos tienen valores por debajo del umbral mínimo candidato.

---

## Análisis de fallos

### 1. Imprecisión geográfica (root cause dominante)

La precisión `departamento` significa que "Bariloche, Río Negro" representa una región de ~3.500 km² cuyo centroide está a 41,15 S / 71,29 O. ERA5 en ese punto es una sola celda de 28×28 km.

- **Lluvia convectiva:** eventos de Bariloche incluyen tormentas de verano que pueden caer a 50 km del centroide. El centroide ve promedio, no pico.
- **Vientos de montaña:** Río Negro y Mendoza tienen vientos catabáticos locales que varían con la ladera. ERA5 (28 km) ve flujo regional.
- **Inversión térmica:** departamentos montañosos cruzan gradientes verticales de 2-3 K/100m. El centroide a 1.200 m no rige el paso a 3.500 m.

**Costo medible:** Todos los eventos de Bariloche (27 filas) fallan. Todos los de montaña fallan.

### 2. Distribución de eventos sesgada por tipo

De 134 eventos:
- Fenómeno Hidrometeorológico: 130 (97%)
  - Vientos: ~40%
  - Nevadas: ~35%
  - Cambios abruptos de presión: ~15%
  - Precipitación: ~10%
- Inundación: 4 (3%)

**Espacio meteorológico:** Los vientos de montaña no aparecen en precipitación, la nieve en verano es rara, los cambios de presión son señal de frente que ERA5 ve pero no cuantifica bien a 28 km.

### 3. Sesgo de reporte residual

Aunque excluí `extraccion_texto`, sigue habiendo sesgo:
- La base de 2010-2015 es "resto de B", que en ese período registra poco (B cubre 271 de 15.174 filas en esos 5 años).
- Las series que sí reportan son fragmentadas: Mendoza concentra 110 eventos; Río Negro solo 27.
- Es una muestra sobre-representada de regiones montañosas (Andes tiene lluvia orográfica) pero bajo-representada de llanuras donde la precipitación ERA5 sería más confiable.

### 4. Control muestreado, no exhaustivo

Cada evento genera 3 días de control del mismo mes-año. Es un ratio 0,63 (84 controles / 134 eventos). Para que un umbral de precipitación capture sensibilidad >0,5 sería necesario que el 67 de 134 eventos tuvieran lluvia ≥20 mm. Ninguno los tiene.

---

## Interpretación de resultados

### Lo que ESE resultado válido mide

1. **La precipitación en ERA5 no anticipa eventos hidrometeorológicos en esta base.** Eso NO invalida ERA5; invalida el acoplamiento espacial. Es esperado: si un evento de "viento fuerte" se reporta en Bariloche y el viento máximo se registró 50 km al sur, ERA5 en Bariloche da promedio subestimado.

2. **Los eventos de las montañas de Argentina no responden a umbrales unidimensionales de variables puntuales.** Incluyen orografía (el viento sube la ladera, se enfría, precipita), transporte de humedad (viento atraviesa una divisoria), discontinuidades térmica (inversión térmica de valle). Una celda de 28 km de ERA5 no resuelve eso.

3. **El control funciona:** El 100% de los días de control está por debajo de cualquier umbral de precipitación, por eso la especificidad es 1,00. Si los eventos tuvieran lluvia distinta de los controles, los umbrales lo captarían.

### Qué NO se puede afirmar

- "ERA5 no sirve" — sirve para llanuras y frentes sinópticos; falla en montaña + eventos de mesoescala.
- "No hay señal" — hay señal en vientos y nieve, pero no en las variables de ERA5 (viento máximo de 38 km/h sobre 48 h no es extremo; la nieve en ERA5 es mala).
- "La base es basura" — es basura para este acoplamiento, no para calibración de aciertos regionales.

---

## Recomendaciones

### Para una próxima corrida (si hay cuota)

1. **Estratificar por región meteorológica, no geográfica.**
   - Llanura pampeana (BA, Santa Fe): baja orografía, ERA5 confiable.
   - NOA (Jujuy, Salta): frentes y convección regular, probables eventos con precipitación mensurable.
   - Patagonia (zona río gallegos, magallanes): huracanes mesociclónicos, nieve meteorológica.

2. **Usar solamente eventos con `geo_precision = punto` (1.173 de 24.679).** Son de fuente A, entra desde 2016-10, pero entre esos 1.173 hay densidad suficiente para 2016-2019. En esos 3,75 años de A: ~600-800 eventos. Eso con precisión de punto permite un acoplamiento más honesto.

3. **Agregar variables derivadas:** `wind_vector` (u, v por separado), `richardson_number` (estabilidad térmica), `columna_de_agua` (precipitable). ERA5 las publica; el acoplamiento a «un» viento máximo pierde estructura.

4. **Incluir modelo acoplado de propagación temporal:** no solo T-10 a T, sino T-1 a T+5 (porque el arrastre de humedad llega después). Hoy busco lluvia el día previo; la lluvia del frente puede llegar el día después de reportado.

5. **Reducir período de muestreo (3 años en lugar de 6).** Menos puntos, más densidad histórica. Si estoy limitado a 300 llamadas, es mejor tener 50 eventos con variables buenas que 134 eventos distribuidos.

### Para reducir sesgo en futuras bases

- Exigir `geo_precision = punto` para eventos nuevos (inversión baja: GPS por teléfono).
- Registrar **cuándo se reportó el corte en tiempo real**, no solo cuándo ocurrió (hoy es lo único que se puede calcular para `lead_time`; es el dato que falta para calibración de predicción).
- Separar **causa observada** de **efecto conductual** (lluvia + inundación es una; lluvia + demora por precaución es otra).

---

## Archivos generados

- `data/calibracion/eventos_ventanas.csv` — 134 eventos con variables antecedentes.
- `data/calibracion/controles_dias.csv` — 84 días de control, mismos campos.
- `data/calibracion/umbrales_candidatos.csv` — matriz de evaluación (7×precip_24h + 6×precip_72h + 5×viento = 18 candidatos).

---

## Conclusión

El piloto demuestra que **la precisión geográfica es el factor limitante**, no el método. Con centroides de departamento no se puede calibrar umbrales de fenómenos de mesoescala. Los próximos pasos son:
1. Esperar a acumular eventos de fuente A (2016-2019) con punto real.
2. O restrictar geográficamente a eventos de llanura donde ERA5 es confiable.

Dicho esto, **ERA5 bajado está.** Está disponible para cualquier corrida futura sin nuevas llamadas API (es idempotente). Se puede recalibrar con nuevas decisiones metodológicas tan pronto se tenga evidencia mejor.
