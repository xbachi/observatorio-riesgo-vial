"""ETL de las bases historicas de eventos de proteccion civil (fuentes A/B/C).

Escribe `observaciones_historicas` + `eventos_historicos` (migracion 142), NO
`observations`/`events`. El porque esta en la cabecera de esa migracion y se
resume en una linea: `events` tiene 1.695 filas, esto son 32.557, y 52 lugares
del nucleo hacen `FROM events` sin filtrar.

Decisiones de deduplicacion: `docs/dedupe_fuentes.md` (Entregable 0, aprobado).
Mapeo de taxonomias: `ingest/config/taxonomia_historica.yaml`.

    uv run cli.py historicos cargar --dir ~/Downloads [--dry-run]

Idempotente: la clave natural es `(fuente, source_row_id)` en las observaciones
y `clave_estable` en los eventos. Correrlo dos veces no duplica.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import unicodedata
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

import yaml

log = logging.getLogger(__name__)

RUTA_YAML = Path(__file__).resolve().parents[1] / "config" / "taxonomia_historica.yaml"

ARCHIVOS = {
    "A": "010117-19 Base de Datos - Eventos Sinagir.xlsx",
    "B": "Eventos2022 (2).kmz",
    "C": "Base_Eventos_hist_base.xls",
    "D": "taxonomia_nivel2.csv",
    "FH": "Fenomeno Hidrometeorologico.kmz",
}

# Duracion maxima plausible por nivel1, en dias. Arriba de esto la fila NO se
# corrige ni se descarta: se marca `duracion_censurada` y la duracion queda en
# NULL. Son eventos que quedaron abiertos en el registro, no eventos largos
# (punto 4 de calidad: hay valores de 367, 526, 628 y 732 dias).
#
# Los topes no son un modelo de nada: son el orden de magnitud por encima del
# cual una duracion deja de describir el fenomeno y pasa a describir al
# formulario. Se declaran para poder discutirlos, no porque esten calibrados.
TOPE_DURACION_DIAS = {
    "Inundación": 120,
    "Incendio": 90,
    "Fenómeno Hidrometeorológico": 30,
    "Remoción en Masa": 30,
    "Sismo": 7,
    "Actividad Volcánica": 365,
    "Colapso": 30,
    "Material Peligroso": 30,
    "Sanitario": 365,
}
TOPE_DURACION_POR_DEFECTO = 90


# ---------------------------------------------------------------------------
# Normalizacion
# ---------------------------------------------------------------------------
def normalizar(valor: Any) -> str:
    """Mayusculas, sin acentos, espacios colapsados. NO toca el `?` del mojibake."""
    if valor is None:
        return ""
    texto = str(valor)
    if texto.strip().lower() in ("nan", "nat", "none", "<null>", "&lt;null&gt;"):
        return ""
    texto = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return " ".join(texto.upper().split())


def limpiar_texto(valor: Any) -> str | None:
    """Texto libre tal como vino, salvo el `<Null>` HTML-escapado de la fuente B.

    NO repara el mojibake de la fuente C: es campo abierto y repararlo agrega
    invencion. El matcher del Entregable 2 va con comodin (`docs/dedupe_fuentes.md` 1.1).
    """
    if valor is None:
        return None
    texto = str(valor).replace("&lt;Null&gt;", "").replace("<Null>", "").strip()
    if not texto or texto.lower() in ("nan", "nat", "none"):
        return None
    return texto


def _num(valor: Any) -> float | None:
    try:
        f = float(str(valor).replace(",", "."))
    except (TypeError, ValueError):
        return None
    return None if f != f else f  # NaN


def _entero(valor: Any) -> int | None:
    f = _num(valor)
    return None if f is None else int(f)


def _fecha(valor: Any, *, dayfirst: bool = True) -> datetime | None:
    import pandas as pd

    if valor is None:
        return None
    try:
        t = pd.to_datetime(valor, format="mixed", dayfirst=dayfirst, errors="coerce")
    except (TypeError, ValueError):
        return None
    if t is None or (isinstance(t, float) and t != t) or pd.isna(t):
        return None
    return t.to_pydatetime()


# ---------------------------------------------------------------------------
# Reparacion de mojibake -- SOLO departamentos (conjunto cerrado)
# ---------------------------------------------------------------------------
def construir_reparador(departamentos_b: set[tuple[str, str]]):
    """`?` como comodin de UN caracter, dentro de la MISMA provincia.

    Se acepta solo si el candidato es UNICO. Con cero o con dos o mas se
    devuelve el nombre original: una fusion falsa borra un evento en silencio y
    para siempre, una separacion falsa deja un duplicado visible
    (`docs/dedupe_fuentes.md` 1.2).
    """
    por_provincia: dict[str, list[str]] = {}
    for prov, dep in departamentos_b:
        por_provincia.setdefault(prov, []).append(dep)
    cache: dict[tuple[str, str], tuple[str, bool]] = {}

    def reparar(prov: str, dep: str) -> tuple[str, bool]:
        if (prov, dep) in cache:
            return cache[(prov, dep)]
        salida = (dep, False)
        if (prov, dep) not in departamentos_b and "?" in dep:
            candidatos = [
                c
                for c in por_provincia.get(prov, [])
                if len(c) == len(dep)
                and all(a == "?" or a == b for a, b in zip(dep, c))
            ]
            if len(candidatos) == 1:
                salida = (candidatos[0], True)
        cache[(prov, dep)] = salida
        return salida

    return reparar


# ---------------------------------------------------------------------------
# Lectura de las fuentes
# ---------------------------------------------------------------------------
@dataclass
class FilaCruda:
    fuente: str
    archivo: str
    source_row_id: str
    codigo_origen: str | None
    etiqueta_origen: str
    provincia: str
    departamento: str
    departamento_origen: str
    localidad: str | None
    ocurrido_desde: datetime | None
    ocurrido_hasta: datetime | None
    lat: float | None
    lon: float | None
    geo_precision: str
    texto_libre: dict[str, str]
    raw: dict[str, Any]
    calidad: list[str] = field(default_factory=list)
    filas_colapsadas: list[str] = field(default_factory=list)
    duracion_raw: Any = None
    evacuados: int | None = None
    mm_caidos: float | None = None
    superficie_ha: float | None = None


def _cargar_kmz(ruta: Path, parser) -> "Any":
    if not ruta.exists():
        raise FileNotFoundError(f"falta {ruta}")
    return parser(str(ruta))


def leer_fuente_a(ruta: Path) -> list[FilaCruda]:
    import pandas as pd

    df = pd.read_excel(ruta)
    filas = []
    # `to_dict("records")` y NO `itertuples`: este ultimo renombra toda columna
    # que no sea identificador valido de Python (`Tipo de Evento` -> `_1`,
    # `F. Inicio` -> `_10`), asi que la fuente A entera se leia vacia y caia a
    # `__sin_clasificar__`. Ademas `raw` guardaria los nombres mutilados.
    for d in df.to_dict("records"):
        prov, dep = normalizar(d.get("Provincia")), normalizar(d.get("Departamento"))
        lat, lon = _num(d.get("Latitud")), _num(d.get("Longitud"))
        calidad = []
        if lat is None or lon is None:
            calidad.append("sin_geometria")
        etiqueta = limpiar_texto(d.get("Tipo de Evento")) or "__sin_clasificar__"
        if etiqueta == "__sin_clasificar__":
            calidad.append("sin_clasificacion")
        f0 = _fecha(d.get("F. Inicio"))
        if f0 is None:
            calidad.append("fecha_ausente")
        filas.append(
            FilaCruda(
                fuente="A",
                archivo=ARCHIVOS["A"],
                source_row_id=str(d.get("ID")),
                codigo_origen=None,
                etiqueta_origen=etiqueta,
                provincia=prov,
                departamento=dep,
                departamento_origen=dep,
                localidad=limpiar_texto(d.get("Localidad/Lugar")),
                ocurrido_desde=f0,
                ocurrido_hasta=_fecha(d.get("F. Fin")),
                lat=lat,
                lon=lon,
                # A es la UNICA con punto real: 730 puntos distintos en 1.179
                # filas, contra los 7,2 eventos por punto de B.
                geo_precision="punto" if lat is not None else "departamento",
                texto_libre={
                    k: v
                    for k, v in (
                        ("Situacion", limpiar_texto(d.get("Situación"))),
                        ("Caracterizacion",
                         limpiar_texto(d.get("Caracterización del Evento - Informe Sinagir"))),
                    )
                    if v
                },
                raw={k: (None if v is None else str(v)) for k, v in d.items()},
                calidad=calidad,
                duracion_raw=d.get("Duración"),
                evacuados=_entero(d.get("Evac.")),
                superficie_ha=_num(d.get("Sup. Af. (HA)")),
            )
        )
    return filas


def leer_fuente_b(ruta: Path, parser) -> list[FilaCruda]:
    df = _cargar_kmz(ruta, parser)
    filas = []
    for d in df.to_dict("records"):
        lat, lon = _num(d.get("lat")), _num(d.get("lon"))
        calidad = []
        codigo = limpiar_texto(d.get("Codigo"))
        if not codigo:
            calidad.append("sin_codigo")
        f0 = _fecha(d.get("Inicio"))
        if f0 is None:
            calidad.append("fecha_ausente")
        if lat is None:
            calidad.append("sin_geometria")
        filas.append(
            FilaCruda(
                fuente="B",
                archivo=ARCHIVOS["B"],
                source_row_id=str(d.get("FID")),
                codigo_origen=codigo,
                etiqueta_origen=str(d.get("Clasificac")),
                provincia=normalizar(d.get("Provincia_")),
                departamento=normalizar(d.get("Depart")),
                departamento_origen=normalizar(d.get("Depart")),
                localidad=limpiar_texto(d.get("Localidad")),
                ocurrido_desde=f0,
                ocurrido_hasta=_fecha(d.get("FechaFin")),
                lat=lat,
                lon=lon,
                # Centroide de localidad en el 100 % de las filas: 15.174
                # eventos sobre 2.106 puntos. NO se puede atribuir un tramo.
                geo_precision="localidad",
                texto_libre={
                    k: v
                    for k, v in (
                        ("Observ", limpiar_texto(d.get("Observ"))),
                        ("Efdanos", limpiar_texto(d.get("Efdaños"))),
                        ("SitiosAfec", limpiar_texto(d.get("SitiosAfec"))),
                        ("Causa", limpiar_texto(d.get("Causa"))),
                    )
                    if v
                },
                raw={k: (None if v is None else str(v)) for k, v in d.items()},
                calidad=calidad,
                duracion_raw=d.get("Duracion"),
                evacuados=_entero(d.get("Evacuados")),
                mm_caidos=_num(d.get("mmCaidos")),
            )
        )
    return filas


def leer_fuente_c(ruta: Path) -> list[FilaCruda]:
    import pandas as pd

    df = pd.read_excel(ruta, engine="xlrd")
    filas = []
    for d in df.to_dict("records"):
        dep = normalizar(d.get("Departamen"))
        calidad = []
        if "?" in dep:
            calidad.append("mojibake_departamento")
        codigo = limpiar_texto(d.get("Codigo"))
        if not codigo:
            calidad.append("sin_codigo")
        f0 = _fecha(d.get("Inicio"))
        if f0 is None:
            calidad.append("fecha_ausente")
        calidad.append("sin_geometria")  # C no tiene coordenadas, nunca
        filas.append(
            FilaCruda(
                fuente="C",
                archivo=ARCHIVOS["C"],
                source_row_id=str(d.get("GID")),
                codigo_origen=codigo,
                etiqueta_origen=str(d.get("Clasificac")),
                provincia=normalizar(d.get("Provincia")),
                departamento=dep,
                departamento_origen=dep,
                localidad=limpiar_texto(d.get("Nombre")),
                ocurrido_desde=f0,
                # `Fechafin` de C es el entero 0 en el 100 % de las filas.
                # No se parsea: se ignora, y por eso no hay `ocurrido_hasta`.
                ocurrido_hasta=None,
                lat=None,
                lon=None,
                geo_precision="departamento",
                texto_libre={
                    k: v
                    for k, v in (
                        ("Observ", limpiar_texto(d.get("Observ"))),
                        ("Efdanos", limpiar_texto(d.get("Efdanos"))),
                        ("SitiosAfec", limpiar_texto(d.get("SitiosAfec"))),
                        ("Causa", limpiar_texto(d.get("Causa"))),
                    )
                    if v
                },
                raw={k: (None if v is None else str(v)) for k, v in d.items()},
                calidad=calidad,
                # `Duracion` de C: 63 % en cero, maximo 7000 dias. Es basura
                # declarada (punto 3 de calidad). No se parsea.
                duracion_raw=None,
                evacuados=_entero(d.get("Evacuados")),
                mm_caidos=_num(d.get("MmCaidos")),
            )
        )
    return filas


# ---------------------------------------------------------------------------
# Duracion: se parsea best-effort, nunca se imputa
# ---------------------------------------------------------------------------
_RE_DURACION = re.compile(
    r"(?i)(\d+(?:[.,]\d+)?)\s*(h(?:s|rs|oras?)?|d(?:ias?|s)?|sem(?:anas?)?|mes(?:es)?)"
)


def parsear_duracion(bruto: Any, nivel1: str) -> tuple[float | None, bool, bool]:
    """Devuelve `(horas, confiable, censurada)`.

    `Duracion` de B es texto libre (`24 hs`, `horas`, `3 dias`) con 8.516
    vacios, asi que sale siempre con `confiable = False`. La de A es
    semi-confiable pero tiene valores de 367 a 732 dias, que no son eventos
    largos sino registros que quedaron abiertos: por encima del tope de su
    nivel1 la duracion queda en NULL y la fila se marca `censurada`.
    Nunca se imputa: si falta, falta.
    """
    if bruto is None:
        return None, False, False
    texto = str(bruto).strip()
    if not texto or texto.lower() in ("nan", "0", "none"):
        return None, False, False

    horas: float | None = None
    confiable = False
    numero = _num(texto)
    if numero is not None and numero > 0:
        horas, confiable = numero * 24.0, True  # numerico puro de A = dias
    else:
        m = _RE_DURACION.search(texto)
        if m:
            valor = float(m.group(1).replace(",", "."))
            unidad = m.group(2).lower()
            factor = (
                1.0 if unidad.startswith("h")
                else 24.0 if unidad.startswith("d")
                else 24.0 * 7 if unidad.startswith("sem")
                else 24.0 * 30
            )
            horas = valor * factor
    if horas is None:
        return None, False, False

    tope = TOPE_DURACION_DIAS.get(nivel1, TOPE_DURACION_POR_DEFECTO) * 24.0
    if horas > tope:
        return None, False, True
    return horas, confiable, False


# ---------------------------------------------------------------------------
# Recuperacion de nivel2 contra el KMZ tematico
# ---------------------------------------------------------------------------
YA_NOMBRADOS_EN_B = {"Tormenta Severa", "Tornado", "Viento Zonda"}
DECIMALES_COORD = 6  # a 9 el ruido de punto flotante deja 20 de 1.010 coincidencias


def construir_mapa_nivel2(df_fh, df_b) -> tuple[dict, dict]:
    """Criterio RESIDUAL por localidad. Ver `recuperacion_nivel2` del YAML.

    Devuelve `(unicos, ambiguos)` indexados por coordenada redondeada.
    """
    def coord(lon, lat):
        return (round(float(lon), DECIMALES_COORD), round(float(lat), DECIMALES_COORD))

    familia = {"Fenómeno Hidrometeorológico"} | YA_NOMBRADOS_EN_B
    ya: dict[tuple, int] = {}
    for d in df_b.to_dict("records"):
        if d.get("Clasificac") in YA_NOMBRADOS_EN_B:
            k = (coord(d["lon"], d["lat"]), d["Clasificac"])
            ya[k] = ya.get(k, 0) + 1

    conteo: dict[tuple, int] = {}
    for d in df_fh.to_dict("records"):
        k = (coord(d["lon"], d["lat"]), d["nivel2"])
        conteo[k] = conteo.get(k, 0) + 1

    residuo: dict[tuple, list[str]] = {}
    for (c, n2), n in conteo.items():
        libre = n - ya.get((c, n2), 0) if n2 in YA_NOMBRADOS_EN_B else n
        if libre > 0:
            residuo.setdefault(c, []).append(n2)
    unicos = {c: v[0] for c, v in residuo.items() if len(v) == 1}
    ambiguos = {c: sorted(v) for c, v in residuo.items() if len(v) > 1}
    del familia
    return unicos, ambiguos


# ---------------------------------------------------------------------------
# Colapso de duplicados internos
# ---------------------------------------------------------------------------
def colapsar_duplicados(filas: list[FilaCruda]) -> tuple[list[FilaCruda], int]:
    """Colapsa filas identicas en TODO lo que describe el hecho.

    Solo se colapsa lo que no tiene ninguna diferencia que perder: si dos filas
    difieren en algo, se conservan las dos y el caso va a `historicos_revision`.
    Medido: B 1.147 de exceso (7,6 %), C 406 (2,5 %), A 11 (0,8 %).
    """
    # La firma va sobre la fila CRUDA ENTERA menos su id tecnico, no sobre un
    # subconjunto de campos. Firmar un subconjunto colapsa filas que difieren en
    # una columna que no miramos: con una firma parcial la fuente A daba 165
    # colapsos contra los 11 reales, o sea 154 filas distintas fusionadas en
    # silencio -- exactamente el error que `docs/dedupe_fuentes.md` 1.2 dice que
    # es el caro de los dos.
    # `C` tiene DOS identificadores tecnicos y los dos son unicos por fila
    # (16.052/16.052 cada uno): dejar `OBJECTID` adentro de la firma bloquea
    # todo colapso y da 0 duplicados, que se lee igual que "la fuente esta
    # limpia".
    tecnicos = {"A": {"ID"}, "B": {"FID"}, "C": {"GID", "OBJECTID"}}
    vistos: dict[str, FilaCruda] = {}
    exceso = 0
    for f in filas:
        firma = json.dumps(
            {k: v for k, v in f.raw.items() if k not in tecnicos[f.fuente]},
            ensure_ascii=False, sort_keys=True,
        )
        clave = f"{f.fuente}|{hashlib.sha1(firma.encode()).hexdigest()}"
        if clave in vistos:
            # Se conserva el `source_row_id` menor y los otros quedan anotados:
            # el dato no se pierde, deja de contarse dos veces.
            vistos[clave].filas_colapsadas = sorted(
                vistos[clave].filas_colapsadas + [f.source_row_id],
                key=lambda x: (len(x), x),
            )
            if "duplicado_colapsado" not in vistos[clave].calidad:
                vistos[clave].calidad.append("duplicado_colapsado")
            exceso += 1
        else:
            vistos[clave] = f
    return list(vistos.values()), exceso


# ---------------------------------------------------------------------------
# Consolidacion en eventos
# ---------------------------------------------------------------------------
def clave_de_evento(f: FilaCruda) -> str:
    """Identidad del evento consolidado. Deterministica: correr dos veces da lo mismo.

    En C la agrupacion es por `Codigo` (8.184 eventos sobre 14.801 filas con
    codigo, hasta 64 departamentos en uno solo). Las 1.251 filas SIN codigo NO
    se agrupan por lugar+fecha: cada una es su propio evento. Agruparlas seria
    inventar una identidad que la fuente no declaro; 366 de ellas tienen un
    gemelo con codigo y ese caso va a revision humana, no a una fusion automatica
    (una fusion falsa borra un evento en silencio y para siempre).
    """
    if f.fuente == "C" and f.codigo_origen:
        base = f"C|{f.codigo_origen}"
    else:
        base = f"{f.fuente}|{f.source_row_id}"
    return hashlib.sha1(base.encode()).hexdigest()[:24]


@dataclass
class EventoConsolidado:
    clave_estable: str
    filas: list[FilaCruda] = field(default_factory=list)


def agrupar(filas: Iterable[FilaCruda]) -> list[EventoConsolidado]:
    por_clave: dict[str, EventoConsolidado] = {}
    for f in filas:
        k = clave_de_evento(f)
        por_clave.setdefault(k, EventoConsolidado(clave_estable=k)).filas.append(f)
    return list(por_clave.values())


# Precedencia por campo (`docs/dedupe_fuentes.md` 4.5). No es "gana la fuente X
# entera": una fuente puede ser la mejor para geometria y la peor para texto.
PRECEDENCIA_GEOMETRIA = ("A", "B", "C")   # punto real > centroide > poligono
PRECEDENCIA_FECHA = ("C", "B", "A")       # empatan en calidad; C cubre mas
PRECEDENCIA_TEXTO = ("A", "B", "C")       # A por prosa; B sobre C por encoding


def _mejor(filas: list[FilaCruda], orden: tuple[str, ...], condicion) -> FilaCruda | None:
    for fuente in orden:
        for f in filas:
            if f.fuente == fuente and condicion(f):
                return f
    return None


def consolidar(ev: EventoConsolidado, mapa_taxonomia: dict, nivel2_unico: dict,
               nivel2_ambiguo: dict) -> dict:
    """Arma la fila de `eventos_historicos` a partir de sus filas de origen."""
    filas = ev.filas
    principal = filas[0]
    mapeo = mapa_taxonomia[principal.fuente][principal.etiqueta_origen]

    aportes: dict[str, str] = {}
    con_geo = _mejor(filas, PRECEDENCIA_GEOMETRIA, lambda f: f.lat is not None)
    con_fecha = _mejor(filas, PRECEDENCIA_FECHA, lambda f: f.ocurrido_desde is not None)
    con_texto = _mejor(filas, PRECEDENCIA_TEXTO, lambda f: bool(f.texto_libre))
    if con_geo:
        aportes[con_geo.source_row_id] = "geometria"
    if con_fecha:
        aportes.setdefault(con_fecha.source_row_id, "")
        aportes[con_fecha.source_row_id] = (aportes[con_fecha.source_row_id] + ",fecha").lstrip(",")
    if con_texto:
        aportes.setdefault(con_texto.source_row_id, "")
        aportes[con_texto.source_row_id] = (aportes[con_texto.source_row_id] + ",texto").lstrip(",")

    # `geo_precision` es la del dato que efectivamente se usa, no la mejor que
    # existiria. Decide despues que se puede y que no se puede afirmar sobre un
    # tramo de ruta, asi que mentirle es caro.
    geo_precision = con_geo.geo_precision if con_geo else principal.geo_precision
    lat = con_geo.lat if con_geo else None
    lon = con_geo.lon if con_geo else None

    departamentos = {f.departamento for f in filas if f.departamento}
    provincias = {f.provincia for f in filas if f.provincia}

    nivel2_inf = nivel2_origen = None
    cola = mapeo.get("cola_resolucion")
    if mapeo.get("tipo") == "pendiente_clasificacion" and cola == "fh_sin_subtipo" and lat is not None:
        c = (round(lon, DECIMALES_COORD), round(lat, DECIMALES_COORD))
        if c in nivel2_unico:
            nivel2_inf, nivel2_origen = nivel2_unico[c], "propagacion_localidad"
        elif c in nivel2_ambiguo:
            cola = "fh_sin_subtipo"

    horas, confiable, censurada = parsear_duracion(
        (con_fecha or principal).duracion_raw or principal.duracion_raw, mapeo["nivel1"]
    )
    fin = next((f.ocurrido_hasta for f in filas if f.ocurrido_hasta), None)

    return {
        "clave_estable": ev.clave_estable,
        "nivel1": mapeo["nivel1"],
        "nivel2": mapeo.get("nivel2"),
        "nivel2_inferido": nivel2_inf,
        "nivel2_origen": nivel2_origen,
        "tipo_historico": mapeo["tipo"],
        "condicion": mapeo.get("condicion"),
        "condicion_origen": mapeo.get("condicion_origen"),
        "causa": mapeo.get("causa"),
        "no_es_amenaza": bool(mapeo.get("no_es_amenaza")),
        "fuera_de_alcance": bool(mapeo.get("fuera_de_alcance")),
        "insuficiente_para_calibrar": bool(mapeo.get("insuficiente_para_calibrar")),
        "cola_resolucion": cola,
        "ocurrido_desde": con_fecha.ocurrido_desde if con_fecha else None,
        "ocurrido_hasta": fin,
        "duracion_horas": horas,
        "duracion_confiable": confiable,
        "duracion_censurada": censurada,
        "provincia": principal.provincia or None,
        "departamento": principal.departamento or None,
        "localidad": (con_texto or principal).localidad,
        "lat": lat,
        "lon": lon,
        "geo_precision": geo_precision,
        "n_departamentos": max(1, len(departamentos)),
        "n_provincias": max(1, len(provincias)),
        "merged_from": [
            {
                "fuente": f.fuente,
                "archivo": f.archivo,
                "fila": f.source_row_id,
                "codigo": f.codigo_origen,
                "aporto": [x for x in aportes.get(f.source_row_id, "").split(",") if x],
            }
            for f in filas
        ],
        "evacuados": next((f.evacuados for f in filas if f.evacuados is not None), None),
        "mm_caidos": next((f.mm_caidos for f in filas if f.mm_caidos is not None), None),
        "superficie_ha": next((f.superficie_ha for f in filas if f.superficie_ha is not None), None),
    }


# ---------------------------------------------------------------------------
# Escritura
# ---------------------------------------------------------------------------
SQL_EVENTO = """
INSERT INTO eventos_historicos (
    clave_estable, nivel1, nivel2, nivel2_inferido, nivel2_origen,
    tipo_historico, condicion, condicion_origen, causa,
    no_es_amenaza, fuera_de_alcance, insuficiente_para_calibrar, cola_resolucion,
    ocurrido_desde, ocurrido_hasta, duracion_horas, duracion_confiable,
    duracion_censurada, provincia, departamento, localidad, geom, geo_precision,
    n_departamentos, n_provincias, merged_from, evacuados, mm_caidos, superficie_ha)
