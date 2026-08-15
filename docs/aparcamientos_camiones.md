# Aparcamiento de camiones y pasos fronterizos

Verificado el 2026-08-15 con el usuario institucional del portal GIS de Seguridad.

> **Corrección de un veredicto anterior.** `docs/fuentes_candidatas.md` §5 concluyó: *"Colas /
> playas de camiones en frontera: **NO existe dato público**. Sólo prensa."* **Es incorrecto.**
> El dato existe, está en el portal del Ministerio de Seguridad y tiene capacidad y ocupación por
> playa. El error vino de buscarlo por la web pública en vez de dentro del portal GIS.

## El tablero

`https://gis.minseg.gob.ar/portal/apps/dashboards/fe4d8c714e18435a8b552adeeb3de4dd`
— *"Tablero de Aparcamientos"*, owner `sebastian.portillo@minseg.gob.ar`, access `shared`.

Consume el Web Map *"Mapa de Aparcamientos"* (`9782703e395a4cf3842c549775320116`), que reúne
**seis capas**:

| Capa | URL | Qué aporta |
|---|---|---|
| **Aparcamientos Mendoza** | `Hosted/Aparcamiento_Mendoza/FeatureServer/0` | 12 playas con capacidad y ocupación |
| **Aparcamientos Neuquén** | `Hosted/Aparcamiento_Plan_Invierno_Neuquén/FeatureServer/0` | 9 retenes del Plan Invierno |
| Pasos Fronterizos GNA | `Hosted/Pasos_Fronterizos_GNA/FeatureServer/1` | 99 pasos con estado (ya documentada) |
| **Previsión de nieve 24 h — CONAE** | `geoservicios2.conae.gov.ar/geoserver/wms` | Predicción de profundidad de nieve |
| Frecuencia histórica de nieve | `CONAE_EMG_MODI10A2_..._2001_2022_RA_tif/MapServer` | Probabilidad de ocurrencia 2001-2022 |
| Nevadas últimas 24 h | `geoservicios2.conae.gov.ar/geoserver/PrecipitacionAcumulada/wms` | Acumulado diario ABI/VIIRS |

## Aparcamientos Mendoza — la capa que importa

Campos: `nombre`, `capacidad`, `aparcados`, `libre`, `layer` (ubicación en texto),
`codigo`, `actualizado` (epoch ms). Geometría: punto.

El campo `layer` trae **ruta, km y localidad** en texto libre, lo que permite ubicar cada playa
sobre la red vial con los mojones que ya tenemos:

```
Playa Aci Expo Uspallata     RN7 - km1151 - Uspallata, Mendoza   cap 550  aparcados 250
Playa YPF ExMostro           RN7 - km1151 - Uspallata, Mendoza   cap 200  aparcados 0
Playa Doña Carmen            RN7 - km1148 - Uspallata, Mendoza   cap 60   aparcados 0
YPF Eloy Guerrero            RN7 - km986  - San Martín, Mendoza  cap 250  aparcados 250  ← lleno
Est. Serv. Alto Verde        RN7 - km984  - San Martín, Mendoza  cap 110  aparcados 0
Est. Serv. Caceres           RN7 - km977  - Santa Rosa, Mendoza  cap 110  aparcados 50
Est. Serv. Las Catitas       RN7 - km955  - Santa Rosa, Mendoza  cap 100  aparcados 0
Peaje La Paz                 RN7 - km899  - La Paz, Mendoza      cap 200  aparcados 0
Laterales Ruta 7 km 986-984                                      cap 600  aparcados 170
Desaguadero                                                      cap 600  aparcados 0
```

Todas sobre la **RN7**, el corredor a Cristo Redentor: es la fila de espera cuando el paso cierra.

## La limitación, sin adornos

**Los datos de la capa están desactualizados.** Las marcas `actualizado` más recientes son de
**junio 2025**, y varias de agosto 2024. La capa se alimenta durante los **operativos invernales**,
no de forma continua.

Se ve comparando con el parte real de la Subjefatura Vial Zona Este, que reporta hoy:

| Playa | Parte de hoy | Capa del portal |
|---|---|---|
| Eloy Guerrero | cap 400 · aparcados 400 | cap 250 · aparcados 250 |
| Caceres | cap 150 · aparcados 115 | cap 110 · aparcados 50 |
| Laterales RN7 986-984 | cap 200 · aparcados 128 | cap 600 · aparcados 170 |
| Las Catitas | cap 100 · aparcados 27 | cap 100 · aparcados 0 |
| Peaje La Paz | cap 120 · aparcados 10 | cap 200 · aparcados 0 |

Difieren tanto las capacidades como las ocupaciones: **el parte operativo circula por otro canal**
(documento, WhatsApp) y no siempre se refleja en la capa.

**Aparcamientos Neuquén** está peor: los 9 retenes tienen `capacidad = 0` y `aparcados = 0`. Solo
sirve como listado de ubicaciones (Pino Hachado, Zapala, Las Lajas, Piedra del Águila…).

## Qué hacer con esto

1. **Ingerirla igual**, con frecuencia baja (60 min). Cuando hay operativo —que es justo cuando el
   dato importa— la capa se mueve. Un aparcamiento al 100 % es una señal operativa fuerte: significa
   que el paso está cerrado y la fila creció.
2. **Nuevo tipo de dato, no un evento.** Un aparcamiento no es un corte: es *capacidad de
   absorción*. Va en tabla propia (`aparcaderos`), como `weather_samples`, y alimenta la capa de
   inteligencia. Reglas naturales:
   - Ocupación > 80 % en playas de la RN7 + paso Cristo Redentor cerrado → amenaza de saturación
   - Todas las playas de un corredor llenas → los camiones que salgan hoy no van a tener dónde parar
3. **Declarar la antigüedad en el dashboard.** Mostrar `actualizado` junto al porcentaje: un 0 % de
   hace catorce meses no es "hay lugar", es "no sabemos".
4. **Pendiente a resolver con la fuente**: el parte de la Subjefatura Vial es más fresco que la
   capa. Vale preguntar por qué canal se publica y si hay forma de recibirlo estructurado — sería
   la diferencia entre un dato de ayer y uno de hoy.

## Capas CONAE de nieve

Las tres capas de nieve del mismo mapa son una fuente aparte y valiosa para la Etapa 8
(detección satelital): **previsión de profundidad de nieve a 24 h** es anticipación pura sobre los
pasos cordilleranos. Son WMS (imagen), no features, así que consumirlas implica consultar por punto
(`GetFeatureInfo`) sobre los pasos y playas que nos interesan, no descargar la grilla entera.
