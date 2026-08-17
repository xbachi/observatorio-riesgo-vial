# Fuente `orsep` — presas: existe como capa SINAME, con estado operativo real

**ACTUALIZACIÓN 2026-08-17 — corrige el veredicto de abajo.** Todo lo que
sigue (hasta "Estado en la base") es la investigación original del
2026-08-16 sobre la **web pública**, y su conclusión sigue siendo cierta
*para ese canal*: no hay, ni hubo, un endpoint HTTP público con el caudal
erogado de las presas. Lo que cambia es que **el portal SINAME (canal
protegido, no la web pública) sí tiene ese dato**: la capa
`Hosted/ORSEP_Presas/FeatureServer/0` trae, por presa,
`caudal_erogado_total__qe_`, `caudal_de_aporte__qa_`, `nivel_de_embalse`,
`tendencia` y `estado`, con valores DISTINTOS por presa (no es un catálogo de
nombres: Futaleufú trae `"220,26"` m³/s y `"normal"`; Florentino Ameghino
trae `"S/D"` y `"N/C"`). Es exactamente el dato que la investigación de abajo
buscó sin encontrar — sólo que estaba detrás de la credencial institucional
del Ministerio de Seguridad, no en `orsep.gob.ar` ni en `argentina.gob.ar`.

**Matiz que no hay que perder**: las 21 filas de la capa comparten
EXACTAMENTE la misma `fecha` (2025-06-01) y `ultima_fecha` (2025-06-02) — un
solo lote, no 21 lecturas independientes. Medido hoy (2026-08-17), ese lote
tiene **más de un año**. No es un semáforo operativo en vivo: es un valor
real que alguien carga a mano de tanto en tanto (la copia hermana
`Hosted/ORSEPpresas/FeatureServer/0` tiene un lote todavía más viejo,
`fecha` 2022-07-27 con `last_edited_date` 2023-11-13 — confirma el patrón de
"recarga manual esporádica", no de stream muerto). La fuente reabierta
(`sources/orsep/fuente.py`) sondea la capa **diariamente**
(`frecuencia_minutos = 1440`) y, mientras ORSEP no publique un lote nuevo,
cada corrida hace upsert sin insertar ninguna fila nueva en `niveles_presa`
(mismo `medido_en`) — comportamiento correcto, no una falla.

**Tampoco son las 31 presas fiscalizadas** que lista este mismo documento más
abajo. La capa trae 21, con al menos dos fusiones evidentes
("Barreales - Loma de la Lata" junta dos nombres del registro;
"Mari Menuco - P. Banderita" junta otros dos) y tres nombres que NO están en
el registro de 31 (`Cabra Corral`, `El Tunal`, `El Cadillal`). No se investiga
esa discrepancia acá — se deja anotada porque cualquier conteo "21 de 31"
sería falso sin resolverla. **Salto Grande y Yacyretá siguen sin aparecer**:
confirma lo que ya se sabía, son binacionales, no fiscalizadas por ORSEP —
la corrección de abajo ("La corrección que importa más que la caída") sigue
en pie.

Implementación: migración `090_presas.sql` (catálogo `presas` + `tramo_presa`
a 20 km sin dirección de flujo, y tabla de medición `niveles_presa`),
`sources/orsep/carga.py::cargar_presas(cur)` (catálogo, una vez — sin
subcomando CLI, `uv run python -m sources.orsep.carga`) y
`sources/orsep/fuente.py::FuenteOrsep` (medición periódica, registrada en
`core/registro.py`). `sources.activa` pasó a `true`.

---

# (original, 2026-08-16) — investigación sobre la web pública

**Veredicto original: no hay ninguna forma HTTP PÚBLICA de obtener el caudal
erogado de las presas argentinas.** Verificado el 2026-08-16. La fuente había
quedado dada de alta en `sources` con `activa = false` (migración 051); la
actualización de arriba la reabre.

No había scraper ni nada preparado hasta la actualización de arriba.

## Por qué se buscó

