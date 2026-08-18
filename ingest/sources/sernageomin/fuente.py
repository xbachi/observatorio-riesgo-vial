"""Fuente `sernageomin_alertas`: alerta volcánica VIVA de SERNAGEOMIN (Chile).

Ver FUENTE.md para el contrato exacto (endpoint, regex, cobertura RNVV, TLS).
Es la pieza que le faltaba al catálogo `volcanes` de SEGEMAR (migración 087):
SEGEMAR nunca publicó un nivel de alerta vivo, sólo una evaluación fechada una
sola vez (ver `sources/segemar/FUENTE.md`). SERNAGEOMIN sí lo publica, y cubre
además los volcanes chilenos/binacionales relevantes para rutas argentinas que
`sources/gvp/carga.py` suma al catálogo.

**Es MEDICIÓN, no hecho reportado**: `extraer()` devuelve siempre `[]`, igual
que `inpres`/`ana`/`clima`. No hay `observations` ni `events` acá; lo que
cambia es `volcanes.nivel_alerta`, en su lugar (no hay serie histórica: la
tabla no es bitemporal para esta columna).

**La página SÓLO lista los volcanes que NO están en verde.** Por eso el nivel
"Verde" no sale de un color leído en la página sino de la AUSENCIA de un slug
en ella, y sólo se aplica a los volcanes que están dentro de la cobertura de
la RNVV (43 volcanes chilenos/binacionales) — nunca a los volcanes puramente
argentinos de SEGEMAR, que SERNAGEOMIN no monitorea y de los que no dice nada
en ningún sentido.
"""

from __future__ import annotations

import json
import logging
import re
import ssl
import unicodedata
from typing import Iterable

import httpx

from core.http import cliente
from core.modelos import Observacion
from core.runner import DocumentoCrudo, FuenteBase

log = logging.getLogger(__name__)

CLAVE = "sernageomin_alertas"

URL_PAGINA = "https://www.sernageomin.cl/wp-json/wp/v2/pages/2645"

# TLS: verificado 2026-08-18, `www.sernageomin.cl` falla la verificación de
# certificado con el stack estándar de httpx/Python
# (`CERTIFICATE_VERIFY_FAILED: unable to get local issuer certificate`) — la
# cadena intermedia que sirve el servidor está incompleta, no es un problema
# de nuestro lado. `rnvv.sernageomin.cl` directamente no negocia TLS y no se
# usa. Se desactiva la verificación SOLO para este cliente, que sólo habla
# con este host; documentado también como deuda en FUENTE.md. NO replicar
# este patrón para otra fuente sin el mismo chequeo.
#
# `core.http.cliente(clave, verify=...)` NO alcanza: siempre arma su propio
# `TransporteConReintentos` envolviendo un `httpx.HTTPTransport()` default y
# se lo pasa a `httpx.Client(transport=...)`, y httpx ignora `verify=` en
# `Client()` en cuanto se le da un `transport` propio (verificado con el 400
# real de la corrida: el `verify` pasado como kwarg no llegaba a ningún
# lado). La forma correcta de mantener los reintentos/política de
# `core.http` y a la vez desactivar la verificación es construir el
# transporte SUBYACENTE con el contexto ya aplicado y pasarlo como
# `transport=` -- `cliente()` lo envuelve en reintentos igual que el default.
_CONTEXTO_TLS_SIN_VERIFICAR = ssl.create_default_context()
_CONTEXTO_TLS_SIN_VERIFICAR.check_hostname = False
_CONTEXTO_TLS_SIN_VERIFICAR.verify_mode = ssl.CERT_NONE


def _transporte_sin_verificar() -> httpx.HTTPTransport:
    return httpx.HTTPTransport(verify=_CONTEXTO_TLS_SIN_VERIFICAR)


# `Alerta_<slug>_<color>.png`, con o sin sufijo de tamaño de WordPress
# (`-200x57`). El slug es todo lo que hay entre `Alerta_` y el color: no se
# fija de antemano (hay 43 volcanes posibles en la RNVV) y se resuelve
# después contra el catálogo con `volcan_para_slug`.
_PATRON_ALERTA = re.compile(
    r"Alerta_([A-Za-z0-9_\-]+?)_(verde|amarilla|naranja|roja)(?:-\d+x\d+)?\.png",
    re.IGNORECASE,
)

# Vocabulario canónico que ya usa el resto del proyecto (SINAME, `volcanes`
# esperado): capitalizado, en castellano.
_COLOR_A_NIVEL = {
    "verde": "Verde",
    "amarilla": "Amarillo",
    "naranja": "Naranja",
    "roja": "Rojo",
}