VALUES (%(clave_estable)s, %(nivel1)s, %(nivel2)s, %(nivel2_inferido)s, %(nivel2_origen)s,
    %(tipo_historico)s, %(condicion)s, %(condicion_origen)s, %(causa)s,
    %(no_es_amenaza)s, %(fuera_de_alcance)s, %(insuficiente_para_calibrar)s, %(cola_resolucion)s,
    %(ocurrido_desde)s, %(ocurrido_hasta)s, %(duracion_horas)s, %(duracion_confiable)s,
    %(duracion_censurada)s, %(provincia)s, %(departamento)s, %(localidad)s,
    CASE WHEN %(lon)s::double precision IS NULL THEN NULL
         ELSE ST_SetSRID(ST_MakePoint(%(lon)s::double precision,
                                      %(lat)s::double precision), 4326)::geography END,
    %(geo_precision)s, %(n_departamentos)s, %(n_provincias)s, %(merged_from)s,
    %(evacuados)s, %(mm_caidos)s, %(superficie_ha)s)
ON CONFLICT (clave_estable) DO UPDATE SET
    nivel1 = EXCLUDED.nivel1, nivel2_inferido = EXCLUDED.nivel2_inferido,
    nivel2_origen = EXCLUDED.nivel2_origen, tipo_historico = EXCLUDED.tipo_historico,
    condicion = EXCLUDED.condicion, condicion_origen = EXCLUDED.condicion_origen,
    causa = EXCLUDED.causa, cola_resolucion = EXCLUDED.cola_resolucion,
    ocurrido_desde = EXCLUDED.ocurrido_desde, ocurrido_hasta = EXCLUDED.ocurrido_hasta,
    duracion_horas = EXCLUDED.duracion_horas, duracion_confiable = EXCLUDED.duracion_confiable,
    duracion_censurada = EXCLUDED.duracion_censurada, geom = EXCLUDED.geom,
    geo_precision = EXCLUDED.geo_precision, n_departamentos = EXCLUDED.n_departamentos,
    n_provincias = EXCLUDED.n_provincias, merged_from = EXCLUDED.merged_from,
    actualizado_en = now()
