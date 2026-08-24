"""Barrido del catálogo del INA y sincronización de `estaciones_hidro`.

Ver FUENTE.md para el contrato de la API y para las tres cosas del catálogo que
no son obvias (la paginación que repite filas, `nivel_alerta` colgando de la
ESTACIÓN y no de la serie, y `public: false` que no significa nada).

QUÉ HACE
========
Un barrido único que se queda con MUY POCAS de las 10.699 series, con dos
filtros encadenados:

  (a) que la estación tenga `nivel_alerta` oficial —lo único que esta fuente
      aporta y ninguna otra tiene—, y
  (b) que esté a menos de `RADIO_RUTA_KM` de un tramo de `red_vial`.

Sin (a) esto sería una fuente de nivel de río más, relativa como `ana`. Sin (b)
sería un observatorio hidrológico: hay estaciones de delta y de isla que no
tienen ninguna ruta que se pueda cortar.

El resultado es un subconjunto chico y estable que se guarda en
`estaciones_hidro`. Correrlo de nuevo es idempotente (upsert por
`operador, codigo`).
"""

from __future__ import annotations

import json
import logging
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import httpx

log = logging.getLogger(__name__)

URL_BASE = "https://alerta.ina.gob.ar/a5"

TIMEOUT_S = 180.0
REINTENTOS = 2

# `var_id` del catálogo para "altura hidrométrica" instantánea. Es el filtro que
# hace manejable el barrido: 1.131 series en vez de 10.699, en UNA página. Las
# demás variables de la misma estación (Hmd media diaria, Hmm media mensual,
# Hmmax, Q caudal...) son AGREGADOS derivados de ésta, y mezclarlas partiría la
# serie en resoluciones distintas bajo el mismo `codigo_estacion`.
VAR_ALTURA = 2

# Tope de filas por página. El servidor devuelve HTTP 500 con limit=12000 y
# responde bien con 4.000; 2.000 deja margen. Con `var_id=2` una sola página
# alcanza, pero el barrido pagina igual por si el catálogo crece.
LIMITE_PAGINA = 2000

# --------------------------------------------------------------------------
# RADIO_RUTA_KM = 15. Por qué 15 y no 5 ni 50.
# --------------------------------------------------------------------------
# Es la MISMA tolerancia con la que el observatorio ya decide que dos reportes
# hablan del mismo hecho (`core/dedup.py`, solape de km ±15). Usar otro número
# acá significaría que la estación "cubre" un tramo que el dedup considera otro
# lugar, o al revés.
#
# Además:
#   * es mayor que el largo de un tramo de `red_vial` (10 km), así que una
#     estación nunca queda entre dos tramos sin tocar ninguno;
#   * medido sobre las 96 estaciones con umbral, el corte en 15 km deja 92 y
#     descarta exactamente 4: Guazucito (39,9 km), Martín García (38,5 km),
#     Chaná Miní (23,2 km) y Canal Nuevo (19,7 km). Las cuatro son escalas de
#     delta e islas del Paraná: no hay ruta que se pueda cortar ahí, y su
#     lectura no es una señal vial. El filtro descarta lo que tiene que
#     descartar y nada más;
#   * bajar a 5 km tiraría 19 estaciones más, entre ellas Bouvier (Paraguay,
#     12,8 km) y Campichuelo (Uruguay, 12,7 km), que sí miran cuencas que
#     cortan la RN11 y la RN14.
RADIO_RUTA_KM = 15.0

# El catálogo escribe la provincia en tres formas distintas para la misma
# ('ENTRERIOS', 'Entre Ríos', 'Entre Rios'). Se normaliza a la forma larga con
# acento porque es la que usa el resto del proyecto (`red_vial.provincia`).
_PROVINCIAS = {
    "buenosaires": "Buenos Aires",
    "caba": "CABA",
    "catamarca": "Catamarca",
    "chaco": "Chaco",
    "chubut": "Chubut",
    "cordoba": "Córdoba",
    "corrientes": "Corrientes",
    "entrerios": "Entre Ríos",
    "formosa": "Formosa",
    "jujuy": "Jujuy",
    "lapampa": "La Pampa",
    "larioja": "La Rioja",
    "mendoza": "Mendoza",
    "misiones": "Misiones",
    "neuquen": "Neuquén",
    "rionegro": "Río Negro",
    "salta": "Salta",
    "sanjuan": "San Juan",
    "sanluis": "San Luis",
    "santacruz": "Santa Cruz",
    "santafe": "Santa Fe",
    "santiagodelestero": "Santiago del Estero",
    "tierradelfuego": "Tierra del Fuego",
    "tucuman": "Tucumán",
}