# Palabras que sobran para matchear un slug contra `volcanes.nombre`: quitan
# ambigüedad sin quitar información (ninguna sirve para distinguir un volcán
# de otro). Ya sin acentos, porque `_palabras` los saca antes de comparar.
_PALABRAS_VACIAS = frozenset(
    {"de", "del", "la", "el", "los", "las", "y", "complejo", "volcanico", "volcan"}
)


def _palabras(texto: str | None) -> frozenset[str]:
    """Minúsculas, sin acentos, sin puntuación, sin palabras vacías."""
    if not texto:
        return frozenset()
    normalizado = unicodedata.normalize("NFKD", texto)
    sin_acentos = "".join(c for c in normalizado if not unicodedata.combining(c))
    solo_alfanumerico = re.sub(r"[^a-z0-9]+", " ", sin_acentos.lower())
    return frozenset(p for p in solo_alfanumerico.split() if p not in _PALABRAS_VACIAS)


def volcan_para_slug(slug: str, volcanes: Iterable[dict]) -> dict | None:
    """Empareja `slug` (`nevados_chillan`) contra `volcanes.nombre`.

    Tolerante: todas las palabras del slug tienen que estar contenidas en las
    del nombre (orden y palabras vacías no importan) — no al revés, porque el
    nombre suele traer más detalle que el slug (`copahue` <= "Copahue";
    `laguna_del_maule` <= "Complejo Volcánico Laguna del Maule"). Si matchea
    más de un volcán, se queda con el que tiene MENOS palabras de sobra (el
    nombre más ceñido al slug), para no confundir un match ambiguo con uno
    bueno. `volcanes` es una lista de dicts con al menos `id`/`nombre`.
    """
    palabras_slug = _palabras(slug.replace("_", " "))
    if not palabras_slug:
        return None
    candidatos: list[tuple[int, dict]] = []
    for v in volcanes:
        palabras_nombre = _palabras(v.get("nombre"))
        if palabras_slug <= palabras_nombre:
            candidatos.append((len(palabras_nombre - palabras_slug), v))
    if not candidatos:
        return None
    candidatos.sort(key=lambda par: par[0])
    return candidatos[0][1]


def parsear_alertas(html: str | None) -> dict[str, str]:
    """HTML de `content.rendered` -> `{slug: nivel canónico}`.

    Un slug repetido varias veces en la página (miniatura + tamaño completo,
    el caso real de `nevados_chillan`) colapsa a una sola entrada. Si el
    mismo slug apareciera con DOS colores distintos en la misma página (no
    observado nunca, pero la página es HTML generado por un humano) se
    avisa por log y se queda con el último color visto, en vez de fallar
    silenciosamente en cualquiera de los dos.
    """
    if not html:
        return {}
    niveles: dict[str, str] = {}
    for slug_crudo, color_crudo in _PATRON_ALERTA.findall(html):
        slug = slug_crudo.lower()
        nivel = _COLOR_A_NIVEL[color_crudo.lower()]
        anterior = niveles.get(slug)
        if anterior is not None and anterior != nivel:
            log.warning(
                "sernageomin: %s aparece con colores distintos en la misma "
                "página (%s y %s); me quedo con %s",
                slug, anterior, nivel, nivel,
            )
        niveles[slug] = nivel
    return niveles


def _es_cobertura_chile(propiedades: dict | None) -> bool:
    """True si el volcán es chileno o binacional (SEGEMAR: `pais`; GVP:
    `Country`) — la única cobertura sobre la que SERNAGEOMIN dice algo."""
    if not propiedades:
        return False
    pais_segemar = str(propiedades.get("pais") or "")
    pais_gvp = str(propiedades.get("Country") or "")
    return "chile" in pais_segemar.lower() or "chile" in pais_gvp.lower()


SQL_ACTUALIZAR_NIVEL = """
UPDATE volcanes SET nivel_alerta = %(nivel)s
 WHERE id = %(id)s AND nivel_alerta IS DISTINCT FROM %(nivel)s
"""


