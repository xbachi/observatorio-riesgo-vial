# Paridad con SINAME — comparativa final y lo que falta

Cierre del 2026-08-19. Continúa la auditoría en vivo de las 11:50–12:15 de hoy (el detalle
capa por capa, con el método de cruce de cada sector, está en esa auditoría y en
`docs/independencia_siname.md` §9); acá va **lo que quedó resuelto desde entonces, medido en
la base a las 15:20**, y **lo que falta**, que es la lista que importa.

Regla que se respetó en todo el documento: un número sin hora y sin cómo se midió no entra.

---

## 1. Lo que se cerró hoy (con la medición que lo prueba)

| Gap de la auditoría de las 12:00 | Estado 15:20 | Evidencia |
|---|---|---|
| **1. El formulario SINAME sólo se leía en su parte vial** (hidromet, inundación, sismo, remoción, volcán quedaban afuera: 25 hechos/30 d, 6 de los 7 activos de hoy) | **cerrado** | `siname_eventos` corre cada 60 min con el `where` ampliado y el mapeo `nivel2 → tipo_evento`. **Nevadas Intensas El Bolsón** —el único hecho activo del portal para el que no teníamos absolutamente nada— entró a las 15:01 como evento 196018 `nieve_hielo` activo. Hoy: 2 `nieve_hielo`, 2 `accidente`, 1 `otro` activos por esa fuente |
| **2. `pasos_gna`: `objectid` inestable + cadencia de 180 min** (14 eventos mezclando dos pasos, 4 tramos CRITICAL sobre pasos abiertos, 35 pasos mostrados cerrados durante la mañana) | **cerrado** | Identidad por nombre normalizado; cadencia 30 min (migración 108, última corrida 14:54). `cli.py pasos reparar-fusionados`: 14 eventos separados, 101 observaciones re-vinculadas, 5 eventos nuevos; la segunda pasada da 0 en todas las líneas. Quedan 2 casos (`hua_hum`, `pino_hachado`) que no son separables desde la base —dos filas del mismo parte con la misma clave— y los separa la primera corrida con el código nuevo |
| **7. El vencimiento a 6 h cerraba lo que SINAME mantiene abierto** (ev. 174336 "Guardia de Cenizas") | **cerrado** | Vencimiento relativo a la cadencia de la fuente, contando sólo los minutos en que le tocaba correr. El 174336 está **activo** (última actualización 14:59). `snmf` pasó de 0 activos / 45 vencidos a **34 activos** |
| **8. Ventana del formulario de incendios 15 d vs "30 días" del portal** (32 de 78 incendios no estaban por ventana) | **cerrado** | `config/focos_calor.yaml: ventana_dias: 30` |
| **Operativo: 5 fuentes sin correr** (`conae` 69 h, `fwi`/`dvba`/`fadeeac`/`inundacion` 33 h; FWI un día atrás del portal) | **cerrado** | El `IntervalTrigger` arrancaba cada job en `ahora + cadencia`, así que cada reinicio del scheduler corría el reloj de cero. Ahora arranca contra el último `ingestion_runs`. A las 15:20: **cero fuentes activas con más de 3 h de atraso**; 34 corridas en 20 min con 2 errores, los dos de la otra punta (`fadeeac` handshake TLS, `ina` 504) |
| **3. Alertas SMN levantadas que no se cierran** (17 eventos fantasma alimentando el motor) | **cerrado** | `persistir_extra` de `smn_alertas` cierra lo que desapareció del snapshot, con guarda de servidor caído. Corrida verde de las 15:31: **17 alertas levantadas cerradas**, con la clave de cada una en el log. Los eventos activos de esa fuente pasaron de 52 a **35 — exactamente las 35 zona-día que publica el portal— y quedan 0 activos sin respaldo en el snapshot**. (La corrida anterior, 15:03, había muerto por `statement_timeout` por contención con las mediciones de rendimiento que corrían en ese momento, no por el cierre.) |

Aparte de la paridad, y porque salió de la misma pasada: `/cobertura` bajó de 23 s a 11,7 s
(migración 111), `job_impactos` volvió a completar (venía fallando **todas** las corridas desde
las 09:37, así que la mitad de `impactos` —los ceros del Brier— no se escribía desde las 09:11),
y `job_amenazas` ya no muere en la tasa base (24 s → 0,07 s).

