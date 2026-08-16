# Fuente `ana` — ANA Brasil, telemetría hidrológica

**Agência Nacional de Águas e Saneamento Básico (ANA)**, Brasil.
Serie de nivel/caudal/lluvia de estaciones telemétricas **aguas arriba** del
tramo argentino del Paraná, el Uruguay y el Paraguay.

## Por qué esta fuente

Las cabeceras de los tres ríos están en Brasil. Cuando la crecida llega a
territorio argentino ya entró: el INA la mide cuando ya está adentro, ANA la ve
antes de entrar. El resto de las fuentes del observatorio anticipa **horas**
(un corte, una restricción, un pronóstico de tormenta); ésta anticipa **días**:

| Estación | Río | Ruta que anticipa | Anticipación |
|---|---|---|---|
| Iraí | Uruguay | RN14 (Paso de los Libres – Concordia) | 2–3 días |
| Passo São Borja | Uruguay | RN14 (Santo Tomé) | 1–2 días |
| Uruguaiana | Uruguay | RN14 (hasta Concordia) | 0–3 días |
| Porto Murtinho | Paraguay | RN11 (Formosa – Chaco) | 6–9 días *(hoy sólo lluvia, ver abajo)* |
| Ladário | Paraguay | RN11 (Formosa – Chaco) | 20–45 días |
| Fazenda Buriti | Paraná (tributario) | RN12 — señal de contexto | 8–14 días |

La lista viva, con lat/lon y notas, está en `ingest/config/estaciones_hidro.yaml`.

## Qué NO es

Las filas **no son eventos ni observaciones**, igual que `weather_samples`. Son
mediciones de una serie temporal: un limnímetro dice que el río está a 700 cm,
nadie reportó que la RN14 esté cortada. Por eso `extraer()` devuelve siempre
`[]` y todo se escribe en `niveles_rio` desde el hook `persistir_extra`. Sin
`event_id`, sin `tipo_evento`, sin vigencia: no hay hecho que consolidar ni
contra el cual deduplicar.

Convertir un nivel en una probabilidad de corte es trabajo del **motor de
probabilidad** (otra etapa), que va a leer `niveles_rio`. Acá no se decide nada.

## Contrato del servicio (legacy, verificado 2026-08-15)

SOAP/XML sobre **HTTP GET**, sin credencial. Devuelve un `DataSet` de ADO.NET
(`diffgram`), no un JSON.

### Lista de estaciones

```
GET https://telemetriaws1.ana.gov.br/ServiceANA.asmx/ListaEstacoesTelemetricas
    ?statusEstacoes=0&origem=0
```

~3,8 MB, 5.189 estaciones, HTTP 200 en ~2 s. Campos por estación:
`NomeEstacao`, `CodEstacao`, `Bacia`, `SubBacia`, `Operadora`, `Responsavel`,
`Municipio-UF`, `Latitude`, `Longitude`, `Altitude`, `CodRio`, `NomeRio`,
`Origem`, `StatusEstacao`.

**No la llama el scraper.** Es catálogo, no dato: se usó una vez a mano para
verificar códigos y sacar lat/lon, y esos valores quedaron congelados en el
YAML. Bajar 3,8 MB cada hora para releer 6 filas no tiene sentido.

### Datos de una estación

```
GET https://telemetriaws1.ana.gov.br/ServiceANA.asmx/DadosHidrometeorologicos
    ?codEstacao=77150000&dataInicio=12/08/2026&dataFim=15/08/2026
```

- `dataInicio` es **obligatorio** y el formato es **`dd/mm/yyyy`**. Con el
  parámetro vacío el servicio responde HTTP **200** con un `ErrorTable`:
  `DataInicio é obrigatório, digite: dd/mm/yyyy`. (El endpoint publicado en el
  pedido original traía las fechas vacías: no funciona así.)
- Una fila por medición, cada **15 min**. Campos: `CodEstacao`, `DataHora`,
  `Vazao` (caudal m³/s), `Nivel` (**cm**), `Chuva` (mm). Vienen ordenadas de
  más nueva a más vieja.
- Latencia observada: ~30 min entre `DataHora` y el momento de la consulta.
- 3 días de una estación ≈ 116 KB, ~360 filas, respuesta en <1 s.

### Modos de fallo (todos con HTTP 200)

El servicio **nunca devuelve un código de error HTTP**. Los errores llegan como
`<ErrorTable><Error>…</Error></ErrorTable>` dentro de un 200. El scraper los
detecta por contenido, no por status:

| Texto | Significado | Qué hace el scraper |
|---|---|---|
| `DataInicio é obrigatório…` | bug nuestro en los parámetros | corrida `error` |
| `Sem dados para esta estação… no período solicitado!` | estación viva pero sin telemetría | se saltea, se loguea, la corrida sigue |

Hay un tercer modo, más silencioso: la estación **responde con filas pero con
campos vacíos**. Verificado en la primera corrida real: **Porto Murtinho
(`67100000`) devolvió 361 lecturas con `Chuva` y con `Nivel`/`Vazao` vacíos**, y
Ladário devolvió nivel y lluvia pero no caudal. No es un error: los campos
ausentes se guardan como `NULL` (regla del proyecto) y la serie sigue siendo
útil por lo que sí trae. Vale la pena mirarlo antes de confiar en una estación:

```sql
SELECT codigo_estacion, count(*) AS filas, count(nivel_cm) AS con_nivel,
       count(caudal_m3s) AS con_caudal, count(lluvia_mm) AS con_lluvia
  FROM niveles_rio GROUP BY 1 ORDER BY 1;
```

## El agujero del Alto Paraná (limitación real, sin resolver)

