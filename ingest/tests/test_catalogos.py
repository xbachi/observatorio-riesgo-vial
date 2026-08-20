"""Catálogos congelados: la geografía que hoy sólo baja con la credencial SINAME.

QUÉ PROTEGE
===========
Varias fuentes del portal traen dos cosas en la misma capa: un **catálogo**
(dónde está cada presa, cada puerto, con sus umbrales) y una **medición** (el
nivel de hoy). Mezcladas, un corte de credencial se lleva las dos — cuando el
catálogo entra en unos pocos kB y no cambia casi nunca.

Es el mismo patrón de las 168 zonas del SMN, y por la misma razón: el corte no
borraba la tabla, la volvía **irreconstruible**, que es peor porque no se nota
hasta que alguien necesita rehacer la base.

Los dos invariantes que estos tests fijan:

1. **No se congela una medición.** Guardar la foto de un martes y hacerla pasar
   por un hecho vigente es el error que este proyecto evita en todos lados.
2. **Lo que no se puede cargar se dice, no se fuerza.** `aparcaderos` tiene una
   tabla que es historial de fotos: escribir el catálogo ahí obligaría a
   inventarle un `actualizado`.
"""

from __future__ import annotations

import pytest

from sources.catalogos import (
    CATALOGOS,
    DIR_CATALOGOS,
    SOLO_REFERENCIA,
    cargar,
    cargar_archivo,
)

TODOS = sorted(set(CATALOGOS) | set(SOLO_REFERENCIA))


class _CursorFalso:
    def __init__(self, total=0):
        self.sqls: list[str] = []
        self.rowcount = 1
        self._total = total

    def execute(self, sql, params=None):
        self.sqls.append(sql)

    def fetchone(self):
        return {"n": self._total}


@pytest.mark.parametrize("nombre", TODOS)
def test_cada_catalogo_tiene_archivo_y_se_parsea(nombre):
    d = cargar_archivo(nombre)
    assert d.get("filas"), f"{nombre} sin filas"
    assert d.get("_congelado_en"), f"{nombre} sin fecha de congelado"
    assert d.get("_origen"), f"{nombre} sin origen declarado"


@pytest.mark.parametrize("nombre", TODOS)
def test_ningun_catalogo_congela_una_medicion(nombre):
    """El invariante de fondo. Un catálogo dice DÓNDE está algo, no CUÁNTO midió
    hoy: congelar una lectura sería guardar la foto de un martes y hacerla pasar
    por un hecho vigente."""
    prohibidos = {
        "registro", "registro_precedente", "variacion", "medido_en", "emitido_en",
        "estado_pna", "aparcados", "libre", "nivel_embalse_m", "caudal_erogado_m3s",
        "caudal_aporte_m3s", "tendencia", "capturado_en", "actualizado",
    }
    for fila in cargar_archivo(nombre)["filas"]:
        intersec = prohibidos & set(fila)
        assert not intersec, f"{nombre} congela campos de medición: {sorted(intersec)}"


def test_un_catalogo_desconocido_falla_con_la_lista():
    with pytest.raises(ValueError) as e:
        cargar_archivo("no_existe")
    for nombre in TODOS:
        assert nombre in str(e.value)


def test_los_solo_referencia_tienen_motivo_escrito():
    """Un catálogo que no se carga tiene que decir por qué, o el próximo lo
    interpreta como un olvido y lo fuerza."""
    for nombre, motivo in SOLO_REFERENCIA.items():
        assert nombre not in CATALOGOS, f"{nombre} no puede estar en los dos lados"
        assert len(motivo) > 40, f"{nombre}: el motivo tiene que explicar, no rotular"


def test_aparcaderos_es_de_solo_referencia_y_el_archivo_existe_igual():
    """Su tabla tiene clave `(capa, id_externo, actualizado)`: es un historial de
    fotos. Pero el archivo se congela igual, porque la ubicación y la capacidad
    de las 21 playas es lo irreconstruible."""
    assert "aparcaderos" in SOLO_REFERENCIA
    d = cargar_archivo("aparcaderos")
    assert len(d["filas"]) == 21
    assert all("capacidad" in f for f in d["filas"])