El razonamiento que la motivaba es bueno y sigue siendo bueno: **una presa que
abre compuertas es una crecida programada aguas abajo, con horas de
anticipación y sin incertidumbre meteorológica.** No es un pronóstico de que
puede llover; es agua que ya va en camino porque alguien decidió soltarla. De
todo lo que ingerimos, sería lo único determinístico.

Y tapaba un agujero anotado: nuestras estaciones de Concordia y Posadas
(`estaciones_hidro`, fuente `ina`) están **aguas abajo de Salto Grande y de
Yacyretá**, y GloFAS —lo que usa `sources/inundacion`— no modela la operación de
las represas. Hoy pronosticamos el agua que llega, no la que el operador
decide soltar.

## Lo que se verificó, con la llamada y la respuesta

Todo con `-A "Mozilla/5.0 ... Chrome/126.0 ..."`, porque los `.gob.ar` suelen
contestar 403 al User-Agent de una librería (es exactamente lo que había pasado
con el SHN, ver `sources/shn/FUENTE.md`). Acá no cambió nada: el problema no es
el WAF.

### 1. El dominio propio: apagado y redirigido, sin backend

```
dig +short orsep.gob.ar          -> 186.33.212.105
dig +short www.orsep.gob.ar      -> 186.33.212.105
dig +short alerta.orsep.gob.ar   -> (vacío)
dig +short datos.orsep.gob.ar    -> (vacío)
dig +short sig.orsep.gob.ar      -> (vacío)

curl https://www.orsep.gob.ar/
  curl: (60) SSL: no alternative certificate subject name matches
        target host name 'www.orsep.gob.ar'

openssl s_client -connect www.orsep.gob.ar:443
  subject= C=AR, ST=Ciudad Autónoma de Buenos Aires,
           O=SECRETARIA DE INNOVACION, CIENCIA Y TECNOLOGIA,
           CN=*.argentina.gob.ar
  Verify return code: 0 (ok)

curl -k https://www.orsep.gob.ar/   -> 503
curl    http://www.orsep.gob.ar/    -> 503
  <html><body><h1>503 Service Unavailable</h1>
  No server is available to handle this request.</body></html>
```

Esto es más específico que "está caído", y el matiz importa para decidir si
vale la pena volver a intentar: **el dominio se apagó y se apuntó a la
infraestructura compartida del portal `argentina.gob.ar`** (esa IP sirve un
certificado wildcard válido de `*.argentina.gob.ar`, que naturalmente no cubre
`orsep.gob.ar`), **y del otro lado no quedó ningún backend**. No es un servidor
sobrecargado que mañana vuelve: es una migración que dejó el nombre colgado.
Los tres subdominios candidatos ni siquiera tienen registro DNS.

### 2. La sección del portal: viva pero rota, y sin datos

```
curl https://www.argentina.gob.ar/orsep                                  -> 200
curl https://www.argentina.gob.ar/orsep/registro-de-presas-fiscalizadas  -> 200
curl .../registro-de-presas-fiscalizadas/regional-norte                  -> 404
curl .../registro-de-presas-fiscalizadas/regional-cuyo-centro            -> 404
curl .../registro-de-presas-fiscalizadas/regional-comahue                -> 404
curl .../registro-de-presas-fiscalizadas/regional-patagonia              -> 404
```

Las cuatro subpáginas regionales **que la propia página índice enlaza** están
en 404. La sección no está incompleta: está rota y sin mantenimiento.

Lo único aprovechable es la lista de nombres del registro de presas
fiscalizadas (ver abajo). Sin coordenadas, sin cotas, sin caudales, sin fecha.

### 3. Datos abiertos: no existe

```
GET https://datos.gob.ar/api/3/action/package_search?q=orsep    -> 200, "count": 0
GET https://datos.gob.ar/api/3/action/package_search?q=presas   -> 200, "count": 1
```

El único resultado es
`inventario-de-presas-y-centrales-hidroelectricas-de-la-republica-argentina`,
de la Secretaría de Energía, cuyos cuatro recursos son **PDFs de un libro**
(`LibroPresas_1.pdf` … `_4.pdf`), con periodicidad `eventual`. Es un inventario
histórico, no dato de operación. `q=embalse` y `q=caudal` no devuelven nada
hidrológicamente útil (lo más cercano son CSVs de calidad de agua de ACUMAR).

