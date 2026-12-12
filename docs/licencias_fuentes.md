# Licencias de las fuentes — qué se puede hacer con cada dato

> Estado al 2026-08-17. La columna `licencia` y `requiere_atribucion` reproducen la tabla
> `sources` **tal como la dejaron las migraciones 071 y 080** (leídas del SQL, no de la base;
> si alguien las editó a mano después, la base manda). El resto de las columnas es lectura de
> los `FUENTE.md` de B, del `docs/FUENTES_PUBLICAS.md` y `docs/COBERTURA_FENOMENOS_Y_FUENTES.md`
> del proyecto A, y de la sección de seguridad del bundle SINAME de A
> (`docs/reconocimiento_siname/fuentes_clave.json → security`, `known_gaps`).
>
> Regla de lectura, heredada de la migración 071 y que conviene no perder: **`NULL` significa
> "no lo sabemos / no está documentado", no "no tiene licencia" ni "es libre"**. Nada se dedujo
> porque "seguro es abierto". Y una segunda regla, de A: **acceso técnico ≠ permiso de reuso
> comercial ≠ permiso de redistribución**; son tres preguntas distintas y acá van en tres
> columnas.

Vocabulario de las columnas "reuso comercial" y "redistribución": **sí** (documentado),
**no** (documentado que no, o el canal es protegido), **no declarado** (nadie lo dice: hoy es
un riesgo abierto, no un permiso), **condicionado** (sí, pero con una condición nombrada).

## Actualización del piloto del 12/12/2026

