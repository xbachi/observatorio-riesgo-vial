"""Tests de la fuente `dnv_obras` (obras en ejecución de la DNV, WFS del SIG Vial).

Puros salvo los del final, que usan el fixture `cursor` (rollback siempre)
porque la identidad del evento y el ciclo de vida (refrescar / reabrir /
cerrar) son SQL contra `events`.

Lo que se prueba es lo que rompería **en silencio**:

1. **Que no se invente nada.** La capa no trae fechas: los cuatro ejes
   temporales tienen que salir en NULL, y las progresivas sólo si vienen.
2. **Que la ruta cruce con `red_vial`.** `'0003'` tiene que ser `RN3` (el
   mismo parser que las anclas de la migración 062), `'RP 0307'` → `RP307`,
   y los códigos alfanuméricos de la DNV (`A017`, `1V09`) quedan tal cual
   porque `red_vial` los guarda así.
3. **Que la identidad sea estable** entre corridas: mismo `id_registro` ⇒
   misma clave ⇒ mismo evento.
4. **Que el snapshot idéntico dé el mismo hash** aunque GeoServer cambie el
   `timeStamp`, y que el latido sí cambie: de eso depende que la obra no se
   venza por silencio sin guardar 1,2 MB por corrida.
5. **Que el ciclo de vida haga lo que dice**: refresca lo que sigue, reabre
   lo vencido que sigue, cierra lo que desapareció y no toca nada con la capa
   vacía.
"""

from __future__ import annotations

import json
import random
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import shapely

from core.dedup import clave_estable_de_observacion
from core.modelos import ExtraidoPor, NaturalezaVentana, TipoEvento
from core.registro import FUENTES
from core.runner import DocumentoCrudo
from sources.dnv_obras.fuente import (
    CAPA_OBRAS,
    CLAVE,
    PREFIJO_CLAVE,
    TZ_ART,
    URL_LATIDO,
    URL_SNAPSHOT,
    FuenteDnvObras,
    clave_de_feature,
    claves_del_documento,
    contenido_latido,
    contenido_snapshot,
    descripcion_de_feature,
    jurisdiccion_de_ruta,
    normalizar_ruta_dnv,
    observacion_de_feature,
    provincia_de_distrito,
)

MUESTRAS = Path(__file__).resolve().parents[1] / "sources" / "dnv_obras" / "muestras"
COUNT3 = MUESTRAS / "obras_count3.json"
BORDES = MUESTRAS / "obras_bordes.json"
ESQUEMA = MUESTRAS / "describe_feature_type.xml"


def _cargar(ruta: Path) -> dict:
    return json.loads(ruta.read_text(encoding="utf-8"))


def _features(ruta: Path) -> list[dict]:
    return _cargar(ruta)["features"]


def _doc_snapshot(features: list[dict]) -> DocumentoCrudo:
    return DocumentoCrudo(
        url=URL_SNAPSHOT,
        contenido_texto=contenido_snapshot(features),
        content_type="application/json",
        metadatos={"documento": "snapshot"},
    )


def _doc_latido(features: list[dict], momento: datetime | None = None) -> DocumentoCrudo:
    return DocumentoCrudo(
        url=URL_LATIDO,
        contenido_texto=contenido_latido(features, momento or datetime.now(TZ_ART)),
        content_type="application/json",
        metadatos={"documento": "latido"},
    )


def _observaciones(features: list[dict]):
    return FuenteDnvObras().extraer(_doc_snapshot(features))


# --------------------------------------------------------------------------
# Registro y muestras
# --------------------------------------------------------------------------


def test_la_fuente_esta_registrada():
    assert FUENTES[CLAVE] is FuenteDnvObras


def test_la_capa_es_la_de_obras_y_se_pagina_por_su_pk():
    assert CAPA_OBRAS.tipo == "dnv:Obras_en_ejecución"
    assert CAPA_OBRAS.campo_id == "id_registro"
    assert CAPA_OBRAS.campo_ruta == "ruta"