class ErrorIna(RuntimeError):
    """Error no recuperable de la API del INA.

    `clase_fallo` implementa el protocolo de `core.http.clasificar_fallo`
    (`getattr(exc, "clase_fallo", None)`): la excepcion DECLARA que clase de
    fallo es, porque `core` no puede importar de `sources` sin invertir las
    capas. Es la misma solucion que ya tiene `ErrorSiname`, y esta aca por el
    mismo motivo, medido el 2026-08-23:

        ina_pluviometros  4 errores / 15 corridas (27 %)  clase_fallo UNKNOWN
        ina_wfs           2 errores /  7 corridas (29 %)  clase_fallo UNKNOWN

    `clasificar_fallo` SI sabe seguir `__cause__`; lo que no habia era cadena
    que seguir. Los `raise` de resumen ---"tras N intentos: {ultimo}"--- metian
    la excepcion en el TEXTO del mensaje y la descartaban como objeto, asi que
    el timeout original se perdia y todo caia a `UNKNOWN`.

    Y `UNKNOWN` no es neutro: esta en `CLASES_TRANSITORIAS`
    (`core/salud_fuentes.py`), o sea que el cortacircuito lo trata como algo
    pasajero y REINTENTA PARA SIEMPRE en vez de pausar. Un 400 de GeoServer
    diciendo que los nombres de campo no existen no se arregla reintentando.
    """

    def __init__(self, mensaje: str, clase_fallo: str | None = None):
        super().__init__(mensaje)
        self.clase_fallo = clase_fallo


def normalizar_provincia(texto: str | None) -> str | None:
    """'ENTRERIOS' / 'Entre Rios' / 'Entre Ríos' -> 'Entre Ríos'."""
    if not texto:
        return None
    plano = unicodedata.normalize("NFKD", texto)
    plano = "".join(c for c in plano if not unicodedata.combining(c))
    plano = "".join(c for c in plano.lower() if c.isalnum())
    return _PROVINCIAS.get(plano, texto.strip())


def a_cm(metros: float | None) -> float | None:
    """El INA publica los niveles en METROS; `niveles_rio` los guarda en cm."""
    if metros is None:
        return None
    return round(float(metros) * 100.0, 2)


# ----------------------------------------------------------------- descarga


def _get(ruta: str, parametros: dict | None = None) -> httpx.Response:
    ultimo: Exception | None = None
    for intento in range(REINTENTOS + 1):
        try:
            with httpx.Client(timeout=TIMEOUT_S) as cliente:
                respuesta = cliente.get(f"{URL_BASE}{ruta}", params=parametros)
            if respuesta.status_code >= 500:
                # Ver `fuente.py`: un 5xx es PROVIDER, no UNKNOWN.
                ultimo = ErrorIna(
                    f"INA respondió {respuesta.status_code} en {ruta}",
                    clase_fallo="PROVIDER",
                )
                log.warning("INA %s en %s (intento %d)", respuesta.status_code, ruta, intento + 1)
                continue
            if respuesta.status_code >= 400:
                raise ErrorIna(
                    f"INA respondió {respuesta.status_code} en {ruta}: "
                    f"{(respuesta.text or '')[:300]}"
                )
            return respuesta
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            ultimo = exc
            log.warning("INA sin respuesta en %s (intento %d): %s", ruta, intento + 1, exc)
    # Ver la nota de `wfs.py`: la causa viaja como `__cause__`, no como texto.
    raise ErrorIna(
        f"INA falló en {ruta} tras {REINTENTOS + 1} intentos: {ultimo}"
    ) from (ultimo if isinstance(ultimo, BaseException) else None)


