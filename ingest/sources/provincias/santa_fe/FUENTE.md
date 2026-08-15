# Fuente: Santa Fe — Informe de Tránsito de Rutas y Accesos (APSV)

**Veredicto: NO IMPLEMENTAR** como fuente oficial directa.
El parte existe y es de muy buena calidad, pero **el Estado provincial no lo publica en ninguna URL web**:
sale sólo por Facebook / X / WhatsApp. Sub-veredicto: ver "Alternativa" al final.

Fecha de investigación: 2026-08-15. Todos los fetch con `curl -sL -A "Mozilla/5.0"`.

## Qué se buscó y qué devolvió

| URL | HTTP | Resultado |
|---|---|---|
| `https://www.santafe.gob.ar/ms/apsv/informe-de-transito/` | **200 pero redirige** a `https://www.santafe.gob.ar/ms/apsv/` | La página que aparece indexada en buscadores **ya no existe**; el WordPress la resuelve al home. Sin datos. |
| `https://www.santafe.gob.ar/ms/apsv/` | 200 (42.525 b) | Home institucional de la Agencia Provincial de Seguridad Vial. Sin estado de rutas, sin iframe, sin sheet. |
| `https://www.santafe.gob.ar/ms/apsv/wp-json/wp/v2/posts?per_page=20` | 200 | WordPress REST **abierto**, pero sólo 13 posts, **el último de 2024-08-08**. Ninguno es informe de tránsito. Sitio abandonado. |
| `https://www.santafe.gob.ar/ms/apsv/wp-json/wp/v2/pages` | 200 | Una sola página (`agencia-provincial-seguridad-vial`, modificada 2026-07-31). No hay página de informe. |
| `https://www.santafe.gob.ar/ms/apsv/feed/` | 200 | RSS del WordPress, mismo contenido muerto de 2024. |
| `https://www.santafe.gob.ar/index.php/web/content/view/full/239909` (DPV Santa Fe) | 200 (33.892 b) | Página institucional de la Dirección Provincial de Vialidad. Sólo texto de gestión, audiencias públicas y registros de oposición. **Cero datos de transitabilidad.** El contenido más nuevo del cuerpo es de 2013. |
| `https://www.santafe.gob.ar/ms/dpv/` | **404** | No existe micrositio de DPV. |
| `https://www.santafe.gob.ar/ms/seguridadvial/` | **404** | No existe. |
| `https://www.santafe.gob.ar/noticias/` | 200 | Cero coincidencias de "informe de tránsito" en el listado. |
| `https://www.santafe.gob.ar/noticias/buscar/?texto=informe+de+transito` | 200 | Cero resultados. |
| `https://www.santafe.gob.ar/index.php/web/buscador/?busq_azda=...` | 200 | Cero resultados. |
| `https://www.santafe.gob.ar/noticias/noticia/264307/` | 200 | Informe de tránsito real… **del 23/01/2019**. Es la última publicación oficial en web que se encontró. |
| `https://www.santafe.gov.ar/index.php/web/content/view/full/119883` | 200 | "Política de control" APSV. Sin datos. |

**Conclusión de la búsqueda:** entre 2019 y 2026 la APSV dejó de publicar el parte en `santafe.gob.ar`.
Hoy el canal declarado por la propia agencia es Facebook `SeguridadVialSantaFe` y X `@redsegvial`.

## Formato del parte (cuando se lo consigue)

Texto libre en castellano, formato boletín diario, con secciones encabezadas por la ruta en **negrita
Unicode matemática** (`𝐑𝐍 𝟏𝟏`, `𝐑𝐍 𝐀𝟎𝟏𝟐`, `𝐍𝐨𝐯𝐞𝐝𝐚𝐝𝐞𝐬:`) — herencia del formato WhatsApp/Facebook.
Hay que **normalizar esos caracteres Unicode a ASCII antes de parsear o de mandarlo al LLM**, o
`RN 11` no matchea nunca.

No es tabla, no es PDF, no es Sheet, no es API. Es prosa. **Requiere extracción por LLM sí o sí.**

## Ejemplo real (parte del 2026-08-04, vía espejo Rufinoweb)

