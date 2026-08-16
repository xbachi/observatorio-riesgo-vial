"""Como cada fuente con LLM llena los ejes temporales de la migracion 022.

Puros: no tocan la red, la base ni el LLM (se le pasa a mano la `Observacion`
que habria devuelto el modelo).

Los tres casos que se prueban aca son bugs reales, no invariantes de adorno:

1. `vialidad_nacional` pisaba `naturaleza_ventana` con una heuristica propia
   ("hay ventana => anunciada") aunque el prompt ya devolviera el valor bueno, y
   leia la ventana del espejo deprecado `vigencia_*` en vez del eje canonico.
2. `dvba` armaba `id_externo` con `cruda.vigencia_desde`. El dia que se retire
   el espejo del prompt ese campo queda en `None` y TODAS las observaciones de
   una noticia colapsan en la misma llave (el bug de "eventos Frankenstein" que
   ya se corrigio en `medios`).
3. `medios` dejaba que el LLM decidiera `publicado_en` teniendo el `pubDate` del
   RSS, que es dato duro, y ese campo es con el que se mide la anticipacion.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from core.modelos import (
    NaturalezaVentana,
    Observacion,
    Sentido,
    Severidad,
    TipoEvento,
)
from sources.dvba.fuente import FuenteDvba
from sources.medios.fuente import _ejes_temporales, recortar_teasers
from sources.vialidad_nacional.fuente import (
    CLAVE_ACTUALIZADO,
    CLAVE_PROVINCIA,
    CLAVE_RUTA,
    CLAVE_TRAMO,
    FuenteVialidadNacional,
)

TZ_ART = ZoneInfo("America/Argentina/Buenos_Aires")
PUBLICADO = datetime(2026, 8, 15, 9, 0, tzinfo=TZ_ART)


# --------------------------------------------------------------------------
# vialidad_nacional: manda el prompt, la heuristica es respaldo
# --------------------------------------------------------------------------


def _tramo() -> dict:
    return {
        CLAVE_PROVINCIA: "Córdoba",
        CLAVE_RUTA: "9",
        CLAVE_TRAMO: "Córdoba - Villa María",
        CLAVE_ACTUALIZADO: PUBLICADO.strftime("%d/%m/%Y %H:%M"),
    }


def _confirmada(extraida: Observacion) -> Observacion:
    return FuenteVialidadNacional._observacion_confirmada(
        _tramo(), "Obra en el km 430 de la RN9.", extraida
    )


def test_vialidad_respeta_la_naturaleza_que_clasifico_el_modelo():
    """`observada` no se convierte en `anunciada` por tener fechas.

    La heuristica vieja miraba solo si habia ventana, asi que cualquier obra que
    el modelo viera EN CURSO quedaba anotada como anunciada de antemano: eso
    mete un hecho ya empezado en el universo de la metrica de anticipacion.
    """
    obs = _confirmada(
        Observacion(
            tipo=TipoEvento.OBRA,
            descripcion_original="obra en curso",
            ocurrido_desde=PUBLICADO - timedelta(days=2),
            naturaleza_ventana=NaturalezaVentana.OBSERVADA,
        )
    )
    assert obs.naturaleza_ventana is NaturalezaVentana.OBSERVADA
    assert obs.ocurrido_desde == PUBLICADO - timedelta(days=2)


def test_vialidad_lee_el_eje_canonico_y_no_el_espejo():
    """El prompt ya devuelve `ocurrido_*`; `vigencia_*` es solo compatibilidad.

    Con el codigo viejo (`ocurrido_desde=extraida.vigencia_desde`) esta
    observacion salia con la ventana en NULL.
    """
    obs = _confirmada(
        Observacion(
            tipo=TipoEvento.OBRA,
            descripcion_original="obra anunciada",
            ocurrido_desde=PUBLICADO + timedelta(days=3),
            ocurrido_hasta=PUBLICADO + timedelta(days=10),
            naturaleza_ventana=NaturalezaVentana.ANUNCIADA,
        )
    )
    assert obs.ocurrido_desde == PUBLICADO + timedelta(days=3)
    assert obs.ocurrido_hasta == PUBLICADO + timedelta(days=10)
    assert obs.naturaleza_ventana is NaturalezaVentana.ANUNCIADA


def test_vialidad_cae_al_espejo_si_el_modelo_contesta_a_la_vieja():
    obs = _confirmada(
        Observacion(
            tipo=TipoEvento.OBRA,
            descripcion_original="obra",
            vigencia_desde=PUBLICADO + timedelta(days=1),
            vigencia_hasta=PUBLICADO + timedelta(days=2),
        )
    )
    assert obs.ocurrido_desde == PUBLICADO + timedelta(days=1)
    assert obs.ocurrido_hasta == PUBLICADO + timedelta(days=2)
    # Sin naturaleza del modelo pero con ventana: la heuristica de respaldo.
    assert obs.naturaleza_ventana is NaturalezaVentana.ANUNCIADA


def test_vialidad_sin_ventana_queda_desconocida():
    obs = _confirmada(
        Observacion(tipo=TipoEvento.OBRA, descripcion_original="obra sin fechas")
    )
    assert obs.ocurrido_desde is None
    assert obs.naturaleza_ventana is NaturalezaVentana.DESCONOCIDA


def test_vialidad_sigue_filtrando_el_fin_inverosimil_del_modelo():
    """El filtro de `vigencia_hasta_confiable` no se pierde al cambiar de eje."""
    obs = _confirmada(
        Observacion(
            tipo=TipoEvento.OBRA,
            descripcion_original="obra",
            ocurrido_hasta=PUBLICADO + timedelta(days=400),
        )
    )
    assert obs.ocurrido_hasta is None
    assert obs.vigencia_hasta is None


# --------------------------------------------------------------------------
# dvba: `id_externo` no puede depender del espejo deprecado
# --------------------------------------------------------------------------


def _restriccion(**campos) -> Observacion:
    base = dict(
        tipo=TipoEvento.RESTRICCION_VEHICULAR,
        descripcion_original="restriccion de camiones",
        ruta="RP11",
        sentido=Sentido.DESCONOCIDO,
        severidad=Severidad.MEDIA,
    )
    base.update(campos)
    return Observacion(**base)


def test_dvba_distingue_dos_ventanas_de_la_misma_noticia_sin_el_espejo():
    """Dos restricciones de la misma noticia y la misma ruta, distinto dia.

    Con `id_externo` armado sobre `vigencia_desde` (y el prompt devolviendo solo
    `ocurrido_*`) las dos llaves eran "n123|RP11|None" y `core.dedup` las fusionaba
    en un unico evento.
    """
    fuente = FuenteDvba()
    viernes = _restriccion(ocurrido_desde=datetime(2026, 8, 14, 18, tzinfo=TZ_ART))
    domingo = _restriccion(ocurrido_desde=datetime(2026, 8, 16, 18, tzinfo=TZ_ART))
    a = fuente._normalizar(viernes, "n123", "Restricciones", PUBLICADO)
    b = fuente._normalizar(domingo, "n123", "Restricciones", PUBLICADO)
    assert a.id_externo != b.id_externo
    assert "None" not in a.id_externo
    assert a.ocurrido_desde == viernes.ocurrido_desde


def test_dvba_sigue_aceptando_el_espejo_mientras_el_prompt_lo_devuelva():
    fuente = FuenteDvba()
    obs = fuente._normalizar(
        _restriccion(vigencia_desde=datetime(2026, 8, 14, 18, tzinfo=TZ_ART)),
        "n123", "Restricciones", PUBLICADO,
    )
    assert obs.ocurrido_desde == datetime(2026, 8, 14, 18, tzinfo=TZ_ART)
    assert "None" not in obs.id_externo


# --------------------------------------------------------------------------
# medios: `publicado_en` del RSS y recorte de teasers
# --------------------------------------------------------------------------


def test_medios_pisa_el_publicado_en_del_modelo_con_el_del_feed():
    """El `pubDate` es dato de la fuente; lo del LLM es conjetura.

    Antes solo se completaba si el modelo lo habia dejado en NULL, asi que una
    fecha inventada por el LLM se quedaba en la columna con la que se mide la
    anticipacion.
    """
    obs = Observacion(
        tipo=TipoEvento.CORTE_TOTAL,
        descripcion_original="corte",
        publicado_en=datetime(2020, 1, 1, tzinfo=TZ_ART),  # conjetura del LLM
    )
    assert _ejes_temporales(obs, PUBLICADO)["publicado_en"] == PUBLICADO


def test_medios_conserva_el_publicado_en_del_modelo_si_el_feed_no_trajo_fecha():
    obs = Observacion(
        tipo=TipoEvento.CORTE_TOTAL,
        descripcion_original="corte",
        publicado_en=PUBLICADO,
    )
    assert "publicado_en" not in _ejes_temporales(obs, None)


CUERPO_CON_TEASER = (
    "Un peatón murió tras ser atropellado por un colectivo en Chacabuco e "
    "Illia, en la ciudad de Córdoba. +MIRÁ MÁS: Tragedia en la autovía 19: "
    "un camionero perdió la vida tras un choque frontal contra un utilitario "
    "El hombre fue trasladado al Hospital de Urgencias, donde falleció."
)


def test_medios_el_recorte_saca_la_ruta_ajena_del_teaser():
    """El unico falso positivo estructural que sobrevivia al filtro de rutas.

    El cuerpo habla de una esquina de Córdoba; la "autovía 19" es de la nota
    enlazada. Sin recorte, la nota pasaba el filtro y se pagaba una
    clasificacion de Haiku.
    """
    recortado = recortar_teasers(CUERPO_CON_TEASER)
    assert "autovía 19" not in recortado
    assert "MIRÁ MÁS" not in recortado
    # Lo anterior al marcador queda entero: es lo unico que esta funcion puede
    # garantizar. El titular ajeno no termina en punto ni deja ninguna otra
    # marca, asi que el corte posterior es por ventana de palabras y se lleva
    # tambien las primeras del cuerpo que sigue. Se acepta a proposito: esto
    # solo decide si la nota entra al embudo (el texto que va al LLM es el
    # original), el veredicto no cambio en ninguna nota del corpus, y el
    # recorte exacto ya lo hace `sin_parrafos_teaser` sobre el HTML del feed,
    # donde el teaser es un <p> propio. Esta funcion es el respaldo para texto
    # ya aplanado.
    assert "Chacabuco e Illia" in recortado
    assert "falleció" in recortado


def test_medios_el_recorte_no_toca_una_nota_sin_teaser():
    texto = "Corte total en la RN9 a la altura del km 430 por un vuelco."
    assert recortar_teasers(texto) == texto
    assert recortar_teasers("") == ""
    assert recortar_teasers(None) == ""


def test_medios_el_recorte_no_se_come_la_ruta_de_la_propia_nota():
    """La guarda de recall: la ruta de la nota esta antes del teaser."""
    texto = (
        "Corte total en la RN9 a la altura del km 430 por un vuelco de camión. "
        "+MIRÁ MÁS: Choque en cadena en la autopista Rosario-Santa Fe dejó "
        "cuatro heridos de gravedad este mediodía "
        "El tránsito se desvía por caminos alternativos."
    )
    recortado = recortar_teasers(texto)
    assert "RN9" in recortado
    assert "Rosario-Santa Fe" not in recortado
