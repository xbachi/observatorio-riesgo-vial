"""La cuota de ERA5 se cuenta UNA vez, y en el lugar donde se gasta.

`sources/reanalisis/carga.py` es la única de las siete fuentes de Open-Meteo que
pega con `httpx` crudo, así que no pasa por `reservar_llamada_persistida` y hasta
el 2026-08-23 su gasto era INVISIBLE en `api_call_counters`. El arreglo se hizo
primero sólo en `backfill.py`, con lo cual `cli.py reanalisis cargar` llamado
directo seguía sin contar --- y si además se hubiera dejado en los dos lados,
habría contado el doble.

Importa porque es el modo de falla que ya se pagó: en agosto la cuota diaria
(10.000) se agotó y la carga de elevación murió con un 429. Nos frenó la API, no
nosotros, y el proveedor corta sin decir cuánto queda.
"""

from __future__ import annotations

import pathlib
from datetime import date

import pytest

from sources.reanalisis import carga as mod
from sources.reanalisis.carga import ErrorReanalisis


@pytest.fixture
def registradas(monkeypatch):
    """Aísla `cargar()` de la DB y de la red, y anota lo que se registraría."""
    anotadas: list[tuple[str, int]] = []
    monkeypatch.setattr(mod, "sumar_llamadas",
                        lambda cur, clave, n: anotadas.append((clave, n)))
    monkeypatch.setattr(mod, "primera_observacion_viva", lambda cur, ids=None: None)
    monkeypatch.setattr(mod, "_contar_era5", lambda cur: 0)
    return anotadas


CELDA = [{"id": 1, "lat": -34.6, "lon": -58.4}]


def _cargar(**kw):
    return mod.cargar(
        cur=object(), desde=date(2020, 1, 1), hasta=date(2020, 1, 1),
        celdas=list(CELDA), **kw,
    )


def test_se_registra_aunque_el_lote_falle(registradas, monkeypatch):
    """El invariante que ordena las líneas: la cuota se asienta ANTES del try.

    La llamada a la API ya se hizo y el proveedor ya la contó. Registrarla sólo
    en el camino feliz haría que un lote fallido gastara invisible, que es
    exactamente el bug que este registro vino a tapar.
    """
    def revienta(*a, **k):
        raise ErrorReanalisis("502 del proveedor")

    monkeypatch.setattr(mod, "pedir_archivo", revienta)
    _cargar()

    assert registradas == [("open_meteo", 1)]


def test_el_dry_run_no_gasta(registradas, monkeypatch):
    """A diferencia de TomTom, acá el `--dry-run` NO consume cuota contable.

    Baja un lote para mostrar filas reales, sí --- pero lo que se está probando
    es el criterio de la fuente: en `tomtom` el contador se persiste igual
    porque el tope es un contrato con el proveedor sobre llamadas facturadas.
    Este test fija cuál de los dos criterios rige acá.
    """
    monkeypatch.setattr(mod, "pedir_archivo",
                        lambda *a, **k: (_ for _ in ()).throw(ErrorReanalisis("x")))
    _cargar(dry_run=True)

    assert registradas == []


def test_usa_la_clave_del_PROVEEDOR_y_no_una_propia():
    """El tope de 10.000/día es de Open-Meteo, no de ERA5.

    `clima`, `inundacion`, `calidad_aire` y el reanálisis comparten la misma
    cuenta porque comparten el proveedor. Una clave propia `reanalisis` daría un
    contador que nunca llega al tope mientras la cuota real se agota.
    """
    assert mod.CLAVE_CUOTA == "open_meteo"


def test_hay_un_solo_lugar_donde_se_cuenta():
    """Estructural a propósito: el bug fue tener el registro en el llamador.

    Dos lugares que cuentan lo mismo terminan contando distinto --- o doble. Si
    aparece un segundo `sumar_llamadas` en el paquete, este test lo frena.
    """
    paquete = pathlib.Path(mod.__file__).parent
    sitios = [
        (f.name, n)
        for f in sorted(paquete.glob("*.py"))
        for n, linea in enumerate(f.read_text().splitlines(), 1)
        if "sumar_llamadas(" in linea and not linea.lstrip().startswith("#")
    ]
    assert len(sitios) == 1, sitios
    assert sitios[0][0] == "carga.py"