def test_las_muestras_existen_y_son_reales():
    assert COUNT3.exists() and BORDES.exists() and ESQUEMA.exists()
    assert len(_features(COUNT3)) == 3
    assert len(_features(BORDES)) == 3
    assert "totalFeatures" in _cargar(COUNT3)  # cabecera cruda de GeoServer


def test_el_esquema_no_tiene_ningun_campo_de_fecha():
    """La decisión de dejar `ocurrido_*`/`publicado_en` en NULL se apoya en
    esto. Si la DNV agrega una fecha, este test avisa que hay que usarla."""
    esquema = ESQUEMA.read_text(encoding="utf-8")
    assert 'type="xsd:date' not in esquema
    assert "fecha" not in esquema.lower()
    for campo in ("id_registro", "ruta", "pki", "pkf", "id_sigo", "geom"):
        assert f'name="{campo}"' in esquema


# --------------------------------------------------------------------------
# Parseo de ruta / km / provincia (puro)
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "crudo, esperado",
    [
        ("0003", "RN3"),
        ("0040", "RN40"),
        ("0151", "RN151"),
        ("RP 0307", "RP307"),
        ("rp 12", "RP12"),
        ("A017", "A017"),
        ("A009", "A009"),
        ("1V09", "1V09"),
        ("Camino Rural", None),
        ("", None),
        (None, None),
    ],
)
def test_normalizar_ruta_dnv(crudo, esperado):
    assert normalizar_ruta_dnv(crudo) == esperado


def test_la_ruta_numerica_usa_el_mismo_parser_que_las_anclas():
    from sources.siname.mojones import normalizar_cod_ruta

    for cod in ("0003", "0009", "0226"):
        assert normalizar_ruta_dnv(cod) == normalizar_cod_ruta(cod)


@pytest.mark.parametrize(
    "ruta, esperado",
    [("RN3", "nacional"), ("A017", "nacional"), ("1V09", "nacional"),
     ("RP307", "provincial"), (None, None)],
)
def test_jurisdiccion_de_ruta(ruta, esperado):
    assert jurisdiccion_de_ruta(ruta) == esperado


@pytest.mark.parametrize(
    "distrito, esperado",
    [
        ("BUENOS AIRES", "Buenos Aires"),
        ("RIO NEGRO", "Río Negro"),
        ("CÓRDOBA", "Córdoba"),
        ("SANTIAGO DEL ESTERO", "Santiago del Estero"),
        ("TIERRA DEL FUEGO", "Tierra del Fuego"),
        ("ENTRE RÍOS", "Entre Ríos"),
        (None, None),
    ],
)
def test_provincia_de_distrito(distrito, esperado):
    assert provincia_de_distrito(distrito) == esperado


def test_la_muestra_real_parsea_ruta_y_km():
    obs = _observaciones(_features(COUNT3))
    assert [o.ruta for o in obs] == ["RN3", "RN3", "RN3"]
    assert [(o.km_desde, o.km_hasta) for o in obs] == [
        (113.78, 140.0), (1139.17, 1180.0), (1911.73, 2113.43),
    ]
    assert all(o.tipo is TipoEvento.OBRA for o in obs)
    assert all(o.jurisdiccion == "nacional" for o in obs)
    assert [o.provincia for o in obs] == ["Buenos Aires", "Río Negro", "Santa Cruz"]
    assert [o.causa for o in obs] == ["Autopistas", "Puentes", "Rehabilitación"]
    assert all(o.extraido_por is ExtraidoPor.REGLA for o in obs)