### 4. La pista de Tableau: no se sostiene

```
GET https://public.tableau.com/api/search/query?query=orsep -> 404, 0 bytes
```

El endpoint de búsqueda de Tableau Public fue retirado y devuelve 404 para
cualquier consulta, así que ese 404 **no prueba nada sobre ORSEP**. Lo que sí
prueba algo es el punto siguiente.

### 5. El archivo histórico: nunca se publicó por HTTP estructurado

```
GET https://web.archive.org/cdx/search/cdx?url=orsep.gob.ar*&limit=3000&collapse=urlkey
  -> 200, 2.618 URLs archivadas
```

Sobre esas 2.618 URLs, las coincidencias con
`tableau|dashboard|caudal|embalse|api|\.json|\.csv|hidro|nivel|monitoreo`
son **cero**. Lo archivado es un CMS de noticias y PDFs (`noticia-1066.html`,
`presa-26.htm`, `bank/data/*.pdf`, `que-es-una-presa.php`), y desde 2022 las
capturas ya son 301 o 404.

**Esta es la conclusión que cambia la decisión**: no estamos esperando a que
vuelva un servicio que existía. Los campos que se buscaban
(`caudal_erogado_total__qe_`, `caudal_de_aporte__qa_`,
`nivel_máximo_extraordinario`, `nivel_de_cresta_de_vertedero`,
`caudal_de_alerta_de_crecidas`) **no aparecen en ningún endpoint público
archivado de ORSEP**. Si ese esquema existe, existe en un sistema interno o en
un tablero que nunca fue accesible sin credencial.

## La corrección que importa más que la caída

**Salto Grande y Yacyretá NO son presas fiscalizadas por ORSEP.**

El registro de presas fiscalizadas lista **31 presas**, todas de concesión
nacional:

> Gral. Manuel Belgrano · Peñas Blancas · Gral. Martín Miguel de Güemes ·
> Dr. Celestino Gelsi · Pueblo Viejo Derivador Los Reales · Pueblo Viejo
> Derivador la Horqueta · Escaba · Batiruana · Río Hondo · Los Quiroga ·
> Agua del Toro · Los Reyunos · Arco de Protección de la Central Los Reyunos ·
> El Tigre · El Nihuil · Aisol · Tierras Blancas · Valle Grande · Derivador
> Punta Negra · Alicurá · Piedra del Águila · Pichi Picún Leufú · El Chocón ·
> Arroyito · Portezuelo Grande · Loma de la Lata · Planicie Banderita ·
> El Chañar · Marí Menuco · Florentino Ameghino · Futaleufú

Son las regionales Norte, Cuyo Centro, Comahue y Patagonia. **Ninguna de las
dos binacionales está**, porque no dependen de ORSEP sino de la CTM de Salto
Grande y de la Entidad Binacional Yacyretá, cada una con su propio estatuto.

O sea: **un ORSEP funcionando tampoco habría cubierto Concordia ni Posadas**,
que era el agujero concreto que se quería tapar. El razonamiento sobre la
erogación sigue siendo correcto; el organismo elegido no era el que tiene ese
dato.

Y los dos que sí lo tendrían tampoco están accesibles:

```
https://www.saltogrande.com/  -> 307 a forsale.godaddy.com (dominio en venta)
https://www.eby.gov.ar/       -> 000 (no conecta)
```

## Cuántas presas están aguas arriba de un tramo de `red_vial`

**No se puede calcular, y no por falta de ganas: falta el insumo.** El registro
publica *nombres* y nada más — ni coordenadas, ni río, ni cuenca. Sin la
geometría de la presa no hay forma de decidir qué tramo tiene aguas abajo, y
sin el caudal erogado no hay nada que propagar aunque se supiera.