class FuenteSernageominAlertas(FuenteBase):
    """Un `DocumentoCrudo` por corrida; no genera `observations`/`events`."""

    clave = CLAVE
    itera_corredores = False
    # `persistir_extra` pone en 'Verde' lo que la página NO lista: es "mutar
    # según lo que falta en el snapshot", el mismo patrón que `smn_acp`/`shn`/
    # `dnv_obras`. Un crudo viejo pondría en Verde hoy un volcán que ese día
    # bien pudo estar en alerta y simplemente no se había clasificado todavía
    # (o viceversa, si hoy está en alerta y el crudo viejo no lo tenía). Ver
    # `FuenteBase.persistir_extra_en_reproceso`.
    persistir_extra_en_reproceso = False

    def __init__(self) -> None:
        self._sin_match: list[str] = []

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        with cliente(self.clave, transport=_transporte_sin_verificar()) as http:
            respuesta = http.get(URL_PAGINA)
            respuesta.raise_for_status()
            datos = respuesta.json()

        # Sólo estos dos campos: el resto del JSON de WordPress trae cosas
        # volátiles (`_links`, metadata de Yoast, etc.) que cambiarían el
        # hash sin que la página haya cambiado de verdad. `modified` es
        # justamente "hubo novedad" -- cambia sólo cuando alguien edita la
        # página.
        contenido = {
            "modified": datos.get("modified"),
            "content": (datos.get("content") or {}).get("rendered") or "",
        }
        yield DocumentoCrudo(
            url=URL_PAGINA,
            contenido_texto=json.dumps(contenido, ensure_ascii=False, sort_keys=True),
            content_type="application/json",
            metadatos={"modified": contenido["modified"]},
        )

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        """No es un hecho vial reportado: el nivel va a `volcanes.nivel_alerta`."""
        return []

    def persistir_extra(self, cur, doc: DocumentoCrudo) -> dict | None:
        self._sin_match = []
        if not doc.contenido_texto:
            return {"encontrados": 0, "nuevos": 0, "repetidos": 0}
        try:
            datos = json.loads(doc.contenido_texto)
        except ValueError:
            log.exception("sernageomin: el crudo no es el JSON esperado")
            return {"encontrados": 0, "nuevos": 0, "repetidos": 0}

        niveles = parsear_alertas(datos.get("content"))

        if cur is None:  # dry-run: no se escribe nada
            self._imprimir_dry_run(niveles)
            return {"encontrados": len(niveles), "nuevos": 0, "repetidos": 0}

        cur.execute("SELECT id, nombre, propiedades FROM volcanes")
        volcanes = cur.fetchall()

        matcheados: set[int] = set()
        actualizados = 0
        for slug, nivel in niveles.items():
            volcan = volcan_para_slug(slug, volcanes)
            if volcan is None:
                log.warning(
                    "sernageomin: el slug %r (%s) no matchea ningún volcán del catálogo",
                    slug, nivel,
                )
                self._sin_match.append(f"{slug}->{nivel}")
                continue
            matcheados.add(volcan["id"])
            cur.execute(SQL_ACTUALIZAR_NIVEL, {"nivel": nivel, "id": volcan["id"]})
            if cur.rowcount:
                actualizados += 1

        # Cobertura de la RNVV que la página NO lista hoy: SERNAGEOMIN calla
        # porque calla lo que está en verde, no porque no lo mire. Sólo se
        # toca lo chileno/binacional (`_es_cobertura_chile`): un volcán
        # puramente argentino de SEGEMAR no está bajo la cobertura de
        # SERNAGEOMIN y ponerlo en 'Verde' sería inventar un dato que nadie
        # publicó.
        verdes = 0
        for v in volcanes:
            if v["id"] in matcheados:
                continue
            if not _es_cobertura_chile(v["propiedades"]):
                continue
            cur.execute(SQL_ACTUALIZAR_NIVEL, {"nivel": "Verde", "id": v["id"]})
            if cur.rowcount:
                verdes += 1

        log.info(
            "sernageomin: %d alerta(s) en la página, %d volcán(es) actualizados, "
            "%d puestos en Verde por cobertura%s",
            len(niveles), actualizados, verdes,
            f", {len(self._sin_match)} sin match ({self._sin_match})" if self._sin_match else "",
        )
        return {"encontrados": len(niveles), "nuevos": actualizados + verdes, "repetidos": 0}

    def nota(self) -> str | None:
        if not self._sin_match:
            return None
        return f"sernageomin: slug(s) sin volcán en el catálogo: {', '.join(self._sin_match)}"

    @staticmethod
    def _imprimir_dry_run(niveles: dict[str, str]) -> None:
        print(f"\n[dry-run] sernageomin_alertas: {len(niveles)} volcán(es) no-verde")
        for slug, nivel in niveles.items():
            print(f"  {slug} -> {nivel}")
        if not niveles:
            print("  (ninguno: hoy la página no lista ningún volcán fuera de verde)")
