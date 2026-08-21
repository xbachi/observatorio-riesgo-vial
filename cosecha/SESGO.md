# SESGO.md — lo que este dataset NO puede decir

Eventos: **362**. Observaciones (capturas Wayback parseadas): **2057**, de las cuales 2057 con estado legible. Fuente única: páginas de detalle de `argentina.gob.ar/seguridad/pasosinternacionales` archivadas por Wayback Machine. **Sólo pasos fronterizos**: no hay ni una fila de ruta interior. Cualquier conclusión sobre 'cortes de ruta en Argentina' a partir de esto es falsa.

## 1. Eventos por año — esto es densidad de archivo, no tendencia

| año | eventos | capturas Wayback | eventos / 100 capturas |
|---|---|---|---|
| 2021 | 103 | 135 | 76.3 |
| 2022 | 53 | 513 | 10.3 |
| 2023 | 176 | 1123 | 15.7 |
| 2024 | 6 | 97 | 6.2 |
| 2025 | 19 | 168 | 11.3 |
| 2026 | 5 | 21 | 23.8 |

La cantidad de capturas por año varía **53×** entre el año más y el menos archivado. El conteo de eventos sigue a las capturas, no al mundo: **el dataset no sirve para inferir tendencia temporal**. Además, el archivo no existe antes de 2021 para estas páginas.

## 2. Eventos por provincia vs. km de red vial

| provincia | eventos | km red_vial (observatorio) | eventos / 1000 km |
|---|---|---|---|
| (sin provincia publicada) | 105 | no disponible | — |
| Misiones | 66 | 3676 | 17.95 |
| Neuquen | 34 | no disponible | — |
| Corrientes | 27 | 7740 | 3.49 |
| Chubut | 21 | 10180 | 2.06 |
| San Juan | 20 | 5336 | 3.75 |
| Mendoza | 17 | 6934 | 2.45 |
| Santa Cruz | 16 | 8509 | 1.88 |
| Salta | 12 | 7239 | 1.66 |
| Formosa | 12 | 3638 | 3.30 |
| Entre Rios | 8 | no disponible | — |
| Jujuy | 6 | 4053 | 1.48 |
| Rio Negro | 6 | no disponible | — |
| Chaco | 3 | 6999 | 0.43 |
| Tierra Del Fuego | 2 | no disponible | — |
| Tierra Del Fuego, Antártida E Islas Del Atlántico Sur | 2 | no disponible | — |
| Catamarca | 1 | 4356 | 0.23 |
| NEUQUEN | 1 | no disponible | — |
| JUJUY | 1 | no disponible | — |
| CATAMARCA | 1 | no disponible | — |
| MENDOZA | 1 | no disponible | — |

El ratio no mide riesgo vial: mide dónde hay pasos fronterizos con página propia y cuántas veces Wayback la visitó. Provincias sin frontera tienen 0 por construcción, no por seguridad.

## 3. Distribución de duración (donde hay fin)

n = 274. Mínimo 14 h · p25 3052 h · mediana 4178 h · p75 7278 h · máximo 30940 h.

Incertidumbre combinada (inicio + fin) mediana: **4181 h**; p90: 7970 h. 68 de 178 duraciones son **menores que su propia incertidumbre**.

Sesgada hacia arriba dos veces: (a) un cierre más corto que el intervalo entre capturas (mediana de semanas) es invisible; (b) la duración medida es distancia entre capturas, que sólo puede ser ≥ la real por el lado del inicio y ≥ por el del fin. **Cualquier mediana calculada acá es una sobreestimación de magnitud desconocida.**

## 4. % de filas con fin_utc, por fuente

| fuente | filas | con fin | % |
|---|---|---|---|
| argentina.gob.ar/seguridad/pasosinternacionales vía Wayback Machine | 362 | 274 | 76 % |

Las fuentes evaluadas y descartadas en `RECONOCIMIENTO.md` (DNV vía Wayback, DesInventar, prensa, Chile) aportan **0 filas**, así que su % es indefinido, no 0.

## 5. n por celda (causa × provincia × trimestre)

Celdas con n ≥ 1: **81**. Celdas con n ≥ 20 (aptas para percentiles): **2**. Causa es `desconocido` en el 100 % de las filas porque la página no la publica, así que el eje 'causa' no separa nada.

| causa | provincia | trimestre | n | apta |
|---|---|---|---|---|
| desconocido |  | 2021T4 | 103 | sí |
| desconocido | Misiones | 2023T2 | 25 | sí |
| desconocido | Misiones | 2023T4 | 17 | no |
| desconocido | San Juan | 2022T3 | 12 | no |
| desconocido | Chubut | 2023T4 | 11 | no |
| desconocido | Misiones | 2023T1 | 10 | no |
| desconocido | Neuquen | 2023T2 | 10 | no |
| desconocido | Corrientes | 2023T2 | 9 | no |
| desconocido | Corrientes | 2023T4 | 9 | no |
| desconocido | Neuquen | 2022T3 | 7 | no |
| desconocido | Chubut | 2023T2 | 7 | no |
| desconocido | Neuquen | 2023T4 | 7 | no |
| desconocido | Formosa | 2023T2 | 6 | no |
| desconocido | San Juan | 2023T1 | 5 | no |
| desconocido | Salta | 2023T2 | 5 | no |
| desconocido | Entre Rios | 2023T2 | 5 | no |
| desconocido | Santa Cruz | 2023T4 | 5 | no |
| desconocido | Mendoza | 2022T3 | 4 | no |
| desconocido | Corrientes | 2023T1 | 4 | no |
| desconocido | Santa Cruz | 2023T2 | 4 | no |
| desconocido | Rio Negro | 2023T2 | 4 | no |
| desconocido | Formosa | 2023T4 | 4 | no |
| desconocido | Salta | 2023T4 | 4 | no |
| desconocido | Misiones | 2025T3 | 4 | no |
| desconocido | Misiones | 2022T3 | 3 | no |

(… 56 celdas más, todas con n < 20.)

## 6. Lo que NO se encontró y dónde creo que está

- **Histórico de estado de rutas de Vialidad Nacional**: la página pública carga la tabla desde una Google Sheet por JavaScript; Wayback tiene 59 capturas de la página (todas con la tabla vacía) y 2 de la API de la Sheet. Está en el historial de revisiones de esa Sheet (privado, DNV) y en los partes internos del CAU 0800-222-6272.
- **Reaperturas con hora**: Gendarmería las publica en el momento (el campo `última actualización` de la página lo prueba), pero nadie las archiva. Están en los partes diarios de los escuadrones de GNA y en el sistema de la Dirección Nacional de Pasos (Ministerio de Seguridad).
- **Cortes de ruta interior con fin**: no hay fuente abierta. Los tienen las concesionarias (Corredores Viales S.A.), los centros de monitoreo provinciales y alertastransito.com (excluido por regla).
- **Causa del cierre de un paso**: la página de detalle no la publica; está en los comunicados de prensa de GNA y en las noticias de la home del portal (texto libre, sin archivo por paso).
- **Pasos 2011–2017**: el sitio viejo de Gendarmería está archivado (1.065 capturas) pero las páginas no contienen el estado en el HTML.
- **DesInventar** (1970–2015) tiene 365 fichas viales con duración en días pero sin URL ni cita: está, pero no cumple las reglas de este dataset.
