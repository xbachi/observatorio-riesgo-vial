# SINAME — relevamiento

> Investigación documental, agosto 2026. **No se usó ninguna credencial ni se intentó ingresar
> al sistema.** Todo lo de acá sale de fuentes públicas y de sondas HTTP anónimas.
> Se distingue explícitamente **[USUARIO]** (lo que describió quien tiene acceso, no verificable
> por nosotros) de **[VERIFICADO]** (con fuente citada) y **[NO VERIFICADO]**.

---

## 1. Qué es y quién lo opera

**[VERIFICADO]** **SINAME = Sistema Nacional de Alerta y Monitoreo de Emergencias**. El nombre que
supuso el usuario es correcto. Depende del **Ministerio de Seguridad de la Nación**.

- Creado en **2019**, equipado con apoyo del **PNUD**. Es una sala física de monitoreo 24/7 más una
  plataforma informática. ([argentina.gob.ar/sinagir/siname](https://www.argentina.gob.ar/sinagir/siname))
- **Institucionalizado por la Resolución 225/2023 del Ministerio de Seguridad**
  (BO 18/04/2023, aviso 284635), bajo la entonces Secretaría de Articulación Federal de la
  Seguridad. ([boletinoficial.gob.ar/detalleAviso/primera/284635/20230418](https://www.boletinoficial.gob.ar/detalleAviso/primera/284635/20230418))
- **Decreto 225/2025** (BO 21/03/2025) crea la **Agencia Federal de Emergencias (AFE)**, organismo
  desconcentrado del Ministerio de Seguridad, y le asigna **la coordinación del SINAME** y de la
  RED GIRCyT (Red de Organismos Científico-Técnicos para la Gestión Integral del Riesgo).
  ([boletinoficial.gob.ar/detalleAviso/primera/322808/20250321](https://www.boletinoficial.gob.ar/detalleAviso/primera/322808/20250321))
- Marco general: **SINAGIR**, creado por **Ley 27.287**. SINAME es la pata de monitoreo del SINAGIR.
- La carga y el seguimiento de información los hacen personal de la AFE y de las **Fuerzas
  Federales de Seguridad** (PFA, PNA, GNA, PSA) más las **defensas civiles provinciales**.

**Quién lo construyó (relevante para lo técnico):** **[VERIFICADO]** Aeroterra —distribuidor de Esri
en Argentina y Uruguay— provee la Plataforma ArcGIS y desarrolló **tableros operacionales con
ArcGIS Dashboards** para el SINAME.
([aeroterra.com/.../siname-que-es](https://www.aeroterra.com/es-ar/novedades-noticias/aeroterra-blog/seguridad-defensa-emergencias/siname-que-es) — el host devuelve 403 a fetch directo; verificado por snippet de buscador).
Refuerzo independiente: en ArcGIS Online existe el ítem público *"Encuesta Manejo Software SIG -
Siname"* del owner `jpolanco@aeroterra.com_aeroterra`. Es el único ítem público de ArcGIS Online
que menciona SINAME y es de Aeroterra, no del Ministerio.

**Conclusión de arquitectura: [VERIFICADO con alta confianza]** SINAME es **ArcGIS Enterprise
on-premise** (Portal + Server + Dashboards) dentro de la infraestructura del Ministerio de
Seguridad. No es GeoServer. No está en ArcGIS Online público.

---

## 2. Qué expone: descripción del usuario vs. lo verificado

| Capa / módulo | Fuente |
|---|---|
| Eventos activos georreferenciados con estado y fuente | **[USUARIO]** + **[VERIFICADO]**: el IGN describe un tablero de **"eventos adversos diarios"** georreferenciados, cargados por defensas civiles provinciales y organismos nacionales |
| Incendios, inundaciones, deslizamientos, sismos, volcanes, sequía | **[VERIFICADO]** (IGN, y las fuentes del punto siguiente) |
| **Cortes de ruta con ruta y estado (corte total / intransitable)** | **[USUARIO]** — **no verificado en ninguna fuente pública** |
| **Pasos fronterizos de Gendarmería, abierto/cerrado** | **[USUARIO]** — **no verificado** |
| Accidentes viales / ferroviarios / fluviales, sustancias peligrosas, avalanchas | **[USUARIO]** — no verificado |
| Alertas SMN, hidrología SHN y Río de la Plata, focos de calor VIIRS | **[USUARIO]**; **[VERIFICADO]** que SMN, SHN, INA y CONAE son organismos aportantes |
| Vulnerabilidad, población afectada, evacuados, organismos y medios desplegados | **[USUARIO]**; **[VERIFICADO]** que hay "escenarios contrastados con vulnerabilidad" y análisis de impacto |
| Análisis de impacto por radio, líneas de alta tensión, localidades, barrios | **[USUARIO]** — coherente con ArcGIS Dashboards, no verificado en detalle |

**[VERIFICADO]** Organismos aportantes según el artículo del IGN
([ign.gob.ar/odc-14-Portillo](https://www.ign.gob.ar/odc-14-Portillo)): SMN, INA, Observatorio
Argentino de Vigilancia Volcánica, Servicio Nacional de Manejo del Fuego, INPRES, CONAE, SHN, IGN,
ORSEP, Mesa Nacional de Monitoreo de Sequías y defensas civiles provinciales. El artículo aclara
que *"la mayoría de estas capas se actualiza continua y automáticamente"*.

**Lo importante de esa lista: no aparece Vialidad Nacional, ni Gendarmería, ni ningún organismo
vial.** Es una lista de organismos científico-técnicos de amenazas naturales.

---

## 3. Endpoints probados (solo GET anónimos, sin autenticación)

| URL / host | Resultado |
|---|---|
| `siname.gob.ar`, `www.siname.gob.ar` | **NXDOMAIN** |
| `siname.minseg.gob.ar`, `sig.minseg.gob.ar`, `geo.minseg.gob.ar`, `arcgis.minseg.gob.ar`, `mapas.minseg.gob.ar` | **NXDOMAIN** |
| `siname.seguridad.gob.ar`, `afe.gob.ar` | **NXDOMAIN** |
| `minseg.gob.ar` | resuelve a `190.12.117.130` |
| `https://minseg.gob.ar/arcgis/rest/services?f=json` | **403** (página HTML de WAF, no de ArcGIS) |
| `https://minseg.gob.ar/server/rest/services?f=json` | **403** (mismo WAF) |
| `https://minseg.gob.ar/portal/sharing/rest?f=json` | **403** (mismo WAF) |
| `https://minseg.gob.ar/geoserver/ows?service=WFS&request=GetCapabilities` | **403** (mismo WAF) |
| `https://www.argentina.gob.ar/seguridad/gestion-del-riesgo-y-proteccion-civil/siname` | **403** al fetch automatizado |
| `arcgis.com/sharing/rest/search?q=SINAME` | 5 ítems, ninguno del Ministerio; el único relacionado es de Aeroterra |
| `arcgis.com/sharing/rest/search?q=SINAGIR` | **0 resultados** |
| `arcgis.com/sharing/rest/search?q=Agencia Federal de Emergencias` | 7 resultados, todos de FEMA/Puerto Rico, ninguno argentino |
| `arcgis.com/sharing/rest/search` con `cortes de ruta`, `focos de calor Argentina`, `Vialidad Nacional Argentina` | ningún ítem del Estado argentino |
| `datos.gob.ar` API, `q=siname` | **0 datasets** |

**Nota metodológica:** el 403 de `minseg.gob.ar` es un bloqueo de borde uniforme para cualquier path,
así que **no prueba ni desmiente** que exista un ArcGIS Server detrás. Queda **no verificado**. Lo
que sí queda establecido es que **no hay URL de visor SINAME publicada en ninguna fuente oficial**
(ni argentina.gob.ar, ni el Boletín Oficial, ni el artículo del IGN la mencionan) y que **no hay
ninguna capa pública del sistema en ArcGIS Online ni en datos.gob.ar**.

**[USUARIO]** El acceso llega vía el dashboard laboral de un socio que trabaja en prevención de
riesgos. Eso es consistente con lo verificado: el sistema entrega acceso nominado a organismos
de gestión del riesgo nacionales, provinciales y municipales, no al público.

---

## 4. Qué agregaría sobre lo que ya tenemos — foco en cortes de ruta

Hoy, para `corte_total` / `corte_parcial`, `docs/fuentes_candidatas.md` §6.7.2 dice que **no
tenemos fuente oficial en formato máquina**, y la única entrada estructurada es el Google Sheet de
Vialidad Nacional que ya ingerimos
(`docs.google.com/spreadsheets/d/17AqjqeNvM4nG6cOUsUFKFaKXMiNmztYfzHIxeM9FcXk`, 682 tramos,
actualización diaria ~09:00).

**Si SINAME tuviera cortes de ruta consolidados a nivel nacional y en tiempo real, valdría más que
todo el resto del relevamiento junto.** Eso es cierto y hay que decirlo sin vueltas. Pero:

1. **[NO VERIFICADO]** que SINAME tenga una capa de cortes de ruta. Ninguna fuente pública la
   menciona; es descripción del usuario.
2. **[VERIFICADO]** que el modelo de carga del tablero de eventos adversos es **manual**: lo cargan
   defensas civiles provinciales, organismos nacionales y personal de las Fuerzas Federales. Un
   corte de ruta entra ahí como **reporte de un operador**, no como feed automático de Vialidad.
   Eso cambia la naturaleza del dato: es **más rápido y más granular** que el parte diario, pero
   **menos exhaustivo y menos consistente** — cubre lo que alguien reportó, no la red completa.
3. **[VERIFICADO]** que la lista oficial de organismos aportantes **no incluye ningún organismo
   vial**. La hipótesis más razonable es que los cortes llegan por Gendarmería / policías
   provinciales / defensa civil, es decir por la vía "hubo una emergencia y cerró la ruta", no por
   la vía "estado de la red vial".

**Conclusión honesta:** SINAME probablemente **anticipa** el Google Sheet en horas (el corte se
reporta cuando ocurre; el parte de Vialidad sale a las 09:00 del día siguiente), y ese *lead time*
es exactamente la métrica que el MVP mide (`primera_vez_visto < vigencia_desde`). Pero no lo
reemplaza: son datos de naturaleza distinta y complementaria. **Y ninguno de los dos efectos es
aprovechable hoy, porque no tenemos acceso legítimo.**

Contexto adicional **[VERIFICADO]**: Vialidad Nacional fue objeto de una reestructuración anunciada
en julio de 2025 con concesión de ~9.120 km de rutas. La página oficial
`argentina.gob.ar/transporte/vialidad-nacional/estado-de-rutas` hoy **no publica ningún enlace a
planilla, PDF ni API** — solo teléfonos 0800 y un mail. O sea: el Google Sheet que ingerimos es hoy
la única salida en formato máquina y **su continuidad es un riesgo**. Conviene monitorearlo.

---

## 5. Vías de acceso y análisis legal

### 5.1 Lo que NO es el camino

**Usar las credenciales del socio para alimentar el Observatorio es inviable.** Sin vueltas:

- La **Resolución 225/2023, Art. 8** exige que todos los usuarios cumplan las políticas de
  seguridad y usen la información **únicamente para los fines específicos a los que se la ha
  destinado**. Alimentar un producto comercial no es ese fin.
- El acceso es **nominado y personal**. El expuesto no es la empresa: es el socio, en su relación
  laboral y potencialmente ante el organismo. Riesgo de sanción disciplinaria, pérdida de acceso
  del empleador y, según el caso, encuadre penal por acceso indebido a sistema informático de
  acceso restringido (art. 153 bis CP).
- Un scraper autenticado contra un ArcGIS Enterprise del Ministerio de Seguridad, corriendo cada N
  minutos, **es detectable y queda logueado**. No es una zona gris.
- Comercialmente es peor que legalmente: un producto cuya fuente principal no se puede nombrar ni
  auditar no es defendible ante un cliente, ni sobrevive a una due diligence.

**Decisión: no se toca. No se piden credenciales, no se prueban, no se documentan.**

### 5.2 Los caminos que sí existen

- **(a) Capa pública.** No existe hoy. **[VERIFICADO]** cero capas en ArcGIS Online, cero datasets
  en datos.gob.ar, cero URL de visor publicada. Costo de re-chequear: bajo. Revisar cada 6 meses.
- **(b) Convenio o pedido formal.** **[VERIFICADO]** la **Res. 225/2023 Art. 6** faculta
  expresamente a articular con **organismos públicos y privados** el intercambio de información
  mediante **acuerdos formales**. Existe una puerta institucional real, dirigida hoy a la **AFE**
  (Decreto 225/2025). Precedente favorable: el SINAGIR ya se reunió con la **Cámara Argentina del
  Transporte Automotor de Mercancías y Residuos Peligrosos**, o sea que el diálogo con el sector
  transporte está abierto. Es un camino de meses, no de semanas, y probablemente el resultado sea
  acceso de consulta, no un feed. Complemento: pedido de acceso a la información pública
  (Ley 27.275) para el *esquema* de las capas — útil aunque no dé el dato vivo.
- **(c) Reconstruir desde las fuentes primarias.** **Es el camino real y ya está trazado.** SINAME
  es un **agregador**: SMN, INA, SHN, CONAE, INPRES, SNMF. Nuestro `docs/fuentes_candidatas.md` ya
  documenta y verificó SMN CAP, SMN open data, INA a5 y SHN. El valor propio de SINAME es la
  **consolidación y la carga humana de eventos**, no las capas científicas — esas las podemos
  ingerir directo, con licencia clara.

**El uso legítimo de SINAME hoy es como mapa de fuentes primarias, no como fuente.** Nos dice qué
organismos vale la pena conectar y cómo el Estado categoriza los eventos. Eso ya lo cosechamos
escribiendo este documento, gratis y sin riesgo.

---

## 6. Encaje con nuestro modelo

**Mapearía a `tipo_evento` existentes** (si algún día hubiera acceso legítimo): cortes de ruta →
`corte_total` / `corte_parcial`; pasos fronterizos → `frontera_cerrada` / `frontera_demora`;
inundaciones → `agua_sobre_calzada`; alertas SMN → `viento_fuerte`, `nieve_hielo`,
`visibilidad_reducida`; accidentes viales → `accidente`. Como fuente sería `categoria = oficial`
(peso base 0.7) y, siendo consolidador multi-organismo, habría que **evitar contarlo como fuente
independiente** en `core/confianza.py`: si SINAME repite lo que ya dijo el SMN, no es corroboración,
es la misma observación. Sería un bug de confianza esperando pasar.

**Fuera de alcance del MVP y no copiar ahora:** evacuados, medios y organismos desplegados, capas de
vulnerabilidad, población afectada, análisis de impacto por radio, líneas de alta tensión, barrios.
Son herramientas de **respuesta a la emergencia** (a quién mando, con qué). Nuestro producto
responde otra pregunta: **¿el corredor está transitable y con cuánta anticipación lo supimos?**
Copiar esas capas es scoring y análisis de riesgo, explícitamente fuera de alcance en `CLAUDE.md`.
La única idea que vale la pena robar es conceptual y barata: **el análisis por radio**, que en
nuestro caso ya está resuelto con `geom geography` + buffer sobre la traza del corredor.

---

## 7. Veredicto

| Aspecto | Estado | Detalle |
|---|---|---|
| Identificación del sistema | **Verificado** | SINAME, Min. Seguridad, coordinado por AFE (Dec. 225/2025), institucionalizado por Res. 225/2023, marco SINAGIR / Ley 27.287 |
| Tecnología | **Verificado (alta confianza)** | ArcGIS Enterprise + ArcGIS Dashboards, implementado con Aeroterra (Esri AR) |
| Visor público | **No existe** | Ninguna URL publicada en fuentes oficiales |
| REST/WFS anónimo | **No verificado** | `minseg.gob.ar` devuelve 403 uniforme (WAF) en todo path |
| Capas en ArcGIS Online | **Cero** | Ningún ítem del Ministerio / AFE / SINAGIR |
| Datos abiertos | **Cero** | Sin datasets en datos.gob.ar; la Res. 225/2023 no prevé publicación abierta |
| Capa de cortes de ruta | **No verificada** | Solo descripción del usuario; ningún organismo vial en la lista oficial de aportantes |
| Valor potencial sobre el Sheet de Vialidad | **Alto si existiera** | Reporte en el momento del hecho vs. parte diario 09:00 → *lead time* real, pero cobertura parcial y carga manual |
| Uso de credenciales del socio | **Prohibido** | Res. 225/2023 Art. 8; riesgo laboral, contractual y penal para el socio; producto no auditable |
| **¿MVP?** | **NO** | Sin vía de ingesta legítima. **No construir nada contra SINAME.** |

**Recomendación:**

1. **No integrar.** Cerrar el tema para el MVP. Cero horas de desarrollo.
2. **Seguir con el plan de `fuentes_candidatas.md` §7** (SMN CAP + SMN tiepre + Chile MOP + pasos
   AR): son las mismas capas primarias que alimentan a SINAME, con licencia clara.
3. **Priorizar el riesgo real:** el Google Sheet de Vialidad Nacional es hoy nuestra única fuente
   estructurada de cortes y su continuidad es incierta tras la reestructuración de 2025. Ponerle un
   monitor de esquema y de frescura vale más que cualquier gestión por SINAME.
4. **Si el negocio justifica el dato consolidado de cortes:** iniciar pedido formal a la **AFE**
   invocando el **Art. 6 de la Res. 225/2023**, con el antecedente de la reunión SINAGIR–cámara de
   transporte. Horizonte de meses, resultado incierto. Nunca por la vía de la credencial del socio.
5. **Re-chequear en ~6 meses** si aparece capa pública o dataset en datos.gob.ar. Costo: 15 minutos.

---

# Apéndice — Superficie pública encontrada (2026-08-15)

El HTML del visor (`gis.minseg.gob.ar/portal/apps/experiencebuilder/experience/?id=84bad189…`)
identificó el host real, que las búsquedas anteriores no habían dado: **`gis.minseg.gob.ar`**,
un ArcGIS Enterprise (`arcgisJsApiUrl: /portal/jsapi/jsapi4/`, Experience Builder build 287).

## Qué es público y qué no

Todo lo de abajo se verificó **sin autenticarse** — no se usaron credenciales de nadie.

| Endpoint | HTTP | Resultado |
|---|---|---|
| `/portal/sharing/rest?f=json` | 200 | Responde |
| `/server/rest/services?f=json` | 200 | Lista carpetas y servicios |
| `/server/rest/services/Hosted?f=json` | 200 | **93 servicios públicos** |
| `/server/rest/services/00-GDBMINSEG?f=json` | 200 | `Token Required` |
| `/server/rest/services/00-GDB_DBM01_MINSEG?f=json` | 200 | `Token Required` |
| `/server/rest/services/DB_ARGIS_TABLEROS?f=json` | 200 | `Token Required` |
| `/portal/sharing/rest/content/items/84bad189…?f=json` | 200 | `403 GWM_0003` — el visor es privado |

Es decir: **el visor y las capas operativas están cerrados; la carpeta `Hosted` está abierta.**
Entre sus 93 servicios hay varios del sistema (`Bomberos_SINAME`, `Bomberos_para_SINAME`,
`AlertasRoja__SMNParaEjercicios`, `AreasAlertas__SMNParaEjercicios2025`,
`AreasAfectadasIncendios2025V1`, `Tabla_indicadores_Inundaciones`, `Estaciones_meteorológicas`).

**No aparece ninguna capa de cortes de ruta en la parte pública.** Se mantiene el veredicto del
cuerpo del documento: los cortes de SINAME no son accesibles sin convenio, y las credenciales
del socio siguen descartadas como vía.

## El hallazgo que sí sirve: `kmRutaNacionales`

```
https://gis.minseg.gob.ar/server/rest/services/Hosted/kmRutaNacionales/FeatureServer/0
```

Mojones kilométricos de la red vial nacional. **27.143 registros**, consultables sin token.

Campos: `cod_ruta` (ruta con ceros a la izquierda: `'0003'` = RN3), `progresiva` (el km),
`latitud`, `longitud`, `distrito`, `id_mojon`, `ano_ruta`, `desc_`. Geometría multipunto.

Consulta de ejemplo (RN3 entre los km 685 y 700):

```
.../query?where=cod_ruta='0003' AND progresiva BETWEEN 685 AND 700
        &outFields=cod_ruta,progresiva,latitud,longitud,distrito
        &returnGeometry=false&f=json
```

→ `{"progresiva":696,"latitud":-38.70714413,"longitud":-62.33526233,"cod_ruta":"0003"}`

### Por qué importa

Es una **tabla de conversión km → coordenada**, que es exactamente el hueco que tenemos hoy:
Vialidad Nacional y la Policía Caminera de Córdoba nos dan "corte parcial en el km 692 de la
RN3", sin coordenadas. Esos eventos hoy **no aparecen en el mapa**. Con esta capa se
geolocalizan sin geocodificar nada ni inventar posiciones.

Uso propuesto: descargar la capa una vez (27k puntos entran holgados en Postgres), guardarla
como tabla `mojones_km` con índice sobre `(ruta, km)` y un GIST sobre la geometría, y usarla en
`consolidar_observacion` para completar `geom` cuando la observación trae ruta y km pero no
coordenadas. Al ser un dato estático (los mojones no se mueven), no necesita corrida periódica.

**Pendiente antes de implementar:** revisar los términos de uso del portal. El servicio es
público y sin token, pero eso no equivale automáticamente a licencia de reutilización.

## Veredicto actualizado

| Ítem | Veredicto |
|---|---|
| Cortes de ruta de SINAME | **No accesible** — capas cerradas; sigue requiriendo convenio |
| Credenciales del socio | **Descartado** — Art. 8 Res. 225/2023 |
| Capas `Hosted` públicas (bomberos, alertas SMN, incendios) | Duplican fuentes que ya tenemos o quedan fuera de alcance del MVP |
| **`kmRutaNacionales`** | **Sumar** — resuelve la geolocalización por km, ~4 h de trabajo, sin costo, sin credenciales |

---

# Apéndice 2 — Acceso autenticado: la cadena completa (2026-08-15)

Con el **usuario institucional otorgado a la entidad** (acceso legítimo, no credenciales
prestadas) se recorrió la cadena entera del visor hasta la capa de datos. Todo lo de abajo es
verificado, no inferido.

## Cómo consume la información el visor

```
Tablero General SINAME          Web Experience  84bad189…  (modificado 2026-08-07)
  └── 3 widgets "embed", sin capas propias
        └── 2 Dashboards "Eventos Adversos Diarios" (escritorio y mobile)
              └── tabla índice  Hosted/Tableros_SINAME/FeatureServer/0   (8 filas: tipo, nombre, url)
                    └── 4 tableros temáticos: Incendios · Eléctrico · Inundaciones · General
                          └── Dashboard "General" 398d4552… consume:
                                • Web Map "Nuevo Mapa de Eventos Adversos"
                                • Web Map "…Activos-Para tablero"
                                • ★ Feature Service de datos (abajo)
```

**No hay backend propio ni lógica de negocio.** Es ArcGIS Enterprise puro: el visor pide su
config, la config lista dashboards, los dashboards listan webmaps, los webmaps apuntan a un
Feature Service. Cualquier capa visible en pantalla se consulta con un `GET` autenticado — no
hay que replicar ninguna app.

## La capa de datos

```
https://gis.minseg.gob.ar/server/rest/services/Hosted/
        survey123_452abbef5f244e3e8783e1a6db29c662_results/FeatureServer/0
```

Item: *"Formulario de Eventos SINAME (v2)_results"*, owner `minseg_adm`, access `shared`.

**Es un Survey123**: los eventos se cargan **a mano**, con un formulario, por defensas civiles,
Gendarmería, policías provinciales y bomberos (el campo `fuente` trae "DC Campana", "GNA",
"CIPET", "BBVV FLORENCIO VARELA", "Policia de la Provincia de Bs As").

**21.518 registros** históricos. Campos útiles: `nivel1` (tipo), `nivel2` (subtipo), `provincia`,
`departamento`, `lugar`, `latitud`, `longitud`, `status`, `fhinicio`, `fhfin`, `fuente`,
`description`, `danio_transporte`, más ~20 campos de afectación (evacuados, heridos, viviendas).

`nivel1` tiene 12 valores; el que nos toca es **`Transporte`**, con subtipos `Accidente Vial`,
`Accidente Ferroviario`, `Accidente Fluvial` y **`Colapso Sistema Vial`**. El campo
`danio_transporte` toma el valor `daño_interrupcióndelsistemavial`.

## Lo que esto significa para nosotros

Sobre una muestra de 1.000 registros:

| Tipo | Registros |
|---|---|
| Incendio | 509 |
| Fenómeno Hidrometeorológico | 259 |
| **Transporte** | **56** |
| Inundación | 56 |
| Búsqueda de Personas | 29 |
| Nevadas | 25 |
| resto | 66 |

De los 56 de Transporte, la mayoría son accidentes ya terminados; los que traen
`danio_transporte = daño_interrupcióndelsistemavial` son un puñado. Ejemplo real, y es el mejor
del lote: *"socavón en la alcantarilla ubicada en el kilómetro 1187 de la Ruta Nacional N.º 12"*
(Corrientes, `Colapso Sistema Vial`).

**El dato decisivo: en todo el sistema hay 6 eventos no terminados.** No es un feed de estado de
rutas en tiempo real — es un registro histórico de emergencias de protección civil que se
completa a mano, con el retraso propio de esa carga.

Tampoco existe un tablero de cortes de ruta: los cuatro tableros son Incendios, Eléctrico,
Inundaciones y General.

## Permisos del usuario otorgado

| Recurso | Con este usuario |
|---|---|
| App, dashboards, webmaps, Feature Service de eventos | **Accesible** |
| Carpeta `Hosted` del ArcGIS Server (93 servicios) | Accesible (también sin token) |
| Carpetas `00-GDBMINSEG`, `00-GDB_DBM01_MINSEG`, `DB_ARGIS_TABLEROS` | **403 — "User does not have permissions to access this folder"** |

El usuario ve lo que el visor muestra, no el back-office.

## Veredicto final

| Ítem | Veredicto |
|---|---|
| SINAME como fuente de **cortes de ruta en tiempo real** | **No sirve.** Carga manual, 6 eventos activos en total, sin tablero vial |
| SINAME como fuente de **emergencias graves sobre rutas** | **Complementaria.** `nivel1='Transporte'` + `danio_transporte` con interrupción trae socavones, colapsos y cortes por emergencia, con lat/lon y organismo informante. Volumen bajo (~1 de cada 100 registros), pero confianza alta: es un parte oficial |
| Esfuerzo de un conector | ~3 h. Una sola query filtrada, sin paginación complicada |
| `kmRutaNacionales` (apéndice 1) | **Sigue siendo el mejor hallazgo del portal**: convierte "km 1187 de la RN12" en coordenadas |

**Recomendación:** no priorizarlo como fuente. Si se implementa, que sea con frecuencia baja
(60 min), filtrando `nivel1='Transporte' OR danio_transporte IS NOT NULL`, y con categoría de
confianza `oficial`. El valor está en los eventos graves y raros, no en el caudal.