def test_los_bordes_reales():
    """Registros 80-82: acceso `A017` (queda tal cual), `RP 0307` sin
    progresivas y `Camino Rural` sin ruta reconocible."""
    obs = {o.id_externo: o for o in _observaciones(_features(BORDES))}
    assert set(obs) == {"80", "81", "82"}

    assert obs["80"].ruta == "A017"
    assert obs["80"].km_desde == 53.98 and obs["80"].km_hasta == 62.22

    assert obs["81"].ruta == "RP307"
    assert obs["81"].jurisdiccion == "provincial"
    assert obs["81"].km_desde is None and obs["81"].km_hasta is None

    assert obs["82"].ruta is None
    assert obs["82"].jurisdiccion is None
    assert obs["82"].km_desde is None and obs["82"].km_hasta is None
    # Sin ruta igual se ubica: la traza viene en la capa.
    assert obs["82"].geom_wkt is not None


def test_las_progresivas_invertidas_se_ordenan_y_no_se_completan():
    base = _features(COUNT3)[0]
    props = dict(base["properties"])

    props.update(pki=140, pkf=113.78)
    obs = observacion_de_feature({**base, "properties": props})
    assert (obs.km_desde, obs.km_hasta) == (113.78, 140.0)

    props.update(pki=None, pkf=140)
    obs = observacion_de_feature({**base, "properties": props})
    assert obs.km_desde is None and obs.km_hasta == 140.0

    props.update(pki=113.78, pkf=None)
    obs = observacion_de_feature({**base, "properties": props})
    assert obs.km_desde == 113.78 and obs.km_hasta is None


# --------------------------------------------------------------------------
# No se inventa nada
# --------------------------------------------------------------------------


def test_sin_fechas_en_la_capa_no_hay_fechas_en_la_observacion():
    for obs in _observaciones(_features(COUNT3)) + _observaciones(_features(BORDES)):
        assert obs.ocurrido_desde is None
        assert obs.ocurrido_hasta is None
        assert obs.publicado_en is None
        assert obs.vigencia_desde is None
        assert obs.vigencia_hasta is None
        assert obs.severidad is None
        assert obs.probabilidad_ocurrencia is None
        assert obs.naturaleza_ventana is NaturalezaVentana.OBSERVADA


def test_la_descripcion_solo_usa_campos_de_la_capa():
    props = _features(COUNT3)[0]["properties"]
    texto = descripcion_de_feature(props)
    assert props["obra"] in texto
    # Los espacios dobles del crudo se colapsan; el texto es el mismo.
    assert " ".join(props["tramo"].split()) in texto
    assert " ".join(props["seccion"].split()) in texto
    assert "km 113.78–140" in texto
    assert f"SIGO {props['id_sigo']}" in texto
    assert "distrito BUENOS AIRES" in texto


def test_la_geometria_es_una_linea_2d_sin_altura():
    """La capa viene en 3D (altura en metros). `observations.geom` es 2D en
    toda la tabla, así que la Z se descarta como en `sigvial.ancla_de_feature`."""
    feature = _features(COUNT3)[0]
    assert len(feature["geometry"]["coordinates"][0][0]) == 3  # el crudo SÍ trae Z
    obs = observacion_de_feature(feature)
    g = shapely.from_wkt(obs.geom_wkt)
    assert g.geom_type == "MultiLineString"
    assert not g.has_z
    lon, lat = list(g.geoms)[0].coords[0]
    assert -74 <= lon <= -53 and -56 <= lat <= -21


def test_una_geometria_fuera_de_argentina_se_descarta_pero_la_obra_queda():
    feature = json.loads(json.dumps(_features(COUNT3)[0]))
    feature["geometry"]["coordinates"] = [[[10.0, 50.0, 1.0], [10.1, 50.1, 1.0]]]
    obs = observacion_de_feature(feature)
    assert obs is not None and obs.geom_wkt is None
    assert obs.ruta == "RN3"


def test_sin_id_registro_no_se_emite():
    feature = json.loads(json.dumps(_features(COUNT3)[0]))
    feature["properties"]["id_registro"] = None
    assert observacion_de_feature(feature) is None


# --------------------------------------------------------------------------
# Identidad y documentos
# --------------------------------------------------------------------------


