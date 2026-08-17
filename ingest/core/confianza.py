"""Calculo de confianza de un evento consolidado (funcion pura + config)."""

from __future__ import annotations

from datetime import datetime
from functools import lru_cache
from pathlib import Path

import yaml

RUTA_CONFIG = Path(__file__).resolve().parents[1] / "config" / "confianza.yaml"


def cargar_config_confianza(ruta: Path | str | None = None) -> dict:
    archivo = Path(ruta) if ruta else RUTA_CONFIG
    return yaml.safe_load(archivo.read_text(encoding="utf-8")) or {}


@lru_cache(maxsize=1)
def config_por_defecto() -> dict:
    return cargar_config_confianza()


def son_tipos_incompatibles(
    tipo_a: str | None,
    tipo_b: str | None,
    config: dict | None = None,
) -> bool:
    """True si dos tipos de evento son operacionalmente incompatibles.

    La tabla vive en `config/confianza.yaml` (`tipos_incompatibles`) y ahi esta
    escrito el criterio: uno afirma que el transito es imposible y el otro que
    es posible aunque degradado. La relacion se declara una sola vez y se lee
    simetrica (a->b o b->a). Un tipo nunca se contradice con si mismo.
    """
    if tipo_a is None or tipo_b is None:
        return False
    a, b = str(tipo_a), str(tipo_b)
    if a == b:
        return False
    cfg = config if config is not None else config_por_defecto()
    tabla = cfg.get("tipos_incompatibles") or {}
    return b in (tabla.get(a) or []) or a in (tabla.get(b) or [])


def calcular_confianza(
    categorias_fuentes: list[str],
    ultima_actualizacion: datetime | None,
    ahora: datetime | None,
    contradicha: bool,
    config: dict | None = None,
    probabilidad_ocurrencia: float | None = None,
) -> float:
    """Confianza en [0, 1].

    - base = max de las bases de las categorias presentes
    - +bonus_fuente_extra por cada fuente independiente adicional (se cuenta por
      cantidad de fuentes, no por categoria distinta), con tope
    - *probabilidad_ocurrencia si la fuente informa una probabilidad real
    - -penalidad_desactualizado si pasaron mas de umbral_horas sin actualizar
    - -penalidad_contradiccion si otra fuente contradice

    QUE TIENE QUE VENIR EN `categorias_fuentes`: **una entrada por TESTIGO
    INDEPENDIENTE**, ya colapsada por quien llama. Esta funcion es pura y no
    tiene forma de saber si dos entradas son dos fuentes que miraron el mundo
    por separado o una fuente y su espejo: cuenta lo que le pasan. Quien colapsa
    es `core/dedup.confianza_de_filas`, agrupando por `sources.linaje_raiz`
    (migracion 067) y quedandose con la categoria mas fuerte de cada linaje. Si
    aparece otro llamador, tiene que hacer lo mismo: pasar aca la lista cruda de
    categorias, una por observacion o una por `source_id`, es lo que hacia que
    un medio republicando el parte de Vialidad sumara +0.15 como si fuera un
    testigo nuevo.

    Sobre `probabilidad_ocurrencia`: es la probabilidad de que el hecho ocurra,
    NO la confianza del extractor. Sale de `observations.probabilidad_ocurrencia`
    (migracion 029), un campo propio; hoy la unica fuente que lo llena es TomTom
    (`probabilityOfOccurrence`). Entra como FACTOR y no como suma porque
    responde a otra pregunta: la base mide cuanto le creemos a la fuente y la
    probabilidad cuanto asegura la fuente que el hecho pasa; "creo 0.60 en una
    fuente que dice que esto ocurre con probabilidad 0.4" es 0.24, no 0.60-0.2.
    Se aplica despues del tope y antes de las penalidades. `None` = no aplica
    (ninguna fuente informa probabilidad, o hay fuentes que afirman el hecho
    como ya ocurrido y entonces no corresponde descontarlo). **`None` no es 0 ni
    1**: es ausencia de dato, y ante ausencia de dato no se toca el valor.
    **No se mezcla con la `confianza_extraccion` de las fuentes con LLM**: ahi
    el numero significa otra cosa (que tan segura esta la extraccion de haber
    leido bien el texto) y promediarlas seria sumar peras con manzanas. Quien
    arma este numero es `core/dedup.probabilidad_de_ocurrencia`, leyendo la
    columna `observations.probabilidad_ocurrencia`. Ya no hace falta la lista
    `fuentes_probabilidad_ocurrencia` del YAML: la columna dice por si sola quien
    informa probabilidad y quien no.
    """
    cfg = config if config is not None else config_por_defecto()
    bases = cfg.get("base", {})

    if not categorias_fuentes:
        return 0.0

    valor = max(float(bases.get(c, 0.0)) for c in categorias_fuentes)

    extras = len(categorias_fuentes) - 1
    if extras > 0:
        valor += extras * float(cfg.get("bonus_fuente_extra", 0.0))

    tope = float(cfg.get("tope", 0.95))
    valor = min(valor, tope)

    if probabilidad_ocurrencia is not None:
        valor *= max(0.0, min(1.0, float(probabilidad_ocurrencia)))

    if ultima_actualizacion is not None and ahora is not None:
        horas = (ahora - ultima_actualizacion).total_seconds() / 3600.0
        if horas > float(cfg.get("umbral_horas", 24)):
            valor -= float(cfg.get("penalidad_desactualizado", 0.0))

    if contradicha:
        valor -= float(cfg.get("penalidad_contradiccion", 0.0))

    return max(0.0, min(1.0, round(valor, 4)))
