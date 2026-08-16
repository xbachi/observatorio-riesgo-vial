"""Tests de la capa WFS del INA (`sources/ina/wfs.py` y `sources/ina/umbral.py`).

Igual que en `test_ina.py`, lo que se testea NO es que ande la descarga —eso lo
dice una corrida real— sino las cosas que si se rompen **no avisan**:

  1. **La cascada de umbral.** Es el único lugar del proyecto donde una
     desigualdad invertida no rompe nada: no tira excepción, no deja una columna
     vacía, no aparece en ningún log. Devuelve números plausibles y al revés.
     Se testean las tres ramas, los DOS bordes exactos, y los dos errores
     documentados (la desigualdad dada vuelta y el `<> evacuacion` de los
     visores).
  2. **Que la cascada de Python y la de SQL sean la misma.** Son dos copias de
     una regla de tres ramas y las dos copias se desincronizan; el test las
     compara sobre los mismos casos, incluidos los bordes.
  3. **El cero que no es un cero.** La capa publica `nivel_de_alerta = 0` para
     las estaciones sin umbral. Si eso entra como valor real, toda la red queda
     "en evacuación" y además rompe el CHECK de `estaciones_hidro`.
  4. **La detección de duplicadas.** Fusionar dos escalas distintas APAGA un
     sensor y nadie se entera; el caso Salto Grande Arriba/Abajo (mismas
     coordenadas, umbrales de 35,50 m y 17,30 m) es el test que impide volver a
     una regla que sólo mire la distancia.
  5. **Que la geometría del tramo salga de `geom_tramo` y no de la feature**,
     que en esa capa es el punto de la estación.

Los puros no necesitan base. El de paridad SQL usa el fixture `cursor`, que
siempre hace rollback.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from sources.ina.umbral import (
    ALERTA,
    EVACUACION,
    NORMAL,
    estado_por_umbral,
    normalizar_tendencia,
    por_encima_de_alerta_cm,
)
from sources.ina.wfs import (
    CAMPOS_LIVIANOS,
    _normalizar_nombre,
    _parsear_serie,
    _umbral,
    a_cm,
    canonica,
    es_misma_escala,
    parsear_estaciones,
    parsear_tramos,
    umbrales_se_contradicen,
)

UTC = timezone.utc


# ===========================================================================
# 1. LA CASCADA
# ===========================================================================


def test_cascada_los_tres_casos():
    """Normal, alerta y evacuación con la misma estación (alerta 470, evac 520)."""
    assert estado_por_umbral(300.0, 470.0, 520.0) == NORMAL
    assert estado_por_umbral(480.0, 470.0, 520.0) == ALERTA
    assert estado_por_umbral(600.0, 470.0, 520.0) == EVACUACION


def test_borde_exacto_de_evacuacion_es_evacuacion():
    """EL borde que pide el enunciado: igual a evacuación NO es alerta.

    Un umbral es una cota que se ALCANZA. La cota de evacuación es el nivel al
    cual se evacúa, no el nivel a partir del cual se evacúa si además se lo
    supera por un centímetro.
    """
    assert estado_por_umbral(520.0, 470.0, 520.0) == EVACUACION


def test_borde_exacto_de_alerta_es_alerta():
    assert estado_por_umbral(470.0, 470.0, 520.0) == ALERTA


def test_un_centimetro_debajo_de_cada_borde():
    assert estado_por_umbral(519.99, 470.0, 520.0) == ALERTA
    assert estado_por_umbral(469.99, 470.0, 520.0) == NORMAL


def test_no_se_copia_el_artefacto_de_visor():
    """`registro >= alerta AND registro <> evacuacion` daría NORMAL en el borde.

    Esa cláusula sólo tiene sentido como exclusión mutua entre clases de símbolo
    de un mapa. Si alguien la copia acá, este test se pone rojo: un río
    exactamente en cota de evacuación jamás puede quedar 'normal'.
    """
    assert estado_por_umbral(520.0, 470.0, 520.0) != NORMAL


def test_desigualdad_invertida_se_nota():
    """Con la desigualdad dada vuelta, un río bajo daría alerta y uno alto normal."""
    bajo = estado_por_umbral(50.0, 470.0, 520.0)
    alto = estado_por_umbral(900.0, 470.0, 520.0)
    assert bajo == NORMAL
    assert alto == EVACUACION
    assert bajo != alto


def test_sin_umbral_no_hay_estado():
    """271 de las 360 estaciones de la capa no tienen umbral: no son 'normales'."""
    assert estado_por_umbral(480.0, None, None) is None
    assert estado_por_umbral(None, 470.0, 520.0) is None


def test_solo_alerta_sin_evacuacion():
    """7 estaciones tienen alerta y no evacuación; la cascada salta la rama."""
    assert estado_por_umbral(300.0, 470.0, None) == NORMAL
    assert estado_por_umbral(470.0, 470.0, None) == ALERTA
    assert estado_por_umbral(9999.0, 470.0, None) == ALERTA


def test_solo_evacuacion_sin_alerta():
    assert estado_por_umbral(600.0, None, 520.0) == EVACUACION
    assert estado_por_umbral(300.0, None, 520.0) == NORMAL


def test_sobre_alerta_en_cm():
    assert por_encima_de_alerta_cm(510.0, 470.0) == 40.0
    assert por_encima_de_alerta_cm(430.0, 470.0) == -40.0
    assert por_encima_de_alerta_cm(510.0, None) is None


def test_tendencia_es_otro_eje():
    """La tendencia no entra en la cascada y la cascada no dice nada de ella."""
    assert estado_por_umbral(600.0, 470.0, 520.0) == EVACUACION  # y podría estar bajando
    assert normalizar_tendencia("BAJA") == "baja"
    assert normalizar_tendencia("ESTAC.") == "permanece"
    assert normalizar_tendencia("S/E.") == "sin_dato"
    assert normalizar_tendencia("permanece") == "permanece"
    assert normalizar_tendencia("") is None


# ===========================================================================
# 2. PARIDAD CON LA FUNCIÓN SQL
# ===========================================================================

CASOS_CASCADA = [
    (300.0, 470.0, 520.0),
    (470.0, 470.0, 520.0),   # borde de alerta
    (519.99, 470.0, 520.0),
    (520.0, 470.0, 520.0),   # borde de evacuación
    (600.0, 470.0, 520.0),
    (300.0, 470.0, None),
    (470.0, 470.0, None),
    (600.0, None, 520.0),
    (480.0, None, None),     # sin umbral
]


def test_sql_y_python_dicen_lo_mismo(cursor):
    """Dos copias de una regla de tres ramas se desincronizan. Ésta no."""
    for registro, alerta, evac in CASOS_CASCADA:
        cursor.execute(
            "SELECT estado_por_umbral(%s::numeric, %s::numeric, %s::numeric) AS e",
            (registro, alerta, evac),
        )
        en_sql = cursor.fetchone()["e"]
        en_python = estado_por_umbral(registro, alerta, evac)
        assert en_sql == en_python, (registro, alerta, evac, en_sql, en_python)


# ===========================================================================
# 3. EL CERO QUE NO ES UN CERO
# ===========================================================================


def test_cero_de_la_capa_es_ausencia_de_umbral():
    assert _umbral(0) is None
    assert _umbral(0.0) is None
    assert _umbral(None) is None
    assert _umbral(4.7) == 4.7
    assert _umbral("no es un numero") is None


def test_cero_como_umbral_pondria_toda_la_red_en_evacuacion():
    """El motivo de fondo: con alerta=0 y evac=0 cualquier lectura es evacuación."""
    assert estado_por_umbral(360.0, 0.0, 0.0) == EVACUACION
    assert estado_por_umbral(360.0, _umbral(0), _umbral(0)) is None


def test_metros_a_centimetros():
    assert a_cm(4.7) == 470.0
    assert a_cm(None) is None


# ===========================================================================
# 4. PARSEO DE LA CAPA
# ===========================================================================


def feature(**kwargs):
    props = {
        "unid": 103,
        "series_id": 103,
        "nombre": "Recreo - Ruta Provincial nº 70",
        "rio": "SALADOSANTAFE",
        "tabla": "alturas_bdhi",
        "fecha": "2026-08-16T13:04:00Z",
        "valor": 3.6,
        "valor_precedente": 3.63,
        "tendencia": "baja",
        "estado": "normal",
        "condicion": "baja:n",
        "percentil": None,
        "cero_ign": 11.09,
        "nivel_de_alerta": 4.7,
        "nivel_de_evacuacion": 0,
        "nivel_de_aguas_bajas": 0,
        "timeseries": json.dumps([["2026-08-10T15:28:00.000Z", "3.61"],
                                  ["2026-08-16T13:04:00.000Z", "3.6"]]),
    }
    props.update(kwargs)
    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [-60.78, -31.49]},
        "properties": props,
    }


def test_parseo_de_una_estacion():
    est = parsear_estaciones({"features": [feature()]})[0]
    # `unid` es el id de ESTACIÓN de a5: es el pegamento con estaciones_hidro.
    assert est.codigo == "103"
    assert est.serie_id == 103
    assert est.nivel_alerta_cm == 470.0
    # Los ceros de la capa son ausencia de umbral, no umbrales de cero.
    assert est.nivel_evacuacion_cm is None
    assert est.nivel_aguas_bajas_cm is None
    assert est.valor_cm == 360.0
    assert est.medido_en == datetime(2026, 8, 16, 13, 4, tzinfo=UTC)
    assert est.tendencia == "baja"
    assert est.estado_fuente == "normal"
    assert est.estado_calculado() == NORMAL
    assert (est.lat, est.lon) == (-31.49, -60.78)


def test_estado_calculado_no_copia_al_de_la_fuente():
    """Si la fuente dice 'normal' con el río sobre el umbral, gana la cascada.

    Hoy no pasa (verificado: coinciden en las 89 con umbral), y justamente por
    eso hay que calcularlo aparte: la única forma de enterarse el día que dejen
    de coincidir es no copiar el campo.
    """
    est = parsear_estaciones({"features": [feature(valor=9.9, estado="normal")]})[0]
    assert est.estado_fuente == "normal"
    assert est.estado_calculado() == ALERTA


def test_feature_sin_geometria_se_descarta():
    f = feature()
    f["geometry"] = None
    assert parsear_estaciones({"features": [f]}) == []


def test_serie_embebida_viene_como_string():
    """`timeseries` es un STRING con un JSON adentro, y los valores son strings."""
    serie = _parsear_serie(json.dumps([["2026-08-11T00:00:00.000Z", "3.62"],
                                       ["2026-08-10T00:00:00.000Z", "3.61"]]))
    assert len(serie) == 2
    assert serie[0][0] < serie[1][0]  # queda ordenada
    assert serie[0][1] == 3.61
    assert _parsear_serie(None) == []
    assert _parsear_serie("no es json") == []


def test_campos_livianos_no_incluyen_la_serie():
    """La fuente en vivo pide la capa sin `timeseries`: 189 kB contra 1,5 MB."""
    assert "timeseries" not in CAMPOS_LIVIANOS
    assert "geom" in CAMPOS_LIVIANOS  # y NO `the_geom`, que da HTTP 400
    assert "nivel_de_alerta" in CAMPOS_LIVIANOS


def test_tramo_toma_la_geometria_de_la_propiedad_no_de_la_feature():
    """En `tramos_condicion_params` la feature es el PUNTO de la estación."""
    linea = {"type": "MultiLineString",
             "coordinates": [[[-54.59, -25.59], [-54.58, -25.59]]]}
    geojson = {"features": [{
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [-54.59, -25.59]},
        "properties": {
            "unid": 8, "series_id": 857, "var_id": 4, "variable": "Caudal",
            "nombre": "Andresito - Desembocadura", "rio": "IGUAZU",
            "fecha": "2026-08-14T03:00:00Z", "valor": 1812.1099,
            "valor_precedente": 2106.1, "tendencia": "baja",
            "condicion": "aguas medias", "percentil": 50,
            "percentiles": json.dumps({"5": 3600, "50": 1400}),
            "cero_ign": None, "geom_tramo": linea,
        },
    }]}
    tramo = parsear_tramos(geojson)[0]
    assert json.loads(tramo.geojson_linea)["type"] == "MultiLineString"
    # El caudal NO se convierte a cm: en `tramos_rio` conviven m y m3/s.
    assert tramo.valor == 1812.1099
    assert tramo.unidades == "m3/s"
    assert tramo.percentiles == {"5": 3600, "50": 1400}


# ===========================================================================
# 5. DUPLICADAS: fusionar de más apaga un sensor
# ===========================================================================


def est(codigo, nombre, alerta=None, filas=0):
    return {"codigo": codigo, "nombre": nombre,
            "nivel_alerta_cm": alerta, "filas": filas}


def test_salto_grande_arriba_y_abajo_no_son_la_misma_escala():
    """Caso real: mismas coordenadas (0,0 m) y son los dos lados de la represa.

    Es el test que impide volver a una regla que sólo mire la distancia.
    """
    arriba = est("77", "Salto Grande Arriba", 3550.0)
    abajo = est("78", "Salto Grande Abajo", 1730.0)
    assert not es_misma_escala(arriba, abajo)


def test_embalse_y_aguas_abajo_no_son_la_misma_escala():
    """Sin umbral en ninguna de las dos, lo único que las separa es el nombre."""
    a = est("6742", "Dique Sotomayor - Embalse")
    b = est("6631", "Dique Sotomayor - Aguas abajo")
    assert not es_misma_escala(a, b)


def test_el_mismo_punto_bajo_dos_ids_si_es_la_misma_escala():
    """Casos reales: el nombre de uno contiene al del otro."""
    assert es_misma_escala(est("6354", "Paraná - La Paz"), est("26", "La Paz", 580.0))
    assert es_misma_escala(est("6569", "Paraná - Goya"), est("2132", "Río Paraná - Goya", 520.0))


def test_mismo_umbral_alcanza_aunque_el_nombre_no_se_parezca():
    """2356 'Río Paraná Túnel' y 5901 'Paraná - Túnel subfluvial', las dos 470 cm."""
    assert es_misma_escala(est("2356", "Río Paraná Túnel", 470.0),
                           est("5901", "Paraná - Túnel subfluvial", 470.0))


def test_tolerancia_de_umbral():
    """Itatí figura con 680 y 684 cm: eso es redondeo, no desacuerdo."""
    assert not umbrales_se_contradicen(680.0, 684.0)
    assert umbrales_se_contradicen(1730.0, 3550.0)
    assert not umbrales_se_contradicen(470.0, None)
    assert not umbrales_se_contradicen(None, None)


def test_nombre_corto_no_se_mete_en_cualquier_lado():
    assert _normalizar_nombre("Paraná - La Paz") == "paranalapaz"
    # Un nombre de menos de 5 caracteres no habilita la contención.
    assert not es_misma_escala(est("1", "Sur"), est("2", "Surubí Grande"))


def test_canonica_prefiere_la_que_tiene_umbral():
    con, sin = est("6569", "Paraná - Goya"), est("2132", "Río Paraná - Goya", 520.0)
    gana, pierde = canonica(con, sin)
    assert gana["codigo"] == "2132"
    assert pierde["codigo"] == "6569"


def test_canonica_desempata_por_historia_y_despues_es_estable():
    a = est("2356", "Río Paraná Túnel", 470.0, filas=305)
    b = est("5901", "Paraná - Túnel subfluvial", 470.0, filas=1974)
    assert canonica(a, b)[0]["codigo"] == "5901"
    # Empate total: el desempate no puede depender del orden de los argumentos.
    x, y = est("10", "X", 100.0, 5), est("20", "X", 100.0, 5)
    assert canonica(x, y)[0]["codigo"] == canonica(y, x)[0]["codigo"]


# ===========================================================================
# 6. LA BANDA DE PLAUSIBILIDAD SIGUE VALIENDO
# ===========================================================================


def test_valor_fuera_de_banda_de_la_capa():
    """`Dique Sotomayor - Embalse` publica 451,03 m: es una cota IGN absoluta.

    No es un centinela (el INA no los marca) ni un error de la capa: es una cota
    sobre el nivel del mar puesta en el campo de una altura de regla. Entra
    perfecto en `numeric(10,2)`, así que lo único que la para es la banda.
    """
    from sources.ina.fuente import nivel_plausible

    assert not nivel_plausible(451.03)
    assert nivel_plausible(3.6)
    assert nivel_plausible(-1.4)


@pytest.mark.parametrize("valor", [1e12, 9999.0, -9999.0])
def test_centinelas_conocidos_siguen_afuera(valor):
    from sources.ina.fuente import nivel_plausible

    assert not nivel_plausible(valor)