---

## 2. Lo que falta

Ordenado por lo que cambia lo que el producto **afirma**, no por esfuerzo.

### Alta — hay dato adentro y no sale a ningún lado

1. **PNA en el motor y en pantalla.** `alturas_pna` tiene los 90 puertos con su umbral ya
   clasificado (`sources/pna/umbrales.py`, `alerta > evacuación ⇒ contradicha`) y desde hoy con
   el reloj corregido (migración 109), pero **no hay señal en `reglas_probabilidad.yaml` ni una
   sola referencia en `web/`** (grep = 0 archivos). Hoy tenía 2 puertos en alerta —Boca
   Gualeguaychú y Paranacito— **15 h antes** que la lectura diaria del INA, y el sistema no lo
   dijo en ninguna parte. Es el gap con mejor relación entre trabajo y anticipación ganada.
2. **Capas de medición en el mapa.** `/mapa` dibuja eventos, amenazas y corredores. Ninguna de
   `alturas_pna`, `niveles_rio`, `sismos`, `volcanes`, `focos_calor`, `indices_peligro_fuego`,
   `niveles_presa`, `zonas_smn` se lee desde `web/` (grep = 0 en `app/`, `lib/`, `components/`).
   El portal las tiene como capas prendibles; nosotros las tenemos en la base y sólo se ven
   indirectamente, cuando una amenaza las cita como evidencia. **Es la diferencia visual más
   grande contra SINAME, y no falta ningún dato para cerrarla.**
3. **Vista "zona SMN × día"** (la tabla de 168 zonas × 4 días con color por fenómeno, que es la
   pantalla más usada del portal) y **"estado de los 98 pasos"** (abierto/cerrado con hora del
   parte, no sólo los 18 cierres que hoy son eventos). Los dos datos ya están adentro:
   `zonas_smn` + eventos `smn_alertas`, y el snapshot de GNA.

### Media — cambia lo que se puede afirmar, pero no hay nadie esperándolo hoy

4. **Volcanes en el motor.** `volcanes` + `tramo_volcan` + `sernageomin_alertas` están cargados
   y vivos; Nevados de Chillán está en Amarillo a 27 km de la RP45 y eso no llega a ninguna
   amenaza ni a ninguna pantalla.
5. **Sismos en el motor.** 52 sismos ingeridos, ninguno alimenta nada. Es medición sin fenómeno
   asociado: hace falta decidir qué afirma un sismo sentido sobre un tramo antes de cablearlo.
6. **Carga manual conectada a la base.** `/nucleo/carga` existe y dice de sí misma que "queda
   persistida en esta sesión (fixtures)". El equivalente del Survey123 del portal es esa
   pantalla escribiendo `observations` con `origen = manual`. Hay otra sesión trabajando en esto
   (worktree `cargamanual/`).
7. **`Aparcamientos/0`**: 18 playas del catálogo 2026 sobre la RN7 de Mendoza, con capacidad, sin
   cargar (tenemos 21 de las otras dos capas). **`Puntos_Invernales`**: 26 retenes del Plan
   Invierno de Santa Cruz, sin cargar. Las dos son cargas estáticas de una tarde.

### Baja — nombradas para que no se redescubran

8. **INMET (Brasil)**: 62 avisos CAP vivos, lluvia aguas arriba de las cuencas que `ana` ya mide.
9. **`Cruces_y_puentes`, `Peligro_*`, `Avalancha` de SEGEMAR**: priors estáticos; tenemos
   `puentes_limitados` + el WFS de DNV, que cubren la parte vial.
10. **`EstacionesHidroNOAV5`**: hoy 56/56 sin datos en el propio portal. Gap nulo mientras siga así.

### No es un gap contra SINAME, pero está abierto

- `coberturaFenomenoRol` tarda 7 s y es la mitad de lo que queda de `/cobertura` (11,7 s).
- `/nucleo` corre sobre fixtures; nunca se evaluó contra datos reales.
- El formulario con `nivel3` / `sup_afectada_total_ha` devolvió HTTP 500 y no se volvió a medir.
- Calor/frío del SMN: el payload los trae, hoy están todos en nivel 1, así que no hay caso con
  el que verificar que el motor los mapea.

