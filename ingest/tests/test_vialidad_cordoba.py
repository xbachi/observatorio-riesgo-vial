"""Tests de la fuente `vialidad_cordoba` (Policia Caminera de Cordoba).

Lo que se prueba acá es el **nombre de ruta**, que es el unico puente entre esta
fuente y `red_vial`: el parte no publica coordenadas ni progresivas oficiales,
asi que si el nombre no coincide exactamente con el de `red_vial` el evento no
tiene por donde llegar a un tramo.

Cordoba nombra su red secundaria con letra + numero (E-34, E-55, S-271, C-45) y
`red_vial` la guarda sin puntuacion (`RPE55`, `RPS271`, `RPC45`). La fuente venia
devolviendo `RP E-34`, que `core.geo.normalizar_ruta` convertia en `RPE-34` — un
nombre con guion que no existe en `red_vial`. De ahi que el test central no sea
"la fuente parsea" sino **"el nombre crudo de la Caminera termina escrito como lo
escribe `red_vial`, y sigue igual despues de pasar por `normalizar_ruta`"**, que
es la funcion que la dedup aplica antes de guardar `events.ruta`.
"""

from __future__ import annotations

from datetime import datetime

import pytest

from core.geo import normalizar_ruta
from core.modelos import TipoEvento
from sources.provincias.cordoba.fuente import (
    RUTAS_LETRADAS_ALIAS,
    TZ_ART,
    FuenteVialidadCordoba,
    normalizar_ruta_letrada,
    ruta_del_titulo,
)
from sources.red_vial.carga import ruta_provincial

# Titulos textuales del `h3.panel-title` del parte, tal como los publica el
# sitio (relevados 2026-08-15/16 y en `observations.id_externo`).
TITULOS_LETRADOS = [
    # El caso que disparó todo: el Camino de las Altas Cumbres. `red_vial` lo
    # tiene como `RP34` (IDECOR lo numera 34 pelado), no como `RPE34`.
    ("PROVINCIAL . ALTAS CUMBRES - E-34", "RP34"),
    ("ALTAS CUMBRES - OBRAS E-34", "RP34"),
    # El resto de la familia letrada sí está en `red_vial` con la letra puesta.
    ("PROVINCIAL - E-55", "RPE55"),
    ("CAMINOS DE LAS SIERRAS - INFORMACION GENERAL - RUTA PCIAL. E-55", "RPE55"),
    ("PROVINCIAL - S-271", "RPS271"),
    ("PROVINCIAL - C-45", "RPC45"),
]


@pytest.mark.parametrize("titulo,esperada", TITULOS_LETRADOS)
def test_titulo_letrado_da_el_nombre_de_red_vial(titulo, esperada):
    ruta, jurisdiccion = ruta_del_titulo(titulo)
    assert ruta == esperada
    assert jurisdiccion == "provincial"


@pytest.mark.parametrize("titulo,esperada", TITULOS_LETRADOS)
def test_el_nombre_sobrevive_a_normalizar_ruta(titulo, esperada):
    """La dedup re-normaliza antes de escribir `events.ruta`.

    Es el paso donde se colaba el guion: `normalizar_ruta` no reconoce `RP E-34`
    (su regex exige digitos pegados al prefijo) y caia al fallback "sacar
    espacios y pasar a mayusculas", que devolvia `RPE-34`. Si esta propiedad se
    rompe, el nombre que guarda la fuente y el que queda en `events` dejan de ser
    el mismo y el join contra `red_vial` vuelve a fallar sin que nadie lo note.
    """
    ruta, _ = ruta_del_titulo(titulo)
    assert normalizar_ruta(ruta) == esperada


@pytest.mark.parametrize("letra,numero", [("E", "55"), ("S", "271"), ("C", "45"), ("A", "188")])
def test_misma_convencion_que_red_vial(letra, numero):
    """El nombre lo tiene que armar igual que `red_vial`, no parecido.

    `sources/red_vial/carga.ruta_provincial` es quien bautiza las rutas
    provinciales de la base; si las dos funciones se separan, el join deja de
    funcionar. Se excluyen los alias a propósito: ahí `red_vial` usa OTRO nombre
    para la misma ruta y la diferencia es deliberada.
    """
    canonica = f"RP{letra}{numero}"
    assert canonica not in RUTAS_LETRADAS_ALIAS
    assert normalizar_ruta_letrada(letra, numero) == ruta_provincial(f"{letra}-{numero}", None)


def test_los_titulos_no_letrados_no_cambian():
    """Regresión: el arreglo no debe tocar lo nacional ni lo provincial numerado."""
    assert ruta_del_titulo("NACIONAL - 36") == ("RN36", "nacional")
    assert ruta_del_titulo("NACIONAL - 9 NORTE") == ("RN9", "nacional")
    assert ruta_del_titulo("AUTOPISTA CORDOBA- ROSARIO - RUTA NACIONAL 9") == ("RN9", "nacional")
    assert ruta_del_titulo("PROVINCIAL - 13") == ("RP13", "provincial")
    assert ruta_del_titulo("OBRAS - PROVINCIAL 10") == ("RP10", "provincial")


