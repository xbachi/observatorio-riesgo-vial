# Observatorio de Riesgo Vial

<!-- impeccable:product-schema 1 -->

## Platform

web

## Usuarios y propósito

Un experto de guardia en Argentina examina lo que está ocurriendo en la red vial nacional y provincial y lo que podría ocurrir en las próximas horas o días. Necesita decidir qué verificar, qué priorizar y cuándo revisar el caso. La decisión sigue siendo humana.

## Contexto de operación

La entrada combina el mapa nacional y una bandeja de casos sincronizados con filtros de tiempo y zona. La referencia de trabajo es el seguimiento multiamenaza de SINAME. El objetivo propio es poder seguir desde cada tramo hasta los datos originales y volver al estado de la red sin perder el contexto.

Se consultan partes, mediciones, pronósticos e historial. Un caso puede tener varias fuentes, correcciones y momentos relevantes. El experto registra por separado la decisión y lo que observó en la calzada.

## Principios

- Distinguir hechos reportados, mediciones, inferencias y acciones humanas.
- Mostrar procedencia, hora local, alcance y límites de la información. Un vacío de datos exige explicitar incertidumbre.
- Preservar el historial de cambios y la capacidad de reproducir qué se conocía al decidir.
- Comunicar los estados con texto y forma además de color. Facilitar lectura densa, teclado y consulta desde pantallas pequeñas.

## Evidencia y límites

El proyecto mantiene las fuentes en `ingest/sources`, las reglas en `ingest/config` y la base de demostración en `ops/demo.sql`. Los datos de prueba son ficticios. Quedan pendientes la calibración con casos verificados y la evaluación de utilidad con operadores. El despacho automático queda fuera del alcance.