```
𝐍𝐨𝐯𝐞𝐝𝐚𝐝𝐞𝐬:
Se registran lloviznas leves que provocan calzadas húmedas y resbaladizas en rutas de las regiones
centro y norte. Extremar precauciones al transitar.

𝐑𝐍 𝐀𝟎𝟏𝟐:
A partir del lunes 3 de agosto y hasta el sábado 8 inclusive, se iniciarán trabajos de reparación de
calzada en el intercambiador de RN AO12 y Autopista Rosario-Buenos Aires. [...]
Por otra parte, se recuerda que se mantiene un corte total en la intersección con RN 34 por el
comienzo de la obra de mantenimiento vial entre Ricardone y Roldán.
Se implementan los siguientes desvíos:
- Vecinos del barrio al norte de A012, acceso por el camino alternativo paralelo a la A012 (sólo
  vehículos livianos).
Para el tránsito pesado, solo podrá acceder al Parque Industrial de Roldán por A012 y RN1 V 09.
Se prohíbe la circulación de camiones en la A012 entre RN1 V 09 y RN 34.

𝐑𝐍 𝟏𝟏 — 𝐏𝐮𝐞𝐧𝐭𝐞 𝐂𝐚𝐫𝐫𝐞𝐭𝐞𝐫𝐨 𝐒𝐚𝐧𝐭𝐨 𝐓𝐨𝐦𝐞-𝐒𝐚𝐧𝐭𝐚 𝐅𝐞:
Con motivo de la construcción del nuevo puente Santo Tomé-Santa Fe y sus accesos, desde el día de
ayer, quedó operativo un desvío para la mano hacia Santo Tomé, en la cabecera santafesina a la altura
del distribuidor de CILSA. De esta manera, la mano que fluye hacia Santa Fe, funciona como mano de
doble sentido por un segmento de 200 metros aproximadamente.
```

Otro parte (23/01/2019, oficial, `noticia/264307`):

```
Ruta Nacional Nº 11: corte total por anegamiento. Hacia el norte se desvía por RP1.
Ruta Provincial N.º 13, en cercanías de El Trébol, sólo circula tránsito pesado.
Ruta Nacional N.º 19, entre los kilómetros 50 y 65, se registra agua sobre la calzada.
Ruta Provincial Nº 1: corte total por socavón de calzada a la altura de Colonia Teresa.
```

## Campos extraíbles

| Campo | Confiabilidad | Nota |
|---|---|---|
| `ruta` | **Alta** | Siempre encabeza la sección. Cubre RN y RP. |
| `estado` | **Alta** | Vocabulario recurrente: "corte total", "calzada húmeda y resbaladiza", "sólo circula tránsito pesado", "desvío operativo", "agua sobre la calzada". |
| `observaciones` | **Alta** | Todo el párrafo. |
| `tramo` | **Media** | A veces por localidades ("entre Ricardone y Roldán", "cercanías de El Trébol"), a veces por referencia ("distribuidor de CILSA"). Geocodificable con esfuerzo. |
| `sentido` | **Media** | Aparece a veces ("Hacia el norte se desvía por RP1", "la mano hacia Santo Tomé"). |
| `vigencia_desde` / `vigencia_hasta` | **Media** | A veces explícita ("desde el lunes 3 de agosto y hasta el sábado 8 inclusive"). |
| `km` | **Baja** | Sólo ocasional ("entre los kilómetros 50 y 65"). En la mayoría de los partes no hay km. **No inferir.** |
| `fecha` del parte | Alta si viene del espejo (`date` del post); en redes hay que leer el encabezado ("Miércoles 29 de julio de 2026"). |

Relevancia alta para `c1` (RN9 / Autopista Rosario–Buenos Aires, A012, RN34, Roldán, Ricardone) y
`c2` (RN33). Es, de las tres provincias, el parte **más rico en contenido**.

## Frecuencia real

Nominalmente diario. En la práctica **irregular**: en el espejo Rufinoweb (WP REST, `search=Informe de
Transito de Rutas`) los últimos posts son 2026-08-04, 2026-08-03, 2026-07-30, 2026-07-22, y antes un
salto grande hasta 2025-02-19 / 02-18 / 02-17 / 02-14. Es decir: **se publica cuando hay novedad
fuerte (lluvia, obra, corte), no todos los días**, y el espejo replica sólo una parte.

## Fragilidad

**Alta, y por eso el NO IMPLEMENTAR:**
- El canal primario es Facebook y X. X bloquea scraping sin API paga; Facebook idem (requiere login y
  rompe ToS). No hay forma limpia ni estable de ingerirlos.
- El único endpoint oficial que existió (`/ms/apsv/informe-de-transito/`) hoy redirige al home: la
  APSV **desmanteló** la publicación web. El WordPress lleva 2 años sin posts.
- El formato con negritas Unicode se rompe distinto en cada espejo.
- Depender de un medio local (Rufinoweb, Rufino, 400 km de Rosario) para un dato provincial es frágil
  por diseño: si el medio deja de replicar, la fuente desaparece sin aviso.

## Alternativa (si se quiere cobertura de Santa Fe igual)

No como fuente `oficial` provincial, sino dentro de `sources/medios`:

```
GET https://rufinoweb.com.ar/wp-json/wp/v2/posts?search=Informe%20de%20Transito%20de%20Rutas&per_page=10&_fields=id,date,title,link,content
```
`HTTP 200` verificado 2026-08-15. WordPress REST abierto, JSON limpio, `content.rendered` trae el
parte completo. Categoría de confianza `medio` (0.4), **no** `oficial`, porque es una republicación.

Recomendación práctica: para Santa Fe, apoyarse en Vialidad Nacional
(`sources/vialidad_nacional`, que cubre RN9/RN33/RN34/A012 en territorio santafesino) y en TomTom
para el corredor `c1`, y dejar el parte de la APSV fuera del pipeline.
