"""La independencia de la credencial SINAME, como propiedad verificada.

POR QUÉ EXISTE
==============
Migrar a fuentes públicas es un acto; **quedarse migrado es una propiedad**, y
sin un test que la sostenga se pierde sola: alcanza con que alguien vuelva a
poner `rutas_ra` como default de la traza provincial, o con que un módulo nuevo
importe `ClienteSiname` "por ahora", para que una base nueva deje de levantarse
sin `SINAME_USUARIO`/`SINAME_PASSWORD` y nadie se entere hasta que haga falta.

Lo que estos tests fijan es el **camino de arranque**: qué hace falta para
construir una base desde cero. Verificado el 2026-08-18 levantando una base real
sin credencial — 20.488 tramos, 24 provincias, 168 zonas, 27.143 mojones.

Las fuentes que SIGUEN necesitando credencial no son un problema de este archivo:
están declaradas abajo, una por una, y la lista es el contrato. Sumar una es una
decisión, no un descuido — y por eso hay que tocar este archivo para hacerlo.
"""

from __future__ import annotations

import ast
import os
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]

#: Módulos que PUEDEN construir un `ClienteSiname`, y por qué. Cada entrada es
#: una dependencia declarada de la credencial, medida el 2026-08-18.
#:
#: Sumar un módulo acá es admitir una dependencia nueva. Sacarlo es haber
#: encontrado un camino público — que es el trabajo.
CON_CREDENCIAL: dict[str, str] = {
    # La infraestructura del cliente. No es una fuente.
    "sources/siname/cliente.py": "es el cliente en sí",
    "sources/siname/descubrir.py": "herramienta de relevamiento manual del portal",
    "core/geoservicios.py": "acepta un cliente ya construido; no lo construye por su cuenta",
    # Fuentes vivas sin sustituto público. Ver docs/independencia_siname.md §1.
    "sources/pasos/gna.py": "59 pasos, 49 que ninguna fuente pública ve",
    "sources/snmf/incendios.py": "formulario que SINAME recolecta; VIIRS cubre el 11,4 %",
    "sources/siname_eventos/fuente.py": "el mismo formulario, rama Transporte",
    "sources/siname_eventos/impactos.py": "backfill de verdad de campo del mismo formulario",
    "sources/pna/fuente.py": "las LECTURAS; el catálogo de 90 puertos ya está congelado",
    "sources/orsep/carga.py": "los NIVELES; el catálogo de 21 presas ya está congelado",
    "sources/aparcaderos/fuente.py": "la OCUPACIÓN; el catálogo de 21 playas ya está congelado",
    "sources/rutas_ra/fuente.py": "estado de rutas provinciales, 25 eventos sin equivalente",
    "sources/smn/fuente.py": "alertas por zona; `smn_cap` es su respaldo público declarado",
    # Caminos que sólo la usan como FALLBACK o para contrastar.
    "sources/fwi/fuente.py": "anónimo por defecto; reintenta con credencial sólo si el portal deja de contestar",
    "sources/smn/zonas.py": "sólo con `--del-portal`, para contrastar contra el archivo congelado",
    "sources/smn_cap/fuente.py": "sólo lo menciona en la documentación del módulo",
    "sources/smn_acp/fuente.py": "RETIRADA (migración 097); el módulo queda pero la fuente está inactiva",
    "sources/red_vial/carga.py": "sólo con `--provinciales-de rutas_ra`; el default es el IGN público",
}

#: El camino de arranque de una base nueva. Ninguno puede necesitar credencial.
#:
#: `red_vial/carga.py` está en la lista de arriba porque conserva el camino por
#: el portal como opción explícita — pero su DEFAULT es el IGN, y eso lo fija
#: `test_la_traza_provincial_sale_del_ign_por_defecto`.
ARRANQUE_SIN_CREDENCIAL = (
    "sources/siname/mojones.py",
    "sources/red_vial/ign.py",
    "sources/red_vial/ign_sombra.py",
    "sources/red_vial/provincias.py",
    "sources/catalogos.py",
)


def _modulos_con_cliente() -> set[str]:
    """Los que mencionan `ClienteSiname` en su código o su documentación."""
    hallados = set()
    for carpeta in ("sources", "core"):
        for ruta in (RAIZ / carpeta).rglob("*.py"):
            if "ClienteSiname" in ruta.read_text(encoding="utf-8"):
                hallados.add(str(ruta.relative_to(RAIZ)))
    return hallados