El **tiempo de propagación** (cuántas horas tarda la erogación en llegar al
cruce de la ruta) queda declarado **desconocido** por la misma razón, con un
agravante: no se deduce de la distancia. Depende del caudal, de la pendiente y
de la sección del cauce, y es justamente lo que los organismos calculan con
modelos calibrados que no publican. `estaciones_hidro` ya tiene las columnas
`propagacion_dias_min/max` para cargarlo a mano cuando haya con qué; hoy no lo
hay para ninguna presa.

Geolocalizar las 31 a mano es posible, pero sería trabajo perdido: **no
habilita nada** mientras no exista el caudal erogado, que es el dato que no
está.

## Lo más cercano que sí existe, y por qué no lo reemplaza

El **SNIH** (Sistema Nacional de Información Hídrica,
`https://snih.hidricosargentina.gob.ar/`) está vivo y tiene una API JSON no
documentada de ASP.NET page methods (POST con `Content-Type: application/json`,
requiere cookie de sesión y header `Referer`):

| Endpoint | Payload | Verificado |
|---|---|---|
| `Filtros.aspx/leerEstaciones` | `{}` | 1,34 MB, **1.432 estaciones** |
| `MuestraDatos.aspx/LeerCodigosMedicion` | `{}` | **179 parámetros** |
| `MuestraDatos.aspx/LeerDatosActuales` | `{estacion:"12096"}` | dato del día anterior |

```json
{"d":{"Mediciones":[{"Codigo":1,"FechaHora":"/Date(1786863600000)/",
                     "NombreCodigo":"Altura","Valor":0.58}],"RespuestaOK":true}}
```

**Pero no es lo mismo, y la diferencia es la que hace valioso a ORSEP:**

* SNIH da **altura y caudal medio diario medidos en estaciones de aforo**. Es
  el agua que ya pasó por un punto, igual que `ina` y `ana`. No es el caudal
  **erogado**, que es lo que el operador decide soltar y lo único que anticipa
  sin incertidumbre.
* No publica cotas de diseño (vertedero, máximo extraordinario) ni umbral de
  alerta de crecida.
* El propio sitio advierte que **"NO es una red de alerta contra inundaciones"**
  sino una red *estadística*, y que el dato a tiempo útil es "el registro crudo
  del sensor, no validado".
* Se superpone con lo que ya tenemos: `ina` cubre 92 estaciones argentinas y
  además publica el **umbral oficial** al lado del dato, que es justo lo que
  SNIH no da.

Sumar SNIH sería una tercera fuente de nivel de río observado, no la señal
determinística que se buscaba. **Es una decisión aparte y no se toma acá.**

## Si alguien quiere volver a intentar

Por orden de probabilidad de dar resultado:

1. **Pedirlo formalmente.** ORSEP tiene un canal de acceso a la información
   (`/orsep/transparencia-activa/pedinos-informacion`), que responde 200. Es la
   vía que queda, y no es HTTP automatizable.
2. **CTM Salto Grande y EBY directamente**, que son quienes tienen el dato de
   Concordia y Posadas. Hoy sus dos sitios están caídos, pero son entidades
   activas y publican partes por otros canales.
3. **Volver a chequear el 503** cada tanto es barato, pero ojo con la
   expectativa: aunque `orsep.gob.ar` vuelva, el Wayback dice que **ahí nunca
   hubo un endpoint de datos**. Lo que volvería es el CMS de noticias.

## Estado en la base (histórico, hasta 2026-08-17)

```sql
SELECT clave, activa, notas FROM sources WHERE clave = 'orsep';
-- activa = false
```

Mismo criterio que `vialidad_santa_fe` y `vialidad_buenos_aires` (ver
`db/migrations/010_seed_sources.sql`): la fila existía para que el motivo
quedara en la base, no porque hubiera algo que correr. `core/registro.py`
**no** la registraba, así que `cli.py run --source orsep` fallaba con
`FuenteNoImplementada`.

**Esto es historia.** Ver "ACTUALIZACIÓN 2026-08-17" al principio del
documento: la migración `090_presas.sql` puso `activa = true` y
`core/registro.py` ahora registra `FuenteOrsep`. `cli.py run --source orsep`
corre igual que cualquier otra fuente del portal SINAME.
