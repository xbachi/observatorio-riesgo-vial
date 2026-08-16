"""La cascada de umbral hidrológico. Tres ramas, y el orden importa.

Vive en un módulo propio, y no adentro de `wfs.py` o de `catalogo.py`, porque
la necesitan tres consumidores que no se conocen entre sí: la sincronización
del catálogo, el motor de probabilidad (`core/probabilidad.py`, que la tiene
que importar de acá y no reescribir) y los tests. Su espejo exacto en SQL es la
función `estado_por_umbral(numeric, numeric, numeric)` de la migración 063.

LA REGLA
========
    if registro >= evacuacion:   EVACUACION
    elif registro >= alerta:     ALERTA
    else:                        NORMAL

Los dos errores documentados que este módulo existe para no volver a cometer:

1. **La desigualdad invertida** (`registro <= alerta`). Es el más caro posible
   porque no rompe nada: no tira una excepción, no deja una columna vacía, no
   aparece en ningún log. Produce números perfectamente plausibles y al revés
   —alerta con el río bajo, normal con el río desbordado— y la única forma de
   detectarlo es leer la línea.

2. **`registro >= alerta AND registro <> evacuacion`**, que aparece en
   documentación de visores. Esa cláusula final sólo tiene sentido como
   exclusión mutua entre CLASES DE SÍMBOLO de un mapa, para que un punto no se
   dibuje dos veces con dos colores. Hidrológicamente es absurda: implica que un
   río exactamente en cota de evacuación no está en alerta. **No se copia.** La
   exclusión mutua sale sola de que la cascada tiene `elif`.

LOS BORDES, EXPLÍCITOS
======================
El `>=` es inclusivo en las dos ramas:

  * registro EXACTAMENTE igual al nivel de evacuación -> EVACUACION (no ALERTA);
  * registro exactamente igual al nivel de alerta -> ALERTA (no NORMAL).

Un umbral es una cota que se alcanza, no una que se supera: la cota de
evacuación es el nivel AL CUAL se evacúa.

SIN UMBRAL NO HAY ESTADO
========================
Devuelve `None`, no `NORMAL`. Decir "normal" sobre una estación que no tiene con
qué compararse es afirmar algo que no sabemos, y son 271 de las 360 estaciones
de la capa WFS: si eso entrara como `NORMAL`, el 75 % de la red diría "todo
bien" sin haber mirado nada.

QUÉ **NO** ES ESTO
==================
La tendencia (`baja`, `crece`, `permanece`) es un EJE DISTINTO y no se mezcla:
un río puede estar en evacuación y bajando, o normal y creciendo rápido. La
fuente informa los dos por separado y el proyecto los guarda en dos columnas
distintas (`estaciones_hidro.estado_fuente` y `.tendencia_fuente`). Combinarlos
en un solo campo pierde información que la fuente sí dio.
"""

from __future__ import annotations

NORMAL = "normal"
ALERTA = "alerta"
EVACUACION = "evacuacion"

# Vocabulario de tendencia de la capa WFS, tal cual lo publica. Otros visores
# del mismo organismo la muestran como BAJA / CRECE / ESTAC. / S/E.: es la misma
# información con otra grafía. Se guarda la de la API, no la del visor.
TENDENCIAS = {"baja", "crece", "permanece"}
SIN_DATO = "sin_dato"


def normalizar_tendencia(texto: str | None) -> str | None:
    """'BAJA' / 'Crece' / 'ESTAC.' / 'S/E.' -> el vocabulario de la API."""
    if texto is None:
        return None
    limpio = texto.strip().lower().rstrip(".")
    if not limpio:
        return None
    equivalencias = {
        "estac": "permanece",
        "estacionaria": "permanece",
        "estable": "permanece",
        "s/e": SIN_DATO,
        "sin estimar": SIN_DATO,
        "crece": "crece",
        "baja": "baja",
        "permanece": "permanece",
    }
    if limpio in equivalencias:
        return equivalencias[limpio]
    return limpio if limpio in TENDENCIAS else None


def estado_por_umbral(
    registro: float | None,
    alerta: float | None = None,
    evacuacion: float | None = None,
) -> str | None:
    """Estado de una lectura frente a sus umbrales. Ver el docstring del módulo.

    Los tres argumentos van en las MISMAS unidades. El proyecto usa centímetros
    en `niveles_rio.nivel_cm` y en `estaciones_hidro.nivel_*_cm`; la fuente
    publica metros. Mezclarlos daría "evacuación" en toda la red y es el tipo de
    error que la banda de plausibilidad no atrapa, así que la conversión se hace
    una sola vez, al entrar el dato, y nunca acá.

    Devuelve `None` cuando no hay ningún umbral con qué comparar (o no hay
    registro): sin umbral no hay estado.
    """
    if registro is None:
        return None
    if evacuacion is not None and registro >= evacuacion:
        return EVACUACION
    if alerta is not None and registro >= alerta:
        return ALERTA
    if alerta is None and evacuacion is None:
        return None
    return NORMAL


def por_encima_de_alerta_cm(
    registro_cm: float | None, alerta_cm: float | None
) -> float | None:
    """Cuántos cm por encima del nivel de alerta está la lectura (negativo si abajo).

    Es el número que convierte "el Paraná está a 4,80 m" en "el Paraná está 40 cm
    por encima de su nivel de alerta oficial", que es lo único que una lectura
    de nivel puede aportarle al motor sin inventar nada.
    """
    if registro_cm is None or alerta_cm is None:
        return None
    return round(float(registro_cm) - float(alerta_cm), 2)
