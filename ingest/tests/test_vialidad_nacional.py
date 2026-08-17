"""Tests de la fuente `vialidad_nacional`: la columna "ruta" del CSV.

La columna trae rutas nacionales numeradas ("9", "36") pero tambien accesos
(A005), variantes (1V09, V143, 1S40) y complementarias (24CA): codigos
alfanumericos que DNV numera SIN el prefijo "RN" (asi los guarda `mojones_km`,
que es de donde sale el nombre de la red nacional en `red_vial`, ver
`sources/red_vial/carga.tramos_nacionales`).

El codigo viejo armaba `f"RN{ruta_cruda}"` a ciegas para toda la columna: para
"A005" eso da "RNA005", que `core.geo.normalizar_ruta` no puede descomponer
(exige digitos pegados al prefijo) y cuyo fallback devuelve intacto. Medido en
`events`: `RNA005`, `RNA012` y `RN1S40` (10 observaciones) nunca podian
alcanzar un tramo por progresiva aunque las tres rutas SI estan en
`mojones_km` con km oficial.

El sheet ademas no es prolijo: el mismo acceso aparece con guion ("A-001",
"A-017") o en minuscula ("1v09") en filas distintas (relevado en el CSV real,
`raw_documents.id=1815`).
"""

from __future__ import annotations

import csv
import io
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from core.geo import normalizar_ruta
from core.modelos import Severidad, TipoEvento
from sources.vialidad_nacional.fuente import (
    CABECERA_ESPERADA,
    CLAVE_ACTUALIZADO,
    CLAVE_ESTADO,
    CLAVE_PROVINCIA,
    CLAVE_RUTA,
    CLAVE_TRAMO,
    ErrorVialidadNacional,
    FuenteVialidadNacional,
    _ruta_vialidad_nacional,
    filas_del_csv,
)

TZ_ART = ZoneInfo("America/Argentina/Buenos_Aires")

# `(ruta_cruda tal como la trae el sheet, ruta esperada)`. Los tres primeros
# grupos son la familia completa (accesos / variantes / complementarias); las
# variantes de escritura (guion, minuscula) son las relevadas en el CSV real.
CODIGOS = [
    # accesos
    ("A005", "A005"),
    ("A012", "A012"),
    ("A-001", "A001"),  # con guion, tal como aparece en el sheet real
    ("A-017", "A017"),
    # variantes
    ("1V09", "1V09"),
    ("1v09", "1V09"),  # en minuscula, tal como aparece en el sheet real
    ("1S40", "1S40"),
    ("V143", "V143"),
    # complementarias (no relevadas hoy en el sheet, cubiertas igual)
    ("24CA", "24CA"),
    ("24CB", "24CB"),
    ("24CJ", "24CJ"),
]


def test_ruta_vialidad_nacional_codigos_dnv():
    for ruta_cruda, esperada in CODIGOS:
        assert _ruta_vialidad_nacional(ruta_cruda) == esperada


def test_ruta_vialidad_nacional_es_idempotente():
    """Aplicar la funcion dos veces (como hace `dedup`, que re-normaliza con
    `normalizar_ruta` antes de escribir `events.ruta`) da el mismo resultado.
    """
    for ruta_cruda, esperada in CODIGOS:
        una_vez = _ruta_vialidad_nacional(ruta_cruda)
        assert normalizar_ruta(una_vez) == esperada


def test_ruta_vialidad_nacional_numeros_no_cambian():
    """Regresion: el arreglo no debe tocar la ruta numerada, que es el 92% del
    sheet (26 de 26 grafias vistas en produccion antes del arreglo, menos las
    3 rotas).
    """
    assert _ruta_vialidad_nacional("9") == "RN9"
    assert _ruta_vialidad_nacional("36") == "RN36"
    assert _ruta_vialidad_nacional("007") == "RN7"


def test_ruta_vialidad_nacional_vacia_es_none():
    assert _ruta_vialidad_nacional("") is None


def test_ruta_vialidad_nacional_texto_libre_no_inventa_identidad():
    """Nombres propios de la columna ("Compl A", "Au. Riccheri", "Ex 34") no
    tienen un codigo DNV reconstruible con certeza: no hay que aliasarlos, y
    el resultado sigue sin existir en `red_vial` igual que antes del arreglo.
    """
    for texto in ("Compl A", "Au. Riccheri", "Ex 34", "S/N"):
        resultado = _ruta_vialidad_nacional(texto)
        assert resultado not in {codigo for _, codigo in CODIGOS}


