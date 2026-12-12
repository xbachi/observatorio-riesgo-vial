"""Clima: convivencia de prediccion y observacion (migracion 025)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from core.calidad import CoberturaCorrida
from core.runner import DocumentoCrudo, FuenteBase
from sources.clima.fuente import (
    FRECUENCIA_MIN,
    HORAS_FUTURAS,
    HORAS_PASADAS,
    SQL_UPSERT,
    ErrorClima,
    FuenteClima,
    emision_del_documento,
    hora_de_emision,
)

UTC = timezone.utc


def _respuesta(emision_local: str, offset_s: int = -3 * 3600) -> str:
    """JSON de Open-Meteo con `HORAS_PASADAS` horas pasadas y `HORAS_FUTURAS` futuras."""
    emision = datetime.fromisoformat(emision_local)
    tiempos = [
        (emision + timedelta(hours=h)).isoformat(timespec="minutes")
        for h in range(-HORAS_PASADAS, HORAS_FUTURAS)
    ]
    n = len(tiempos)
    return json.dumps(
        [
            {
                "latitude": -32.95,
                "longitude": -60.64,
                "utc_offset_seconds": offset_s,
                "hourly": {
                    "time": tiempos,
                    "precipitation": [float(i) for i in range(n)],
                    "wind_gusts_10m": [0.0] * n,
                    "wind_speed_10m": [0.0] * n,
                    "visibility": [10000.0] * n,
                    "snowfall": [0.0] * n,
                    "temperature_2m": [15.0] * n,
                },
            }
        ]
    )


def _documento(emision_local: str, con_metadato: bool = True) -> DocumentoCrudo:
    metadatos = {"corredor": "c1", "puntos": [[-32.95, -60.64]]}
    if con_metadato:
        emision = datetime.fromisoformat(emision_local).replace(
            tzinfo=timezone(timedelta(seconds=-3 * 3600))
        )
        metadatos["emitido_en"] = emision.astimezone(UTC).isoformat()
    return DocumentoCrudo(
        url="https://api.open-meteo.com/v1/forecast",
        contenido_texto=_respuesta(emision_local),
        content_type="application/json",
        metadatos=metadatos,
    )


def test_hora_de_emision_trunca_a_la_hora():
    momento = datetime(2026, 8, 15, 18, 47, 33, 12, tzinfo=UTC)
    assert hora_de_emision(momento) == datetime(2026, 8, 15, 18, 0, tzinfo=UTC)


def test_todas_las_filas_del_documento_comparten_la_emision():
    """`emitido_en` identifica la corrida: no puede variar fila a fila."""
    filas = FuenteClima().filas(_documento("2026-08-15T18:00"))
    assert len({f[6] for f in filas}) == 1


def test_la_serie_separa_observacion_de_pronostico():
    filas = FuenteClima().filas(_documento("2026-08-15T18:00"))
    # `es_pronostico` lo deriva la base como `medido_en >= emitido_en`.
    pronostico = [f for f in filas if f[5] >= f[6]]
    observacion = [f for f in filas if f[5] < f[6]]
    assert len(observacion) == HORAS_PASADAS
    assert len(pronostico) == HORAS_FUTURAS


def test_emision_se_deduce_de_la_serie_si_el_documento_es_viejo():
    """Un `raw_document` anterior a la 025 no trae `emitido_en` en metadatos."""
    doc = _documento("2026-08-15T18:00", con_metadato=False)
    filas = FuenteClima().filas(doc)
    esperada = datetime(2026, 8, 15, 18, 0, tzinfo=timezone(timedelta(hours=-3)))
    assert filas[0][6] == esperada
    assert len([f for f in filas if f[5] < f[6]]) == HORAS_PASADAS


def test_emision_del_documento_prefiere_el_metadato():
    metadatos = {"emitido_en": "2026-08-15T21:00:00+00:00"}
    assert emision_del_documento(metadatos, [], 0) == datetime(2026, 8, 15, 21, 0, tzinfo=UTC)


def test_prediccion_y_observacion_conviven_en_la_base(cursor):
    """Dos corridas distintas sobre el MISMO punto y hora dejan dos filas.

    Es lo que la clave vieja `(lat_r, lon_r, medido_en)` no permitia: la
    observacion pisaba la prediccion y no se podia medir si el pronostico
    acerto.
    """
    hora = datetime(2035, 1, 1, 18, 0, tzinfo=UTC)  # futuro: no choca con datos reales
    lat, lon = -12.3456, -45.6789
    # (rafaga, viento, visibilidad, nieve, temperatura, direccion_viento).
    # La direccion la sumo la migracion 138 y va ULTIMA, antes de `fuente`.
    fijos = (0.0, 0.0, 10000.0, 0.0, 20.0, None)

    # la corrida de las 15:00 la pronostica...
    cursor.execute(SQL_UPSERT, ("c1", 0, None, lat, lon, hora, hora - timedelta(hours=3), 7.0, *fijos))
    assert cursor.fetchone()["insertada"] is True
    # ...y la de las 19:00 la observa
    cursor.execute(SQL_UPSERT, ("c1", 0, None, lat, lon, hora, hora + timedelta(hours=1), 2.0, *fijos))
    assert cursor.fetchone()["insertada"] is True

    cursor.execute(
        """
        SELECT emitido_en, es_pronostico, precipitacion_mm
          FROM weather_samples
         WHERE lat_r = round(%s::numeric, 4) AND lon_r = round(%s::numeric, 4)
           AND medido_en = %s
         ORDER BY emitido_en
        """,
        (lat, lon, hora),
    )
    filas = cursor.fetchall()
    assert [f["es_pronostico"] for f in filas] == [True, False]
    assert [f["precipitacion_mm"] for f in filas] == [7.0, 2.0]


def test_la_misma_corrida_actualiza_en_vez_de_duplicar(cursor):
    hora = datetime(2035, 1, 2, 18, 0, tzinfo=UTC)
    emision = datetime(2035, 1, 2, 15, 0, tzinfo=UTC)
    lat, lon = -12.3456, -45.6789
    # (rafaga, viento, visibilidad, nieve, temperatura, direccion_viento).
    # La direccion la sumo la migracion 138 y va ULTIMA, antes de `fuente`.
    fijos = (0.0, 0.0, 10000.0, 0.0, 20.0, None)

    cursor.execute(SQL_UPSERT, ("c1", 0, None, lat, lon, hora, emision, 1.0, *fijos))
    assert cursor.fetchone()["insertada"] is True
    cursor.execute(SQL_UPSERT, ("c1", 0, None, lat, lon, hora, emision, 9.0, *fijos))
    assert cursor.fetchone()["insertada"] is False

    cursor.execute(
        "SELECT count(*) AS n, max(precipitacion_mm) AS mm FROM weather_samples "
        " WHERE medido_en = %s AND emitido_en = %s AND lat_r = round(%s::numeric, 4)",
        (hora, emision, lat),
    )
    fila = cursor.fetchone()
    assert (fila["n"], fila["mm"]) == (1, 9.0)


def test_la_purga_no_toca_observaciones(cursor):
    """La retencion borra pronostico viejo y nunca la serie observada."""
    vieja = datetime.now(UTC) - timedelta(days=400)
    lat, lon = -12.3457, -45.6790
    # (rafaga, viento, visibilidad, nieve, temperatura, direccion_viento).
    # La direccion la sumo la migracion 138 y va ULTIMA, antes de `fuente`.
    fijos = (0.0, 0.0, 10000.0, 0.0, 20.0, None)
    # pronostico viejo (medido >= emitido) y observacion vieja (medido < emitido)
    cursor.execute(SQL_UPSERT, ("c1", 0, None, lat, lon, vieja + timedelta(hours=1), vieja, 1.0, *fijos))
    cursor.execute(SQL_UPSERT, ("c1", 0, None, lat, lon, vieja - timedelta(hours=1), vieja, 1.0, *fijos))

    cursor.execute("SELECT purgar_pronosticos_weather(180) AS borradas")
    assert cursor.fetchone()["borradas"] >= 1

    cursor.execute(
        "SELECT es_pronostico FROM weather_samples WHERE lat_r = round(%s::numeric, 4)",
        (lat,),
    )
    assert [f["es_pronostico"] for f in cursor.fetchall()] == [False]


# --------------------------------------------------------------------------
# Grilla (migracion 040)
# --------------------------------------------------------------------------


def test_el_documento_de_grilla_escribe_la_celda_y_no_el_corredor():
    doc = _documento("2026-08-15T18:00")
    doc.metadatos = dict(doc.metadatos, celdas=[4321])
    del doc.metadatos["corredor"]
    fila = FuenteClima().filas(doc)[0]
    assert (fila[0], fila[1], fila[2]) == (None, None, 4321)


def test_un_documento_viejo_se_sigue_reprocesando_por_corredor():
    """`raw_documents` no se modifica nunca: los crudos previos a la 040 siguen."""
    fila = FuenteClima().filas(_documento("2026-08-15T18:00"))[0]
    assert (fila[0], fila[1], fila[2]) == ("c1", 0, None)


def test_la_ventana_cubre_el_hueco_entre_corridas():
    """Si `HORAS_PASADAS` no cubre la frecuencia, la serie observada tiene huecos
    y el acumulado de lluvia del motor subestima."""
    assert HORAS_PASADAS * 60 >= FRECUENCIA_MIN


def test_los_placeholders_del_upsert_son_los_de_la_tupla_que_se_arma():
    """El guardián que faltaba, y que se pagó el 2026-08-23.

    La migración 138 le agregó `direccion_viento_grados` al INSERT y todo lo que
    arma la tupla POSICIONALMENTE quedó con la forma vieja. El desfase no se ve
    leyendo el código --- se ve recién cuando psycopg dice «14 placeholders pero
    13 parámetros», o sea contra la base.

    `test_reanalisis` ya tenía el equivalente para su propio `SQL_UPSERT`; esta
    fuente no, y es la misma clase de acoplamiento implícito: las columnas se
    listan a mano en un lado y la tupla se arma a mano en el otro.

    No necesita DB: cuenta y compara, así que falla en el primer segundo de la
    suite en vez de a los cinco minutos.
    """
    cabecera = SQL_UPSERT.split("INSERT INTO weather_samples (")[1].split(")")[0]
    columnas = [c.strip() for c in cabecera.replace("\n", " ").split(",")]

    valores = SQL_UPSERT.split("VALUES (")[1].split("\nON CONFLICT")[0]
    placeholders = valores.count("%s")

    # `fuente` y `capturado_en` van literales en el SQL, no como parámetro.
    literales = {"fuente", "capturado_en"}
    assert placeholders == len(columnas) - len(literales), (columnas, placeholders)

    # Y que la columna de la 138 siga estando: si alguien la saca, el crosswind
    # se apaga en silencio (sin dirección no se calcula, por diseño).
    assert "direccion_viento_grados" in columnas

def test_parte_sin_novedad_y_descarga_sin_datos_son_distintos():
    control = CoberturaCorrida(datetime.now(UTC))
    assert control.defecto(FuenteBase()) is None
    assert control.defecto(FuenteClima()) == "La fuente no entregó documentos"


def test_repetir_el_lote_no_completa_otro_ni_extiende_el_horizonte():
    fuente = FuenteClima()
    doc = _documento("2026-08-15T18:00")
    doc.metadatos.update(celdas=[123], lotes=2, lote=1)
    inicio = datetime.fromisoformat(doc.metadatos["emitido_en"])
    control = CoberturaCorrida(inicio)
    for _ in range(2):
        control.recibir(fuente, doc)
        control.medir(fuente, doc, {"resultado": "repetido"})
    assert control.defecto(fuente) == "Se recibieron 1 de 2 lotes"
    assert control.horas_faltantes == 0
    assert fuente.cobertura_serie(doc, None, inicio + timedelta(hours=8))[1] == 8


@pytest.mark.parametrize("valor", [None, -1, "NaN", False])
def test_valor_invalido_no_pasa_por_cero_ni_se_descarta_la_temperatura(valor):
    fuente = FuenteClima()
    doc = _documento("2026-08-15T18:00")
    doc.metadatos.update(celdas=[123])
    inicio = datetime.fromisoformat(doc.metadatos["emitido_en"])
    datos = json.loads(doc.contenido_texto)
    datos[0]["hourly"]["precipitation"][-1] = valor
    doc.contenido_texto = json.dumps(datos)
    assert fuente.filas(doc)[-1][7] is None
    assert fuente.cobertura_serie(doc, None, inicio) == (HORAS_FUTURAS + HORAS_PASADAS, 1)


def test_lote_truncado_no_desplaza_mediciones_de_una_celda_a_otra():
    doc = _documento("2026-08-15T18:00")
    doc.metadatos.update(celdas=[123, 124])
    with pytest.raises(ErrorClima, match="2 celdas"):
        FuenteClima().filas(doc)
