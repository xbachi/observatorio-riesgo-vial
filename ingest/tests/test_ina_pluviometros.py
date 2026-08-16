"""ina_pluviometros: parseo de las vistas de precipitación y contrato con el motor.

Muestras REALES recortadas del 2026-08-16 en `sources/ina/muestras/`. Los tests
puros no tocan la base; los de idempotencia y de no-doble-conteo usan el
fixture `cursor` (rollback siempre).

Lo que se prueba es lo que puede romper en silencio:

  * las claves de `valor` son hora ART aunque `timestart` diga `Z`;
  * `medido_en` es el CIERRE del intervalo y `emitido_en` lo deja como
    observación (`es_pronostico = false`);
  * la horaria y la diaria van a `fuente` distintas y el motor
    (`_leer_lluvia_observada_por_tramo`) suma SÓLO la horaria;
  * una segunda corrida no duplica filas;
  * los negativos se descartan y se cuentan.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from core.runner import DocumentoCrudo
from sources.ina.pluviometros import (
    CAPA_POR_NOMBRE,
    CAPAS,
    DESFASE_EMISION,
    FUENTE_SERIE,
    TZ_INA,
    FuenteInaPluviometros,
    escribir,
    filas,
    parsear_capa,
)

MUESTRAS = Path(__file__).resolve().parents[1] / "sources" / "ina" / "muestras"
HORARIA = CAPA_POR_NOMBRE["public2:precip_horario_view"]
DIARIA = CAPA_POR_NOMBRE["public2:precip_diarias_view"]
TRES_H = CAPA_POR_NOMBRE["public2:precip_3horario_view"]


def _geojson(nombre: str) -> dict:
    return json.loads((MUESTRAS / nombre).read_text(encoding="utf-8"))


@pytest.fixture()
def horaria() -> dict:
    return _geojson("precip_horario_2026-08-16.json")


@pytest.fixture()
def diaria() -> dict:
    return _geojson("precip_diarias_2026-08-16.json")


# ---------------------------------------------------------------------------
# Parseo
# ---------------------------------------------------------------------------


def test_horaria_una_lectura_por_hora_y_estacion(horaria):
    p = parsear_capa(horaria, HORARIA)
    assert p.estaciones == 3
    # 24 + 24 + 15 (Pigüe reportó 15 horas): coincide con `n_obs` de la vista.
    assert len(p.lecturas) == 24 + 24 + 15
    assert p.descartes == {}
    assert {l.fuente for l in p.lecturas} == {"ina-pluviometro"}
    assert FUENTE_SERIE == "ina-pluviometro"


def test_las_claves_de_valor_son_hora_ART_y_medido_en_es_el_cierre(horaria):
    """Verificado contra `a5`: la clave "2026-08-15 18:00:00" es 18:00 ART =
    21:00Z y cubre 18→19 ART. `medido_en` = cierre = 22:00Z."""
    p = parsear_capa(horaria, HORARIA)
    luro = [l for l in p.lecturas if "Pedro Luro" in l.estacion]
    assert len(luro) == 24
    primera = luro[0]
    assert primera.medido_en == datetime(2026, 8, 15, 22, 0, tzinfo=timezone.utc)
    # el valor de esa hora en la vista es 0; el de la siguiente (19→20 ART) 0.2
    assert primera.mm == 0.0
    assert luro[1].medido_en == datetime(2026, 8, 15, 23, 0, tzinfo=timezone.utc)
    assert luro[1].mm == pytest.approx(0.2)
    # coordenadas de la geometría (lon, lat), no al revés
    assert primera.lat == pytest.approx(-39.459, abs=1e-3)
    assert primera.lon == pytest.approx(-62.679, abs=1e-3)


def test_emitido_en_deja_la_fila_como_observacion(horaria, diaria):
    """`es_pronostico` es `medido_en >= emitido_en`: tiene que ser falso siempre."""
    for geojson, capa in ((horaria, HORARIA), (diaria, DIARIA)):
        for l in parsear_capa(geojson, capa).lecturas:
            assert l.emitido_en == l.medido_en + DESFASE_EMISION
            assert l.medido_en < l.emitido_en


def test_diaria_cierra_24_h_despues_y_va_a_otra_fuente(diaria):
    p = parsear_capa(diaria, DIARIA)
    assert p.estaciones == 3
    assert {l.fuente for l in p.lecturas} == {"ina-pluviometro-diario"}
    luro = [l for l in p.lecturas if "Pedro Luro" in l.estacion]
    assert len(luro) == 7
    # clave "2026-08-15 09:00:00" ART = 12:00Z; cierre 24 h después
    ultima = luro[-1]
    assert ultima.medido_en == datetime(2026, 8, 16, 12, 0, tzinfo=timezone.utc)
    assert sum(l.mm for l in luro) == pytest.approx(3.2)
    lavalle = [l for l in p.lecturas if "Puente Lavalle" in l.estacion]
    assert sum(l.mm for l in lavalle) == pytest.approx(163.0)


def test_capa_vacia_no_rompe():
    p = parsear_capa(_geojson("precip_3horario_2026-08-16.json"), TRES_H)
    assert p.estaciones == 0 and p.lecturas == []


def test_negativos_y_fuera_de_banda_se_descartan_y_se_cuentan():
    geojson = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-60.0, -30.0]},
         "properties": {"nombre": "Sintética", "id_externo": "1", "series_id": 1,
                        "valor": json.dumps({
                            "2026-08-16 10:00:00": "-1",
                            "2026-08-16 11:00:00": "0.5",
                            "2026-08-16 12:00:00": "9999",
                            "2026-08-16 13:00:00": "no",
                        })}},
        {"type": "Feature", "geometry": None,
         "properties": {"nombre": "Sin geometría", "valor": json.dumps({"2026-08-16 10:00:00": "1"})}},
    ]}
    p = parsear_capa(geojson, HORARIA)
    assert [l.mm for l in p.lecturas] == [0.5]
    assert p.descartes["negativas"] == 1
    assert p.descartes["fuera_de_banda"] == 1
    assert p.descartes["lectura_invalida"] == 1
    assert p.descartes["sin_geometria"] == 1


def test_nombres_repetidos_se_desambiguan_con_el_id():
    """El motor agrupa por `estacion` y toma min(lat)/min(lon): dos estaciones
    con el mismo nombre se fundirían en una con coordenada inventada."""
    def feat(id_, lon):
        return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, -30.0]},
                "properties": {"nombre": "Repetida", "id_externo": id_,
                               "valor": json.dumps({"2026-08-16 10:00:00": "1"})}}
    p = parsear_capa({"features": [feat("7", -60.0), feat("8", -61.0)]}, HORARIA)
    assert {l.estacion for l in p.lecturas} == {"Repetida [7]", "Repetida [8]"}


def test_filas_no_repiten_clave_dentro_del_documento():
    geojson = {"features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-60.00001, -30.00001]},
         "properties": {"nombre": "A", "valor": json.dumps({"2026-08-16 10:00:00": "1"})}},
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-60.00002, -30.00002]},
         "properties": {"nombre": "B", "valor": json.dumps({"2026-08-16 10:00:00": "2"})}},
    ]}
    p = parsear_capa(geojson, HORARIA)
    assert len(p.lecturas) == 2
    assert len(filas(p.lecturas)) == 1  # misma posición a 4 decimales: se queda la primera


def test_la_fuente_reconoce_la_capa_por_los_metadatos(horaria):
    fuente = FuenteInaPluviometros()
    doc = DocumentoCrudo(
        url="x", contenido_texto=json.dumps(horaria), content_type="application/json",
        metadatos={"capa": HORARIA.nombre, "acumulacion": "horaria"},
    )
    assert fuente.extraer(doc) == []
    resultado = fuente.persistir_extra(None, doc)  # dry-run: imprime, no escribe
    assert resultado == {"encontrados": 63, "nuevos": 0}
    assert "horaria: 3 estaciones, 63 lecturas" in (fuente.nota() or "")


def test_el_yaml_del_motor_solo_lee_la_horaria():
    """`lluvia_observada.fuentes` es el contrato: la diaria y la 3-horaria NO
    tienen que estar, o el motor sumaría dos veces la misma lluvia."""
    from core.probabilidad import cargar_reglas

    fuentes = set((cargar_reglas().get("lluvia_observada") or {}).get("fuentes") or [])
    assert FUENTE_SERIE in fuentes
    for capa in CAPAS:
        if capa is not HORARIA:
            assert capa.fuente not in fuentes


# ---------------------------------------------------------------------------
# Con base: idempotencia y no-doble-conteo (rollback siempre)
# ---------------------------------------------------------------------------


def _tramo_lejos_de_pluviometros(cur) -> dict | None:
    """Un tramo real sin ninguna estación de la serie a menos de 25 km, para
    que la sintética que ponemos encima sea la más cercana sin discutir."""
    cur.execute(
        """
        SELECT r.id, ST_Y(ST_Centroid(r.geom::geometry)) AS lat,
               ST_X(ST_Centroid(r.geom::geometry)) AS lon
          FROM red_vial r
         WHERE r.geom IS NOT NULL
           AND NOT EXISTS (
               SELECT 1 FROM weather_samples w
                WHERE w.fuente = %s AND w.estacion IS NOT NULL
                  AND w.medido_en > now() - interval '30 hours'
                  AND ST_DWithin(r.geom, ST_SetSRID(ST_MakePoint(w.lon, w.lat), 4326)::geography, 30000))
         ORDER BY r.id
         LIMIT 1
        """,
        (FUENTE_SERIE,),
    )
    return cur.fetchone()


def _sintetica(lat: float, lon: float, ahora: datetime) -> dict:
    """24 h horarias de 1 mm + una diaria de 24 mm de la MISMA estación."""
    def clave(dt: datetime) -> str:
        return dt.astimezone(TZ_INA).strftime("%Y-%m-%d %H:%M:%S")

    inicio_horas = ahora.replace(minute=0, second=0, microsecond=0) - timedelta(hours=25)
    horaria = {clave(inicio_horas + timedelta(hours=i)): "1" for i in range(24)}
    diaria = {clave(ahora - timedelta(hours=25)): "24"}
    def feat(valor):
        return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
                "properties": {"nombre": "TEST pluviómetro sintético", "id_externo": "T1",
                               "series_id": 1, "valor": json.dumps(valor)}}
    return {"horaria": {"features": [feat(horaria)]}, "diaria": {"features": [feat(diaria)]}}


def test_segunda_corrida_no_duplica_y_diaria_no_se_suma_a_la_horaria(cursor):
    from core.probabilidad import _leer_lluvia_observada_por_tramo, cargar_reglas

    tramo = _tramo_lejos_de_pluviometros(cursor)
    if tramo is None:
        pytest.skip("sin red_vial cargada")
    ahora = datetime.now(timezone.utc)
    datos = _sintetica(float(tramo["lat"]), float(tramo["lon"]), ahora)
    horaria = parsear_capa(datos["horaria"], HORARIA).lecturas
    diaria = parsear_capa(datos["diaria"], DIARIA).lecturas
    assert len(horaria) == 24 and len(diaria) == 1

    escritas, nuevas = escribir(cursor, horaria + diaria)
    assert (escritas, nuevas) == (25, 25)
    escritas2, nuevas2 = escribir(cursor, horaria + diaria)  # misma corrida otra vez
    assert (escritas2, nuevas2) == (25, 0)

    cursor.execute(
        "SELECT fuente, count(*) AS n, bool_or(es_pronostico) AS algun_pronostico "
        "FROM weather_samples WHERE estacion = %s GROUP BY fuente ORDER BY fuente",
        ("TEST pluviómetro sintético",),
    )
    por_fuente = {f["fuente"]: f for f in cursor.fetchall()}
    assert por_fuente["ina-pluviometro"]["n"] == 24
    assert por_fuente["ina-pluviometro-diario"]["n"] == 1
    assert not any(f["algun_pronostico"] for f in por_fuente.values())

    # El motor: la estación sintética es la más cercana al tramo (está encima)
    # y suma SÓLO la horaria: 24 filas de 1 mm, no 24 + 24.
    cfg = cargar_reglas()
    obs = _leer_lluvia_observada_por_tramo(cursor, cfg, ahora)
    mio = obs.get(int(tramo["id"]))
    assert mio is not None, "el tramo tendría que ver la estación sintética"
    assert mio["estacion"] == "TEST pluviómetro sintético"
    assert mio["fuente"] == "ina-pluviometro"
    # las 24 horas cierran entre ahora-24h y ahora; alguna puede quedar justo
    # en el borde según el minuto: entre 23 y 24 mm, nunca 48
    assert 22.0 <= mio["mm_24h"] <= 24.0
    assert 11.0 <= mio["mm_12h"] <= 12.0


def test_el_crudo_no_cambia_si_solo_cambia_la_cabecera_de_geoserver(horaria):
    """`timeStamp` y el `fid` de cada feature son distintos en cada respuesta:
    si entraran al hash, la diaria se guardaría 24 veces por día."""
    from sources.ina.pluviometros import contenido_snapshot

    otra = json.loads(json.dumps(horaria))
    otra["timeStamp"] = "2099-01-01T00:00:00.000Z"
    otra["features"] = list(reversed(otra["features"]))
    for i, f in enumerate(otra["features"]):
        f["id"] = f"precip_horario_view.fid--otro_{i}"
    assert contenido_snapshot(horaria) == contenido_snapshot(otra)
    # y el snapshot sigue siendo parseable igual que la respuesta original
    assert len(parsear_capa(json.loads(contenido_snapshot(otra)), HORARIA).lecturas) == 63