RETURNING id
"""

SQL_OBS = """
INSERT INTO observaciones_historicas (
    evento_historico_id, fuente, archivo, source_row_id, codigo_origen,
    etiqueta_origen, provincia, departamento, departamento_origen, localidad,
    ocurrido_desde, ocurrido_hasta, geom, geo_precision, texto_libre, raw,
    calidad, filas_colapsadas)
VALUES (%(evento_id)s, %(fuente)s, %(archivo)s, %(source_row_id)s, %(codigo_origen)s,
    %(etiqueta_origen)s, %(provincia)s, %(departamento)s, %(departamento_origen)s,
    %(localidad)s, %(ocurrido_desde)s, %(ocurrido_hasta)s,
    CASE WHEN %(lon)s::double precision IS NULL THEN NULL
         ELSE ST_SetSRID(ST_MakePoint(%(lon)s::double precision,
                                      %(lat)s::double precision), 4326)::geography END,
    %(geo_precision)s, %(texto_libre)s, %(raw)s, %(calidad)s, %(filas_colapsadas)s)
-- El UPDATE refresca TODAS las columnas mutables, no un subconjunto. Con una
-- lista parcial la recarga termina en verde y deja los datos viejos adentro:
-- al arreglar el bug de `itertuples` esta clausula no refrescaba `raw` ni
-- `ocurrido_desde`, asi que `eventos_historicos` quedo bien y
-- `observaciones_historicas` siguio con las claves mutiladas (`_1`, `_10`) y
-- sin fechas. Mismo mecanismo que la firma parcial de `colapsar_duplicados`:
-- enumerar a mano un subconjunto de columnas es una lista que se desactualiza.
ON CONFLICT (fuente, source_row_id) DO UPDATE SET
    evento_historico_id = EXCLUDED.evento_historico_id,
    archivo = EXCLUDED.archivo,
    codigo_origen = EXCLUDED.codigo_origen,
    etiqueta_origen = EXCLUDED.etiqueta_origen,
    provincia = EXCLUDED.provincia,
    departamento = EXCLUDED.departamento,
    departamento_origen = EXCLUDED.departamento_origen,
    localidad = EXCLUDED.localidad,
    ocurrido_desde = EXCLUDED.ocurrido_desde,
    ocurrido_hasta = EXCLUDED.ocurrido_hasta,
    geom = EXCLUDED.geom,
    geo_precision = EXCLUDED.geo_precision,
    texto_libre = EXCLUDED.texto_libre,
    raw = EXCLUDED.raw,
    calidad = EXCLUDED.calidad,
    filas_colapsadas = EXCLUDED.filas_colapsadas