def test_la_clave_estable_es_la_pk_de_la_capa():
    features = _features(COUNT3)
    obs = _observaciones(features)
    assert [o.id_externo for o in obs] == ["1", "2", "3"]
    for feature, o in zip(features, obs):
        assert clave_de_feature(feature) == f"{PREFIJO_CLAVE}{o.id_externo}"
        assert clave_estable_de_observacion(o, fuente=CLAVE) == f"dnv_obras:{o.id_externo}"


def test_el_snapshot_ignora_la_cabecera_volatil_de_geoserver():
    """GeoServer pone `timeStamp` en cada respuesta: si entrara al hash, cada
    corrida guardaría 1,2 MB de crudo idéntico."""
    a = _cargar(COUNT3)
    b = json.loads(json.dumps(a))
    b["timeStamp"] = "2099-01-01T00:00:00.000Z"
    b["numberReturned"] = 999
    assert _doc_snapshot(a["features"]).hash() == _doc_snapshot(b["features"]).hash()


def test_el_snapshot_es_estable_ante_el_orden_de_los_features():
    features = _features(COUNT3)
    al_reves = list(reversed(features))
    assert _doc_snapshot(features).hash() == _doc_snapshot(al_reves).hash()
    # Y cambia si cambia una obra.
    tocado = json.loads(json.dumps(features))
    tocado[0]["properties"]["pkf"] = 141
    assert _doc_snapshot(features).hash() != _doc_snapshot(tocado).hash()


def test_el_latido_cambia_con_la_hora_y_lleva_las_claves():
    features = _features(COUNT3)
    t0 = datetime(2026, 8, 16, 10, 5, tzinfo=TZ_ART)
    mismo_bloque = t0 + timedelta(minutes=40)
    otro_bloque = t0 + timedelta(hours=4)
    assert _doc_latido(features, t0).hash() == _doc_latido(features, mismo_bloque).hash()
    assert _doc_latido(features, t0).hash() != _doc_latido(features, otro_bloque).hash()

    datos = json.loads(contenido_latido(features, t0))
    assert datos["claves"] == ["dnv_obras:1", "dnv_obras:2", "dnv_obras:3"]
    assert datos["fecha_hora"] == "2026-08-16T10"
    assert len(contenido_latido(features, t0)) < 1000  # chico: es un latido, no un snapshot


def test_el_latido_no_genera_observaciones():
    assert FuenteDnvObras().extraer(_doc_latido(_features(COUNT3))) == []


def test_claves_del_documento_para_los_dos_tipos():
    features = _features(COUNT3)
    esperadas = ["dnv_obras:1", "dnv_obras:2", "dnv_obras:3"]
    assert claves_del_documento(json.loads(contenido_snapshot(features))) == esperadas
    assert claves_del_documento(json.loads(contenido_latido(features, datetime.now(TZ_ART)))) == esperadas
    # Un latido con claves de otra fuente no las toma: el LIKE del cierre es
    # sobre `dnv_obras:%` y acá se filtra igual.
    assert claves_del_documento({"claves": ["smn_acp:x", "dnv_obras:7"]}) == ["dnv_obras:7"]


def test_un_documento_ilegible_no_tira_la_corrida():
    fuente = FuenteDnvObras()
    assert fuente.extraer(DocumentoCrudo(url="x", contenido_texto="no soy json")) == []
    assert fuente.extraer(DocumentoCrudo(url="x", contenido_texto=None)) == []
    assert fuente.persistir_extra(None, DocumentoCrudo(url="x", contenido_texto="{")) is None


def test_el_dry_run_no_necesita_base(capsys):
    fuente = FuenteDnvObras()
    assert fuente.persistir_extra(None, _doc_latido(_features(COUNT3))) is None
    assert "[dry-run] dnv_obras" in capsys.readouterr().out


# --------------------------------------------------------------------------
# Identidad y ciclo de vida contra la base (rollback siempre)
# --------------------------------------------------------------------------


def _source_id(cur) -> int:
    cur.execute("SELECT id FROM sources WHERE clave = %s", (CLAVE,))
    fila = cur.fetchone()
    if fila is None:
        pytest.skip("falta la fuente dnv_obras en `sources` (correr `cli.py db migrate`)")
    return fila["id"]


