# Capas del portal GIS del Ministerio de Seguridad

Inventario verificado el 2026-08-15 con el **usuario institucional de la entidad**.
Complementa `docs/siname.md` (cadena del visor) y `docs/fuentes_candidatas.md` (fuentes web).

El Site "Subsecretaría de Gestión del Riesgo y Protección Civil"
(`/portal/apps/sites/#/…`) resultó ser una **página de presentación sin catálogo**
(`values.catalog` vacío). Las capas se encuentran buscando en el portal, no en el Site.

## Lo que hay, capa por capa

| Capa | URL | Registros | Acceso | ¿Sirve? |
|---|---|---|---|---|
| **Pasos Fronterizos GNA** | `Hosted/Pasos_Fronterizos_GNA/FeatureServer/1` | 99 | shared | **Sí** |
| Pasos Fronterizos (catastro) | `Hosted/Pasos_Fronterizos/FeatureServer/53` | 158 | org | Referencia |
| FC_Cortes / Cortes ENRE | `Hosted/FC_Cortes/FeatureServer/0` | 84 | shared | **No** — energía eléctrica |
| ENRE Cortes AMBA | `Hosted/Cortes_energía_eléctrica_en_el_AMBA/…` | 18 | shared | No |
| Eventos SINAME (Survey123) | `Hosted/survey123_452abbef…_results/…/0` | 21.518 | shared | Marginal (ver `siname.md`) |
| **kmRutaNacionales** | `Hosted/kmRutaNacionales/FeatureServer/0` | 27.143 | **público** | **Sí** |
| ORSEP Presas | `Hosted/…` | — | shared | Marginal |
| SHN Avisos Río de la Plata | Feature Service | — | shared | Ver abajo |
| Estaciones INA API | Feature Service | — | org | Duplica la API del INA |
| CONAE (anegamientos, agua superficial) | WMS / Map Service | — | shared | A futuro |

### El hallazgo: `Pasos_Fronterizos_GNA`

Capa de Gendarmería con el **estado operativo** de 99 pasos. Campos: `nombre`,
`estado_actual`, `nombre_provincia`, `pais_limitrofe`, `motivo_cierre`,
`cierre_motivo`, `observaciones`, `actualizacion` (epoch ms).

Muestra real: *Sistema Cristo Redentor (Mendoza/Chile) → Cerrado*, *Sico (Salta/Chile) →
Cerrado*, *Yaciretá (Corrientes/Paraguay) → Cerrado*.

Mapea directo a nuestros tipos `frontera_cerrada` / `frontera_demora`, con
`categoria_confianza = oficial`. **Una sola query, sin paginación: ~2 h de trabajo.**

Límite medido: la marca `actualizacion` más reciente es de **~11 días atrás**. Se actualiza
por novedad, no continuamente — apropiado para pasos de montaña (cambian por temporada y
nieve), inútil como semáforo minuto a minuto.

## `FC_Cortes` no son cortes de ruta

Vale aclararlo porque el nombre engaña: sus campos son `empresa`, `subestacion`,
`alimentador`, `usuarios_afectados`, `hora_estimada_de_normalizacion`. Es el feed del **ENRE**
de cortes de **energía eléctrica** en el AMBA. Cierra la pregunta que quedaba abierta: en todo
el portal **no hay una capa de cortes de ruta**.

## Cruce con las fuentes web ya relevadas

| Fuente | Estado |
|---|---|
| INA (`alerta.ina.gob.ar/a5`) | Ya verificada en `fuentes_candidatas.md`: REST público, sin token, 2.219 estaciones. **Mejor ir a la API directa** que a la capa del portal (`org`, sin acceso). |
| SHN (`hidro.gov.ar`) | Ya verificada: CSV de mareógrafos. La capa del portal agrega los polígonos de aviso, útil para el mapa. |
| Pasos AR (`argentina.gob.ar/seguridad/pasosinternacionales`) | Ya verificada: 155 pasos con `estado` y `demoras` sub-horaria. **Más fresca que la capa GNA.** |
| Pasos Chile (MOP ArcGIS) | Ya verificada: transitabilidad, cadenas, habilitación por tipo de vehículo. |
| ORSEP, Prefectura (puertos), Comisión de Fronteras | Sin relación con camiones en ruta sobre nuestros corredores. |
| CONAE | Imágenes y agua superficial; valioso para inundaciones, pesado de procesar. Fuera del MVP. |

## Recomendación

Ninguno de los tres corredores del MVP toca una frontera: `c1` Rosario–Córdoba, `c2`
Rosario–Bahía Blanca y `c3` accesos AMBA son todos interiores. Las fuentes fronterizas —
por buenas que sean — **no producen un solo evento en el alcance actual**.

Orden propuesto, por impacto sobre los corredores que sí tenemos:

1. **`kmRutaNacionales`** (público, ~4 h) — geolocaliza los eventos de Vialidad Nacional y
   Córdoba, que hoy llegan con km pero sin coordenadas y no aparecen en el mapa.
2. **SMN — feed CAP** (público, CC BY 4.0, ~6 h) — alertas de tormenta, viento, nieve y
   niebla con polígonos; cubre los tres corredores. Es la fuente pendiente de mayor valor.
3. **INA — API a5** (público, ~8 h) — alturas y alertas hidrológicas; aporta a
   `agua_sobre_calzada` en el litoral y la cuenca del Salado.
4. **Pasos fronterizos** (GNA + `argentina.gob.ar` + Chile MOP, ~6 h) — **cuando se amplíe
   el alcance** más allá de los tres corredores. Hoy no aportan nada.
5. El resto (ORSEP, Prefectura, CONAE, SINAME) — documentado, sin implementar.