"""

# Sin fallback por cercania, al reves que `tramo_zona_smn`: darle a un evento el
# departamento vecino afirmaria que paso ahi. La fila sin match se REPORTA.
SQL_MATCH_DEPTO = """
UPDATE eventos_historicos e SET departamento = d.nombre
FROM departamentos d
WHERE e.geom IS NOT NULL AND e.departamento IS NULL
  AND ST_Intersects(e.geom, d.geom)
"""


def escribir(cur, eventos: list[dict], filas_por_clave: dict[str, list[FilaCruda]]) -> dict:
    from psycopg.types.json import Jsonb

    escritos = 0
    for ev in eventos:
        cur.execute(SQL_EVENTO, {**ev, "merged_from": Jsonb(ev["merged_from"])})
        evento_id = cur.fetchone()["id"]
        for f in filas_por_clave[ev["clave_estable"]]:
            cur.execute(
                SQL_OBS,
                {
                    "evento_id": evento_id,
                    "fuente": f.fuente,
                    "archivo": f.archivo,
                    "source_row_id": f.source_row_id,
                    "codigo_origen": f.codigo_origen,
                    "etiqueta_origen": f.etiqueta_origen,
                    "provincia": f.provincia or None,
                    "departamento": f.departamento or None,
                    "departamento_origen": f.departamento_origen or None,
                    "localidad": f.localidad,
                    "ocurrido_desde": f.ocurrido_desde,
                    "ocurrido_hasta": f.ocurrido_hasta,
                    "lat": f.lat,
                    "lon": f.lon,
                    "geo_precision": f.geo_precision,
                    "texto_libre": Jsonb(f.texto_libre),
                    "raw": Jsonb(f.raw),
                    "calidad": f.calidad,
                    "filas_colapsadas": f.filas_colapsadas,
                },
            )
        escritos += 1
    return {"eventos": escritos}


SQL_TAXONOMIA = """
INSERT INTO taxonomia_nivel2 (nivel1, nivel2, archivo_origen, n_placemarks, tipo_historico, condicion)
VALUES (%s, %s, %s, %s, %s, %s)
ON CONFLICT (nivel1, nivel2) DO UPDATE SET
    archivo_origen = EXCLUDED.archivo_origen, n_placemarks = EXCLUDED.n_placemarks,
    tipo_historico = EXCLUDED.tipo_historico, condicion = EXCLUDED.condicion