def pedir_catalogo(var_id: int | None = VAR_ALTURA, limite: int = LIMITE_PAGINA) -> list[dict]:
    """Barrido paginado del catálogo de series puntuales, DEDUPLICADO.

    La paginación por `offset` del servidor NO es estable: la consulta no lleva
    un `ORDER BY` determinista, así que dos páginas consecutivas pueden traer la
    misma fila y saltearse otra. Medido el 2026-08-16 sobre el catálogo entero:
    3 páginas de 4.000 devolvieron 10.699 filas —el total declarado— pero sólo
    8.423 ids distintos, o sea 2.276 duplicados y otros tantos faltantes.

    Por eso el barrido (a) deduplica por id y (b) avisa si terminó con menos
    ids distintos de los que el servidor declara. No se puede "arreglar" desde
    el cliente: lo que se puede es no creerle a la cuenta de filas.
    """
    filas: dict[int, dict] = {}
    offset = 0
    total_declarado: int | None = None

    while True:
        parametros = {"limit": limite, "offset": offset}
        if var_id is not None:
            parametros["var_id"] = var_id
        datos = _get("/obs/puntual/series", parametros).json()
        pagina = datos.get("rows") or []
        # `total` viene como int sin filtro y como STRING con `var_id`: el
        # servidor lo saca de un `count(*)` de Postgres, que es bigint, y sólo
        # en una de las dos ramas lo castea. Verificado el 2026-08-16.
        crudo_total = datos.get("total")
        if crudo_total is not None:
            try:
                total_declarado = int(crudo_total)
            except (TypeError, ValueError):
                pass
        for fila in pagina:
            if fila.get("id") is not None:
                filas[int(fila["id"])] = fila
        if not pagina or datos.get("is_last_page") or len(pagina) < limite:
            break
        offset += limite
        if offset > 60000:  # cinturón contra un `is_last_page` que nunca llega
            log.warning("INA: corte del barrido en offset %d", offset)
            break

    if total_declarado and len(filas) < total_declarado:
        log.warning(
            "INA: el catálogo declara %d series y el barrido juntó %d distintas "
            "(la paginación por offset no es estable, ver docstring)",
            total_declarado, len(filas),
        )
    return list(filas.values())


def pedir_metadata(serie_id: int) -> dict:
    """Metadata de UNA serie.

    Existe porque el listado y el detalle NO devuelven lo mismo: `provincia` y
    `percentiles_ref` sólo aparecen en el detalle. Son 92 pedidos, una vez.
    """
    return _get(f"/obs/puntual/series/{serie_id}").json()


# ------------------------------------------------------------------ selección


def _cobertura(fila: dict) -> tuple[str, int]:
    rango = fila.get("date_range") or {}
    return (str(rango.get("timeend") or ""), int(rango.get("count") or 0))


def series_con_umbral(filas: list[dict]) -> list[dict]:
    """Una serie por estación: la de mayor cobertura, entre las que tienen umbral.

    `nivel_alerta` cuelga de la ESTACIÓN, no de la serie. Contar series con
    umbral (174 con `var_id=2`, 1.319 sobre el catálogo entero) sobreestima el
    universo por un factor de casi 14: son 96 estaciones, y varias publican dos
    o tres series de altura instantánea (distinto `procedimiento` o `fuente`,
    alguna sin un solo dato). Alternar entre ellas partiría la serie temporal
    bajo el mismo `codigo_estacion`, así que se elige una y se fija: la de
    `timeend` más reciente y, a igualdad, la de más registros.
    """
    mejor: dict[int, dict] = {}
    for fila in filas:
        estacion = fila.get("estacion") or {}
        if estacion.get("nivel_alerta") is None:
            continue
        if not ((estacion.get("geom") or {}).get("coordinates")):
            continue
        clave = estacion.get("id")
        if clave is None:
            continue
        actual = mejor.get(clave)
        if actual is None or _cobertura(fila) > _cobertura(actual):
            mejor[clave] = fila
    return [mejor[k] for k in sorted(mejor)]


@dataclass
class Estacion:
    """Una fila lista para `estaciones_hidro`."""

    codigo: str
    serie_id: int
    nombre: str | None
    rio: str | None
    provincia: str | None
    red: str | None
    lat: float
    lon: float
    nivel_alerta_cm: float | None
    nivel_evacuacion_cm: float | None
    nivel_aguas_bajas_cm: float | None
    cero_ign_m: float | None
    percentiles_ref: dict | None
    rango_desde: str | None
    rango_hasta: str | None
    registros_declarados: int | None
    dist_ruta_km: float | None = None
    tramo_id: int | None = None