- `vialidad_mendoza` fue incorporada después del relevamiento de agosto. La migración 143 dejó ambos campos en `desconocido`. Al consultar el [reporte de la DPV](https://www.mendoza.gob.ar/vialidad/reporte/) se recibió HTTP 403. Tampoco se verificó una autorización específica de uso comercial o redistribución del [reporte publicado en Información Oficial](https://informacionoficial.mendoza.gob.ar/vialidad/estado-de-rutas/reporte-de-estado/). Queda registrado el pendiente para ambos usos. Esta revisión no concede permisos ni cambia el estado de la fuente.
- El aforo 2025 ahora tiene como origen predeterminado la capa `TMDA_2025_DNV` del [SIG Vial](https://www.argentina.gob.ar/transporte/vialidad-nacional/sig-vial). Mantener los dos usos pendientes de confirmación, igual que para el aforo anterior.

## Fuentes con fila en `sources`

| clave | licencia (071/080) | atribución | reuso comercial | redistribución | fuente de la afirmación |
|---|---|---|---|---|---|
| `tomtom` | NULL | no | **UNKNOWN** — contractual, según el plan contratado; sus términos no están en el repo | UNKNOWN | 071 (comentario, punto 1); A `FUENTES_PUBLICAS.md` ("licencia y redistribución `UNKNOWN`"); `sources/tomtom/MAPEO.md` sólo documenta cuota |
| `vialidad_nacional` | NULL | no | no declarado (Google Sheet pública embebida en argentina.gob.ar, sin términos) | no declarado | 071 (punto 3); `vialidad_nacional/FUENTE.md`; A `FUENTES_PUBLICAS.md` ("permiso de uso/retención por confirmar") |
| `vialidad_mendoza` | NULL | sin verificar | desconocido | desconocido | 143 y revisión del 12/12/2026 |
| `vialidad_cordoba` | NULL | no | no declarado (scraper de `policiacordoba.gov.ar`, sin términos relevados) | no declarado | 071 (queda en NULL); `provincias/cordoba/FUENTE.md` no trae sección de licencia |
| `vialidad_santa_fe`, `vialidad_buenos_aires` | NULL | no | n/a — inactivas, sin fuente pública | n/a | migración 010 (`activa=false`) |
| `medios` | NULL | no | **no** sin acuerdo: contenido de terceros con derechos propios | no del texto; sí de la cita y el enlace | 071 (punto 4) |
| `clima` (Open-Meteo) | CC BY 4.0 | sí (puesta en `web/app/layout.tsx`) | **condicionado**: la licencia lo permite, pero el **plan gratuito es de uso no comercial** por contrato → pasar a `customer-api.open-meteo.com` **antes** de vender | sí, con atribución (CC BY) | `clima/FUENTE.md:277-293`; 071; A `FUENTES_PUBLICAS.md` ("prototipo no comercial; validar plan") |
| `reanalisis` (Open-Meteo ERA5) | CC BY 4.0 (derivada de `clima`) | sí | condicionado, igual que `clima` (misma API, mismo plan) | sí, con atribución | 071 (único valor derivado; explica por qué) |
| `inundacion` (GloFAS vía Open-Meteo) | **dato vs canal**: el *dato* (GloFAS por el CEMS Early Warning Data Store) es "CEMS-FLOODS datasets licence", **sin cláusula NC**, y desde el 2025-07-02 CC-BY en CDS/ADS/EWDS; el *canal* (plan gratuito de Open-Meteo) es el que restringe por contrato a uso no comercial. En `sources` figura CC BY-NC 4.0, que describe el canal, no el dato | sí | **condicionado por el canal**, no por el dato: con plan pago de Open-Meteo queda habilitado el uso comercial (el mismo plan cubre `clima`, `reanalisis` e `inundacion`) | sí, con atribución obligatoria de CEMS: *"Generated using Copernicus Emergency Management Service information [Year]"* (o *"Contains modified Copernicus Emergency Management Service information [Year]"* si se modificó) | `inundacion/FUENTE.md:64,247`; `027_pronostico_caudal.sql:20`; `docs/glofas.md:131`; 071; `docs/investigacion_apps_externas.md` §9 (licencia CEMS-FLOODS, anuncio ECMWF del pasaje a CC-BY, términos de Open-Meteo) |
| `smn_alertas` (espejo en portal MinSeg) | CC BY 4.0 | sí | **condicionado**: el contenido del SMN es CC BY 4.0 (feed CAP) → sí con atribución; el **canal** es una capa protegida del portal (`access: org`, token) con condiciones propias no relevadas | contenido sí; canal no | 071 (matiz explícito); `fuentes_candidatas.md:18-19`; `smn/FUENTE.md`; A: web SMN declara CC BY 2.5 AR, feed CAP CC BY 4.0 (`key_sources.smn_alertas.reuse_status`) |
| `smn_cap` (feeds CAP públicos) | CC BY 4.0 | sí | sí, con atribución ("Servicio Meteorológico Nacional (SMN). Licencia CC BY 4.0", en el `<copyright>` del feed) | sí, con atribución | 080; `smn_cap/FUENTE.md:12,390` |
| `smn_acp` (espejo en portal MinSeg) | NULL | no | condicionado, igual que `smn_alertas`: contenido SMN (el mismo aviso viene por `smn_cap` con CC BY 4.0), canal protegido | contenido sí (vía feed público); canal no | 071 (punto 3: "la de mayor valor" sin licencia relevada); `smn_acp/FUENTE.md` |
| `tiepre` (SMN datos abiertos) | NULL | sí ("citar al SMN") | no declarado (A afirma que la web del SMN declara CC BY 2.5 AR; **no verificado en B**) | no declarado | `tiepre/FUENTE.md:257-260`; 071; A `key_sources.smn_alertas` |
| `rutas_ra` (portal MinSeg) | NULL | no | **no** sin autorización: registros protegidos del portal; permiso institucional "para el fin por el que se otorgó" (Res. 225/2023 Art. 8) | **no** | 071 (punto 3); `siname/FUENTE.md`; `rutas_ra/FUENTE.md`; bundle A `security` ("no asumir que una capa visible puede exportarse/reutilizarse comercialmente") |
| `pasos_gna` (portal MinSeg) | NULL | sí ("Ministerio de Seguridad de la Nación") | **no** sin autorización (capa interna, ídem `rutas_ra`) | no | `pasos/FUENTE.md:157-160`; 071; bundle A `security` |
| `aparcaderos` (portal MinSeg) | NULL | sí ("Ministerio de Seguridad de la Nación") | **no** sin autorización (capa interna) | no | `aparcaderos/FUENTE.md:92-95`; 071 |
| `snmf` (Formulario de Eventos SINAME, portal) | NULL | no | **no** sin autorización: son los registros SINAME propiamente dichos ("Protected/authenticated records: do not bulk-export/store/commercially reuse without explicit authorization") | **no** | 071 (punto 3); `snmf/FUENTE.md`; bundle A `key_sources.siname_events.reuse_status` |
| `fwi` (`indices_kriging`, portal) | NULL | no | no declarado para el dato SNMF; canal protegido → **no** sin autorización | no | 071 (queda en NULL); `fwi/FUENTE.md` |
| `pasos_ar` (argentina.gob.ar) | NULL | sí ("Ministerio de Seguridad de la Nación") | no declarado ("datos públicos, sin términos explícitos") | no declarado | `pasos/FUENTE.md:157-160`; 071; A ("condiciones de redistribución por confirmar") |
| `pasos_cl` (MOP Chile) | NULL | sí ("Dirección de Vialidad, MOP Chile") | no declarado | no declarado | `pasos/FUENTE.md:157-160`; 071 |
| `ana` (ANA Brasil) | NULL | sí ("citar la fuente al publicar") | no declarado ("acceso abierto") | no declarado | `ana/FUENTE.md:192-195`; 071 |
| `ina`, `ina_wfs`, `ina_pluviometros` | NULL | no | no declarado — público sin licencia confirmada | no declarado | 071 (punto 3); A `FUENTES_PUBLICAS.md` ("términos de reutilización por aprobar; cuota y uso comercial por confirmar"), `key_sources.ina_siyah.reuse_status` |
| `shn` (CAP público) | NULL | no | no declarado — A: "faltan términos/licencias explícitos para upstreams SHN XML" | no declarado | 071 (punto 3); `shn/FUENTE.md`; bundle A `known_gaps` |
| `focos_viirs` (NASA FIRMS vía Esri) | NULL | no | **dato vs canal**: el *dato* (NASA FIRMS/VIIRS) es abierto con atribución según la política de datos de la NASA; el *canal* es un FeatureServer de Esri (`services9.arcgis.com`) con términos **no relevados**. Como el canal es lo que efectivamente usamos, la fila **sigue `desconocido`**: la apertura del dato no promueve el canal a `permitido` | según A, sí con atribución del dato; el canal no relevado | 071 (punto 3); `snmf/FUENTE.md:102`; A `COBERTURA_FENOMENOS_Y_FUENTES.md` (FIRMS), `key_sources.nasa_firms_viirs.reuse_status` |
| `conae` | mixta: CC BY 4.0 (agua superficial `*_FLD`) + CONAE restringida (SAOCOM: leyenda literal obligatoria «Producto SAOCOM® - ©CONAE - año. Todos los derechos reservados», **uso comercial restringido**, acceso revocable) + sin declarar (API, percentiles, número de curva) | sí | **condicionado por rama**: `*_FLD` sí; SAOCOM **no** sin resolverlo con CONAE; API/percentiles/curva no declarado — y esa rama es la que sostiene el modulador | `*_FLD` sí con atribución; SAOCOM no; resto no declarado | `conae/FUENTE.md:532-563`; 071; A ("CONAE público sin licencia confirmada; verificar términos por capa y SAOCOM") |
| `dnv_obras` (SIG Vial DNV, WFS) | NULL | sí ("Dirección Nacional de Vialidad — SIG Vial") | no declarado (sin términos en el GeoServer) | no declarado | `dnv_obras/FUENTE.md:133-137`; 071 |
| `ruta0` (sitio privado, scraper) | NULL | no | **no hay permiso documentado** ("sin API, sin contrato, sin términos"; se integra por decisión explícita del usuario) | no | 071 (punto 2); `ruta0/FUENTE.md:1-5` |
| `fadeeac` (sitio gremial, WP REST) | NULL | no | no declarado (republica a DVBA) | no declarado | 071 (queda en NULL); `fadeeac/FUENTE.md` |
| `dvba` (Vialidad PBA, sitio oficial) | NULL | no | no declarado | no declarado | 071 (queda en NULL); `dvba/FUENTE.md` |
| `orsep` | NULL | no | n/a — inactiva, sin dato HTTP; A anota que faltan términos del Tableau público de ORSEP | n/a | migración 051; `orsep/FUENTE.md`; bundle A `known_gaps` |

## Cargas estáticas sin fila en `sources`

No pasan por el pipeline y por eso no tienen `licencia` en la base, pero son datos de terceros
que se muestran y se venden igual.

| tabla | origen | reuso comercial | redistribución | fuente de la afirmación |
|---|---|---|---|---|
| `mojones_km` | `Hosted/kmRutaNacionales/FeatureServer/0` del portal MinSeg (público, sin token; 27.143 puntos) | no declarado — "público sin token no equivale a licencia de reutilización" | no declarado | `docs/siname.md` ap. 1; `sources/siname/mojones.py` |
| `red_vial` (anclas y trazas) | SIG Vial DNV (`sigvial.vialidad.gob.ar`, WFS público) + IGN (`wms.ign.gob.ar/geoserver/ows`, WFS público) + `Rutas_RA` (portal MinSeg, provinciales) | DNV/IGN: no declarado (A: "uso comercial de capas IGN por confirmar"); la parte de `Rutas_RA` hereda lo del portal | ídem | `red_vial/SIGVIAL.md`; `red_vial/ign.py`; A `FUENTES_PUBLICAS.md` (IGN) |
| `puentes_limitados` | PDF mensual de la DNV (`puentes_limitados_<mes>.pdf`) | no declarado | no declarado | `vialidad_nacional/puentes.py`; migración 018 |
| `tmda` (exposición) | Vialidad Nacional | no declarado | no declarado | `red_vial/TMDA.md`; migración 056 |
| `servicios_emergencia` (hospitales, comisarías, bomberos) | tres KMZ atribuidos a **CIPET**, que llegan por mail; el contenido es un extracto de una tabla CartoDB (`cartodb_id` en cada registro) | **no declarado** — el mail no trae términos y la atribución a CIPET es lo único que se sabe | **no declarado**: no se redistribuye hasta relevarlo. Los KMZ crudos no entran al repo (`.gitignore`: `ingest/data/entradas/`) | `sources/cipet/FUENTE.md`; migración 110 |
| `zonas_smn`, umbrales | SMN (zonas y umbrales oficiales, `config/umbrales_smn.yaml`) | contenido SMN: CC BY 4.0 según feed CAP / CC BY 2.5 AR según web (A) | sí con atribución | `smn_cap/FUENTE.md`; A |

## Qué dice esto en una línea por bloque

- **Con licencia explícita y compatible con vender, con atribución**: `smn_cap` (y el contenido de
  `smn_alertas`/`smn_acp`, no su canal), la rama `*_FLD` de `conae`, y `clima`/`reanalisis`
  **sólo después** de pasar al plan pago de Open-Meteo.
- **Explícitamente no comercial hoy** (y por decisión del 2026-08-20, así se queda): el **plan
  gratuito de Open-Meteo** (`clima`,
  `reanalisis` **e `inundacion`** — la restricción es del canal contratado, no del dato: la
  licencia CEMS-FLOODS de GloFAS no tiene cláusula NC) y los productos SAOCOM de `conae`.
- **Canal protegido del portal MinSeg** (7 fuentes + carga de `red_vial` cuelgan de la misma
  credencial): `smn_alertas`, `smn_acp`, `rutas_ra`, `pasos_gna`, `aparcaderos`, `snmf`, `fwi`.
  Los registros son protegidos; el permiso institucional es para el fin por el que se otorgó.
- **Sin nada declarado** (riesgo abierto, no permiso): `vialidad_nacional`, `vialidad_cordoba`, `vialidad_mendoza`,
  `pasos_ar`, `pasos_cl`, `ana`, `ina*`, `shn`, `dnv_obras`, `fadeeac`, `dvba`, `focos_viirs`
  (salvo lo que afirma A), `tiepre` (salvo lo que afirma A), `mojones_km`, `red_vial`,
  `puentes_limitados`, `tmda`.
- **Sin permiso documentado y contenido de terceros**: `medios`, `ruta0`, `tomtom` (contractual).

## Hay que resolver antes de vender

En orden de lo que rompe más si aparece una restricción, y qué acción concreta cierra cada uno:

1. **Portal MinSeg / SINAME** — autorización formal (AFE, Res. 225/2023 Art. 6) que cubra
   consulta automatizada, almacenamiento, presentación a clientes y redistribución de
   `Rutas_RA`, `Pasos_Fronterizos_GNA`, `Alertas_SMN`, `SMN_aviso_corto_plazo`,
   `Aparcamiento_*`, `indices_kriging`, formulario de eventos y `kmRutaNacionales`. Mientras
   tanto, para lo que tiene upstream público ya existe el camino: `smn_cap` (SMN), `pasos_ar`
   (pasos), SIG Vial (progresivas). Lo que **no** tiene upstream público hoy: `Rutas_RA`,
   `Pasos_Fronterizos_GNA`, `Aparcamiento_*`, `indices_kriging`, formulario de eventos.
2. **Open-Meteo** — ⛔ **DECIDIDO EL 2026-08-20: no se contrata por ahora.** El pendiente queda
   ABIERTO y con eso `clima`, `reanalisis` e `inundacion` **siguen siendo no comerciales por
   contrato** mientras se use el plan gratuito. No es un hueco de relevamiento sino una decisión
   tomada: lo que falta es plata, no información. Sigue valiendo para un observatorio interno.
   Lo que cierra el pendiente, cuando se decida: contratar el plan comercial
   (`customer-api.open-meteo.com` + `apikey`),
   que cierra las **tres** fuentes de una vez: `clima`, `reanalisis` **e `inundacion`**. No hay
   que elegir entre no vender el pronóstico de caudal y reimplementar el acceso directo a
   Copernicus: el "NC" nunca fue del dato (licencia CEMS-FLOODS, sin cláusula non-commercial, y
   CC-BY en EWDS desde el 2025-07-02) sino del plan gratuito de Open-Meteo. Falta además sumar
   la atribución de CEMS (*"Generated using Copernicus Emergency Management Service information
   [Year]"*) donde ya está la de Open-Meteo (`web/app/layout.tsx`).
   **[NO VERIFICADO] los montos**: se citan USD 29/mes (Standard) y USD 99/mes (Professional),
   sin confirmar contra la página de pricing. Verificado sólo la **estructura** de planes.
3. **TomTom** — leer el contrato del plan: atribución, almacenamiento, presentación a terceros y
   redistribución de incidentes. Hoy es `UNKNOWN` en A y NULL en B.
4. **CONAE SAOCOM** — resolver con CONAE la restricción de uso comercial de `DSS_MSM/MSMKR/PSM/PSMKR`
   o dejar el modulador sólo sobre API/percentiles/curva (que hoy sostienen el cálculo, pero
   tampoco tienen declaración publicada: pedirla).
5. **Organismos públicos sin términos** — un pedido por organismo (Ley 27.275 o mail
   institucional) que confirme reuso y redistribución: SMN (`tiepre` y zonas/umbrales; confirmar
   CC BY 2.5 AR vs 4.0), INA (a5 y WFS), SHN (CAP), DNV (SIG Vial, PDF de puentes, TMDA), IGN
   (WFS de rutas y provincias), Vialidad Nacional (Sheet), Policía de Córdoba, DVBA, ANA Brasil,
   MOP Chile, `argentina.gob.ar` (pasos). Es una carta, no ingeniería.
6. **NASA FIRMS / Esri** — verificar en B la política de datos de FIRMS y los términos del
   FeatureServer de Esri (`services9.arcgis.com`) por el que se lee; A dice "público con
   atribución" y hoy la atribución no está puesta en la web.
7. **Contenido de terceros** — `medios` (derechos de los medios: mostrar cita y enlace, no el
   texto), `ruta0` (sitio privado sin términos: o se consigue un acuerdo o se saca antes de
   vender), `fadeeac` (gremial, republica a DVBA: preferir `dvba` como fuente citada).
8. **Poner la atribución que ya se debe** — hoy sólo está la de Open-Meteo en
   `web/app/layout.tsx`. Faltan SMN (`smn_cap`, `tiepre`), CONAE (leyenda literal SAOCOM si se
   muestra), ANA, DNV, MinSeg (`pasos_*`, `aparcaderos`), MOP Chile. Es la condición de las
   licencias CC BY y de todos los `requiere_atribucion = true` de la tabla.