def test_la_lista_de_dependencias_esta_al_dia():
    """El contrato. Si aparece un módulo nuevo que toca la credencial, este test
    falla y obliga a declararlo — o a encontrarle un camino público."""
    hallados = _modulos_con_cliente()
    declarados = set(CON_CREDENCIAL)
    nuevos = hallados - declarados
    assert not nuevos, (
        f"módulos que usan `ClienteSiname` y no están declarados: {sorted(nuevos)}. "
        "Declararlos en CON_CREDENCIAL con el motivo, o migrarlos a una fuente pública."
    )
    sobran = declarados - hallados
    assert not sobran, (
        f"declarados y ya no usan `ClienteSiname`: {sorted(sobran)}. "
        "Sacarlos de la lista: la independencia ganada se anota."
    )


def test_cada_dependencia_declara_su_motivo():
    """Un módulo en la lista sin explicación se lee como inevitable, y casi
    ninguno lo es."""
    for modulo, motivo in CON_CREDENCIAL.items():
        assert len(motivo) > 15, f"{modulo}: el motivo tiene que explicar, no rotular"


@pytest.mark.parametrize("modulo", ARRANQUE_SIN_CREDENCIAL)
def test_el_arranque_no_toca_la_credencial(modulo):
    """Levantar una base desde cero no puede pedir credencial. Es la propiedad
    que se verificó a mano el 2026-08-18 y que este test sostiene."""
    ruta = RAIZ / modulo
    assert ruta.is_file(), f"falta {modulo}"
    assert "ClienteSiname" not in ruta.read_text(encoding="utf-8"), (
        f"{modulo} está en el camino de arranque y toca la credencial"
    )


def test_la_traza_provincial_sale_del_ign_por_defecto():
    """El 82,2 % de `red_vial`. Si alguien vuelve a poner `rutas_ra` de default,
    una base nueva deja de poder construirse sin credencial."""
    from sources.red_vial.carga import ORIGENES_PROVINCIALES, cargar_red_vial

    firma = cargar_red_vial.__defaults__ or ()
    assert "ign" in ORIGENES_PROVINCIALES
    assert "ign" in firma, "el default de `origen_provinciales` tiene que ser `ign`"
    assert "rutas_ra" not in firma, "`rutas_ra` no puede ser el default"


def test_las_zonas_del_smn_se_cargan_del_repo_por_defecto():
    """Los 168 polígonos: sin ellos 20.282 tramos se quedan sin región."""
    from sources.smn import zonas

    assert zonas.ARCHIVO_GEOMETRIA.is_file()
    fuente = Path(zonas.__file__).read_text(encoding="utf-8")
    # El portal sólo se toca con la opción explícita.
    assert "--del-portal" in fuente
    assert "args.del_portal" in fuente or "del_portal" in fuente


def test_los_catalogos_congelados_no_necesitan_credencial():
    from sources.catalogos import CATALOGOS, SOLO_REFERENCIA, cargar_archivo

    assert set(CATALOGOS) | set(SOLO_REFERENCIA), "no hay ningún catálogo congelado"
    for nombre in set(CATALOGOS) | set(SOLO_REFERENCIA):
        assert cargar_archivo(nombre)["filas"], f"{nombre} vacío"


@pytest.mark.auditoria
def test_las_fuentes_con_credencial_son_las_declaradas(cursor):
    """Auditoría contra la base: la lista del documento y lo que está activo
    tienen que coincidir. Si alguien reactiva `smn_acp`, se ve acá."""
    esperadas = {
        "smn_alertas", "snmf", "siname_eventos", "pna", "orsep",
        "aparcaderos", "pasos_gna", "rutas_ra",
    }
    cursor.execute(
        "SELECT clave FROM sources WHERE activa AND clave = ANY(%s)",
        (sorted(esperadas | {"smn_acp", "fwi"}),),
    )
    activas = {f["clave"] for f in cursor.fetchall()}
    assert "smn_acp" not in activas, "smn_acp se retiró en la migración 097"
    # `fwi` entra anónimo: no cuenta como dependencia.
    if os.getenv("OBSERVATORIO_GUARDIA") == "1":
        assert not activas, f"Fuentes con credencial activas en la guardia pública: {activas}"
        cursor.execute("SELECT clave FROM sources WHERE activa")
        assert {f["clave"] for f in cursor.fetchall()} == {
            "manual", "pasos_ar", "vialidad_nacional", "dnv_obras", "tiepre",
            "smn_cap", "ina", "inpres", "shn",
        }
        return
    assert activas - {"fwi"} == esperadas, (
        f"las fuentes activas con credencial cambiaron: {sorted(activas - {'fwi'})}"
    )