---

## 3. Comparativa final, sector por sector (15:20)

| Sector | Ellos | Nosotros | Veredicto |
|---|---|---|---|
| Formulario de eventos (7 d) | 10 hechos | 10/10 | **paridad**, incluido El Bolsón desde las 15:01 |
| Formulario (30 d) | 104 | incendios con ventana de 30 d; hidromet e inundación ya entran | **paridad de alcance**; el histórico anterior al 01/08 no se recupera (la fuente arrancó el 16/08) |
| Cortes viales (`Rutas_RA`) | 27 features, capa sin tocarse desde el 10/08 | 27/27, y además 8 bloqueos activos que el portal no tiene | **los superamos** |
| Pasos fronterizos | 98 pasos, 17 cierres operativos | 17/17, cadencia 30 min, identidad estable | **paridad** |
| Alertas SMN | 35 zona-día hoy | 35/35 por `smn_alertas` y 35/35 por `smn_cap` (público); 35 activos, 0 fantasmas | **paridad**; falta sólo la vista zona × día |
| Aviso a corto plazo | 0 vigentes | 0 | paridad |
| Focos de calor | capa congelada en 2024 | VIIRS vivo, 738 focos/36 h | **los superamos** |
| Volcanes | 120 Verde + 1 Amarillo | mismo cuadro, + 60 volcanes del GVP | paridad de dato, **sin uso** |
| Ríos PNA | 90 puertos, 2 en alerta | 90/90, y 15 h antes | paridad de dato, **sin uso** (gap 1) |
| Ríos INA / NOA | 0 en alerta / 56 sin datos | 362 estaciones midiendo | los superamos |
| Sismos | 50 sentidos | 52 (sentidos y no) | paridad de dato, **sin uso** |
| Peligro de incendio (FWI) | vigente al 21/08 | al día desde el arreglo del scheduler | paridad |
| Nevadas pronosticadas | capa muerta (2024) | Open-Meteo `nieve_cm` | los superamos |
| Playas de camiones | 4 capas, ocupación congelada | 2 de 4 (21 playas), mismo dato congelado | **faltan 18** |
| SHN / ORSEP / INMET | sin avisos / congelado / 62 avisos | igual / igual / no se consume | paridad, paridad, gap bajo |
| Webmap con capas prendibles | sí, 38 capas | eventos + amenazas + corredores | **gap 2** |
| Análisis de impacto (buffer) | buffer 10/80 km sobre un punto elegido | `evento_tramo` a radio fijo | distinto por diseño; falta el buffer ad hoc |

**Lo que tenemos y ellos no**, que es la razón de ser del producto: probabilidad por tramo de
10 km con evidencia trazable y **versión del evento** (`event_revision_id`), alertas por cambio
de estado con respuesta humana, backtest de 6 métricas, catálogo de impactos, historial
bitemporal, salud por fuente (estancada / pausada / DLQ / cuotas), licencias por fuente, y ocho
fuentes viales que el portal no publica (DNV Sheet 35 activos, TomTom 39, Ruta0 83, medios 18,
Córdoba 11, pasos AR/CL 35, `dnv_obras` 47, `smn_cap` 82). Hoy el motor tiene 5.159 tramos INFO,
23 WATCH y 165 CRITICAL en la ventana de 24 h.

---

## 4. Dependencia de la credencial

Sin cambios respecto de la auditoría de las 12:00: 8 fuentes activas usan `ClienteSiname` con
credencial (`rutas_ra`, `smn_alertas`, `pna`, `siname_eventos`, `aparcaderos`, `pasos_gna`,
`snmf`, `orsep`); `fwi` arranca anónimo. Si se corta, `smn_cap` cubre 35/35 alertas, las fuentes
públicas 21/27 cortes, `pasos_ar`/`pasos_cl` 7/17 cierres de frontera, el INA 75/90 puertos, y
**el formulario (incendios y hechos cargados a mano) no tiene sustituto**.
