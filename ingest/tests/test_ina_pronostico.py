"""ina_pronostico: parseo del pronostico oficial de nivel del INA y contrato
del upsert de `pronostico_nivel`.

Muestras REALES recortadas del 2026-08-17 en `sources/ina_pronostico/muestras/`
(ver `sources/ina_pronostico/FUENTE.md` para el contrato completo). Los tests
puros no tocan la base; el de idempotencia usa el fixture `cursor` (rollback
siempre).

Lo que se prueba es lo que puede romper en silencio:

  * `seriesProno` NO trae lat/lon (a diferencia de lo asumido al empezar la
    tarea): esos campos salen del `responseHeader` de `datosProno`;
  * el join real es por `sitecode`/`estacion_id` (= `estaciones_hidro.codigo`),
    NO por `estaciones_hidro.serie_id` (espacio de ids distinto, verificado
    en vivo);
  * `forecastdate`/`timestart`/`timeend` sin offset son ART, no UTC;
  * el ensamble (mas de un `valor` por `timestart`) se colapsa al MAXIMO;
  * el parser tolera un envelope bajo `series` ademas del real (`data`);
  * el upsert es idempotente por `(serie_id, emitido_en, valido_en)`.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from sources.ina_pronostico.fuente import (
    SQL_UPSERT,
    parsear_datos_prono,
    parsear_series_prono,
)

MUESTRAS = Path(__file__).resolve().parents[1] / "sources" / "ina_pronostico" / "muestras"

UTC = timezone.utc


def _texto(nombre: str) -> str:
    return (MUESTRAS / nombre).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# seriesProno: catalogo de series
# ---------------------------------------------------------------------------


def test_seriesProno_no_trae_lat_lon():
    """Correccion al plan de partida: la hipotesis era 'lista de series con
    id/lat/lon'. Verificado en vivo que NO es asi: `seriesProno` solo trae la
    identidad de la serie (`seriesid`, `sitecode`, `varid`, `calid`,
    `forecastdate`); lat/lon salen del `responseHeader` de `datosProno`."""
    series = parsear_series_prono(_texto("seriesProno.json"))
    assert series
    for fila in series:
        assert "lat" not in fila and "lon" not in fila


def test_seriesProno_trae_serie_estacion_variable_y_calibracion():
    series = parsear_series_prono(_texto("seriesProno.json"))
    corrientes = next(s for s in series if s["sitecode"] == "19" and s["varid"] == 2)
    assert corrientes["seriesid"] == 1540
    assert corrientes["calid"] == 289
    assert corrientes["cal_name"] == "tabprono_central"
    assert corrientes["estacion_nombre"] == "Corrientes"
    assert corrientes["forecastdate"] == "2026-08-14T00:00:00"


def test_seriesProno_devuelve_todas_las_variables_sin_filtrar():
    """El filtro por `var_id`/estacion con umbral lo aplica `descargar()`, que
    tiene el contexto (la lista de codigos de `estaciones_hidro`); el parser
    es puro y devuelve el catalogo entero tal cual viene."""
    series = parsear_series_prono(_texto("seriesProno.json"))
    varids = {s["varid"] for s in series}
    assert 2 in varids
    assert len(varids) > 1  # la muestra incluye otras variables a proposito


# ---------------------------------------------------------------------------
# datosProno: la serie de una calibracion
# ---------------------------------------------------------------------------


def test_datosProno_el_join_real_es_por_estacion_no_por_serie_id():
    """Correccion verificada en vivo: `estaciones_hidro.serie_id` (catalogo
    OBSERVADO, a5) y el `seriesid` de pronostico son espacios de ids
    DISTINTOS. Lo que coincide es `estacion_id` del `responseHeader` (acá
    19, Corrientes) contra `estaciones_hidro.codigo` -- nunca contra
    `.serie_id` (que para otra estacion cualquiera puede coincidir por
    casualidad, pero no es el campo correcto)."""
    info = parsear_datos_prono(_texto("datosProno_1540.json"))
    assert info["estacion"] == "19"  # sitecode/estacion_id, NO seriesid (1540)


def test_datosProno_zona_horaria_sin_offset_es_ART():
    """`forecastdate`/`timestart` no traen offset; se interpretan como ART
    (UTC-3, Argentina sin horario de verano desde 2009) y se guardan en UTC."""
    info = parsear_datos_prono(_texto("datosProno_1540.json"))
    # "2026-08-14T00:00:00" ART -> 03:00 UTC
    assert info["emitido_en"] == datetime(2026, 8, 14, 3, 0, tzinfo=UTC)
    # primer valido_en: "2026-08-18T00:00:00" ART -> 03:00 UTC
    assert info["filas"][0]["valido_en"] == datetime(2026, 8, 18, 3, 0, tzinfo=UTC)


def test_datosProno_colapsa_el_ensamble_al_maximo():
    """Corrientes/calId=289 trae 3 valores por cada `timestart` pronosticado
    (verificado en vivo, sin etiqueta de cual miembro es cual). Se guarda el
    maximo: para una señal que compara contra un umbral importa el peor
    escenario, no el promedio."""
    crudo = json.loads(_texto("datosProno_1540.json"))
    valores_primer_instante = [
        f["valor"] for f in crudo["data"] if f["timestart"] == "2026-08-18T00:00:00"
    ]
    assert len(valores_primer_instante) == 3  # la muestra real trae 3 miembros

    info = parsear_datos_prono(_texto("datosProno_1540.json"))
    assert info["filas"][0]["valor"] == max(valores_primer_instante)


def test_datosProno_filas_ordenadas_por_valido_en():
    info = parsear_datos_prono(_texto("datosProno_3414_442.json"))
    momentos = [f["valido_en"] for f in info["filas"]]
    assert momentos == sorted(momentos)
    # la muestra recortada trae 2 instantes distintos (colapsados del ensamble)
    assert len(momentos) == 2


def test_datosProno_trae_lat_lon_unidad_y_cal_id_del_responseHeader():
    info = parsear_datos_prono(_texto("datosProno_1540.json"))
    assert info["lat"] == -27.46364349
    assert info["lon"] == -58.8388696
    assert info["unidad"] == "m"
    assert info["cal_id"] == 289


def test_datosProno_envelope_series_ademas_de_data():
    """El contrato verificado usa siempre `data`, pero el parser prueba otras
    claves (`series`, `results`, `forecast`, `values`) de forma defensiva: el
    mismo GeoServer del INA publica `features` en otro producto
    (`sources/ina/wfs.py`). Este archivo es SINTETICO (ver su cabecera
    `_nota`), no bajado en vivo."""
    info = parsear_datos_prono(_texto("datosProno_sintetico_envelope_series.json"))
    assert info["estacion"] == "999"
    assert len(info["filas"]) == 2  # 2 timestart distintos, el primero con 2 miembros
    assert info["filas"][0]["valor"] == 4.5  # max(4.1, 4.5) del primer timestart


def test_datosProno_sin_forecastdate_no_rompe():
    payload = json.dumps({"responseHeader": {}, "data": []})
    info = parsear_datos_prono(payload)
    assert info["emitido_en"] is None
    assert info["filas"] == []


# ---------------------------------------------------------------------------
# Upsert (necesita base; el fixture siempre hace rollback)
# ---------------------------------------------------------------------------


def _fila_test(serie_id: int, emitido_en: datetime, valido_en: datetime, valor: float) -> list:
    return [
        serie_id, "test:estacion", -32.0, -60.0,   # serie_id, estacion, lat, lon
        -32.0, -60.0, -60.0, -32.0,                 # geom: null-check(lat,lon) + point(lon,lat)
        emitido_en, valido_en, valor, "m", 1,        # emitido_en, valido_en, valor, unidad, cal_id
    ]


def test_upsert_es_idempotente_por_serie_emision_y_validez(cursor):
    emitido = datetime(2026, 8, 17, 9, 0, tzinfo=UTC)
    valido = datetime(2026, 8, 18, 0, 0, tzinfo=UTC)
    fila = _fila_test(999999001, emitido, valido, 3.5)

    cursor.execute(SQL_UPSERT, fila)
    assert cursor.fetchone()["insertada"] is True

    # Releer la MISMA serie/emision/validez con un valor distinto: se
    # actualiza en lugar de duplicar.
    fila[10] = 3.9
    cursor.execute(SQL_UPSERT, fila)
    assert cursor.fetchone()["insertada"] is False

    cursor.execute(
        "SELECT valor FROM pronostico_nivel "
        "WHERE serie_id = %s AND emitido_en = %s AND valido_en = %s",
        (999999001, emitido, valido),
    )
    filas = cursor.fetchall()
    assert len(filas) == 1
    assert float(filas[0]["valor"]) == 3.9


def test_upsert_una_nueva_emision_de_la_misma_serie_es_otra_fila(cursor):
    """Distinta CORRIDA del modelo (`emitido_en`) para el mismo `valido_en`:
    conviven las dos, igual criterio que `pronostico_caudal` con `caudal`."""
    valido = datetime(2026, 8, 18, 0, 0, tzinfo=UTC)
    fila1 = _fila_test(999999002, datetime(2026, 8, 15, 9, 0, tzinfo=UTC), valido, 3.0)
    fila2 = _fila_test(999999002, datetime(2026, 8, 17, 9, 0, tzinfo=UTC), valido, 3.4)

    cursor.execute(SQL_UPSERT, fila1)
    assert cursor.fetchone()["insertada"] is True
    cursor.execute(SQL_UPSERT, fila2)
    assert cursor.fetchone()["insertada"] is True

    cursor.execute(
        "SELECT valor FROM pronostico_nivel WHERE serie_id = %s ORDER BY emitido_en",
        (999999002,),
    )
    assert [float(f["valor"]) for f in cursor.fetchall()] == [3.0, 3.4]