def _tramo(ruta: str, estado: str = "CORTE TOTAL") -> dict:
    return {
        CLAVE_PROVINCIA: "Santa Fe",
        CLAVE_RUTA: ruta,
        CLAVE_TRAMO: "Emp. RN 9 (O) - San Lorenzo",
        CLAVE_ESTADO: estado,
        CLAVE_ACTUALIZADO: "16/08/2026 00:00",
    }


def test_la_observacion_de_un_acceso_lleva_el_nombre_de_mojones_km():
    """De punta a punta: el caso real medido (`A012`, Santa Fe) ya no pierde
    el prefijo "RN" espurio.
    """
    fuente = FuenteVialidadNacional(dry_run=True)
    obs = fuente._observacion_de_regla(_tramo("A012"), "Santa Fe", "CORTE TOTAL", "corte total")
    assert obs.ruta == "A012"
    assert normalizar_ruta(obs.ruta) == "A012"
    assert obs.tipo == TipoEvento.CORTE_TOTAL
    assert obs.severidad == Severidad.ALTA


def test_la_observacion_de_una_variante_lleva_el_nombre_de_mojones_km():
    """El otro caso real medido: `1S40` (Rio Negro), 10 observaciones."""
    fuente = FuenteVialidadNacional(dry_run=True)
    obs = fuente._observacion_de_regla(
        _tramo("1S40", "RESTRINGIDA"), "Río Negro", "RESTRINGIDA", "banquinas con barro"
    )
    assert obs.ruta == "1S40"
    assert normalizar_ruta(obs.ruta) == "1S40"


# --------------------------------------------------------------------------
# Header de la Google Sheet como detector de drift (1.7l)
#
# `filas_del_csv` exigia solo `filtro-provincia` presente. El gviz devuelve
# fila 1 = claves de columna (nunca se leen por posicion), asi que perder o
# ganar UNA clave no rompia nada a simple vista: el codigo seguia corriendo
# con `tramo.get(clave)` devolviendo `None` en silencio para la que falta, o
# ignorando la que sobra. Exigir el conjunto completo lo convierte en un error
# explicito, antes de gastar un solo token de LLM.
# --------------------------------------------------------------------------


def _csv_con_claves(claves: list[str]) -> str:
    buffer = io.StringIO()
    escritor = csv.writer(buffer)
    escritor.writerow(claves)
    escritor.writerow([c.title() for c in claves])  # fila 2: titulos (se descartan)
    escritor.writerow([f"dato-{c}" for c in claves])  # fila 3: un tramo
    return buffer.getvalue()


def test_filas_del_csv_con_el_header_completo_no_revienta():
    contenido = _csv_con_claves(sorted(CABECERA_ESPERADA))
    filas = filas_del_csv(contenido)
    assert len(filas) == 1
    assert filas[0][CLAVE_PROVINCIA] == "dato-filtro-provincia"


def test_filas_del_csv_con_columnas_vacias_al_final_no_es_drift():
    """Artefacto real del gviz (ver FUENTE.md): columnas sin nombre al final
    de la fila. No cuentan como clave "nueva"."""
    contenido = _csv_con_claves([*sorted(CABECERA_ESPERADA), "", "", ""])
    filas = filas_del_csv(contenido)
    assert len(filas) == 1


def test_filas_del_csv_sin_estado_es_drift():
    claves = [c for c in CABECERA_ESPERADA if c != "estado"]
    with pytest.raises(ErrorVialidadNacional, match="drift"):
        filas_del_csv(_csv_con_claves(claves))


def test_filas_del_csv_con_columna_nueva_es_drift():
    claves = [*CABECERA_ESPERADA, "filtro-region"]
    with pytest.raises(ErrorVialidadNacional, match="drift"):
        filas_del_csv(_csv_con_claves(claves))


def test_filas_del_csv_el_mensaje_de_drift_nombra_lo_que_falta_y_lo_que_sobra():
    claves = [c for c in CABECERA_ESPERADA if c != "estado"] + ["filtro-region"]
    with pytest.raises(ErrorVialidadNacional) as exc_info:
        filas_del_csv(_csv_con_claves(claves))
    mensaje = str(exc_info.value)
    assert "estado" in mensaje
    assert "filtro-region" in mensaje