"""


def cargar_taxonomia(cur, cfg: dict) -> int:
    """Fuente D como tabla de REFERENCIA. No produce eventos: no tiene fechas."""
    n = 0
    for nivel1, bloque in cfg["canonico"].items():
        for nivel2, d in (bloque.get("nivel2") or {}).items():
            if not isinstance(d, dict):
                continue
            cur.execute(SQL_TAXONOMIA, (nivel1, nivel2, d.get("archivo_origen"),
                                        d.get("n_placemarks"), d.get("tipo"),
                                        d.get("condicion")))
            n += 1
    return n


# ---------------------------------------------------------------------------
# Orquestador
# ---------------------------------------------------------------------------
def _parser_kmz(directorio: Path):
    """Usa `parse_kmz.py` tal cual, sin reescribirlo (`doc.kml` pesa 33 MB)."""
    import importlib.util

    ruta = directorio / "parse_kmz.py"
    if not ruta.exists():
        raise FileNotFoundError(f"falta {ruta} (el parser provisto, no se reescribe)")
    spec = importlib.util.spec_from_file_location("parse_kmz", ruta)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.parse_kmz


def cargar(cur, directorio: Path, *, dry_run: bool = False) -> dict:
    cfg = yaml.safe_load(RUTA_YAML.read_text(encoding="utf-8"))
    parser = _parser_kmz(directorio)

    log.info("leyendo las tres fuentes...")
    filas_a = leer_fuente_a(directorio / ARCHIVOS["A"])
    filas_b = leer_fuente_b(directorio / ARCHIVOS["B"], parser)
    filas_c = leer_fuente_c(directorio / ARCHIVOS["C"])
    leidas = {"A": len(filas_a), "B": len(filas_b), "C": len(filas_c)}

    # Reparacion de mojibake SOLO en departamentos (conjunto cerrado). El texto
    # libre NO se toca: el matcher del Entregable 2 va con comodin.
    deptos_b = {(f.provincia, f.departamento) for f in filas_b}
    reparar = construir_reparador(deptos_b)
    reparadas = 0
    for f in filas_c:
        nuevo, cambio = reparar(f.provincia, f.departamento)
        if cambio:
            f.departamento, reparadas = nuevo, reparadas + 1
            f.calidad = [c for c in f.calidad if c != "mojibake_departamento"]
            f.calidad.append("mojibake_reparado")
        elif "mojibake_departamento" in f.calidad:
            f.calidad = [c for c in f.calidad if c != "mojibake_departamento"]
            f.calidad.append("mojibake_sin_reparar")

    colapsos = {}
    filas_a, colapsos["A"] = colapsar_duplicados(filas_a)
    filas_b, colapsos["B"] = colapsar_duplicados(filas_b)
    filas_c, colapsos["C"] = colapsar_duplicados(filas_c)

    ruta_fh = directorio / ARCHIVOS["FH"]
    nivel2_unico, nivel2_ambiguo = ({}, {})
    if ruta_fh.exists():
        import pandas as pd  # noqa: F401
        nivel2_unico, nivel2_ambiguo = construir_mapa_nivel2(
            parser(str(ruta_fh)), parser(str(directorio / ARCHIVOS["B"]))
        )

    todas = filas_a + filas_b + filas_c
    grupos = agrupar(todas)
    eventos, filas_por_clave, sin_mapeo = [], {}, []
    for g in grupos:
        etiqueta = g.filas[0].etiqueta_origen
        if etiqueta not in cfg[f"fuente_{g.filas[0].fuente.lower()}"]:
            sin_mapeo.append((g.filas[0].fuente, etiqueta))
            continue
        eventos.append(consolidar(
            g,
            {"A": cfg["fuente_a"], "B": cfg["fuente_b"], "C": cfg["fuente_c"]},
            nivel2_unico, nivel2_ambiguo,
        ))
        filas_por_clave[g.clave_estable] = g.filas

    resumen = {
        "leidas": leidas,
        "mojibake_reparado": reparadas,
        "duplicados_colapsados": colapsos,
        "observaciones": len(todas),
        "eventos": len(eventos),
        "sin_mapeo": sin_mapeo,
        "nivel2_recuperado": sum(1 for e in eventos if e["nivel2_inferido"]),
    }
    if dry_run:
        resumen["dry_run"] = True
        return resumen

    cargar_taxonomia(cur, cfg)
    escribir(cur, eventos, filas_por_clave)
    cur.execute(SQL_MATCH_DEPTO)
    resumen["cola_revision"] = poblar_cola_revision(cur, nivel2_ambiguo)
    cur.execute("SELECT count(*) AS n FROM eventos_historicos")
    resumen["en_tabla_eventos"] = cur.fetchone()["n"]
    cur.execute("SELECT count(*) AS n FROM observaciones_historicas")
    resumen["en_tabla_observaciones"] = cur.fetchone()["n"]
    return resumen


# ---------------------------------------------------------------------------
# Cola de revision humana
# ---------------------------------------------------------------------------
SQL_LIMPIAR_COLA = "DELETE FROM historicos_revision WHERE NOT resuelto AND motivo = %s"
SQL_INSERTAR_COLA = "INSERT INTO historicos_revision (motivo, detalle) VALUES (%s, %s)"

# Mismo lugar y nivel1, fecha corrida +-1/+-2 dias, sin match exacto. NO se
# resuelven solas: un dia de desfase puede ser el mismo evento fechado distinto,
# dos eventos reales consecutivos, o la diferencia entre "cuando empezo" y
# "cuando se reporto". Las tres son indistinguibles desde los datos.
SQL_DESFASE = """
SELECT DISTINCT c.provincia, c.departamento, c.ocurrido_desde::date AS fecha_c,
       (b.ocurrido_desde::date - c.ocurrido_desde::date) AS desfase_dias,
       e.nivel1, c.codigo_origen
