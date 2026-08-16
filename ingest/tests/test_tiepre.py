"""tiepre: las trampas del formato y la clave de `weather_samples`.

Todo offline: ni red ni base. Lo que se prueba es exactamente lo que rompió (o
podía romper) en silencio:

  * el HTTP 200 con el cuerpo `El archivo no existe.`;
  * la visibilidad en unidades mixtas (300 mts vs 45 km);
  * que `emitido_en` deje la fila como OBSERVACIÓN y no como pronóstico;
  * que dos corridas de la misma hora produzcan la misma clave.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from core.runner import DocumentoCrudo
from sources.tiepre.cliente import ErrorTiepre, _validar, nombre_archivo, parsear_momento
from sources.tiepre.fuente import (
    DESFASE_EMISION,
    FUENTE_SERIE,
    I_EMITIDO,
    I_ESTACION,
    I_MEDIDO,
    I_VISIBILIDAD,
    FuenteTiepre,
    cargar_estaciones,
)
from sources.tiepre.parser import (
    parsear_archivo,
    parsear_linea,
    parsear_viento,
    parsear_visibilidad,
)

# Líneas reales del archivo del 2026-08-16.
LINEAS = [
    "Azul;16-agosto-2026;00:00;Cielo invisible con niebla;300 mts;12;No se calcula; 97;Este  9;995.2 / ",
    "Jujuy;16-agosto-2026;00:00;Nublado con humo;7 km;11.6;No se calcula; 81;Noroeste  11;907.8 / ",
    "Jachal;15-agosto-2026;21:00;Algo nublado con polvo en suspensión;10 km;12.1;No se calcula; 51;Sudeste  3;878.5 / ",
    "Bolívar;15-agosto-2026;21:00;Cubierto con neblina;1.0 km;12.8;No se calcula; 100;Calma;1002.2 / ",
    "Base Belgrano II;16-agosto-2026;00:00;Nublado con nevada;Menor a 100 mts;-22.9;-42.7; 65;Norte  85;983.1 / ",
]
ARCHIVO = "\n".join(LINEAS)


# ---------------------------------------------------------------------------
# La trampa: error con HTTP 200
# ---------------------------------------------------------------------------


def test_el_cuerpo_de_error_con_http_200_es_un_error():
    """Es LA trampa de esta fuente: 200 OK con `El archivo no existe.` adentro.

    Un cliente que sólo mire el status guarda ese texto como si fuera un día de
    observaciones.
    """
    with pytest.raises(ErrorTiepre):
        _validar("observaciones/tiepre.txtEl archivo no existe.")


def test_respuesta_corta_o_sin_separadores_tambien_es_error():
    with pytest.raises(ErrorTiepre):
        _validar("Azul;16-agosto-2026;00:00;Despejado;10 km;12;;97;Calma;1000 /")  # < 1 kB
    with pytest.raises(ErrorTiepre):
        _validar("no es un csv\n" * 200)


def test_el_archivo_se_pide_con_la_fecha_ART():
    """A las 23:30 ART ya es otro día en UTC, y el archivo de mañana no existe."""
    momento = datetime.fromisoformat("2026-08-16T23:30:00-03:00")
    assert nombre_archivo(momento) == "observaciones/tiepre20260816.txt"


# ---------------------------------------------------------------------------
# Visibilidad: unidades mixtas
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "texto, metros",
    [
        ("300 mts", 300.0),
        ("500 mts", 500.0),
        ("1.0 km", 1000.0),
        ("1.5 km", 1500.0),
        ("10 km", 10000.0),
        ("45 km", 45000.0),
        # Cota superior: la real es menor, así que cualquier umbral "< X" salta igual.
        ("Menor a 100 mts", 100.0),
    ],
)
def test_visibilidad_normaliza_a_metros(texto, metros):
    assert parsear_visibilidad(texto) == metros


def test_asumir_km_invertiria_la_senal():
    """300 m de niebla cerrada leídos como km serían visibilidad perfecta."""
    assert parsear_visibilidad("300 mts") < parsear_visibilidad("10 km")


def test_visibilidad_ilegible_es_none_y_no_rompe():
    assert parsear_visibilidad("s/d") is None
    assert parsear_visibilidad("") is None


# ---------------------------------------------------------------------------
# Viento
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "texto, kmh, direccion",
    [
        ("Noreste  5", 5.0, "Noreste"),
        ("Norte  85", 85.0, "Norte"),
        # Calma es 0 km/h MEDIDOS, no un dato faltante.
        ("Calma", 0.0, "Calma"),
        ("Direcciones Variables  8", 8.0, "Direcciones Variables"),
        ("Direcciones Variables", None, "Direcciones Variables"),
    ],
)
def test_viento(texto, kmh, direccion):
    assert parsear_viento(texto) == (kmh, direccion)


# ---------------------------------------------------------------------------
# Línea completa
# ---------------------------------------------------------------------------


def test_parseo_de_una_linea_real():
    m = parsear_linea(LINEAS[0])
    assert m.estacion == "Azul"
    assert m.medido_en == datetime.fromisoformat("2026-08-16T00:00:00-03:00")
    assert m.estado_tiempo == "Cielo invisible con niebla"
    assert m.visibilidad_m == 300.0
    assert m.temperatura_c == 12.0
    assert m.humedad_pct == 97.0
    assert m.viento_kmh == 9.0
    # El ` / ` del final es separador de registro, no parte de la presión.
    assert m.presion_hpa == 995.2


def test_fenomenos_de_visibilidad_salen_del_texto_del_observador():
    por_estacion = {m.estacion: m for m in parsear_archivo(ARCHIVO)}
    assert por_estacion["Azul"].fenomenos == ["niebla", "cielo_invisible"]
    assert por_estacion["Jujuy"].fenomenos == ["humo"]
    assert por_estacion["Jachal"].fenomenos == ["polvo"]
    assert por_estacion["Bolívar"].fenomenos == ["neblina"]
    assert "nevada" in por_estacion["Base Belgrano II"].fenomenos


def test_una_linea_rota_no_tira_el_archivo():
    texto = ARCHIVO + "\nBasura sin campos\nOtra;fecha-mala;00:00;x;10 km;1;;1;Calma;1 /"
    assert len(parsear_archivo(texto)) == len(LINEAS)


def test_fecha_en_castellano():
    assert parsear_momento("16-agosto-2026", "21:00").month == 8
    with pytest.raises(ValueError):
        parsear_momento("16-brumario-2026", "21:00")


# ---------------------------------------------------------------------------
# Filas para weather_samples
# ---------------------------------------------------------------------------


def _fuente() -> FuenteTiepre:
    return FuenteTiepre()


def _doc(texto: str = ARCHIVO) -> DocumentoCrudo:
    return DocumentoCrudo(url="http://x", contenido_texto=texto, metadatos={"archivo": "x"})


def test_el_yaml_de_estaciones_cubre_a_las_que_reportan():
    estaciones = cargar_estaciones()
    assert len(estaciones) >= 120
    for linea in LINEAS:
        assert linea.split(";")[0] in estaciones


def test_las_filas_son_observacion_y_no_pronostico():
    """`es_pronostico` es GENERATED (`medido_en >= emitido_en`).

    Si `emitido_en` fuera la hora de la corrida, una medición de las 21:00
    bajada a las 21:20 quedaría marcada como PRONÓSTICO. Una estación en tierra
    nunca pronostica nada.
    """
    for fila in _fuente().filas(_doc()):
        assert fila[I_MEDIDO] < fila[I_EMITIDO]
        assert fila[I_EMITIDO] - fila[I_MEDIDO] == DESFASE_EMISION


def test_la_clave_depende_del_dato_y_no_del_momento_de_la_corrida():
    """Dos corridas de la misma hora tienen que escribir la MISMA fila.

    El archivo trae estaciones pegadas en una hora vieja (el del 2026-08-16
    traía una del 14-08 a las 21:00). Si `emitido_en` saliera del reloj, cada
    corrida horaria generaría una copia nueva de la misma medición.
    """
    primera = _fuente().filas(_doc())
    segunda = _fuente().filas(_doc())
    clave = lambda f: (f[I_MEDIDO], f[I_EMITIDO], f[I_ESTACION])
    assert [clave(f) for f in primera] == [clave(f) for f in segunda]


def test_todas_las_filas_llevan_la_fuente_de_la_serie():
    assert {f[-1] for f in _fuente().filas(_doc())} == {FUENTE_SERIE}


def test_una_estacion_desconocida_se_descarta_y_queda_denunciada_en_la_nota():
    """Sin coordenada no hay dónde poner la fila, pero el hueco tiene que verse."""
    fuente = _fuente()
    texto = ARCHIVO + "\nEstacion Nueva;16-agosto-2026;00:00;Despejado;10 km;12;;50;Calma;1000 / "
    filas = fuente.filas(_doc(texto))
    assert len(filas) == len(LINEAS)
    assert "Estacion Nueva" in (fuente.nota() or "")


def test_no_se_repiten_claves_dentro_de_una_misma_transaccion():
    """Dos INSERT con la misma clave y un ON CONFLICT revientan la transacción."""
    fuente = _fuente()
    filas = fuente.filas(_doc(ARCHIVO + "\n" + LINEAS[0]))
    claves = [(f[0], f[1], f[I_MEDIDO], f[I_EMITIDO]) for f in filas]
    assert len(claves) == len(set(claves)) == len(LINEAS)


def test_la_visibilidad_llega_a_la_fila():
    por_estacion = {f[I_ESTACION]: f for f in _fuente().filas(_doc())}
    assert por_estacion["Azul"][I_VISIBILIDAD] == 300.0
    assert por_estacion["Jujuy"][I_VISIBILIDAD] == 7000.0


def test_el_desfase_de_emision_es_de_una_hora():
    assert DESFASE_EMISION == timedelta(hours=1)
