"""Tests de las dos fuentes de fuego: `snmf` (incendios) y `focos_viirs` (focos).

Puros salvo dos, que usan el fixture `cursor` (rollback siempre) para el filtro
espacial contra `red_vial`, que es SQL y no se puede probar de otra forma.

Lo que se prueba no es "la fuente anda". Se prueba lo que rompería en silencio:

1. **Que un foco nunca se convierta en evento.** Es la regla del proyecto y es
   una línea de código de distancia: si alguien hace que `extraer()` devuelva
   observaciones, el observatorio empieza a inventar cortes de ruta a partir de
   píxeles calientes y nadie se entera hasta que la tasa de anticipación se
   ensucia.
2. **Que el `contenido_hash` no dependa de la hora de la corrida.** Es el bug
   que llena `raw_documents` de copias idénticas, y es invisible: la fuente
   sigue "andando".
3. **Que no se inventen km, horarios ni severidad.** Regla dura de CLAUDE.md.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from core.dedup import clave_estable_de_observacion
from core.modelos import ExtraidoPor, NaturalezaVentana, Severidad, TipoEvento
from core.registro import FUENTES
from core.runner import DocumentoCrudo
from sources.snmf.config import CLAVES_FOCOS, ConfigFocosInvalida, cargar_config
from sources.snmf.focos import (
    CAMPOS as CAMPOS_FOCOS,
    FUENTE_SERIE,
    FuenteFocosViirs,
    cercanos_a_red_vial,
)
from sources.snmf.incendios import (
    CONFIANZA,
    STATUS_TERMINALES,
    FuenteSnmf,
    descripcion_de,
    es_status_terminal,
    hay_dano_vial,
    ocurrido_hasta_de,
    severidad_de,
)

UTC = timezone.utc


# --------------------------------------------------------------------------
# Config
# --------------------------------------------------------------------------


def test_config_real_tiene_todo_lo_que_el_scraper_necesita():
    datos = cargar_config()
    assert set(CLAVES_FOCOS) <= set(datos["focos"])
    assert datos["focos"]["radio_red_vial_m"] > 0
    assert datos["incendios"]["ventana_dias"] > 0


def test_config_incompleta_falla_fuerte(tmp_path):
    """Un radio ausente NO puede degradar a un default escondido: si el corte
    espacial se mueve, tiene que estar escrito en el YAML."""
    archivo = tmp_path / "focos_calor.yaml"
    archivo.write_text("focos:\n  bbox: {lon_min: -73, lat_min: -55, lon_max: -53, lat_max: -21}\n")
    with pytest.raises(ConfigFocosInvalida):
        cargar_config(archivo)


# --------------------------------------------------------------------------
# focos_viirs: un foco NUNCA es un evento
# --------------------------------------------------------------------------


def _config_focos(**cambios) -> dict:
    base = {
        "bbox": {"lon_min": -73.6, "lat_min": -55.1, "lon_max": -53.6, "lat_max": -21.5},
        "radio_red_vial_m": 20000,
        "ventana_inicial_horas": 24,
        "ventana_maxima_horas": 168,
        "solape_horas": 3,
        "max_paginas": 10,
    }
    base.update(cambios)
    return {"focos": base, "incendios": {"ventana_dias": 15}}


def _foco(**cambios) -> dict:
    base = {
        "latitude": -31.4,
        "longitude": -64.2,
        "acq_time": 1786248720000,
        "satellite": "N20",
        "confidence": "nominal",
        "frp": 3.5,
        "bright_ti4": 320.1,
        "bright_ti5": 290.0,
        "daynight": "N",
        "version": "2.0NRT",
        "tramo_id": 77,
        "distancia_tramo_m": 1234.5,
    }
    base.update(cambios)
    return base


def _doc_focos(focos: list[dict], **metadatos) -> DocumentoCrudo:
    import json

    return DocumentoCrudo(
        url="https://ejemplo/query",
        contenido_texto=json.dumps(focos, ensure_ascii=False, sort_keys=True),
        content_type="application/json",
        metadatos=metadatos,
    )


def test_un_foco_de_calor_nunca_genera_observaciones():
    """LA regla del proyecto. Si este test se cae, el observatorio empieza a
    inventar cortes de ruta a partir de píxeles calientes."""
    fuente = FuenteFocosViirs(config=_config_focos())
    assert fuente.extraer(_doc_focos([_foco(), _foco(latitude=-30.0)])) == []


def test_focos_no_pide_campos_derivados():
    """`hours_old` y `esritimeutc` cambian en cada request. Si entraran al
    crudo, el `contenido_hash` cambiaría siempre y `raw_documents` se llenaría
    de copias del mismo dato."""
    assert "hours_old" not in CAMPOS_FOCOS
    assert "esritimeutc" not in CAMPOS_FOCOS
    assert "acq_time" in CAMPOS_FOCOS  # el eje temporal absoluto sí


def test_el_hash_del_crudo_no_depende_de_la_hora_de_la_corrida():
    focos = [_foco(), _foco(latitude=-30.0)]
    a = _doc_focos(focos, desde="2026-08-16T00:00:00+00:00", focos_en_bbox=804)
    b = _doc_focos(focos, desde="2026-08-16T03:00:00+00:00", focos_en_bbox=811)
    assert a.hash() == b.hash()


def test_filas_mapea_los_campos_y_arma_el_punto():
    filas = FuenteFocosViirs.filas(_doc_focos([_foco()]))
    assert len(filas) == 1
    fila = filas[0]
    assert fila[0] == FUENTE_SERIE
    assert fila[1] == "N20"
    assert fila[2] == datetime.fromtimestamp(1786248720000 / 1000, tz=UTC)
    assert (fila[3], fila[4]) == (-31.4, -64.2)
    # El punto va (lon, lat) para `ST_MakePoint`, al revés que (lat, lon).
    assert (fila[5], fila[6]) == (-64.2, -31.4)
    assert fila[7] == "nominal"      # confianza, texto crudo del proveedor
    assert fila[13] == 77            # tramo_id
    assert fila[14] == 1234.5        # distancia_tramo_m


def test_la_confianza_del_proveedor_no_se_traduce_a_numero():
    """`low|nominal|high` es una etiqueta de calidad del algoritmo, no una
    probabilidad: convertirla a 0,3/0,6/0,9 sería inventar una escala."""
    for etiqueta in ("low", "nominal", "high"):
        assert FuenteFocosViirs.filas(_doc_focos([_foco(confidence=etiqueta)]))[0][7] == etiqueta


def test_dos_focos_con_la_misma_clave_no_rompen_el_on_conflict():
    """Dos INSERT con la misma clave en la misma transacción revientan con
    "cannot affect row a second time". Se queda el primero."""
    filas = FuenteFocosViirs.filas(_doc_focos([_foco(frp=1.0), _foco(frp=9.0)]))
    assert len(filas) == 1
    assert filas[0][8] == 1.0


def test_foco_sin_hora_o_sin_posicion_se_saltea():
    focos = [_foco(acq_time=None), _foco(latitude=None), _foco(longitude=None), _foco()]
    assert len(FuenteFocosViirs.filas(_doc_focos(focos))) == 1


class _CursorFalso:
    """Devuelve lo que devolvería el `SELECT max(medido_en)`."""

    def __init__(self, ultimo):
        self._ultimo = ultimo

    def execute(self, *_a, **_k):
        return None

    def fetchone(self):
        return {"ultimo": self._ultimo}


def test_ventana_inicial_cuando_la_tabla_esta_vacia():
    fuente = FuenteFocosViirs(config=_config_focos())
    desde = fuente.ventana(_CursorFalso(None))
    horas = (datetime.now(UTC) - desde).total_seconds() / 3600
    assert 23.9 < horas < 24.2


def test_ventana_incremental_con_solape():
    """El `>` del servicio es estricto y muchos focos comparten instante de
    adquisición: sin solape se pierden los que llegan tarde al mismo gránulo."""
    ultimo = datetime.now(UTC) - timedelta(hours=5)
    fuente = FuenteFocosViirs(config=_config_focos())
    assert fuente.ventana(_CursorFalso(ultimo)) == ultimo - timedelta(hours=3)


def test_ventana_no_pide_mas_atras_que_la_ventana_del_servicio():
    """El servicio publica ~7 días: pedir más no devuelve nada y sólo alarga
    la consulta."""
    ultimo = datetime.now(UTC) - timedelta(days=60)
    fuente = FuenteFocosViirs(config=_config_focos())
    desde = fuente.ventana(_CursorFalso(ultimo))
    horas = (datetime.now(UTC) - desde).total_seconds() / 3600
    assert 167.9 < horas < 168.2


def test_focos_lejos_de_la_red_vial_no_se_guardan(cursor):
    """El filtro espacial es lo que hace que la fuente entre en decenas de MB.

    Un punto en el medio del Atlántico no tiene ninguna traza cerca; uno sobre
    un tramo real de `red_vial` sí.
    """
    cursor.execute("SELECT ST_Y(ST_LineInterpolatePoint(geom::geometry, 0.5)) lat, "
                   "ST_X(ST_LineInterpolatePoint(geom::geometry, 0.5)) lon "
                   "FROM red_vial WHERE geom IS NOT NULL LIMIT 1")
    fila = cursor.fetchone()
    if fila is None:
        pytest.skip("red_vial vacía")
    sobre_la_ruta = _foco(latitude=fila["lat"], longitude=fila["lon"])
    en_el_mar = _foco(latitude=-40.0, longitude=-45.0)

    cerca = cercanos_a_red_vial(cursor, [sobre_la_ruta, en_el_mar], 20000)
    assert len(cerca) == 1
    assert cerca[0]["latitude"] == fila["lat"]
    assert cerca[0]["tramo_id"] is not None
    assert cerca[0]["distancia_tramo_m"] <= 20000


def test_cercania_con_lista_vacia_no_toca_la_base():
    assert cercanos_a_red_vial(None, [], 20000) == []


# --------------------------------------------------------------------------
# snmf: un incendio reportado SÍ es un hecho
# --------------------------------------------------------------------------


def _props(**cambios) -> dict:
    base = {
        "globalid": "{ABC-123}",
        "nombredelincendio": "El Oferton",
        "provincia": "Catamarca",
        "departamento": "Capital",
        "notalugar": None,
        "nivel1": "Incendio",
        "nivel2": "Incendio Forestal",
        "status": "Extinguido",
        # 2026-08-13 15:00 UTC y 2026-08-15 15:00 UTC: la capa publica con
        # granularidad de día, siempre a las 15:00 UTC (12:00 ART).
        "fhinicio": 1786633200000,
        "fhfin": 1786806000000,
        "created_date": 1786669919613,
        "observestado": None,
        "description": None,
        "danio_transporte": None,
        "sup_afectada_total_ha": 0.1,
        "ubicacionsnmf": None,
        "latitud": -28.41,
        "longitud": -65.83,
    }
    base.update(cambios)
    return base


def _rasgo(props: dict | None = None, geometria: dict | None = "sin dato") -> dict:
    if geometria == "sin dato":
        geometria = {"type": "Point", "coordinates": [-65.8379, -28.4117]}
    return {"properties": props or _props(), "geometry": geometria}


def _obs(**cambios):
    return FuenteSnmf(cliente=object(), config=_config_focos())._observacion(
        _rasgo(_props(**cambios))
    )


def test_incendio_entra_como_otro_y_nunca_inventa_ruta_ni_km():
    """`tipo_evento` describe el EFECTO vial y la capa no publica ninguno.
    Los km salen del texto o no salen (CLAUDE.md)."""
    obs = _obs()
    assert obs.tipo is TipoEvento.OTRO
    assert obs.causa == "Incendio Forestal"
    assert obs.ruta is None
    assert obs.km_desde is None and obs.km_hasta is None
    assert obs.sentido is None
    assert obs.extraido_por is ExtraidoPor.REGLA
    assert obs.confianza_extraccion == CONFIANZA


def test_un_cruce_de_rutas_en_el_texto_no_se_convierte_en_ruta():
    """`ubicacionsnmf` dice "RUTA 154 Y RUTA 30": eso es un cruce, no una
    progresiva, y la fuente no tiene que leerlo."""
    obs = _obs(ubicacionsnmf="RUTA 154 Y RUTA 30")
    assert obs.ruta is None
    assert obs.km_desde is None


def test_ejes_temporales_y_naturaleza_observada():
    obs = _obs()
    assert obs.ocurrido_desde == datetime(2026, 8, 13, 15, 0, tzinfo=UTC)
    assert obs.ocurrido_hasta == datetime(2026, 8, 15, 15, 0, tzinfo=UTC)
    assert obs.publicado_en == datetime.fromtimestamp(1786669919613 / 1000, tz=UTC)
    assert obs.naturaleza_ventana is NaturalezaVentana.OBSERVADA
    # Espejo deprecado (migración 022), se mantiene por el dashboard.
    assert obs.vigencia_desde == obs.ocurrido_desde
    assert obs.vigencia_hasta == obs.ocurrido_hasta


def test_la_ventana_del_portal_es_de_30_dias():
    """El portal muestra "últimos 30 días" y nosotros pedíamos 15: medido el
    2026-08-19, **32 de los 78 incendios de 30 días quedaban afuera**."""
    datos = cargar_config()
    assert datos["incendios"]["ventana_dias"] == 30
    where = FuenteSnmf(cliente=object(), config=datos).where()
    assert "INTERVAL '30' DAY" in where
    # Sigue siendo sólo incendios: el resto del formulario es `siname_eventos`.
    assert "nivel1 = 'Incendio'" in where


# --------------------------------------------------------------------------
# status: cierre EXPLICITO, nunca por silencio (evento 174336)
# --------------------------------------------------------------------------


def test_guardia_de_cenizas_no_es_un_incendio_cerrado():
    """El evento 174336 (incendio urbano de Tolosa, La Plata) se venció a las
    6 h por silencio mientras SINAME lo mantenía en "Guardia de Cenizas".

    Los estados que NO cierran tienen que quedar sin `ocurrido_hasta`, incluso
    si la fila trajera un `fhfin`: un fin cargado en un hecho que la fuente da
    por abierto es un fin anunciado, no un hecho cerrado.
    """
    assert set(STATUS_TERMINALES) == {"Extinguido", "Terminado"}
    for status in ("Activo", "Controlado", "Guardia de Cenizas", "Contenido", None, ""):
        assert not es_status_terminal(status)
        assert _obs(status=status).ocurrido_hasta is None
        assert _obs(status=status, fhfin=None).ocurrido_hasta is None


def test_status_terminal_sin_fhfin_cierra_con_capturado_en():
    """Un `Extinguido` sin `fhfin` cierra EXPLÍCITAMENTE con la hora del
    documento (no `now()`: un reproceso tiene que dar el mismo valor)."""
    capturado = datetime(2026, 8, 19, 12, 0, tzinfo=UTC)
    props = _props(status="Extinguido", fhfin=None)
    assert ocurrido_hasta_de(props, capturado) == capturado
    fuente = FuenteSnmf(cliente=object(), config=_config_focos())
    obs = fuente._observacion(_rasgo(props), capturado)
    assert obs.ocurrido_hasta == capturado
    assert obs.vigencia_hasta == capturado


def test_publicado_en_es_created_date_y_no_la_hora_de_la_corrida():
    """La latencia mediana de publicación es de 19 h: la fuente no anticipa
    nada y eso tiene que verse en la métrica, no quedar escondido."""
    obs = _obs()
    assert obs.publicado_en > obs.ocurrido_desde


def test_severidad_solo_sube_si_la_fuente_declara_dano_vial():
    assert severidad_de(_props()) is Severidad.BAJA
    assert severidad_de(_props(danio_transporte="daño_interrupcióndelsistemavial")) is Severidad.ALTA
    # Normalización: sin acentos, sin guiones, otras etiquetas alrededor.
    assert hay_dano_vial("danio_interrupciondelsistemavial,danio_poblacion")
    assert not hay_dano_vial("daño_viviendas")
    assert not hay_dano_vial(None)


def test_la_severidad_no_se_deduce_de_la_superficie_quemada():
    """100 ha en el monte no le hacen nada a una ruta; 2 ha al costado de la
    RN9 la cierran. Inferirla de la magnitud del fuego sería inventar el dato
    que justamente falta."""
    assert severidad_de(_props(sup_afectada_total_ha=50000)) is Severidad.BAJA


def test_id_externo_es_globalid_y_da_la_clave_estable():
    """Sin esto, cada corrida crea un evento nuevo en vez de actualizar el que
    ya existe (el peor bug del proyecto, ver `reprocesar_raw_document`)."""
    obs = _obs()
    assert obs.id_externo == "{ABC-123}"
    assert clave_estable_de_observacion(obs, fuente="snmf") == "snmf:{ABC-123}"


def test_incendio_sin_globalid_se_descarta():
    """Sin identidad estable la segunda corrida duplicaría el evento: mejor
    perder la fila y que quede en el log."""
    fuente = FuenteSnmf(cliente=object(), config=_config_focos())
    assert fuente._observacion(_rasgo(_props(globalid=None))) is None
    assert fuente._observacion(_rasgo(_props(globalid="   "))) is None


def test_el_punto_sale_de_la_geometria_y_cae_a_las_columnas_lat_lon():
    fuente = FuenteSnmf(cliente=object(), config=_config_focos())
    con_geom = fuente._observacion(_rasgo())
    assert (con_geom.lon, con_geom.lat) == (-65.8379, -28.4117)

    sin_geom = fuente._observacion(_rasgo(_props(), geometria=None))
    assert (sin_geom.lon, sin_geom.lat) == (-65.83, -28.41)

    sin_nada = fuente._observacion(_rasgo(_props(latitud=None, longitud=None), geometria=None))
    assert sin_nada.lat is None and sin_nada.lon is None


def test_descripcion_no_pierde_el_estado_ni_el_lugar():
    texto = descripcion_de(_props(observestado="Controlado, sin recursos aéreos"))
    assert "Incendio Forestal" in texto
    assert "El Oferton" in texto
    assert "Capital / Catamarca" in texto
    assert "estado: Extinguido" in texto
    assert "Controlado, sin recursos aéreos" in texto


def test_la_ventana_del_where_sale_del_yaml():
    fuente = FuenteSnmf(cliente=object(), config={"incendios": {"ventana_dias": 15}})
    where = fuente.where()
    assert "nivel1 = 'Incendio'" in where
    assert "INTERVAL '15' DAY" in where
    # `fhinicio IS NOT NULL`: la capa tiene 2.828 incendios históricos sin
    # fecha de inicio y no aportan nada operativo.
    assert "fhinicio IS NOT NULL" in where


def test_las_dos_fuentes_estan_registradas():
    assert FUENTES["snmf"] is FuenteSnmf
    assert FUENTES["focos_viirs"] is FuenteFocosViirs