def _raw_document(cur) -> int:
    cur.execute(
        """
        INSERT INTO raw_documents (source_id, url, contenido_hash, contenido_texto, content_type)
        SELECT id, %s, %s, '', 'application/json' FROM sources WHERE clave = %s
        RETURNING id
        """,
        (URL_SNAPSHOT, f"test-dnv-obras-{uuid.uuid4()}", CLAVE),
    )
    return cur.fetchone()["id"]


def _consolidar(cur, obs) -> int:
    from core.dedup import consolidar_observacion
    from core.runner import _insertar_observacion

    obs_id = _insertar_observacion(cur, obs, _raw_document(cur), _source_id(cur))
    return consolidar_observacion(cur, obs_id)


def _features_de_prueba() -> list[dict]:
    """La muestra real con `id_registro` y `ruta` que no existen en la base:
    así la dedup (por clave y por ruta+km) no engancha con las obras reales
    que la corrida de verdad ya cargó."""
    features = json.loads(json.dumps(_features(COUNT3)))
    base = random.randint(10**8, 10**9)
    for i, f in enumerate(features):
        f["properties"]["id_registro"] = base + i
        f["properties"]["ruta"] = "9998"
    return features


def _estado(cur, event_id: int) -> dict:
    cur.execute(
        "SELECT estado::text AS estado, vigencia_hasta, ultima_actualizacion "
        "FROM events WHERE id = %s",
        (event_id,),
    )
    return cur.fetchone()


def test_dos_corridas_de_la_misma_capa_no_crean_dos_eventos(cursor):
    features = _features_de_prueba()
    primera = [_consolidar(cursor, o) for o in _observaciones(features)]
    segunda = [_consolidar(cursor, o) for o in _observaciones(features)]
    assert primera == segunda
    for f in features:
        cursor.execute("SELECT count(*) AS n FROM events WHERE clave_estable = %s",
                       (clave_de_feature(f),))
        assert cursor.fetchone()["n"] == 1


def test_el_latido_refresca_reabre_y_cierra(cursor):
    features = _features_de_prueba()
    obs = _observaciones(features)
    ids = [_consolidar(cursor, o) for o in obs]
    sigue, vencido_por_silencio, desaparecida = ids

    # Simulamos el paso del tiempo: los tres quedaron viejos, y a uno lo cerró
    # `marcar_vencidos` por una corrida perdida.
    cursor.execute(
        "UPDATE events SET ultima_actualizacion = now() - interval '10 hours' WHERE id = ANY(%s)",
        (ids,),
    )
    cursor.execute(
        "UPDATE events SET estado = 'vencido', vigencia_hasta = now() - interval '4 hours' "
        "WHERE id = %s",
        (vencido_por_silencio,),
    )

    # Latido siguiente: la tercera obra ya no está en la capa.
    fuente = FuenteDnvObras()
    fuente.persistir_extra(cursor, _doc_latido(features[:2]))

    cursor.execute("SELECT now() - interval '1 minute' AS hace_un_rato")
    hace_un_rato = cursor.fetchone()["hace_un_rato"]

    e = _estado(cursor, sigue)
    assert e["estado"] == "activo" and e["ultima_actualizacion"] > hace_un_rato

    e = _estado(cursor, vencido_por_silencio)
    assert e["estado"] == "activo", "seguía en la capa: se vencíó por silencio nuestro"
    assert e["vigencia_hasta"] is None
    assert e["ultima_actualizacion"] > hace_un_rato

    e = _estado(cursor, desaparecida)
    assert e["estado"] == "vencido"
    assert e["vigencia_hasta"] is not None and e["vigencia_hasta"] > hace_un_rato

    # `_cerrados` puede traer además las obras REALES de la base (no están en
    # este latido de prueba); el rollback del fixture las deja como estaban.
    assert set(fuente._refrescados) == {sigue}
    assert fuente._reabiertos == [vencido_por_silencio]
    assert desaparecida in fuente._cerrados
    assert sigue not in fuente._cerrados and vencido_por_silencio not in fuente._cerrados