def a_estacion(fila: dict, detalle: dict | None = None) -> Estacion:
    estacion = fila.get("estacion") or {}
    det_est = ((detalle or {}).get("estacion") or {})
    rango = fila.get("date_range") or {}
    lon, lat = estacion["geom"]["coordinates"]
    percentiles = (detalle or {}).get("percentiles_ref") or None
    return Estacion(
        codigo=str(estacion["id"]),
        serie_id=int(fila["id"]),
        nombre=estacion.get("nombre"),
        rio=estacion.get("rio"),
        provincia=normalizar_provincia(det_est.get("provincia")),
        red=(estacion.get("red") or {}).get("nombre"),
        lat=float(lat),
        lon=float(lon),
        nivel_alerta_cm=a_cm(estacion.get("nivel_alerta")),
        nivel_evacuacion_cm=a_cm(estacion.get("nivel_evacuacion")),
        nivel_aguas_bajas_cm=a_cm(estacion.get("nivel_aguas_bajas")),
        cero_ign_m=estacion.get("cero_ign"),
        percentiles_ref=percentiles if isinstance(percentiles, dict) else None,
        rango_desde=rango.get("timestart"),
        rango_hasta=rango.get("timeend"),
        registros_declarados=int(rango["count"]) if rango.get("count") else None,
    )


# ------------------------------------------------------- filtro por red vial


SQL_TRAMO_MAS_CERCANO = """
SELECT r.id,
       round((ST_Distance(r.geom, %(p)s::geography) / 1000)::numeric, 2) AS km
FROM red_vial r
WHERE r.geom IS NOT NULL
ORDER BY r.geom <-> %(p)s::geography
LIMIT 1
"""


def anotar_distancia_a_ruta(cur, estaciones: list[Estacion]) -> None:
    """Completa `dist_ruta_km` y `tramo_id` de cada estación (in place)."""
    for est in estaciones:
        cur.execute(
            SQL_TRAMO_MAS_CERCANO,
            {"p": f"SRID=4326;POINT({est.lon} {est.lat})"},
        )
        fila = cur.fetchone()
        if fila is None:
            est.dist_ruta_km, est.tramo_id = None, None
        else:
            est.dist_ruta_km, est.tramo_id = float(fila["km"]), int(fila["id"])


def cerca_de_ruta(estaciones: list[Estacion], radio_km: float = RADIO_RUTA_KM) -> list[Estacion]:
    return [
        e for e in estaciones
        if e.dist_ruta_km is not None and e.dist_ruta_km <= radio_km
    ]


# ------------------------------------------------------------- persistencia


SQL_UPSERT_INA = """
INSERT INTO estaciones_hidro (
    operador, codigo, serie_id, nombre, rio, pais, provincia, red, geom,
    nivel_alerta_cm, nivel_evacuacion_cm, nivel_aguas_bajas_cm, cero_ign_m,
    percentiles_ref, rango_desde, rango_hasta, registros_declarados,
    dist_ruta_km, tramo_id, activa, notas, actualizado_en
) VALUES (
    'ina', %(codigo)s, %(serie_id)s, %(nombre)s, %(rio)s, 'AR', %(provincia)s,
    %(red)s, ST_SetSRID(ST_MakePoint(%(lon)s::float8, %(lat)s::float8), 4326)::geography,
    %(alerta)s, %(evacuacion)s, %(bajas)s, %(cero_ign)s,
    %(percentiles)s::jsonb, %(rango_desde)s::timestamptz, %(rango_hasta)s::timestamptz,
    %(registros)s, %(dist_km)s, %(tramo_id)s, true, %(notas)s, now()
)
ON CONFLICT (operador, codigo) DO UPDATE SET
    serie_id             = EXCLUDED.serie_id,
    nombre               = EXCLUDED.nombre,
    rio                  = EXCLUDED.rio,
    provincia            = EXCLUDED.provincia,
    red                  = EXCLUDED.red,
    geom                 = EXCLUDED.geom,
    nivel_alerta_cm      = EXCLUDED.nivel_alerta_cm,
    nivel_evacuacion_cm  = EXCLUDED.nivel_evacuacion_cm,
    nivel_aguas_bajas_cm = EXCLUDED.nivel_aguas_bajas_cm,
    cero_ign_m           = EXCLUDED.cero_ign_m,
    percentiles_ref      = EXCLUDED.percentiles_ref,
    rango_desde          = EXCLUDED.rango_desde,
    rango_hasta          = EXCLUDED.rango_hasta,
    registros_declarados = EXCLUDED.registros_declarados,
    dist_ruta_km         = EXCLUDED.dist_ruta_km,
    tramo_id             = EXCLUDED.tramo_id,
    actualizado_en       = now()
-- `activa` y `notas` NO se pisan: son la decisión humana sobre esa estación
-- (igual que en el YAML de ANA, donde una estación queda desactivada con el
-- motivo escrito al lado). Un barrido del catálogo no puede reactivar sola una
-- estación que alguien apagó a mano.
RETURNING (xmax = 0) AS insertada
"""