FROM observaciones_historicas c
JOIN eventos_historicos e ON e.id = c.evento_historico_id
JOIN observaciones_historicas b
  ON b.fuente = 'B' AND b.provincia = c.provincia AND b.departamento = c.departamento
 AND b.ocurrido_desde::date BETWEEN c.ocurrido_desde::date - 2
                               AND c.ocurrido_desde::date + 2
 AND b.ocurrido_desde::date <> c.ocurrido_desde::date
JOIN eventos_historicos eb ON eb.id = b.evento_historico_id AND eb.nivel1 = e.nivel1
WHERE c.fuente = 'C' AND c.ocurrido_desde IS NOT NULL
  AND NOT EXISTS (
      SELECT 1 FROM observaciones_historicas x
      JOIN eventos_historicos ex ON ex.id = x.evento_historico_id
      WHERE x.fuente = 'B' AND x.provincia = c.provincia
        AND x.departamento = c.departamento
        AND x.ocurrido_desde::date = c.ocurrido_desde::date
        AND ex.nivel1 = e.nivel1)
"""

# Filas de C sin `Codigo` con un gemelo del mismo lugar/fecha/etiqueta que SI lo
# trae. Son el grueso de la cola. Tampoco se fusionan: si el gemelo fuera un
# evento distinto del mismo dia en la misma localidad, fusionarlo lo borra sin
# dejar rastro (`docs/dedupe_fuentes.md` 1.2 y 8.3).
SQL_GEMELOS = """
SELECT h.source_row_id AS fila_sin_codigo, g.source_row_id AS fila_con_codigo,
       g.codigo_origen, h.provincia, h.departamento, h.localidad,
       h.ocurrido_desde::date AS fecha, h.etiqueta_origen