def test_la_capa_vacia_no_cierra_nada(cursor):
    features = _features_de_prueba()
    ids = [_consolidar(cursor, o) for o in _observaciones(features)]
    FuenteDnvObras().persistir_extra(cursor, _doc_latido([]))
    cursor.execute(
        "SELECT count(*) AS n FROM events WHERE id = ANY(%s) AND estado = 'activo'", (ids,)
    )
    assert cursor.fetchone()["n"] == len(ids)


def test_el_ciclo_de_vida_respeta_el_veredicto_humano_y_a_otras_fuentes(cursor):
    features = _features_de_prueba()
    ids = [_consolidar(cursor, o) for o in _observaciones(features)]
    desmentido = ids[0]
    cursor.execute("UPDATE events SET estado = 'desmentido' WHERE id = %s", (desmentido,))

    # Un evento de otra fuente que "desaparece" del latido no se toca.
    cursor.execute(
        """
        INSERT INTO events (tipo, ruta, clave_estable, primera_vez_visto, ultima_actualizacion)
        VALUES ('obra', 'RN9998', %s, now(), now()) RETURNING id
        """,
        (f"otra_fuente:test-{uuid.uuid4()}",),
    )
    ajeno = cursor.fetchone()["id"]

    FuenteDnvObras().persistir_extra(cursor, _doc_latido([]))  # vacío: no cierra
    FuenteDnvObras().persistir_extra(cursor, _doc_latido(features[1:2]))  # sólo sigue la 2

    assert _estado(cursor, desmentido)["estado"] == "desmentido"
    assert _estado(cursor, ids[1])["estado"] == "activo"
    assert _estado(cursor, ids[2])["estado"] == "vencido"
    assert _estado(cursor, ajeno)["estado"] == "activo"


def test_la_obra_que_reaparece_reabre_el_mismo_evento(cursor):
    features = _features_de_prueba()
    obs = _observaciones(features)[0]
    original = _consolidar(cursor, obs)
    FuenteDnvObras().persistir_extra(cursor, _doc_latido(features[1:]))
    assert _estado(cursor, original)["estado"] == "vencido"
    assert _consolidar(cursor, obs) == original
    assert _estado(cursor, original)["estado"] == "activo"


def test_la_traza_real_cruza_la_red_vial(cursor):
    """El registro 1 (RN3, km 113,78-140, Buenos Aires) tiene que caer a menos
    de 2 km de tramos de `red_vial` de la MISMA ruta: es lo que hace que la
    obra pese sobre el tramo correcto en el motor.

    Es un test de CÓDIGO, no una auditoría de datos, aunque lea la base: la
    geometría sale de un fixture fijo (`COUNT3`) y `red_vial` es la unidad
    espacial ESTABLE —20.345 tramos anclados al km 0, que ningún job del
    scheduler escribe; sólo `cli.py red-vial cargar` a mano—. Lo que puede
    moverlo es una regresión del parseo (un lat/lon dado vuelta, un SRID
    equivocado), que es exactamente lo que tiene que avisar. Por eso no se aísla
    ni se manda a la auditoría: el `skip` de abajo cubre el único caso de dato
    faltante, una base sin la red cargada.
    """
    obs = _observaciones(_features(COUNT3))[0]
    cursor.execute("SELECT count(*) AS n FROM red_vial WHERE ruta = 'RN3'")
    if cursor.fetchone()["n"] == 0:
        pytest.skip("red_vial sin RN3 (correr `cli.py red-vial cargar`)")
    cursor.execute(
        """
        SELECT count(*) AS n FROM red_vial r
         WHERE r.ruta = 'RN3'
           AND ST_DWithin(r.geom, ST_GeogFromText('SRID=4326;' || %s), 2000)
        """,
        (obs.geom_wkt,),
    )
    assert cursor.fetchone()["n"] >= 2
