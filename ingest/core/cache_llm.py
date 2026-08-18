"""Caché PERSISTENTE de extracción LLM (`cache_extraccion_llm`, migración 100).

Por qué existe: `vialidad_nacional` es 82-92 % del gasto de LLM del proyecto,
y cada corrida productiva manda **las mismas ~33 llamadas con el mismo texto**
que ya se mandaron la corrida anterior. Ya había un `cache[pendiente.texto]`
en `_aplicar_llm` (sources/vialidad_nacional/fuente.py), pero es en memoria y
muere al terminar la corrida — no ahorra nada entre corridas. Este módulo es
ese mismo caché llevado a disco, como segundo nivel detrás del de memoria.

Qué NO es: no es un caché de HTTP (eso lo resuelve `contenido_hash` de
`raw_documents`) ni reemplaza la dedup del runner — éste opera un nivel más
abajo, sobre UN texto suelto dentro de un documento.

La clave es (`fuente`, `modelo`, `prompt_hash`, `texto_hash`): si cambia el
prompt o el modelo, cambia la clave y no hay hit falso contra una extracción
hecha con otro criterio. `resultado` guarda el `ResultadoExtraccion`
serializado tal como lo devolvió el LLM (`model_dump(mode="json")`), no el
`Observacion` final que arma cada fuente después de post-procesarlo.

`resultado = NULL` es un HIT VÁLIDO, no un miss: es el LLM contestando "nada
que extraer de este texto" (`{"observaciones": []}`), y esa respuesta hay que
cachearla igual que cualquier otra. Por eso `buscar` devuelve una tupla
`(hubo_hit, resultado)`: el booleano es lo único que distingue "no hay nada
guardado para esta clave" de "hay algo guardado y es NULL".
"""

from __future__ import annotations

import hashlib
import json
import logging

log = logging.getLogger(__name__)


def _hash(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def buscar(cur, fuente: str, modelo: str, prompt: str, texto: str) -> tuple[bool, dict | None]:
    """Busca una extracción cacheada. Devuelve `(hubo_hit, resultado)`.

    `hubo_hit=False` ⇒ no hay fila para esta clave, `resultado` es siempre
    `None` (no informativo). `hubo_hit=True` ⇒ hay fila; `resultado` puede
    ser `None` de verdad (el LLM dijo "nada que extraer", ver el docstring
    del módulo) o el `dict` serializado de un `ResultadoExtraccion`.

    En hit, adelanta `ultimo_uso_en` y suma `veces_usado` (para poder purgar
    por frialdad más adelante).
    """
    cur.execute(
        """
        UPDATE cache_extraccion_llm
           SET ultimo_uso_en = now(), veces_usado = veces_usado + 1
         WHERE fuente = %s AND modelo = %s AND prompt_hash = %s AND texto_hash = %s
        RETURNING resultado
        """,
        (fuente, modelo, _hash(prompt), _hash(texto)),
    )
    fila = cur.fetchone()
    if fila is None:
        return False, None
    return True, fila["resultado"]


def guardar(
    cur, fuente: str, modelo: str, prompt: str, texto: str, resultado: dict | None
) -> None:
    """Guarda (o refresca) la extracción de `texto` para `(fuente, modelo, prompt)`.

    `resultado=None` cachea explícitamente "nada que extraer" — no es lo
    mismo que no llamar a `guardar`. `ON CONFLICT` cubre el caso de dos
    llamadas concurrentes sobre el mismo texto (dos fuentes que comparten
    texto, o un reintento).
    """
    # `None` viaja tal cual (Postgres lo guarda como NULL de columna, no como
    # el literal JSON `null`): son cosas distintas y acá se quiere la primera
    # (ver el docstring del módulo). `json.dumps` sólo para un resultado real,
    # mismo patrón que `raw_documents.metadatos` en `core/runner.py`.
    valor = json.dumps(resultado) if resultado is not None else None
    cur.execute(
        """
        INSERT INTO cache_extraccion_llm
            (fuente, modelo, prompt_hash, texto_hash, resultado)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (fuente, modelo, prompt_hash, texto_hash) DO UPDATE
           SET resultado = EXCLUDED.resultado,
               ultimo_uso_en = now(),
               veces_usado = cache_extraccion_llm.veces_usado + 1
        """,
        (fuente, modelo, _hash(prompt), _hash(texto), valor),
    )