SQL_UPSERT_ANA = """
INSERT INTO estaciones_hidro (
    operador, codigo, nombre, rio, pais, geom,
    rutas_afectadas, propagacion_dias_min, propagacion_dias_max,
    activa, notas, actualizado_en
) VALUES (
    'ana', %(codigo)s, %(nombre)s, %(rio)s, %(pais)s,
    CASE WHEN %(lat)s::float8 IS NULL OR %(lon)s::float8 IS NULL THEN NULL
         ELSE ST_SetSRID(ST_MakePoint(%(lon)s::float8, %(lat)s::float8), 4326)::geography END,
    %(rutas)s::text[], %(prop_min)s, %(prop_max)s, %(activa)s, %(notas)s, now()
)
ON CONFLICT (operador, codigo) DO UPDATE SET
    nombre               = EXCLUDED.nombre,
    rio                  = EXCLUDED.rio,
    pais                 = EXCLUDED.pais,
    geom                 = EXCLUDED.geom,
    rutas_afectadas      = EXCLUDED.rutas_afectadas,
    propagacion_dias_min = EXCLUDED.propagacion_dias_min,
    propagacion_dias_max = EXCLUDED.propagacion_dias_max,
    activa               = EXCLUDED.activa,
    notas                = EXCLUDED.notas,
    actualizado_en       = now()
RETURNING (xmax = 0) AS insertada
"""


# Un umbral oficial que no corresponde al cero de la regla que hoy publica la
# estacion es el unico error de esta fuente que NO se ve mirando el dato: la
# serie es correcta, el umbral es correcto, y la comparacion entre los dos es
# basura. Caso real: Federacion (76), rio Uruguay, con `nivel_alerta = 3,90 m`
# y una serie cuya MEDIANA es 34,20 m -- la estacion quedo dentro del embalse
# de Salto Grande y el umbral es el del rio anterior a la represa. Resultado:
# 94,8 % de los dias "en alerta", que como tasa base es veneno.
#
# No se puede corregir (el INA no publica la fecha de vigencia del umbral) pero
# si se puede DETECTAR, y de una forma que sirve para cualquier estacion futura:
# si la mediana historica de la serie ya esta por encima del umbral, el umbral
# no es un umbral. Se avisa despues de cada barrido.
SQL_UMBRAL_SOSPECHOSO = """
SELECT e.codigo, e.nombre, e.rio, e.nivel_alerta_cm,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY n.nivel_cm)::numeric, 0) AS mediana_cm,
       round(100.0 * count(*) FILTER (WHERE n.nivel_cm >= e.nivel_alerta_cm)
             / count(*), 1) AS pct_en_alerta
FROM estaciones_hidro e
JOIN niveles_rio n ON n.codigo_estacion = 'ina:' || e.codigo AND n.es_historico
WHERE e.operador = 'ina' AND e.nivel_alerta_cm IS NOT NULL
GROUP BY 1, 2, 3, 4
HAVING percentile_cont(0.5) WITHIN GROUP (ORDER BY n.nivel_cm) >= e.nivel_alerta_cm
ORDER BY pct_en_alerta DESC
"""


def umbrales_sospechosos(cur) -> list[dict]:
    """Estaciones cuya mediana historica ya supera su propio nivel de alerta.

    Necesita que la carga historica haya corrido; sin filas `es_historico`
    devuelve vacio y no dice nada, que es lo correcto.
    """
    cur.execute(SQL_UMBRAL_SOSPECHOSO)
    return [dict(f) for f in cur.fetchall()]


@dataclass
class Resultado:
    series_catalogo: int = 0
    estaciones_con_umbral: int = 0
    cerca_de_ruta: int = 0
    escritas: int = 0
    nuevas: int = 0
    ana_escritas: int = 0
    estaciones: list[Estacion] = field(default_factory=list)
    sospechosas: list[dict] = field(default_factory=list)