**Los dos códigos del Paraná del pedido original no sirven.** `64843010`
(Guaíra Porto) y `64918100` (R-4, Foz do Iguaçu) **existen** y figuran
`StatusEstacao = Ativo` en el catálogo, pero `DadosHidrometeorologicos`
responde `Sem dados para esta estação`. Quedaron en el YAML con `activa: false`
y el motivo escrito, para no volver a probarlas.

No es un problema de esas dos estaciones. Buscando el reemplazo aguas arriba
apareció un patrón: **sólo alimentan el servicio de telemetría las estaciones
operadas por SGB-CPRM con responsable ANA.** Las operadas por concesionarias
(ITAIPU, IAT-PR, COPEL, ENGIE, CESP, Céu Azul) figuran activas y no devuelven
nada. Verificado uno por uno el 2026-08-15:

- Falla: `64843010`, `64918100`, `64575003`, `02253016`, `64580010`,
  `64859900` (Paraná), `65986900`, `65999030` (Iguazú).
- Responde: `74100000`, `77150000`, `75780000`, `74800000`, `67100000`,
  `66825000`, `63970000` — todas SGB-CPRM.

Y **todo el Alto Paraná cerca de la frontera está instrumentado por ITAIPU e
IAT-PR**. Filtrando el catálogo, en las subcuencas 62–65 (cuenca del Paraná) la
única estación SGB-CPRM activa que no es un piezómetro es `63970000` (Fazenda
Buriti, río Pardo, MS): un tributario ~1.400 km aguas arriba de Posadas y por
**encima** de Itaipu.

**Conclusión honesta: hoy no tenemos anticipación útil sobre la RN12.** Fazenda
Buriti quedó `activa: true` pero documentada como *señal de contexto*, no como
pronóstico: como Itaipu regula lo que llega a Posadas, cuánta agua entra al
sistema no dice cuánta sale. Los caminos reales para tapar el agujero son otra
fuente, no otra estación de ANA:

- **Open-Meteo Flood** (`flood-api.open-meteo.com`), que sirve el pronóstico de
  caudal de GloFAS en JSON, sin API key y sin dependencias nuevas. Es la
  recomendación de `docs/glofas.md` y daría caudal pronosticado en Posadas.
- **Itaipu Binacional**, que publica cotas y caudales por su cuenta.
- **INA / SNIH** del lado argentino (medición, no anticipación).

## Zona horaria (riesgo asumido, documentado)

`DataHora` viene **sin zona**: `2026-08-15 18:30:00`. El scraper la interpreta
como **hora de Brasilia (UTC−3)** y guarda `medido_en` en UTC.

La evidencia: al momento de la verificación eran las **21:58 UTC** y las siete
estaciones que responden traían su última lectura entre las 17:45 y las 18:30.
Si el campo fuera UTC eso implicaría 3 h 30 min de latencia en un servicio que
mide cada 15 min; leído como UTC−3 la latencia queda en 28 min – 2 h, que es lo
que declara ANA. No es una prueba formal.

Si alguna vez se comprueba que es UTC, **se cambia una sola constante**:
`TZ_ANA` en `fuente.py`. Las filas ya guardadas quedarían 3 h corridas y habría
que reprocesarlas.

## Riesgo: el servicio legacy tiene baja anunciada

ANA anunció el apagado de `telemetriaws1.ana.gov.br/ServiceANA.asmx` en favor
de una API nueva (HidroWebService, REST + JSON, con token). **La prórroga
venció el 30/06/2026: el servicio está funcionando de prestado y puede morir
cualquier día.**

Cómo está manejado en el código:

- Cada estación se pide por separado y en su propio `try`. Una que falla no
  arrastra a las otras: la corrida termina `parcial`, no `error`.
- Si el servicio entero se cae (timeout, DNS, 5xx), la corrida queda registrada
  en `ingestion_runs` con `estado = 'error'` y el mensaje. **El pipeline no se
  rompe ni deja de correr el resto de las fuentes**: el scheduler llama a cada
  fuente en su propio `try`.
- `nota()` deja en la corrida el conteo de estaciones ok / sin datos / con
  error, para que la caída se vea en la salud de fuentes sin leer logs.

### Trámite pendiente (no hecho)

**Pedir el token de la API nueva a `hidro@ana.gov.br`.** Es el único camino de
continuidad. Hasta que llegue, esta fuente vive con fecha de vencimiento. El
día que se tenga el token hay que reescribir sólo `descargar()` y `_filas()`:
`niveles_rio`, el YAML y el resto del pipeline no cambian.

## Presupuesto y frecuencia

Sin costo, sin API key, sin cuota publicada. **Sin LLM**: el XML se parsea con
`xml.etree` de la stdlib, `extraido_por` no aplica porque no hay observaciones.

`frecuencia_minutos = 60`, 6 estaciones activas ⇒ 6 llamadas/hora, ~4.300/mes.
La estación mide cada 15 min, pero cada corrida pide una ventana de 3 días
(`dias_ventana` en el YAML) y hace *upsert*: bajar más seguido no agrega
información y una corrida perdida se recupera sola en la siguiente, sin lógica
de reintento ni de backfill.

Un detalle del runner que importa acá: el dedup por `contenido_hash` corre
**antes** de `persistir_extra`. Si ANA devuelve el XML idéntico al de la corrida
anterior (estación sin lecturas nuevas), el documento se cuenta como repetido y
no se toca la base. Es el comportamiento correcto: no hay nada que escribir.

## Licencia

Datos públicos de ANA / SGB-CPRM (Serviço Geológico do Brasil), de acceso
abierto. Corresponde citar la fuente al publicar.