def test_los_accesos_nacionales_no_llevan_el_prefijo_rn():
    """`A019`/`A012`: accesos de la red nacional, no rutas numeradas.

    Bug medido: `ruta_del_titulo` armaba `f"RNA0{...}"` -> `RNA019`, que
    `core.geo.normalizar_ruta` no puede descomponer (exige digitos pegados al
    prefijo) y devolvia intacto. Ese nombre no existe en `red_vial`. `A012` SI
    esta en `mojones_km` (con km oficial) y perdia el refuerzo por progresiva
    por este solo motivo; `A019` NO esta (hueco de red, no de nombre) y sigue
    sin matchear despues del arreglo, pero ahora por la razon correcta.
    """
    assert ruta_del_titulo(
        "AV. CIRCUNVALACION A019 - NACIONAL. AVENIDA CIRCUNVALACIÓN"
    ) == ("A019", "nacional")
    assert ruta_del_titulo("NACIONAL - ACCESO A012") == ("A012", "nacional")
    assert normalizar_ruta("A012") == "A012"


def test_los_paneles_informativos_siguen_sin_ruta():
    """Los pseudo-paneles del combo no son un hecho vial: no inventan ruta."""
    for titulo in (
        "PRECIPITACIONES Y VISIBILIDAD - INFORME DEL OBSERVATORIO HIDRO-METEOROLOGICO",
        "EVENTOS - EVENTOS",
        "",
    ):
        assert ruta_del_titulo(titulo) == (None, None)


def test_la_observacion_del_panel_de_altas_cumbres_lleva_el_nombre_correcto():
    """De punta a punta: el panel real de Altas Cumbres -> `Observacion.ruta`."""
    panel = {
        "titulo": "PROVINCIAL . ALTAS CUMBRES - E-34",
        "estado": "CIRCULAR CON PRECAUCION",
        "motivo": "NIEBLA",
        "fecha": "15/08/2026",
        "aviso": (
            "¡ATENCION! CIRCULAR CON PRECAUCION sobre RUTA PROVINCIAL E34 CAMINOS de las "
            "ALTAS CUMBRES se registran BANCOS DE NIEBLA entre el km 16 y el km 18"
        ),
    }
    obs = FuenteVialidadCordoba._observacion(panel, datetime(2026, 8, 15, 10, tzinfo=TZ_ART))
    assert obs is not None
    assert obs.ruta == "RP34"
    assert normalizar_ruta(obs.ruta) == "RP34"
    assert obs.provincia == "Córdoba"
    assert obs.jurisdiccion == "provincial"
    assert obs.tipo == TipoEvento.VISIBILIDAD_REDUCIDA


def test_los_nombres_que_publica_la_fuente_existen_en_red_vial(cursor):
    """El unico test que puede desmentir el alias: preguntarle a `red_vial`.

    Sin esto el resto son tests de forma. Acá se verifica lo que se afirmó al
    elegir cada nombre: que la ruta está cargada con ese nombre exacto, y que
    los nombres viejos (con guion) y `RPE34` no existen — o sea que el evento de
    Altas Cumbres no tenía forma de llegar a `red_vial` antes del arreglo.
    """
    esperados = {esperada for _, esperada in TITULOS_LETRADOS}
    cursor.execute(
        "SELECT ruta, count(*) AS n FROM red_vial WHERE ruta = ANY(%s) GROUP BY ruta",
        (sorted(esperados),),
    )
    cargadas = {f["ruta"]: f["n"] for f in cursor.fetchall()}
    assert set(cargadas) == esperados, f"faltan en red_vial: {esperados - set(cargadas)}"
    assert all(n > 0 for n in cargadas.values())

    cursor.execute(
        "SELECT ruta FROM red_vial WHERE ruta = ANY(%s) LIMIT 1",
        (["RPE-34", "RPE34", "RP E-34", "RPE-55"],),
    )
    assert cursor.fetchone() is None, "red_vial no usa nombres con guion; el alias sobra"


def test_el_camino_de_altas_cumbres_es_ese_rp34(cursor):
    """El alias E-34 -> RP34 se sostiene en la geometría, no en el nombre.

    Se comprueba contra tres puntos del corredor Mina Clavero – Cuesta Blanca:
    la traza del `RP34` de Córdoba tiene que pasar cerca de los tres, y ninguna
    otra ruta de `red_vial` debe estar más cerca. Si alguna vez se recarga
    `red_vial` y ese `RP34` deja de ser el Camino de las Altas Cumbres, este test
    lo dice antes de que el alias empiece a mentir.
    """
    puntos = [
        ("El Cóndor / Pampa de Achala", -31.6118, -64.8370),
        ("Copina", -31.6080, -64.7005),
        ("extremo este (Cuesta Blanca)", -31.5366, -64.4751),
    ]
    for nombre, lat, lon in puntos:
        cursor.execute(
            """
            SELECT ruta, provincia,
                   ST_Distance(geom, ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography) AS d
              FROM red_vial
             ORDER BY d
             LIMIT 1
            """,
            (lon, lat),
        )
        fila = cursor.fetchone()
        if fila is None:
            pytest.skip("red_vial vacía")
        assert fila["ruta"] == "RP34", f"{nombre}: la más cercana es {fila['ruta']}"
        assert fila["provincia"] == "Córdoba"
        assert fila["d"] < 1000, f"{nombre}: RP34 a {fila['d']:.0f} m"