FROM observaciones_historicas h
JOIN observaciones_historicas g
  ON g.fuente = 'C' AND g.codigo_origen IS NOT NULL
 AND g.provincia = h.provincia AND g.departamento = h.departamento
 AND g.localidad IS NOT DISTINCT FROM h.localidad
 AND g.ocurrido_desde = h.ocurrido_desde
 AND g.etiqueta_origen = h.etiqueta_origen
WHERE h.fuente = 'C' AND h.codigo_origen IS NULL
"""

SQL_CONTAR_EN_COORD = """
SELECT count(*) AS n FROM eventos_historicos
WHERE cola_resolucion = 'fh_sin_subtipo' AND geom IS NOT NULL
  AND round(ST_X(geom::geometry)::numeric, 6) = %s
  AND round(ST_Y(geom::geometry)::numeric, 6) = %s
"""


def poblar_cola_revision(cur, nivel2_ambiguo: dict) -> dict:
    """Llena `historicos_revision`.

    Solo borra lo NO resuelto: una decision humana ya tomada no se pisa por
    volver a correr el ETL.
    """
    from psycopg.types.json import Jsonb

    conteo: dict[str, int] = {}
    for motivo, sql in (("desfase_temporal", SQL_DESFASE), ("gemelo_sin_codigo", SQL_GEMELOS)):
        cur.execute(SQL_LIMPIAR_COLA, (motivo,))
        cur.execute(sql)
        vistos, n = set(), 0
        for f in cur.fetchall():
            d = {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in f.items()}
            clave = json.dumps(d, sort_keys=True, ensure_ascii=False)
            if clave in vistos:
                continue
            vistos.add(clave)
            cur.execute(SQL_INSERTAR_COLA, (motivo, Jsonb(d)))
            n += 1
        conteo[motivo] = n

    cur.execute(SQL_LIMPIAR_COLA, ("nivel2_ambiguo",))
    n = 0
    for (lon, lat), subtipos in nivel2_ambiguo.items():
        cur.execute(SQL_CONTAR_EN_COORD, (lon, lat))
        afectados = cur.fetchone()["n"]
        if afectados:
            cur.execute(SQL_INSERTAR_COLA, ("nivel2_ambiguo", Jsonb(
                {"lon": lon, "lat": lat, "subtipos": subtipos,
                 "eventos_afectados": afectados})))
            n += 1
    conteo["nivel2_ambiguo"] = n
    return conteo