def sincronizar(
    cur,
    radio_km: float = RADIO_RUTA_KM,
    dry_run: bool = False,
    yaml_ana: Path | None = None,
) -> Resultado:
    """Barrido único: catálogo -> filtro -> `estaciones_hidro`.

    Sincroniza las dos mitades del catálogo: las estaciones de ANA desde el YAML
    (que sigue siendo la fuente editable de esos campos) y las del INA desde la
    API.
    """
    res = Resultado()

    filas = pedir_catalogo()
    res.series_catalogo = len(filas)

    candidatas = series_con_umbral(filas)
    res.estaciones_con_umbral = len(candidatas)

    estaciones = [a_estacion(f) for f in candidatas]
    anotar_distancia_a_ruta(cur, estaciones)
    elegidas = cerca_de_ruta(estaciones, radio_km)
    res.cerca_de_ruta = len(elegidas)

    # El detalle (provincia y percentiles) se pide SÓLO de las que sobrevivieron
    # al filtro: 92 pedidos en vez de 96, y sobre todo en vez de 1.131.
    for est in elegidas:
        try:
            detalle = pedir_metadata(est.serie_id)
        except ErrorIna as exc:
            log.warning("INA: sin detalle de la serie %s: %s", est.serie_id, exc)
            continue
        completa = a_estacion(
            next(f for f in candidatas if int(f["id"]) == est.serie_id), detalle
        )
        est.provincia = completa.provincia
        est.percentiles_ref = completa.percentiles_ref

    res.estaciones = elegidas
    if dry_run:
        return res

    for est in elegidas:
        cur.execute(
            SQL_UPSERT_INA,
            {
                "codigo": est.codigo,
                "serie_id": est.serie_id,
                "nombre": est.nombre,
                "rio": est.rio,
                "provincia": est.provincia,
                "red": est.red,
                "lat": est.lat,
                "lon": est.lon,
                "alerta": est.nivel_alerta_cm,
                "evacuacion": est.nivel_evacuacion_cm,
                "bajas": est.nivel_aguas_bajas_cm,
                "cero_ign": est.cero_ign_m,
                "percentiles": json.dumps(est.percentiles_ref) if est.percentiles_ref else None,
                "rango_desde": est.rango_desde,
                "rango_hasta": est.rango_hasta,
                "registros": est.registros_declarados,
                "dist_km": est.dist_ruta_km,
                "tramo_id": est.tramo_id,
                "notas": None,
            },
        )
        res.escritas += 1
        if cur.fetchone()["insertada"]:
            res.nuevas += 1

    res.ana_escritas = sincronizar_ana(cur, yaml_ana)
    res.sospechosas = umbrales_sospechosos(cur)
    for fila in res.sospechosas:
        log.warning(
            "ina: umbral sospechoso en %s (%s): alerta %s cm pero la mediana "
            "histórica es %s cm -> %s%% de los días 'en alerta'",
            fila["codigo"], fila["nombre"], fila["nivel_alerta_cm"],
            fila["mediana_cm"], fila["pct_en_alerta"],
        )
    return res


def sincronizar_ana(cur, archivo: Path | None = None) -> int:
    """Vuelca `config/estaciones_hidro.yaml` (las 8 de ANA) a la tabla.

    El YAML deja de ser la fuente de verdad y pasa a ser la SEMILLA: se sigue
    editando a mano —ahí viven `propagacion_dias_*`, `rutas_afectadas` y las
    notas de por qué una estación está apagada, que ningún catálogo publica— y
    este comando lo empuja a la tabla.
    """
    from sources.ana.fuente import cargar_config

    config = cargar_config(archivo)
    escritas = 0
    for est in config.get("estaciones") or []:
        cur.execute(
            SQL_UPSERT_ANA,
            {
                "codigo": str(est["codigo"]),
                "nombre": est.get("nombre"),
                "rio": est.get("rio"),
                "pais": est.get("pais") or "BR",
                "lat": est.get("lat"),
                "lon": est.get("lon"),
                "rutas": est.get("rutas_afectadas") or [],
                "prop_min": est.get("propagacion_dias_min"),
                "prop_max": est.get("propagacion_dias_max"),
                "activa": bool(est.get("activa")),
                "notas": (est.get("notas") or "").strip() or None,
            },
        )
        cur.fetchone()
        escritas += 1
    return escritas
