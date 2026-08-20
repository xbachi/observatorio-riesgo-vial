# `dmh_py` — Nivel del Paraguay y del Paraná, DMH Paraguay

**Qué es**: la Dirección de Meteorología e Hidrología de Paraguay publica el
nivel diario del río por localidad, una página por estación, **sin credencial**.

**Qué NO es**: no es un hecho reportado. Es MEDICIÓN, con el mismo rol que
`ana`: `extraer()` devuelve `[]`, escribe en `niveles_rio` desde
`persistir_extra`, no genera `observations` ni `events`.

**Por qué importa**: es medición **aguas arriba y fuera del país**. Bahía Negra,
Concepción, Asunción y Pilar están días río arriba de Formosa y Corrientes; eso
es lo que convierte una lectura en anticipación en vez de confirmación. Es
exactamente el argumento de `ana` sobre el Uruguay, aplicado al Paraguay.

## Contrato verificado (2026-08-20)

```
GET https://www.meteorologia.gov.py/nivel-rio/vermas.php?id=2000086297
→ HTTP 200, text/html, ~126 kB, sin login
```

`http://` responde **301** a `https://`: se pide https directo, no se depende
del redirect.

La página trae un `<h1>Nivel del Río de Encarnación</h1>`, un
`<h3>Localidad: …</h3>` y una tabla `FECHA` / `NIVEL DEL DÍA` con filas
`20-08-2026` / `10.18m`.

## Las cuatro trampas

**1. El encabezado dice 60 días y la tabla trae 30.** Medido: `<h3>Nivel del Río
de los Últimos 60 días</h3>` y 30 filas. No se ajusta nada por eso — se ingiere
lo que hay — pero queda escrito para que nadie diagnostique un parser roto
buscando las 30 filas que faltan.

**2. La página publica FECHA, no instante.** No hay hora en ninguna parte
(`«actualizados diariamente y para las estaciones automáticas, en intérvalos de
10 minutos»` es todo lo que dice el sitio). `medido_en` se fija en **00:00 hora
de Asunción**, que es una CONVENCIÓN, no una medición: es el piso del día. Para
una señal cuya propagación se mide en días un corrimiento de horas no cambia
ninguna inferencia, pero `medido_en` es parte de la clave y decir de dónde sale
es la diferencia entre una convención y un dato inventado.

**3. Metros en la página, centímetros en la tabla.** `niveles_rio.nivel_cm` está
en cm sobre el cero de ESA regla; la página publica `10.18m`. Se multiplica por
100 al escribir. El cero es local: el valor absoluto no compara contra otra
estación, lo que informa es la tendencia de la serie contra sí misma.

**4. Ladário no se ingiere, y es a propósito.** DMH republica Ladário (Brasil)
porque es la referencia aguas arriba del Paraguay — pero está a **1 km** de
`ana:66825000 LADÁRIO (BASE NAVAL)`, que ya se ingiere. Es la misma regla, no un
sensor distinto: contarla dos veces le daría al motor una "corroboración entre
fuentes independientes" que no existe (el +0,15 de `core/confianza.py`). Queda
en el catálogo con `activa = false` y el motivo escrito, que es distinto de
borrarla: la próxima persona no vuelve a descubrir por qué falta.

Las **otras** cercanías sí entran, por la razón opuesta: Encarnación está a 7 km
de Posadas, Itá Corá a 4 km de Itatí, Alberdi a 2 km de Formosa. Son reglas
**distintas en orillas opuestas** del mismo río, operadas por organismos
distintos. Un sensor distinto no es un duplicado — mismo criterio que
`sources/ohmc`.

## De dónde sale la lista de estaciones

De `estaciones_hidro WHERE operador = 'dmh_py' AND activa`, que se carga con
`cli.py catalogos cargar --catalogo estaciones_cuenca_plata`. El `codigo` **es**
el `id` de la URL: es la identidad con la que se consulta la serie, así que
partirla del nombre no era una opción.

`pais = 'PY'` en las filas de `niveles_rio` es **el país del operador, no el de
la regla**: Villeta y Alberdi caen dentro del polígono IGN de Formosa, e Itá
Corá, Cerrito y Panchito López están sobre la margen argentina del Paraná
aunque los publique Paraguay. Hoy no hay con qué resolverlo y ninguna decisión
del sistema depende del campo. Ver el `_pais` del catálogo congelado.

## Cadencia

`frecuencia_minutos = 720` (12 h) contra una fuente diaria: alcanza y sobra. 19
GETs por corrida con `intervalo_min_s: 1.0` en `config/politicas_http.yaml`.

## Licencia

El sitio no publica términos de uso. `reuso_comercial` y `redistribucion` en
`desconocido`, que **no es `permitido`** (migración 085).