@pytest.mark.parametrize("nombre", sorted(CATALOGOS))
def test_el_upsert_es_idempotente_por_la_clave_real(nombre):
    """`ON CONFLICT` tiene que apuntar a una restricción que exista: si no, la
    carga revienta con `no unique or exclusion constraint matching` — pasó con
    los dos, porque supuse las claves en vez de mirarlas."""
    sql = CATALOGOS[nombre]["sql"]
    assert "ON CONFLICT" in sql and "DO UPDATE" in sql


def test_las_coordenadas_no_estan_redondeadas():
    """Este test nació de romper la base de producción, y por segunda vez con el
    mismo error.

    La clave única de `presas` es `(nombre, geom)`. La primera versión del
    archivo congeló las coordenadas redondeadas a 6 decimales, así que
    `ST_MakePoint` producía una geometría distinta de la guardada, `ON CONFLICT`
    no matcheaba y la carga **duplicó las 21 presas a 42** en vez de
    actualizarlas. Es exactamente el mismo error que con las 168 zonas del SMN
    —donde `ST_AsGeoJSON` redondeaba a 9 decimales y `ST_Equals` daba todo como
    redibujado—, cometido de nuevo dos días después.

    Un catálogo cuya clave incluye la geometría no tolera redondeo. Ninguno.

    SE MIDE POR ARCHIVO, NO POR COORDENADA, y eso importa: un valor con
    exactamente 6 decimales puede ser el dato real (`-30.984375` es una fracción
    binaria exacta y viene así del KML del IGN). Uno es coincidencia; que la
    mitad del archivo tenga exactamente 6 es redondeo — en `presas` eran las 21
    de 21. El umbral está en la mitad porque la firma del bug es un archivo
    ENTERO pasado por `round(x, 6)`, no una fila suelta.
    """
    for nombre in TODOS:
        filas = cargar_archivo(nombre)["filas"]
        coordenadas = [
            (campo, float(fila[campo]))
            for fila in filas
            for campo in ("lat", "lon")
            if fila.get(campo) is not None
        ]
        if not coordenadas:
            continue

        sin_decimales = [c for c in coordenadas if "." not in repr(c[1])]
        assert not sin_decimales, f"{nombre}: coordenada sin parte decimal: {sin_decimales[:3]}"

        # 6 decimales exactos es la firma del redondeo que rompió esto, salvo
        # que el valor también sea exacto a 4 (ahí no hubo pérdida posible).
        sospechosas = [
            c
            for c in coordenadas
            if len(repr(c[1]).split(".")[1]) == 6 and c[1] != round(c[1], 4)
        ]
        assert len(sospechosas) * 2 < len(coordenadas), (
            f"{nombre}: {len(sospechosas)} de {len(coordenadas)} coordenadas tienen "
            f"exactamente 6 decimales (ej. {sospechosas[0][1]}): el archivo parece "
            "congelado con round(x, 6). Ver el docstring de este test."
        )


def test_cargar_escribe_una_vez_por_fila():
    cur = _CursorFalso(total=21)
    r = cargar(cur, "presas")
    assert r["en_el_repo"] == 21
    assert len([s for s in cur.sqls if "INSERT INTO presas" in s]) == 21


@pytest.mark.auditoria
def test_los_catalogos_cargados_coinciden_con_el_repo(cursor):
    """Auditoría: si la tabla y el archivo divergen, levantar una base nueva
    daría un catálogo distinto del que está produciendo las amenazas de hoy."""
    for nombre, cfg in CATALOGOS.items():
        esperadas = len(cargar_archivo(nombre)["filas"])
        cursor.execute(f"SELECT count(*) AS n FROM {cfg['tabla']}")
        hay = cursor.fetchone()["n"]
        assert hay >= esperadas, (
            f"{cfg['tabla']} tiene {hay} filas y el repo congela {esperadas}: "
            f"correr `uv run cli.py catalogos cargar --catalogo {nombre}`"
        )


@pytest.mark.auditoria
def test_los_archivos_estan_donde_dice_el_modulo(cursor):
    assert DIR_CATALOGOS.is_dir(), f"falta {DIR_CATALOGOS}"
    for nombre in TODOS:
        archivo = (CATALOGOS.get(nombre) or {}).get("archivo") or f"{nombre}.json"
        assert (DIR_CATALOGOS / archivo).is_file(), f"falta {archivo}"
