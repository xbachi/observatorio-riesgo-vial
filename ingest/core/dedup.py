"""Deduplicacion y consolidacion de observaciones en eventos.

Reglas (ver CLAUDE.md):
  misma `ruta` normalizada + solape de km (+/- tolerancia) + solape de vigencia
  => es el mismo evento.

Decisiones documentadas:
  - Si alguna de las dos partes NO tiene kilometros, no podemos comparar
    posiciones: se consideran compatibles SOLO si comparten ruta y ademas
    coinciden en provincia o en localidad. Es deliberadamente conservador:
    preferimos dos eventos separados antes que fusionar cosas distintas.
  - Si falta `vigencia_desde` se asume `creado_en` (o `primera_vez_visto`).
    Si falta `vigencia_hasta` se asume infinito: el evento sigue vigente hasta
    que `marcar_vencidos` lo cierre por falta de reportes.
  - **Pasos fronterizos** (`frontera_cerrada` / `frontera_demora`): un paso no
    esta "en una ruta y un km", es un LUGAR, y las tres fuentes que lo reportan
    (`pasos_ar`, `pasos_gna`, `pasos_cl`) no publican ni ruta ni progresiva. La
    regla general los dejaria como tres eventos separados y nunca veriamos que
    Argentina da un paso por abierto mientras Chile lo da con cadenas
    obligatorias. Para estos dos tipos se compara por `localidad` normalizada
    (el nombre canonico del paso, ver `sources/pasos/comun.py`) en lugar de
    exigir `ruta`. Es el mismo problema que resolvio `_evento_por_id_externo`
    para `smn_alertas`, pero ahi el identificador es propio de cada fuente y
    aca hace falta cruzar fuentes distintas, asi que la llave es el nombre.
  - **Contradicciones**: ver `detectar_contradicciones`. Ojo con el detalle
    contraintuitivo: dos fuentes que se contradicen NO terminan en el mismo
    evento, porque toda la dedup exige mismo `tipo` (Pino Hachado: Gendarmeria
    lo da `frontera_cerrada` y Chile `frontera_demora` => dos eventos). Por eso
    la deteccion mira tambien los eventos hermanos que describen el mismo hecho.
  - **`dudoso`**: ver `estado_por_contradiccion`. Es el estado del lado NO
    oficial de una contradiccion contra una fuente `oficial`. Es DERIVADO, no
    un veredicto humano (eso es `desmentido`): lo escribe `recalcular_evento`
    junto con `contradicciones` y `confianza`, y sale solo cuando la
    contradiccion asimetrica deja de existir.
  - **Eventos huerfanos**: ver `eliminar_eventos_huerfanos`.
  - **Identidad estable**: ver `clave_estable_de_observacion`. La dedup de
    arriba compara CAMPOS y por eso depende de que las observaciones existan;
    `events.clave_estable` guarda la identidad en el evento mismo, asi que
    sobrevive a que `reprocess` borre todas sus observaciones. Es un camino
    adicional, no un reemplazo: si la clave no acierta, se usa la dedup de
    siempre.
"""

from __future__ import annotations

import json
import logging
import math
import psycopg
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from core.confianza import calcular_confianza, config_por_defecto, son_tipos_incompatibles
from core.geo import (
    UMBRAL_MOJON_KM,
    corredores_para_punto,
    geom_por_ruta_km,
    normalizar_ruta,
)

log = logging.getLogger(__name__)

#: Cota del lock de la reafirmacion. Corta a proposito: si otra corrida tiene el
#: evento, no vale la pena esperar los 30 s del `statement_timeout` por adelantar
#: una marca de bookkeeping. Ver `reafirmar_eventos_del_crudo`.
LOCK_TIMEOUT_REAFIRMACION = "2s"

CATEGORIA_OFICIAL = "oficial"

# Tipos que describen un LUGAR (un paso fronterizo) y no un tramo de ruta: se
# deduplican por `localidad` normalizada. Ver el docstring del modulo.
TIPOS_POR_LOCALIDAD = frozenset({"frontera_cerrada", "frontera_demora"})

#: Prefijos de ruta PROVINCIAL, segun `core.geo.normalizar_ruta` y lo que hay
#: cargado en `red_vial` (RP: 15.244 tramos, y las variantes RPS/RPE/RPA que
#: empiezan igual). "RN" es nacional y "AU" autopista: los dos son unicos en
#: todo el pais y por eso NO entran.
PREFIJOS_RUTA_PROVINCIAL = ("RP",)


def es_ruta_provincial(ruta: str | None) -> bool:
    """True si el numero de ruta solo es unico DENTRO de una provincia.

    Es la precondicion de la guarda de provincia de `son_mismo_evento`: "RP2" es
    la RP2 de cada provincia, mientras que "RN34" es una sola RN34 en todo el
    pais y cruza varias.
    """
    return bool(ruta) and ruta.upper().startswith(PREFIJOS_RUTA_PROVINCIAL)

# TZ de negocio: el "dia" de la clave estable es el dia argentino, no UTC. Un
# corte anunciado para las 22:00 ART del lunes es del lunes para cualquiera que
# lea el dashboard, aunque en UTC ya sea martes.
TZ_NEGOCIO = ZoneInfo("America/Argentina/Buenos_Aires")

# Ancho del tramo que entra en la clave estable de un hecho de ruta, en km.
# Grueso a proposito: ver el comentario de `clave_estable_de_observacion` y la
# migracion 038.
ANCHO_TRAMO_CLAVE_KM = 10


def _leer(obj: Any, campo: str, defecto=None):
    if obj is None:
        return defecto
    if isinstance(obj, dict):
        return obj.get(campo, defecto)
    return getattr(obj, campo, defecto)


def _normalizar_texto(valor: str | None) -> str | None:
    if valor is None:
        return None
    limpio = " ".join(valor.split()).strip().lower()
    return limpio or None


def _rango_km(obj: Any) -> tuple[float, float] | None:
    desde = _leer(obj, "km_desde")
    hasta = _leer(obj, "km_hasta")
    if desde is None and hasta is None:
        return None
    if desde is None:
        desde = hasta
    if hasta is None:
        hasta = desde
    a, b = float(desde), float(hasta)
    return (min(a, b), max(a, b))


def _inicio_vigencia(obj: Any) -> datetime | None:
    return (
        _leer(obj, "vigencia_desde")
        or _leer(obj, "creado_en")
        or _leer(obj, "primera_vez_visto")
    )


def _solapan_vigencias(a: Any, b: Any) -> bool:
    a_ini, b_ini = _inicio_vigencia(a), _inicio_vigencia(b)
    a_fin, b_fin = _leer(a, "vigencia_hasta"), _leer(b, "vigencia_hasta")
    if a_ini is not None and b_fin is not None and a_ini > b_fin:
        return False
    if b_ini is not None and a_fin is not None and b_ini > a_fin:
        return False
    return True


def se_dedupe_por_localidad(obj: Any) -> bool:
    """True si el tipo del objeto describe un lugar y no un tramo de ruta."""
    tipo = _leer(obj, "tipo")
    return tipo is not None and str(tipo) in TIPOS_POR_LOCALIDAD


def _dia_del_hecho(obj: Any) -> str:
    """Dia (ART) en que ocurre el hecho, para la clave estable.

    Orden deliberado: `ocurrido_desde` (cuando pasa), `vigencia_desde` (desde
    cuando rige) y `publicado_en` (cuando lo dijo la fuente). Los tres son
    propiedades del hecho o del parte, no de nuestra captura.

    **Nunca** se usa `creado_en` ni `primera_vez_visto`: son de nuestro reloj y
    meterlos aca daria un evento nuevo por corrida, que es exactamente el bug
    que esta clave existe para no repetir.
    """
    momento = (
        _leer(obj, "ocurrido_desde")
        or _leer(obj, "vigencia_desde")
        or _leer(obj, "publicado_en")
    )
    if momento is None:
        return "sin-fecha"
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=timezone.utc)
    return momento.astimezone(TZ_NEGOCIO).date().isoformat()


def clave_estable_de_observacion(obs: Any, fuente: str | None = None) -> str | None:
    """Identidad del hecho que describe `obs`, o `None` si no hay llave honesta.

    Es la contraparte en Python del backfill de `db/migrations/038`: las dos
    tienen que producir EXACTAMENTE las mismas cadenas o el backfill no sirve de
    nada. Cualquier cambio de formato va en las dos, o en ninguna.

    Tres formatos, en orden de fuerza:

    1. ``<fuente>:<id_externo>`` — la fuente publica su propio identificador.
       Es la llave mas fuerte y hoy cubre las 281 filas vivas. Ojo con el matiz
       que hace que esto valga la pena: `_evento_por_id_externo` ya buscaba por
       `id_externo`, pero lo hacia haciendo JOIN contra `observations`, y
       `reprocesar_raw_document` BORRA las observaciones antes de reconsolidar.
       O sea que la llave se destruia justo antes de necesitarla. Guardada en
       `events.clave_estable` sobrevive al borrado.
    2. ``<tipo>:<localidad>`` — pasos fronterizos. Un paso es un LUGAR; ninguna
       de las tres fuentes publica ruta ni progresiva (ver el docstring del
       modulo).
    3. ``<tipo>:<ruta>:<decena_km>:<dia_ART>`` — hechos de ruta.

    `None` cuando no hay nada de eso (sin id propio, sin localidad de paso y sin
    ruta+km). Es deliberado: inventar una llave a partir de campos que cambian
    seria peor que no tener llave. Esos eventos siguen dependiendo de la dedup
    geometrica de siempre, que no cambio.

    Sobre el `decena_km`: la tolerancia de dedup es +/-15 km, asi que dos
    reportes del mismo corte a km 99 y km 101 dan claves distintas. No es una
    regresion. `consolidar_observacion` consulta la clave PRIMERO y, si no
    acierta, cae en `buscar_evento_candidato`, que sigue siendo la red de
    seguridad. La clave nunca fusiona menos que antes: solo agrega un enganche
    exacto que sobrevive al reproceso.

    ⚠️ LO QUE ESTA CLAVE NO DISTINGUE, Y HAY QUE ARREGLAR ANTES DE TRAER DATOS
    PROVINCIALES
    -------------------------------------------------------------------------
    La clave de un hecho de ruta **no incluye la provincia**, y `red_vial.ruta`
    tampoco: "RP2" es un solo nombre para la RP2 de cada provincia. Medido el
    2026-08-17: 964 nombres de ruta provincial distintos, `provincia` NULL en
    10.268 de los 16.727 tramos provinciales, y **11.235 de 20.345 tramos
    (55,2 %) comparten clave `(ruta, km_desde)` con otro** — peor caso, 17
    tramos distintos para "RP2 km 0". `RP6` va de lon -71,5 a -55,1 y de lat
    -23,8 a -54,6, con km de 0 a 1.403: no es una ruta, es la union de la RP6 de
    cada provincia.

    Consecuencia POTENCIAL: un `corte_total` en la RP2 km 5 de Salta y otro en la
    RP2 km 5 de Buenos Aires el mismo dia darian LA MISMA clave.

    **Medido el 2026-08-18, y el riesgo por ESTA via es teorico**: de los 777
    eventos con clave, los 777 usan la forma `fuente:id_externo`, porque el
    `if fuente and id_externo` de arriba corta primero y todas las fuentes vivas
    publican un id propio. NINGUNO usa la forma de ruta. Decir que "se consolidan
    en un solo evento" era exagerar: por esta funcion no pasa.

    Por donde SI queda abierto es `son_mismo_evento`, que es el camino de la
    dedup entre fuentes DISTINTAS (la clave solo engancha el re-reporte de la
    misma fuente). Ahi la guarda de provincia existe pero solo corre cuando falta
    el km — ver el comentario en esa funcion. Ese es el agujero real, y lo
    despierta traer la traza provincial de las 20 vialidades por el WFS del IGN
    (`sources/red_vial/ign_sombra.py`). Ver `docs/independencia_siname.md` §4.
    """
    fuente = fuente or _leer(obs, "src_clave") or _leer(obs, "fuente")
    id_externo = _leer(obs, "id_externo")
    if fuente and id_externo:
        return f"{fuente}:{id_externo}"

    tipo = _leer(obs, "tipo")
    if tipo is None:
        return None
    tipo = str(tipo)

    if tipo in TIPOS_POR_LOCALIDAD:
        localidad = _normalizar_texto(_leer(obs, "localidad"))
        return f"{tipo}:{localidad}" if localidad else None

    ruta = normalizar_ruta(_leer(obs, "ruta"))
    km_desde = _leer(obs, "km_desde")
    if not ruta or km_desde is None:
        return None
    tramo = int(math.floor(float(km_desde) / ANCHO_TRAMO_CLAVE_KM) * ANCHO_TRAMO_CLAVE_KM)
    return f"{tipo}:{ruta}:{tramo}:{_dia_del_hecho(obs)}"


def son_mismo_evento(
    a: Any, b: Any, tolerancia_km: float = 15.0, cerca: bool | None = None
) -> bool:
    """True si `a` y `b` describen el mismo hecho vial.

    `cerca` es la respuesta a "¿las dos geometrias estan a menos de la
    tolerancia?", calculada en SQL por `buscar_evento_candidato` (aca no hay
    cursor y PostGIS no se reimplementa en Python). Tres valores, y los tres
    significan algo distinto:

    * ``True`` / ``False`` — los DOS tienen geometria y se midio la distancia.
    * ``None`` — no se pudo medir (a alguno le falta `geom`, o el llamador es
      un test que compara campos sueltos). Ahi vale la regla vieja.

    Solo se usa en la rama "sin kilometros": con km, el solape de progresivas
    ya decide y la geometria no agrega nada.
    """
    # Pasos fronterizos: mismo nombre de paso + solape de vigencia. No se
    # exige ruta porque ninguna de las tres fuentes la publica.
    if se_dedupe_por_localidad(a) or se_dedupe_por_localidad(b):
        if not (se_dedupe_por_localidad(a) and se_dedupe_por_localidad(b)):
            return False
        if str(_leer(a, "tipo")) != str(_leer(b, "tipo")):
            return False
        loc_a = _normalizar_texto(_leer(a, "localidad"))
        loc_b = _normalizar_texto(_leer(b, "localidad"))
        return loc_a is not None and loc_a == loc_b and _solapan_vigencias(a, b)

    ruta_a = normalizar_ruta(_leer(a, "ruta"))
    ruta_b = normalizar_ruta(_leer(b, "ruta"))
    if not ruta_a or not ruta_b or ruta_a != ruta_b:
        return False

    if not _solapan_vigencias(a, b):
        return False

    # PROVINCIAS DISTINTAS, LAS DOS CONOCIDAS: no es el mismo hecho, aunque la
    # ruta y el km coincidan.
    #
    # `red_vial.ruta` no incluye la provincia y "RP2" nombra la RP2 de CADA
    # provincia: 11.235 de 20.345 tramos comparten clave `(ruta, km_desde)` con
    # otro, peor caso 17. Sin esta guarda, un corte en la RP2 km 5 de Salta y
    # otro en la RP2 km 5 de Buenos Aires se consolidaban en un solo evento.
    #
    # La condicion exige las DOS provincias presentes y distintas, y esa forma
    # es deliberada: sirve solo para SEPARAR lo que hoy se une, nunca para unir
    # nada nuevo. Una provincia en NULL (la mayoria de las fuentes no la
    # publica) deja el comportamiento exactamente como estaba — que es lo que
    # hace seguro agregarla sin re-consolidar el historico.
    #
    # ⚠️ SOLO PARA RUTAS PROVINCIALES, y no es un detalle: la primera version de
    # esta guarda la aplicaba a TODAS las rutas y **habria partido tres eventos
    # reales**, medidos antes de shipearla — la obra 53715 en la RN11
    # (Chaco | Santa Fe, 11 observaciones), la obra 53719 en la RN34
    # (Jujuy | Salta, 12) y el accidente 118459 en la RN14 (Corrientes |
    # Misiones, 6). Una ruta NACIONAL cruza provincias y su numero es unico en
    # todo el pais: dos fuentes que le ponen provincias distintas al mismo tramo
    # de RN34 describen el MISMO hecho. Una ruta PROVINCIAL, por definicion, no
    # sale de su provincia.
    #
    # Con la guarda acotada: 0 eventos de ruta provincial tienen observaciones de
    # dos provincias, o sea que no separa nada de lo ya consolidado. Es una
    # guarda para lo que viene, y lo que viene es la traza provincial de las 20
    # vialidades (ver `sources/red_vial/ign_sombra.py`).
    prov_a_conocida = _normalizar_texto(_leer(a, "provincia"))
    prov_b_conocida = _normalizar_texto(_leer(b, "provincia"))
    if (
        es_ruta_provincial(ruta_a)
        and prov_a_conocida is not None
        and prov_b_conocida is not None
        and prov_a_conocida != prov_b_conocida
    ):
        return False

    km_a, km_b = _rango_km(a), _rango_km(b)
    if km_a is None or km_b is None:
        # SIN KILOMETROS. Si los dos tienen geometria, la DISTANCIA decide y la
        # provincia no se mira: es el unico dato de posicion que hay y es mucho
        # mas fino que "coinciden en provincia".
        #
        # Por que hubo que cambiarlo: `ruta0` publica muchos segmentos de la
        # misma ruta sin progresiva pero CON geometria, y "misma ruta + misma
        # provincia" los metia a todos en un solo evento. Medido el 2026-08-19:
        # el evento 63949 (RN40, Neuquen) juntaba 10 `id_externo` distintos
        # ("Chos Malal - Las Lajas", "Buta Ranquil - Barrancas", "Lago Espejo
        # Chico"...), su `geom` era la union de 618 km y tenia 103 filas en
        # `evento_tramo` mientras su ultima observacion medía 26 km; 27 eventos
        # activos con la misma forma. Marcar 103 tramos por un hecho de 2 no es
        # consolidar, y ademas un segmento liberado no cerraba nada porque los
        # otros nueve ids sostenian el evento. Viola el criterio del docstring
        # del modulo: preferimos dos eventos separados antes que fusionar cosas
        # distintas.
        #
        # La provincia queda SOLO para cuando la distancia no se puede medir
        # (a alguno le falta `geom`): ahi seguimos igual que siempre, que es lo
        # que hace seguro el cambio — no une nada que antes no uniera.
        if cerca is not None:
            return cerca
        prov_a = prov_a_conocida
        prov_b = prov_b_conocida
        loc_a = _normalizar_texto(_leer(a, "localidad"))
        loc_b = _normalizar_texto(_leer(b, "localidad"))
        misma_prov = prov_a is not None and prov_a == prov_b
        misma_loc = loc_a is not None and loc_a == loc_b
        return misma_prov or misma_loc

    return (km_a[0] - tolerancia_km) <= km_b[1] and (km_b[0] - tolerancia_km) <= km_a[1]


# --------------------------------------------------------------------------
# Acceso a base (SQL directo)
# --------------------------------------------------------------------------


def _evento_por_id_externo(cur, obs: Any) -> dict | None:
    """Evento que ya sostiene otra observacion de LA MISMA fuente con el mismo
    `id_externo` y el mismo tipo.

    `observations.id_externo` existe justamente "para reconocer actualizaciones"
    (ver 007_observations.sql, que ya trae el indice `(source_id, id_externo)`),
    pero nadie lo usaba: el candidato se buscaba solo por ruta + km + vigencia.
    Con eso, una fuente sin ruta (`smn_alertas`: la alerta es por zona
    meteorologica) creaba un evento nuevo por cada corrida, porque
    `son_mismo_evento` corta apenas falta la ruta.

    Se exige misma fuente Y mismo tipo: si un tramo pasa de `corte_total` a
    `corte_parcial` son dos hechos distintos y cada uno sigue su propio evento.
    """
    id_externo = _leer(obs, "id_externo")
    source_id = _leer(obs, "source_id")
    tipo = _leer(obs, "tipo")
    if not id_externo or source_id is None or tipo is None:
        return None

    cur.execute(
        """
        SELECT e.id, e.tipo, e.ruta, e.km_desde, e.km_hasta, e.provincia,
               e.localidad, e.vigencia_desde, e.vigencia_hasta,
               e.primera_vez_visto, e.estado
          FROM events e
          JOIN observations o ON o.event_id = e.id
         WHERE o.source_id = %s
           AND o.id_externo = %s
           AND e.estado IN ('activo', 'dudoso')
           AND e.tipo = %s::tipo_evento
         ORDER BY e.ultima_actualizacion DESC
         LIMIT 1
        """,
        (source_id, str(id_externo), str(tipo)),
    )
    return cur.fetchone()


def _evento_por_localidad(cur, obs: Any) -> dict | None:
    """Evento del mismo paso fronterizo (mismo tipo + misma `localidad`).

    Complemento en SQL de la regla de `son_mismo_evento` para
    `TIPOS_POR_LOCALIDAD`: el filtro por `ruta` de la busqueda general no sirve
    aca porque estas observaciones no traen ruta.
    """
    if not se_dedupe_por_localidad(obs):
        return None
    localidad = _normalizar_texto(_leer(obs, "localidad"))
    if not localidad:
        return None

    cur.execute(
        """
        SELECT id, tipo, ruta, km_desde, km_hasta, provincia, localidad,
               vigencia_desde, vigencia_hasta, primera_vez_visto, estado
          FROM events
         WHERE estado IN ('activo', 'dudoso')
           AND tipo = %s::tipo_evento
           -- mismo criterio que `_normalizar_texto`: minusculas y espacios colapsados
           AND lower(btrim(regexp_replace(localidad, '\\s+', ' ', 'g'))) = %s
         ORDER BY ultima_actualizacion DESC
         LIMIT 1
        """,
        (str(_leer(obs, "tipo")), localidad),
    )
    return cur.fetchone()


def buscar_evento_candidato(cur, obs: Any, tolerancia_km: float | None = None) -> dict | None:
    """Busca un evento activo/dudoso de la misma ruta y tipo que matchee con `obs`.

    El filtro grueso (ruta + tipo + estado) va en SQL y usa `ix_events_ruta`;
    el fino (km + vigencia) queda en `son_mismo_evento`. No hay LIMIT: con
    cobertura nacional una ventana de los N eventos mas recientes dejaba fuera
    las rutas poco activas y las duplicaba en cada corrida.

    Comparamos `ruta` directo porque en `events` ya se guarda normalizada
    (`consolidar_observacion` y `recalcular_evento` la escriben con
    `normalizar_ruta`, que ademas es idempotente).
    """
    cfg = config_por_defecto()
    tol = float(tolerancia_km if tolerancia_km is not None else cfg.get("tolerancia_km", 15))

    # Primero el identificador propio de la fuente: es la señal mas fuerte y la
    # unica que funciona cuando no hay ruta (ver `_evento_por_id_externo`).
    por_id = _evento_por_id_externo(cur, obs)
    if por_id is not None:
        return por_id

    # Pasos fronterizos: la llave es el nombre del paso, no la ruta. Va antes
    # del filtro por ruta porque estas observaciones no la traen.
    por_localidad = _evento_por_localidad(cur, obs)
    if por_localidad is not None:
        return por_localidad

    ruta = normalizar_ruta(_leer(obs, "ruta"))
    tipo = _leer(obs, "tipo")
    if not ruta or tipo is None:
        return None

    # `cerca` se resuelve en la MISMA consulta que trae los candidatos: es una
    # columna calculada, no una consulta por candidato. El conjunto ya viene
    # filtrado por ruta + tipo + estado (decenas de filas, no la tabla entera),
    # asi que el `ST_DWithin` corre sobre eso y no sobre `events` completa.
    #
    # `geography` sin cast a `geometry` (ver CLAUDE.md): el cast anula el indice
    # GiST. La geometria de la observacion viaja como parametro —una sola, no
    # una lista— y se castea desde su texto EWKB, que es como la devuelve el
    # SELECT de `consolidar_observacion`.
    geom_obs = _leer(obs, "geom")
    tol_geom_m = float(cfg.get("tolerancia_geom_km", tol)) * 1000.0
    cur.execute(
        """
        SELECT id, tipo, ruta, km_desde, km_hasta, provincia, localidad,
               vigencia_desde, vigencia_hasta, primera_vez_visto, estado,
               CASE WHEN geom IS NOT NULL AND %(geom)s::text IS NOT NULL
                    THEN ST_DWithin(geom, %(geom)s::text::geography, %(tol_m)s)
               END AS cerca
          FROM events
         WHERE estado IN ('activo', 'dudoso')
           AND ruta = %(ruta)s
           AND tipo = %(tipo)s::tipo_evento
         ORDER BY ultima_actualizacion DESC
        """,
        {
            "ruta": ruta,
            "tipo": str(tipo),
            "geom": str(geom_obs) if geom_obs is not None else None,
            "tol_m": tol_geom_m,
        },
    )
    for candidato in cur.fetchall():
        if son_mismo_evento(candidato, obs, tol, cerca=candidato.get("cerca")):
            return candidato
    return None


def _resumen_preferido(filas: list[dict]) -> str | None:
    """Descripcion de fuente oficial si la hay; si no, la mas larga."""
    if not filas:
        return None
    oficiales = [f for f in filas if f.get("categoria_confianza") == CATEGORIA_OFICIAL]
    universo = oficiales or filas
    return max(
        (f.get("descripcion_original") or "" for f in universo),
        key=len,
        default=None,
    ) or None


# Orden total de `severidad`. Es el MISMO del enum de Postgres
# (`db/migrations/*`: baja < media < alta < critica), y esta escrito aca para
# que `severidad_consolidada` no dependa del orden alfabetico, que daria
# alta < baja < critica < media.
_ORDEN_SEVERIDAD = {"baja": 0, "media": 1, "alta": 2, "critica": 3}


def severidad_consolidada(filas_extension: list[dict]) -> str | None:
    """La severidad MAS ALTA que alguna fuente sostiene HOY.

    Se calcula sobre `filas_extension` —la ultima observacion de cada
    `(fuente, id_externo)`— y no sobre `filas`, por la misma razon que la
    extension: **la severidad es una propiedad del presente, no de la
    historia**. Con las dos elecciones juntas el resultado es correcto en los
    dos casos que importan, y ninguna otra lo es:

    * **Desescalada.** El SMN baja un aviso de naranja a amarillo. Las dos
      observaciones comparten `(fuente, id_externo)`, asi que la vieja no llega
      a `filas_extension` y el evento baja. Un `max` sobre `filas` dejaria el
      aviso en naranja para siempre.
    * **Dos hechos distintos bajo el mismo evento.** Cuando la fuente no
      publica progresivas, la dedup consolida todos los tramos de una ruta en
      un evento (ver `sources/provincias/neuquen/FUENTE.md`). Ahi cada tramo es
      un `id_externo` propio, los dos sobreviven, y gana el mas grave.

    Lo que estaba antes era `_primero_no_nulo(filas, "severidad")` con el orden
    `(oficial) DESC, creado_en DESC`, o sea "la mas reciente de fuente oficial".
    Entre dos observaciones **simultaneas de la misma fuente oficial** sobre
    hechos distintos eso es una moneda al aire, y salia la mas baja: medido el
    2026-08-21, **30 eventos activos** reportaban menos severidad que su propia
    evidencia, 5 de ellos `baja` cuando una observacion viva decia `alta` (las
    tres rutas intransitables de Neuquen figuraban `media`).

    Un evento nunca deberia afirmar menos gravedad que la que alguien esta
    sosteniendo: el error es en la direccion que no avisa.
    """
    severidades = [
        f.get("severidad") for f in filas_extension if f.get("severidad") is not None
    ]
    if not severidades:
        return None
    return max(severidades, key=lambda v: _ORDEN_SEVERIDAD.get(str(v), -1))


def _ultima_por_id_externo(filas: list[dict]) -> list[dict]:
    """La observacion mas reciente de cada `(fuente, id_externo)`.

    Sirve para calcular la EXTENSION del evento (km y geometria) con lo que las
    fuentes dicen hoy y no con la acumulacion de todo lo que dijeron alguna vez.
    Una fila sin `id_externo` no se puede agrupar con ninguna otra, asi que es
    su propio grupo y siempre sobrevive: la funcion nunca descarta evidencia que
    no sepa reemplazar. El desempate por `id` deja el resultado estable cuando
    dos observaciones comparten `creado_en` (pasa en el reproceso, que las
    reinserta todas con `raw_documents.capturado_en`).
    """
    mejor: dict[tuple, dict] = {}
    for fila in filas:
        id_externo = fila.get("id_externo")
        llave = (
            fila.get("src_id"),
            str(id_externo) if id_externo is not None else f"#{fila.get('id')}",
        )
        actual = mejor.get(llave)
        if actual is None or (fila.get("creado_en"), fila.get("id") or 0) > (
            actual.get("creado_en"),
            actual.get("id") or 0,
        ):
            mejor[llave] = fila
    return list(mejor.values())


def _primero_no_nulo(filas: list[dict], campo: str):
    for fila in filas:
        if fila.get(campo) is not None:
            return fila[campo]
    return None


# Precedencia de `naturaleza_ventana` al consolidar un evento (ver
# `db/migrations/022_ejes_temporales.sql`). Criterio: gana la ventana con mayor
# certeza de cumplirse. Una ventana `observada` es un hecho ya ocurrido; una
# `anunciada` la fija quien corta la ruta; una `pronosticada` depende del clima
# y puede no pasar; `desconocida` es ausencia de informacion y nunca le gana a
# algo informado. Empate imposible: el orden es total.
PRECEDENCIA_NATURALEZA = {
    "observada": 4,
    "anunciada": 3,
    "pronosticada": 2,
    "desconocida": 1,
}


def naturaleza_mas_fuerte(naturalezas) -> str:
    """Devuelve la naturaleza de ventana mas fuerte del conjunto.

    Valores desconocidos o `None` se tratan como `desconocida`.
    """
    mejor = "desconocida"
    for nat in naturalezas:
        clave = str(nat) if nat is not None else "desconocida"
        if PRECEDENCIA_NATURALEZA.get(clave, 1) > PRECEDENCIA_NATURALEZA[mejor]:
            mejor = clave
    return mejor


def consolidar_ejes_temporales(filas: list[dict]) -> dict:
    """Consolida los tres ejes temporales de un evento desde sus observaciones.

    - `ocurrido_desde`: el minimo (cuando empieza lo mas temprano que se sepa).
    - `ocurrido_hasta`: el maximo (cuando termina lo mas tarde que se sepa).
    - `publicado_en`: la publicacion mas temprana (cuando se supo por primera
      vez desde afuera, sin depender de cuando lo capturamos nosotros).
    - `naturaleza_ventana`: la mas fuerte (ver `PRECEDENCIA_NATURALEZA`).
    """
    return {
        "ocurrido_desde": min(
            (f["ocurrido_desde"] for f in filas if f.get("ocurrido_desde") is not None),
            default=None,
        ),
        "ocurrido_hasta": max(
            (f["ocurrido_hasta"] for f in filas if f.get("ocurrido_hasta") is not None),
            default=None,
        ),
        "publicado_en": min(
            (f["publicado_en"] for f in filas if f.get("publicado_en") is not None),
            default=None,
        ),
        "naturaleza_ventana": naturaleza_mas_fuerte(
            f.get("naturaleza_ventana") for f in filas
        ),
    }


def describen_el_mismo_hecho(a: Any, b: Any, tolerancia_km: float = 15.0) -> bool:
    """True si `a` y `b` hablan del mismo hecho vial, **sin mirar el tipo**.

    Es `son_mismo_evento` menos la exigencia de que los tipos coincidan: sirve
    para cruzar dos eventos que la dedup separo justamente porque discrepan en
    el tipo (Gendarmeria dice `frontera_cerrada`, Chile `frontera_demora` del
    mismo paso). Para pasos fronterizos la llave sigue siendo la `localidad`.
    """
    if se_dedupe_por_localidad(a) or se_dedupe_por_localidad(b):
        loc_a = _normalizar_texto(_leer(a, "localidad"))
        loc_b = _normalizar_texto(_leer(b, "localidad"))
        return loc_a is not None and loc_a == loc_b and _solapan_vigencias(a, b)
    return son_mismo_evento(a, b, tolerancia_km)


def _ultima_por_fuente(cur, event_id: int) -> list[dict]:
    """La observacion MAS RECIENTE de cada fuente que sostiene el evento.

    Una fuente por fila a proposito: dos observaciones de la misma fuente en
    momentos distintos son una ACTUALIZACION, no un desacuerdo, y compararlas
    entre si daria contradicciones fantasma.

    Trae ademas `categoria` (`sources.categoria_confianza`): es lo que permite
    saber si una contradiccion tiene asimetria de autoridad, o sea si de un lado
    hay una autoridad vial y del otro no. Ver `estado_por_contradiccion`.
    """
    cur.execute(
        """
        SELECT DISTINCT ON (o.source_id)
               o.source_id, s.clave, s.categoria_confianza::text AS categoria,
               o.tipo::text AS tipo, o.creado_en
          FROM observations o
          JOIN sources s ON s.id = o.source_id
         WHERE o.event_id = %s
         ORDER BY o.source_id, o.creado_en DESC, o.id DESC
        """,
        (event_id,),
    )
    return cur.fetchall()


def _eventos_del_mismo_hecho(cur, evento: dict, tolerancia_km: float) -> list[dict]:
    """Eventos activos de tipo incompatible que describen el mismo hecho."""
    cfg = config_por_defecto()
    tabla = cfg.get("tipos_incompatibles") or {}
    tipo = str(evento["tipo"])
    incompatibles = sorted(
        set(tabla.get(tipo) or []) | {t for t, otros in tabla.items() if tipo in (otros or [])}
    )
    if not incompatibles:
        return []

    cur.execute(
        """
        SELECT id, tipo::text AS tipo, ruta, km_desde, km_hasta, provincia,
               localidad, vigencia_desde, vigencia_hasta, primera_vez_visto
          FROM events
         WHERE id <> %s
           AND estado IN ('activo', 'dudoso')
           AND tipo::text = ANY(%s)
        """,
        (evento["id"], incompatibles),
    )
    return [c for c in cur.fetchall() if describen_el_mismo_hecho(evento, c, tolerancia_km)]


def detectar_contradicciones(cur, event_id: int) -> list[dict]:
    """Fuentes que se contradicen sobre el hecho que sostiene `event_id`.

    Definicion de contradiccion (las tres condiciones a la vez):
      1. las dos observaciones describen EL MISMO HECHO (mismo evento, o dos
         eventos que `describen_el_mismo_hecho`);
      2. vienen de FUENTES DISTINTAS — misma fuente en dos momentos es una
         actualizacion, no un desacuerdo;
      3. sus tipos son operacionalmente incompatibles segun la tabla
         `tipos_incompatibles` del YAML (`son_tipos_incompatibles`).

    Devuelve una lista ordenada y estable de pares, no un booleano: el dato
    interesante es QUIEN discrepa con QUIEN, y eso es lo que se guarda en
    `events.contradicciones` para el dashboard. Lista vacia = sin contradiccion.

    Cada par lleva ademas la `categoria` de cada lado (`categoria` es la de la
    fuente propia, `categoria_contraria` la de la ajena). La deteccion en si
    sigue siendo SIMETRICA —los dos lados ven el mismo desacuerdo y los dos
    reciben la misma penalidad de confianza— pero con las categorias a la vista
    `estado_por_contradiccion` puede distinguir el caso en que uno de los dos es
    una autoridad vial y el otro no.
    """
    cfg = config_por_defecto()
    tol = float(cfg.get("tolerancia_km", 15))

    cur.execute(
        """
        SELECT id, tipo::text AS tipo, ruta, km_desde, km_hasta, provincia,
               localidad, vigencia_desde, vigencia_hasta, primera_vez_visto
          FROM events WHERE id = %s
        """,
        (event_id,),
    )
    evento = cur.fetchone()
    if evento is None:
        return []

    propias = _ultima_por_fuente(cur, event_id)
    if not propias:
        return []

    ajenas: list[tuple[int, dict]] = []
    # Dentro del propio evento (hoy raro: la dedup agrupa por tipo, pero un
    # cambio de reglas puede dejar tipos mezclados en un mismo evento).
    ajenas.extend((event_id, fila) for fila in propias)
    for hermano in _eventos_del_mismo_hecho(cur, evento, tol):
        ajenas.extend((hermano["id"], fila) for fila in _ultima_por_fuente(cur, hermano["id"]))

    pares: list[dict] = []
    vistos: set[tuple] = set()
    for propia in propias:
        for otro_id, ajena in ajenas:
            if propia["source_id"] == ajena["source_id"]:
                continue  # misma fuente: actualizacion, no contradiccion
            if not son_tipos_incompatibles(propia["tipo"], ajena["tipo"], cfg):
                continue
            clave = (propia["clave"], ajena["clave"], otro_id)
            if clave in vistos:
                continue
            vistos.add(clave)
            pares.append(
                {
                    "fuente": propia["clave"],
                    "tipo": propia["tipo"],
                    "categoria": propia.get("categoria"),
                    "fuente_contraria": ajena["clave"],
                    "tipo_contrario": ajena["tipo"],
                    "categoria_contraria": ajena.get("categoria"),
                    "evento_contrario": otro_id,
                }
            )
    return sorted(pares, key=lambda p: (p["fuente"], p["fuente_contraria"], p["evento_contrario"]))


def estado_por_contradiccion(pares: list[dict]) -> str:
    """`dudoso` si el evento es el lado NO oficial de la contradiccion; si no, `activo`.

    El enum `estado_evento` trae `dudoso` desde la migracion 002 y hasta ahora
    no lo escribia nadie: la jerarquia de autoridad existia en `sources.
    categoria_confianza` y la contradiccion la ignoraba. Cuando un medio dice
    una cosa y Vialidad la contraria, los dos eventos quedaban exactamente
    iguales, con la misma penalidad y el mismo estado, y el sistema tenia con
    que saber cual de los dos merece mas credito.

    QUE HACE Y QUE NO:
      - **no toca la confianza.** Los dos lados siguen recibiendo
        `penalidad_contradiccion` (-0.30), como siempre. Esa penalidad no habla
        de autoridad sino de que el hecho esta en disputa, y estar en disputa
        con una fuente oficial degrada el reporte oficial tambien. Lo unico que
        se agrega es el estado.
      - **solo actua ante asimetria de autoridad.** Oficial contra oficial (el
        caso Pino Hachado, Gendarmeria vs. Chile) NO produce ningun `dudoso`:
        dos autoridades que discrepan no se arbitran solas, y elegir una seria
        inventar informacion. No-oficial contra no-oficial, lo mismo.
      - **`oficial` es la unica categoria que da autoridad**, no la base
        numerica de `confianza.yaml`. `tomtom` (0.60) le gana a `gremial`
        (0.50) en confianza y aun asi no es una autoridad vial: no cierra rutas
        ni publica partes, mide transito. Ordenar por base convertiria una
        diferencia de peso en una jerarquia que no existe.
      - **el lado propio se juzga por TODAS sus fuentes en disputa**, no par por
        par. Un evento que sostienen un medio Y Vialidad no es "el lado no
        oficial" aunque el medio aparezca en un par: la version oficial esta de
        este lado tambien.

    COMO SE SALE DE `dudoso`: por el mismo camino por el que se entra. Es un
    campo DERIVADO, igual que `confianza` y `contradicciones`, y lo escribe
    `recalcular_evento` con esos dos en el mismo UPDATE: si la contradiccion
    asimetrica ya no esta, la funcion devuelve `activo` y el evento vuelve. No
    hay ninguna transicion que solo entre. Nunca pisa `vencido` ni `desmentido`
    (ese es el veredicto humano y no se deriva de nada).

    El unico rezago posible es un evento que quedo `dudoso`, dejo de recibir
    observaciones y cuyo contradictor se vencio: nadie vuelve a llamar a
    `recalcular_evento` sobre el. Esta acotado y no es una trampa —
    `marcar_vencidos` lo cierra a las `horas_abandono_sin_reporte` como a
    cualquier evento vivo— y es el mismo rezago que ya tiene la penalidad de
    confianza, que tampoco se revisa cuando el otro lado muere. Corregirlo
    aparte obligaria a mover el estado sin mover `contradicciones` ni
    `confianza`, y esas tres cosas se escriben juntas justamente para que la
    fila nunca se contradiga a si misma.
    """
    if not pares:
        return "activo"
    mias = {p.get("categoria") for p in pares}
    ajenas = {p.get("categoria_contraria") for p in pares}
    if CATEGORIA_OFICIAL in ajenas and CATEGORIA_OFICIAL not in mias:
        return "dudoso"
    return "activo"


def probabilidad_de_ocurrencia(filas: list[dict], config: dict | None = None) -> float | None:
    """Probabilidad de que el hecho ocurra, si TODAS las fuentes la informan.

    Lee `observations.probabilidad_ocurrencia` (migracion 029), que es el campo
    con ese significado y nada mas. Antes se leia `confianza_extraccion`
    filtrando por la lista `fuentes_probabilidad_ocurrencia` del YAML: era un
    parche para no confundir dos magnitudes distintas metidas en la misma
    columna (probabilidad de que el hecho ocurra vs. seguridad del extractor de
    haber leido bien). Con un campo por significado el parche sobra: cualquier
    fuente nueva que publique una probabilidad la escribe donde corresponde y no
    hay que tocar ninguna lista.

    Reglas:
      - `NULL` significa "esta fuente no informa probabilidad". **NULL no es 0
        ni es 1**: es ausencia de dato.
      - si alguna fuente del evento NO la informa, devuelve `None` (el factor no
        se aplica): esa fuente afirma el hecho, y no corresponde descontarle
        probabilidad a algo que alguien reporta como ya ocurrido;
      - entre las que si la informan se toma la MAYOR (la lectura mas
        afirmativa) de la ultima observacion de cada fuente.

    `filas` son observaciones con `src_clave`, `creado_en` y
    `probabilidad_ocurrencia` (las que arma `recalcular_evento`).

    `config` ya no se usa (quedo por compatibilidad de firma con los llamadores;
    la decision dejo de depender de la configuracion).
    """
    if not filas:
        return None

    ultima_por_fuente: dict[str, dict] = {}
    for fila in sorted(filas, key=lambda f: (f.get("creado_en") is not None, f.get("creado_en"))):
        ultima_por_fuente[fila.get("src_clave")] = fila

    valores: list[float] = []
    for fila in ultima_por_fuente.values():
        probabilidad = fila.get("probabilidad_ocurrencia")
        if probabilidad is None:
            return None  # alguien afirma el hecho sin ponerle probabilidad
        valores.append(float(probabilidad))
    return max(valores) if valores else None


def probabilidad_consolidada(filas: list[dict]) -> float | None:
    """`events.probabilidad_ocurrencia`: maximo entre las observaciones que la
    informan. `None` si ninguna la informa.

    OJO, no confundir con `probabilidad_de_ocurrencia`, que es parecida pero
    responde otra pregunta y por eso tiene otra regla:

      - esta funcion consolida el CAMPO del evento: las observaciones que dejan
        `NULL` no votan (no arrastran el maximo hacia abajo) y el maximo gana
        porque la lectura mas afirmativa es la que manda. Es la semantica que
        documenta la migracion 029 y la que consume `core/probabilidad.py`.
      - `probabilidad_de_ocurrencia` decide si se aplica el FACTOR en la
        confianza, y ahi una sola fuente que no informa alcanza para no aplicar
        nada: si alguien afirma el hecho sin ponerle probabilidad, descontarle
        confianza al evento por la probabilidad que puso otro seria castigar al
        hecho por una informacion que nadie contradijo.
    """
    valores = [
        float(f["probabilidad_ocurrencia"])
        for f in filas
        if f.get("probabilidad_ocurrencia") is not None
    ]
    return max(valores) if valores else None


def _linaje_de_fila(fila: dict) -> object:
    """Identidad del TESTIGO detras de una observacion (no de la fuente).

    `sources.linaje_raiz` (migracion 067) es la clave de la fuente ORIGINAL de
    la informacion: una fuente propia apunta a su propia clave y un espejo
    apunta al origen. La query lo trae como `src_linaje`.

    El COALESCE contra `src_clave` / `src_id` NO es defensa contra un NULL en la
    base —la columna es `not null` y hay un trigger que la rellena con la propia
    clave— sino contra un llamador que arme las filas a mano sin ese campo
    (tests, y cualquier query futura que se olvide de sumar la columna). Ahi la
    regla vieja, una entrada por fuente, es el fallback correcto: no colapsa
    nada que no colapsara antes.
    """
    return fila.get("src_linaje") or fila.get("src_clave") or fila.get("src_id")


def confianza_de_filas(
    filas: list[dict],
    ahora: datetime,
    contradicha: bool,
    config: dict | None = None,
) -> float:
    """Confianza de un evento a partir de sus observaciones.

    Vive aparte porque tiene DOS llamadores que tienen que dar exactamente el
    mismo numero: `recalcular_evento` (cuando llega una observacion nueva) y
    `recalcular_confianzas_desactualizadas` (cuando lo unico que cambio es el
    reloj). Si cada uno armara el calculo por su cuenta, la penalidad por
    desactualizacion podria quedar aplicada con criterios distintos.

    `filas` son observaciones con `src_id`, `categoria_confianza`, `src_clave`,
    `src_linaje`, `creado_en` y `confianza_extraccion` (las que arma
    `recalcular_evento`).

    UNA ENTRADA POR LINAJE, NO POR `source_id` (migracion 067). El `+0.15` de
    `bonus_fuente_extra` paga CORROBORACION: dos testigos que miraron el mundo
    por separado y coinciden. Un medio que republica textualmente el parte de
    Vialidad no es un testigo nuevo, es el mismo testigo reimpreso, y contarlo
    inflaba la confianza del hecho sin que nadie hubiera agregado informacion.
    `sources.linaje_raiz` dice de quien es la informacion; dos fuentes con el
    mismo linaje colapsan en una sola entrada.

    Cuando dos filas del mismo linaje traen CATEGORIAS distintas (el caso real:
    `dvba` es `oficial` y `fadeeac`, que la republica, es `gremial`) se conserva
    la MAS FUERTE, o sea la de mayor base. Dos razones: colapsar no puede
    degradar lo que ya sabiamos —la version oficial del parte sigue estando— y
    quedarse con la primera fila haria que el resultado dependa del ORDER BY del
    llamador, que en `recalcular_confianzas_desactualizadas` ni siquiera ordena
    por categoria. Antes esto no importaba porque cada fuente aportaba su propia
    entrada y `calcular_confianza` se quedaba con el maximo igual.
    """
    cfg = config if config is not None else config_por_defecto()
    bases = cfg.get("base", {}) or {}

    def _base(categoria: str | None) -> float:
        return float(bases.get(categoria, 0.0))

    # una entrada por fuente independiente (no por observacion repetida, ni por
    # espejo de una fuente que ya esta contada)
    categoria_por_linaje: dict[object, str] = {}
    for fila in filas:
        linaje = _linaje_de_fila(fila)
        categoria = fila["categoria_confianza"]
        previa = categoria_por_linaje.get(linaje)
        if previa is None or _base(categoria) > _base(previa):
            categoria_por_linaje[linaje] = categoria
    categorias_unicas = list(categoria_por_linaje.values())

    return calcular_confianza(
        categorias_unicas,
        max(f["creado_en"] for f in filas),
        ahora,
        contradicha=contradicha,
        config=config,
        probabilidad_ocurrencia=probabilidad_de_ocurrencia(filas, config),
    )


def recalcular_confianzas_desactualizadas(cur, ahora: datetime | None = None) -> int:
    """Aplica la penalidad por evento desactualizado a los eventos que siguen
    activos. Devuelve cuantos cambiaron de confianza.

    El problema que resuelve: `calcular_confianza` descuenta
    `penalidad_desactualizado` cuando pasaron mas de `umbral_horas` sin
    novedades, pero la confianza SOLO se calculaba al consolidar una observacion
    nueva. Un evento que dejo de reportarse se quedaba con la confianza del dia
    que se reporto por ultima vez: la penalidad existia en el codigo y no
    existia en los datos. El unico termino de la formula que depende del reloj
    es ese, asi que alcanza con volver a calcular cuando el reloj avanza.

    Se engancha en `marcar_vencidos` (que ya recorre los eventos activos cada 30
    min desde el scheduler) en vez de crear un comando propio.

    Alcance deliberado:
      - solo eventos vivos (`activo` y `dudoso`). Un `vencido` ya no se cree ni
        se deja de creer: su confianza es el registro historico de cuanto le
        creimos mientras estaba vivo, y reescribirla despues solo agrega ruido.
        Un `dudoso` en cambio sigue vivo —esta en disputa con una autoridad,
        no cerrado— y tiene que envejecer como cualquier otro; excluirlo lo
        habria dejado congelado en la confianza del dia que se contradijo.
      - solo los que NO tienen ninguna observacion mas nueva que el umbral. Los
        demas ya tienen la confianza al dia (se recalculo al consolidar) y
        recalcularlos seria trabajo puro. Como el tiempo solo avanza, esto es
        idempotente: una vez penalizado sigue penalizado hasta que llegue una
        observacion nueva, que dispara `recalcular_evento`.
      - la contradiccion NO se vuelve a detectar (`detectar_contradicciones` es
        cara y nada cambio en las observaciones): se reusa lo que ya quedo
        guardado en `events.contradicciones`.
    """
    cfg = config_por_defecto()
    momento = ahora or datetime.now(timezone.utc)
    corte = momento - timedelta(hours=float(cfg.get("umbral_horas", 24)))

    cur.execute(
        """
        SELECT e.id AS event_id, e.confianza AS confianza_previa,
               e.contradicciones,
               o.creado_en, o.probabilidad_ocurrencia,
               s.id AS src_id, s.categoria_confianza, s.clave AS src_clave,
               COALESCE(s.linaje_raiz, s.clave) AS src_linaje
          FROM events e
          JOIN observations o ON o.event_id = e.id
          JOIN sources s ON s.id = o.source_id
         WHERE e.estado IN ('activo', 'dudoso')
           AND NOT EXISTS (
                SELECT 1 FROM observations o2
                 WHERE o2.event_id = e.id AND o2.creado_en >= %s
           )
         ORDER BY e.id
        """,
        (corte,),
    )

    por_evento: dict[int, list[dict]] = {}
    for fila in cur.fetchall():
        por_evento.setdefault(fila["event_id"], []).append(fila)

    cambiados = 0
    for event_id, filas in por_evento.items():
        previa = float(filas[0]["confianza_previa"] or 0.0)
        nueva = confianza_de_filas(
            filas, momento, contradicha=bool(filas[0]["contradicciones"]), config=cfg
        )
        if abs(nueva - previa) < 1e-6:
            continue
        cur.execute("UPDATE events SET confianza = %s WHERE id = %s", (nueva, event_id))
        cambiados += 1
        log.debug("evento %s: confianza %.4f -> %.4f por desactualizacion",
                  event_id, previa, nueva)

    return cambiados


def eliminar_eventos_huerfanos(cur, event_ids: list[int] | None = None) -> int:
    """Resuelve los eventos que quedaron sin ninguna observacion.

    Un evento huerfano es residuo tecnico de `cli.py reprocess`, que borra las
    observaciones de un crudo y deja el cascaron. Se resuelve de DOS formas
    distintas segun si alguien mas lo esta mirando:

    * **Se cierra (`vencido`) si tiene `amenaza_evidencia` apuntandolo.** Esa
      fila de evidencia dice "en el momento T inferimos esto a partir de este
      evento": borrar el evento pone su `event_id` en NULL (migracion 035) y la
      inferencia deja de ser auditable. Es exactamente lo que ya paso —
      **28.385 de 30.536 filas de `amenaza_evidencia` perdieron el enlace** — y
      es el activo mas caro del proyecto: sin ese enlace no hay calibracion, ni
      backtest, ni forma de decir "el 12 de agosto le dimos 0,8 a esto y no
      paso". Cerrarlo como vencido dice la verdad (ya nadie lo sostiene) sin
      romper la cadena.
    * **Se borra si no lo mira nadie.** Ahi si es basura pura: la evidencia de
      fondo sigue intacta en `raw_documents`, que es inmutable.

    Se INVIERTE la decision anterior, que borraba siempre. El motivo original
    del borrado indiscriminado esta escrito en el codigo viejo: se borraban
    porque "`cli.py stats` agrupa por dia, tipo y corredor sin filtrar
    `estado`". Es decir, se estaba pagando con la identidad de los eventos para
    no arreglar un `WHERE`. El `WHERE` se arreglo (ver `cmd_stats`), asi que
    cerrar como `vencido` ahora si alcanza y los cascarones no vuelven a
    contaminar ninguna tasa base.

    Devuelve cuantos eventos se resolvieron (cerrados + borrados).

    Con `event_ids` se limita a esos eventos (uso normal: los tocados por un
    reproceso, en la misma transaccion). Sin argumento barre toda la tabla.
    """
    if event_ids is not None and not event_ids:
        return 0

    filtro_ids = "AND e.id = ANY(%(ids)s)" if event_ids is not None else ""
    parametros = {"ids": list(event_ids)} if event_ids is not None else {}

    cur.execute(
        f"""
        UPDATE events e
           SET estado = 'vencido'
         WHERE e.estado <> 'vencido'
           {filtro_ids}
           AND NOT EXISTS (SELECT FROM eventos_unificados WHERE origen_id=e.id)
           AND NOT EXISTS (SELECT 1 FROM observations o WHERE o.event_id = e.id)
           AND EXISTS (SELECT 1 FROM amenaza_evidencia ae WHERE ae.event_id = e.id)
        """,
        parametros,
    )
    cerrados = cur.rowcount or 0

    cur.execute(
        f"""
        DELETE FROM events e
         WHERE true
           {filtro_ids}
           AND NOT EXISTS (SELECT FROM eventos_unificados WHERE origen_id=e.id OR destino_id=e.id)
           AND NOT EXISTS (SELECT FROM intervenciones_evento WHERE event_id=e.id)
           AND NOT EXISTS (SELECT 1 FROM observations o WHERE o.event_id = e.id)
           AND NOT EXISTS (SELECT 1 FROM amenaza_evidencia ae WHERE ae.event_id = e.id)
        """,
        parametros,
    )
    borrados = cur.rowcount or 0

    if cerrados:
        log.info("%d evento(s) huerfano(s) cerrados por tener evidencia colgada", cerrados)
    return cerrados + borrados


# --------------------------------------------------------------------------
# Cadencia de la fuente: la regla de "sin fin declarado y sin reportes" no es
# absoluta
# --------------------------------------------------------------------------
#
# `horas_vencimiento_sin_fin` (6 h) era un numero de reloj y no miraba cada
# cuanto publica la fuente que sostiene el evento. Para una fuente de SNAPSHOT
# —la que no publica "se levanto el corte" sino una foto de lo que sigue
# cortado— el silencio entre corridas NO es informacion: `snmf` corre cada
# 360 min, `dnv_obras` cada 240, `tomtom` cada 180 y ademas SOLO de 05 a 21.
# Con el umbral absoluto, una sola corrida salteada vencia todos sus eventos y
# la siguiente los reabria: 520 cambios de estado medidos en 188 eventos en
# 24 h (2026-08-18/19), 12 alertas CRITICAL falsas, y `tomtom` cerrando 29
# eventos cada madrugada porque sus 8 h fuera de ventana pasaban las 6.
#
# El umbral pasa a ser `GREATEST(piso, factor x cadencia)` medido en MINUTOS
# HABILES de la fuente (los que caen dentro de su `ventana_desde/hasta`), que
# es exactamente la cuenta que ya hace `cobertura_fuentes.atraso_habil_min`
# desde la migracion 073. La funcion `minutos_habiles(...)` vive en la base y
# se reusa desde aca en vez de reescribirla en Python: una segunda
# implementacion de la misma regla es una divergencia esperando pasar.
#
# ⚠️ Cerrar y reabrir tienen que usar LA MISMA VARA: si `marcar_vencidos` es mas
# generoso que `evidencia_sostiene_el_evento`, la guarda que impide reabrir un
# vencido bloquea eventos que la regla de cierre ya no habria cerrado. Por eso
# las dos funciones llaman a `_umbral_sin_fin_minutos` y a `_minutos_sin_reporte`.


def _umbral_sin_fin_minutos(frecuencia_minutos: Any, config: dict | None = None) -> float:
    """Minutos sin reporte que tolera un evento SIN fin declarado.

    `GREATEST(horas_vencimiento_sin_fin, factor_ciclos_sin_reporte x cadencia)`.
    Una fuente sin cadencia conocida (o de cadencia mas rapida que el piso) se
    queda con el piso de siempre, asi que esto nunca cierra ANTES que la regla
    vieja: solo espera mas donde esperar mas es lo correcto.
    """
    cfg = config if config is not None else config_por_defecto()
    piso = float(cfg.get("horas_vencimiento_sin_fin", 6)) * 60.0
    factor = float(cfg.get("factor_ciclos_sin_reporte", 2))
    try:
        cadencia = float(frecuencia_minutos) if frecuencia_minutos is not None else 0.0
    except (TypeError, ValueError):
        cadencia = 0.0
    return max(piso, factor * cadencia)


def _fuente_de_la_observacion(cur, obs: Any) -> dict | None:
    """Cadencia y ventana horaria de la fuente que publico esta observacion."""
    source_id = _leer(obs, "source_id")
    if cur is None or source_id is None:
        return None
    if isinstance(obs, dict) and {"frecuencia_minutos", "ventana_desde", "ventana_hasta"} <= obs.keys():
        return obs
    cur.execute(
        "SELECT frecuencia_minutos, ventana_desde, ventana_hasta FROM sources WHERE id = %s",
        (source_id,),
    )
    return cur.fetchone()


def _minutos_sin_reporte(cur, desde: datetime, hasta: datetime, fuente: dict | None) -> float:
    """Minutos entre `desde` y `hasta` **en los que a la fuente le tocaba correr**.

    Sin fuente conocida o sin ventana declarada es la resta de siempre; con
    ventana delega en `minutos_habiles(...)` (migracion 073), que es la misma
    funcion que usa `cobertura_fuentes`.
    """
    reloj = (hasta - desde).total_seconds() / 60.0
    if cur is None or not fuente or fuente.get("ventana_desde") is None:
        return reloj
    cur.execute(
        "SELECT minutos_habiles(%s, %s, %s, %s) AS minutos",
        (desde, hasta, fuente["ventana_desde"], fuente["ventana_hasta"]),
    )
    fila = cur.fetchone()
    return float(fila["minutos"]) if fila and fila["minutos"] is not None else reloj


def evidencia_sostiene_el_evento(
    obs: Any, ahora: datetime, config: dict | None = None, cur=None
) -> bool:
    """True si ESTA observacion, por si sola, dejaria el evento activo.

    Son las tres reglas de `marcar_vencidos` leidas al reves y aplicadas a una
    observacion en vez de a un evento: donde alla se mira
    `events.ultima_actualizacion`, aca se mira `observations.creado_en`, que
    desde el arreglo de `reprocesar_raw_document` es el momento en que
    REALMENTE leimos el documento (`raw_documents.capturado_en`) y no el del
    reproceso.

    Sirve para una sola pregunta, la de `_evento_por_clave_estable`: ¿esta
    evidencia alcanza para reabrir un evento vencido? El criterio es "si
    reabrirlo con esta evidencia, ¿`marcar_vencidos` lo volveria a cerrar en la
    proxima pasada?". Si la respuesta es si, reabrirlo no es una correccion
    sino un parpadeo: dos revisiones de ruido y un evento que el dashboard
    muestra vivo hasta la proxima corrida del scheduler. Vale igual en un
    reproceso que en una ingesta normal: `snmf` republica cada 6 h una ventana
    de 15 dias de incendios ya extinguidos, y ahi la llegada del documento
    tampoco es novedad sobre cada foco de adentro (medido: 382 cambios de
    estado en 42 eventos en 48 h, ver `_evento_por_clave_estable`).

    `cur` es opcional y sirve para una sola cosa: leer la CADENCIA y la ventana
    horaria de la fuente de la observacion, para que la regla 2 use el mismo
    umbral relativo que `marcar_vencidos` (ver `_umbral_sin_fin_minutos`). Sin
    `cur` se cae al piso absoluto de siempre, que es el comportamiento viejo.
    """
    if obs is None:
        return False
    cfg = config if config is not None else config_por_defecto()
    leida = _leer(obs, "creado_en")
    if leida is None:
        return False

    fin = _leer(obs, "vigencia_hasta")
    if fin is not None and fin < ahora:
        return False  # regla 1: la fuente dijo cuando termina y ya termino

    if fin is None:
        # Regla 2: sin fin declarado y sin reportes hace rato. "Hace rato" es
        # relativo a cada cuanto publica la fuente y descuenta las horas en que
        # no le tocaba correr — la MISMA vara que usa `marcar_vencidos` para
        # cerrarlo, o cerrar y reabrir dirian cosas distintas.
        fuente = _fuente_de_la_observacion(cur, obs)
        umbral = _umbral_sin_fin_minutos(
            (fuente or {}).get("frecuencia_minutos"), cfg
        )
        if leida < ahora and _minutos_sin_reporte(cur, leida, ahora, fuente) > umbral:
            return False

    horas_abandono = float(cfg.get("horas_abandono_sin_reporte", 48))
    ocurrido_desde = _leer(obs, "ocurrido_desde")
    if leida < ahora - timedelta(hours=horas_abandono) and (
        ocurrido_desde is None or ocurrido_desde <= ahora
    ):
        return False  # regla 3: abandonado (con la salvaguarda de ventana futura)

    return True


def _evento_por_clave_estable(cur, clave: str | None, obs: Any = None) -> dict | None:
    """Evento que ya tiene esta `clave_estable`, reabriendolo si estaba vencido.

    Reabrir es deliberado y es lo que sostiene la identidad. Si el hecho vuelve
    a reportarse con la misma llave, es EL MISMO hecho: crear un gemelo seria
    volver justo al problema que la clave resuelve. Y no se puede "crear un
    gemelo con la misma clave" de todos modos, porque la columna es UNIQUE.

    `desmentido` NO se reabre: ahi hubo un veredicto humano diciendo que el
    hecho es falso, y una observacion nueva no alcanza para revertirlo. El
    evento se reusa igual (la evidencia nueva se le cuelga y queda auditable),
    pero conserva su estado.

    **REPROCESO: reabrir aca resucitaba muertos.** Medido: `cli.py reprocess
    --raw-document 25` paso los eventos 182, 439 y 441 de `vencido` a `activo`,
    y quedo registrado en `event_revisiones` (revisiones 469-471, `motivo =
    'reproceso'`, `campos_cambiados = {estado}`). Nadie volvio a reportar esos
    cortes: volvimos a parsear un JSON del dia anterior. Un backtest habria
    contado tres cortes reabiertos que nunca se reabrieron.

    **Y una ingesta normal reabria SIEMPRE, sin condicion, y eso tambien era un
    bug.** El supuesto era "si el documento llega de nuevo, la llegada ES la
    novedad", y para una fuente que publica un hecho a la vez eso es cierto.
    Pero `snmf` republica cada 6 h una VENTANA RODANTE de 15 dias de incendios,
    y la mayoria de esos focos ya estan extinguidos (`fhfin` en el pasado): que
    el DOCUMENTO sea nuevo no dice nada sobre si un FOCO puntual adentro sigue
    activo. Medido en 48 h: 382 cambios de estado en 42 eventos, todos
    reabiertos por la sola llegada de la corrida siguiente y cerrados minutos
    despues por `marcar_vencidos` — flapping puro, sin ningun hecho nuevo en el
    mundo.

    La distincion no puede hacerse mirando si esto es o no un reproceso —el
    bug de `snmf` pasaba en ingesta normal— asi que en los dos casos se mira la
    EVIDENCIA: `evidencia_sostiene_el_evento` responde si esta observacion, con
    su `creado_en` real (= `now()` en ingesta normal, `raw_documents.
    capturado_en` en un reproceso, ver `runner.reprocesar_raw_document`),
    dejaria el evento activo segun las mismas reglas de `marcar_vencidos`. Si
    no, el evento se REUSA igual (la observacion se le cuelga, la identidad se
    mantiene, la evidencia queda auditable) pero **el estado no se toca**.
    """
    if not clave:
        return None
    cur.execute(
        """
        SELECT d.id, d.estado::text AS estado
          FROM events e LEFT JOIN eventos_unificados u ON u.origen_id=e.id
          JOIN events d ON d.id=coalesce(u.destino_id,e.id)
         WHERE e.clave_estable=%s
        """,
        (clave,),
    )
    fila = cur.fetchone()
    if fila is None:
        return None
    if fila["estado"] != "vencido":
        return fila

    if not evidencia_sostiene_el_evento(obs, datetime.now(timezone.utc), cur=cur):
        log.info(
            "el evento %s (clave %s) sigue vencido: la evidencia entrante no lo sostiene",
            fila["id"], clave,
        )
        return fila

    cur.execute("UPDATE events SET estado = 'activo' WHERE id = %s", (fila["id"],))
    log.info("evento %s reabierto por clave estable %s", fila["id"], clave)
    return fila


def _adoptar_clave_estable(cur, event_id: int, clave: str | None) -> None:
    """Le pone la clave a un evento que la dedup geometrica encontro sin ella.

    Pasa con los eventos creados antes de la migracion 038 y con los que se
    crearon a partir de una observacion sin llave (por ejemplo sin km) y despues
    recibieron una que si la tiene. Solo escribe si el evento no tenia clave:
    una clave asignada no se reescribe nunca, o dejaria de ser estable.

    El savepoint es por la carrera real: dos fuentes pueden consolidar en
    paralelo (el scheduler corre los jobs en hilos distintos) y la otra puede
    haber tomado esta clave entre el SELECT y el UPDATE. Si eso pasa, perder la
    adopcion es inocuo — el evento sigue funcionando por dedup geometrica —
    mientras que dejar reventar la transaccion tira la corrida entera.
    """
    if not clave:
        return
    try:
        with cur.connection.transaction():
            cur.execute(
                "UPDATE events SET clave_estable = %s WHERE id = %s AND clave_estable IS NULL",
                (clave, event_id),
            )
    except Exception:
        log.warning(
            "no se pudo adoptar la clave estable %s en el evento %s (la tomo otro)",
            clave, event_id,
        )


def consolidar_observacion(cur, obs_id: int) -> int:
    """Enlaza la observacion a un evento (o lo crea) y recalcula el evento.

    Orden de busqueda, de mas fuerte a mas debil:

    1. `clave_estable` — identidad guardada EN el evento. Va primera porque es
       la unica que sobrevive a que se borren todas las observaciones del
       evento, que es exactamente lo que hace `reprocesar_raw_document`.
    2. `buscar_evento_candidato` — la dedup de siempre (id_externo por JOIN,
       localidad de paso, ruta + km + vigencia). Sigue intacta: la clave suma un
       camino, no reemplaza ninguno.
    3. crear el evento, con su clave.
    """
    cur.execute(
        """
        SELECT o.*, s.categoria_confianza, s.clave AS src_clave
          FROM observations o
          JOIN sources s ON s.id = o.source_id
         WHERE o.id = %s
        """,
        (obs_id,),
    )
    obs = cur.fetchone()
    if obs is None:
        raise ValueError(f"No existe la observación {obs_id}")

    clave = clave_estable_de_observacion(obs)

    evento = _evento_por_clave_estable(cur, clave, obs)
    if evento is None:
        evento = buscar_evento_candidato(cur, obs)
        if evento is not None:
            _adoptar_clave_estable(cur, evento["id"], clave)

    if evento is None:
        # `ON CONFLICT` y no un SELECT previo: es el unico upsert atomico. Si
        # otra corrida en paralelo creo el evento con esta clave un instante
        # antes, esto se engancha a ese en vez de reventar por UNIQUE.
        cur.execute(
            """
            INSERT INTO events (tipo, ruta, clave_estable, primera_vez_visto, ultima_actualizacion)
            VALUES (%s::tipo_evento, %s, %s, now(), now())
            ON CONFLICT (clave_estable) DO UPDATE
                SET ultima_actualizacion = now()
            RETURNING id
            """,
            (obs["tipo"], normalizar_ruta(obs.get("ruta")), clave),
        )
        event_id = cur.fetchone()["id"]
    else:
        event_id = evento["id"]

    cur.execute("UPDATE observations SET event_id = %s WHERE id = %s", (event_id, obs_id))
    recalcular_evento(cur, event_id)
    completar_geom_derivada(cur, event_id)
    return event_id


def completar_geom_derivada(cur, event_id: int) -> bool:
    """Si el evento quedo sin `geom` pero tiene ruta + km, la deriva de `mojones_km`.

    Nunca pisa una geometria informada por la fuente: solo actua cuando `geom`
    es NULL. Cuando la completa marca `geom_derivada = true`, para que el mapa
    pueda distinguir una posicion informada de una deducida.
    """
    cur.execute(
        "SELECT ruta, km_desde, km_hasta, geom IS NULL AS sin_geom FROM events WHERE id = %s",
        (event_id,),
    )
    evento = cur.fetchone()
    if evento is None or not evento["sin_geom"]:
        return False
    if not evento["ruta"] or evento["km_desde"] is None:
        return False

    wkt = geom_por_ruta_km(cur, evento["ruta"], evento["km_desde"], evento["km_hasta"])
    if not wkt:
        log.info(
            "evento %s: %s km %s cae fuera del rango de mojones (o a mas de %s km "
            "del extremo): queda sin geom",
            event_id, evento["ruta"], evento["km_desde"], UMBRAL_MOJON_KM,
        )
        return False

    cur.execute(
        """
        UPDATE events
           SET geom = ST_GeogFromText('SRID=4326;' || %s),
               geom_derivada = true
         WHERE id = %s
        """,
        (wkt, event_id),
    )
    return True


def recalcular_evento(cur, event_id: int, propagar: bool = True) -> None:
    """Recalcula campos derivados del evento a partir de sus observaciones.

    Incluye la deteccion de contradicciones (`detectar_contradicciones`), que
    ademas de penalizar la `confianza` guarda el detalle en
    `events.contradicciones`. Como una contradiccion es simetrica, con
    `propagar=True` se recalcula tambien el evento del otro lado (una sola vez,
    sin recursion) para que ambos queden penalizados y no dependa de cual se
    haya consolidado ultimo.

    De la misma deteccion sale `estado` (`activo` / `dudoso`, ver
    `estado_por_contradiccion`): las tres cosas —contradicciones, confianza y
    estado— se derivan de la misma lectura y se escriben en el mismo UPDATE,
    asi que la fila nunca queda diciendo dos cosas distintas. La propagacion
    tambien alcanza al estado: el lado oficial se recalcula y se queda `activo`.
    """
    cur.execute(
        """
        SELECT o.*, s.categoria_confianza, s.id AS src_id, s.clave AS src_clave,
               COALESCE(s.linaje_raiz, s.clave) AS src_linaje
          FROM observations o
          JOIN sources s ON s.id = o.source_id
         WHERE o.event_id = %s
         ORDER BY (s.categoria_confianza = 'oficial') DESC, o.creado_en DESC
        """,
        (event_id,),
    )
    filas = cur.fetchall()
    if not filas:
        return

    # EXTENSION del evento: solo la ULTIMA observacion de cada (fuente,
    # id_externo), no la historia entera.
    #
    # `filas` trae TODAS las observaciones que alguna vez colgaron del evento, y
    # de ahi salian `km_desde`/`km_hasta` (min/max) y la union de geometrias.
    # Una fuente de snapshot reinserta el mismo hecho en cada corrida, asi que
    # la extension del evento crecia monotonamente con cada re-reporte aunque la
    # fuente hubiera achicado el tramo: el evento 63949 medía 618 km cuando su
    # ultima observacion medía 26. Lo que el evento ocupa HOY es lo que cada
    # fuente dice HOY de cada uno de sus hechos.
    #
    # ⚠️ Los EJES TEMPORALES y la confianza siguen leyendo `filas` completas, y
    # no es un descuido: `publicado_en` es el minimo (la primera vez que la
    # fuente lo publico) y `primera_vez_visto` tambien. Recortarlos a la ultima
    # observacion correria esas marcas hacia adelante y **destruiria la metrica
    # de anticipacion**, que es justo lo que el observatorio mide. La extension
    # es del presente; los ejes son historia.
    filas_extension = _ultima_por_id_externo(filas)

    source_ids = {f["src_id"] for f in filas}

    ahora = datetime.now(timezone.utc)
    ultima = max(f["creado_en"] for f in filas)
    contradicciones = detectar_contradicciones(cur, event_id)
    confianza = confianza_de_filas(filas, ahora, contradicha=bool(contradicciones))

    corredores = _corredores_del_evento(cur, event_id, filas)
    ejes = consolidar_ejes_temporales(filas)

    cur.execute(
        """
        UPDATE events SET
            tipo = %s::tipo_evento,
            ruta = %s,
            jurisdiccion = COALESCE(%s, jurisdiccion),
            km_desde = %s,
            km_hasta = %s,
            sentido = COALESCE(%s::sentido, sentido),
            localidad = COALESCE(%s, localidad),
            provincia = COALESCE(%s, provincia),
            causa = COALESCE(%s, causa),
            -- Restriccion vehicular estructurada (migracion 069). Mismo
            -- COALESCE que `causa`: la primera fuente que declara el dato lo
            -- fija y una fuente posterior que calla NO lo borra. Ojo con
            -- `restriccion_cadenas`: tiene tres estados y `_primero_no_nulo`
            -- respeta el `false` explicito (no lo confunde con "no dice nada").
            restriccion_tonelaje_max_kg = COALESCE(%s::integer, restriccion_tonelaje_max_kg),
            restriccion_cadenas = COALESCE(%s::boolean, restriccion_cadenas),
            restriccion_clase_vehiculo = COALESCE(
                %s::clase_vehiculo, restriccion_clase_vehiculo
            ),
            resumen = %s,
            -- DEPRECADOS: se siguen escribiendo solo para el dashboard.
            vigencia_desde = %s,
            vigencia_hasta = %s,
            ocurrido_desde = %s,
            ocurrido_hasta = %s,
            publicado_en = %s,
            naturaleza_ventana = %s::naturaleza_ventana,
            severidad = COALESCE(%s::severidad, severidad),
            confianza = %s,
            -- Magnitud DISTINTA de `confianza` (ver migracion 029): esto es la
            -- chance de que el hecho ocurra, no cuanto le creemos al reporte.
            probabilidad_ocurrencia = %s,
            contradicciones = %s::jsonb,
            -- Estado DERIVADO de la contradiccion (ver `estado_por_contradiccion`).
            -- El CASE es la guarda: esto solo se mueve entre `activo` y
            -- `dudoso`. Un `vencido` no se reabre desde aca (para eso esta
            -- `_evento_por_clave_estable`, que ademas mira si la evidencia lo
            -- sostiene) y un `desmentido` es veredicto humano: no se deriva.
            estado = CASE
                WHEN estado IN ('activo', 'dudoso') THEN %s::estado_evento
                ELSE estado
            END,
            cantidad_fuentes = %s,
            corredores = %s,
            -- Si ninguna observacion trae geometria, se conserva la que
            -- derivamos de `mojones_km` (ver `completar_geom_derivada`); si
            -- alguna la trae, la informada gana y deja de ser derivada.
            -- `DISTINCT ON (source_id, id_externo)`: la ULTIMA foto de cada
            -- hecho de cada fuente, no la union de todas las que hubo. Ver el
            -- comentario de `filas_extension` mas arriba. Una observacion sin
            -- `id_externo` es su propio grupo (no hay con que agruparla, y
            -- descartarla seria peor).
            geom = COALESCE(
                (
                    SELECT ST_Union(u.geom::geometry)::geography
                      FROM (
                        SELECT DISTINCT ON (o.source_id, COALESCE(o.id_externo, o.id::text))
                               o.geom
                          FROM observations o
                         WHERE o.event_id = %s AND o.geom IS NOT NULL
                         ORDER BY o.source_id,
                                  COALESCE(o.id_externo, o.id::text),
                                  o.creado_en DESC, o.id DESC
                      ) u
                ),
                CASE WHEN geom_derivada THEN geom END
            ),
            geom_derivada = geom_derivada AND NOT EXISTS (
                SELECT 1 FROM observations o
                 WHERE o.event_id = %s AND o.geom IS NOT NULL
            ),
            primera_vez_visto = LEAST(primera_vez_visto, %s),
            ultima_actualizacion = GREATEST(ultima_actualizacion, %s)
        WHERE id = %s
        """,
        (
            filas[0]["tipo"],
            normalizar_ruta(_primero_no_nulo(filas, "ruta")),
            _primero_no_nulo(filas, "jurisdiccion"),
            min(
                (f["km_desde"] for f in filas_extension if f["km_desde"] is not None),
                default=None,
            ),
            max(
                (f["km_hasta"] for f in filas_extension if f["km_hasta"] is not None),
                default=None,
            ),
            _primero_no_nulo(filas, "sentido"),
            _primero_no_nulo(filas, "localidad"),
            _primero_no_nulo(filas, "provincia"),
            _primero_no_nulo(filas, "causa"),
            _primero_no_nulo(filas, "restriccion_tonelaje_max_kg"),
            _primero_no_nulo(filas, "restriccion_cadenas"),
            _primero_no_nulo(filas, "restriccion_clase_vehiculo"),
            _resumen_preferido(filas),
            min((f["vigencia_desde"] for f in filas if f["vigencia_desde"] is not None), default=None),
            max((f["vigencia_hasta"] for f in filas if f["vigencia_hasta"] is not None), default=None),
            ejes["ocurrido_desde"],
            ejes["ocurrido_hasta"],
            ejes["publicado_en"],
            ejes["naturaleza_ventana"],
            # La MAS ALTA que alguna fuente sostiene hoy, no la mas reciente.
            # Ver `severidad_consolidada`.
            severidad_consolidada(filas_extension),
            confianza,
            probabilidad_consolidada(filas),
            json.dumps(contradicciones),
            estado_por_contradiccion(contradicciones),
            len(source_ids),
            corredores,
            event_id,
            event_id,
            min(f["creado_en"] for f in filas),
            ultima,
            event_id,
        ),
    )

    if propagar:
        for otro_id in sorted({p["evento_contrario"] for p in contradicciones} - {event_id}):
            recalcular_evento(cur, otro_id, propagar=False)


def _corredores_del_evento(cur, event_id: int, filas: list[dict]) -> list[str]:
    """Corredores por geometria; si no hay geom, por ruta declarada."""
    cur.execute(
        """
        SELECT ST_Y(ST_Centroid(geom::geometry)) AS lat,
               ST_X(ST_Centroid(geom::geometry)) AS lon
          FROM observations
         WHERE event_id = %s AND geom IS NOT NULL
        """,
        (event_id,),
    )
    ids: set[str] = set()
    for punto in cur.fetchall():
        if punto["lat"] is not None and punto["lon"] is not None:
            ids.update(corredores_para_punto(punto["lat"], punto["lon"]))

    if not ids:
        ruta = normalizar_ruta(_primero_no_nulo(filas, "ruta"))
        if ruta:
            cur.execute(
                "SELECT id FROM corredores WHERE activo AND %s = ANY(rutas)",
                (ruta,),
            )
            ids.update(f["id"] for f in cur.fetchall())
    return sorted(ids)


def marcar_vencidos(
    cur, ahora: datetime | None = None, event_ids: list[int] | None = None
) -> int:
    """Marca como vencidos los eventos con vigencia pasada o abandonados.

    `event_ids` acota TODO el barrido a esos eventos (cierre, penalidad por
    desactualizacion y huerfanos). Lo usa `cli.py pasos reparar-fusionados`, que
    crea eventos a partir de observaciones viejas y tiene que dejarlos en el
    estado que les corresponde sin pasar por encima del resto de la base.
    `None` (el caso del scheduler) es el barrido completo de siempre.

    Tres reglas, en orden de fuerza:

    1. **Fin declarado ya pasado** (`vigencia_hasta < ahora`). La fuente dijo
       cuando termina y ya termino.
    2. **Sin fin declarado y sin reportes** hace mas de lo que la CADENCIA de
       sus fuentes justifica: `GREATEST(horas_vencimiento_sin_fin,
       factor_ciclos_sin_reporte x max(frecuencia_minutos))`, contando solo los
       minutos en que a la fuente le tocaba correr (`ventana_desde/hasta`, via
       `minutos_habiles` de la migracion 073). No sabemos cuando termina y
       nadie lo vuelve a mencionar: se asume terminado.
    3. **Abandonado**: hace mas de `horas_abandono_sin_reporte` (48 h) que
       ninguna fuente lo menciona, aunque haya declarado un fin lejano.

    **Por que la regla 2 es relativa y no absoluta** (ver el bloque de
    `_umbral_sin_fin_minutos`): una fuente de snapshot no publica el cierre de
    un hecho, publica la foto de lo que sigue pasando, asi que entre corrida y
    corrida su silencio no dice nada. Con 6 h fijas, una sola corrida salteada
    vencia TODOS los eventos de `snmf` (360'), `dnv_obras` (240') o `tomtom`
    (180' y solo 05-21) y la siguiente los reabria — 520 cambios de estado en
    188 eventos en 24 h, 12 alertas CRITICAL falsas, y `tomtom` cerrando 29
    eventos todas las madrugadas porque sus 8 h fuera de ventana pasaban las 6.
    El piso de 6 h no se mueve: el umbral nuevo nunca cierra ANTES que el viejo.

    Cuando varias fuentes sostienen el mismo evento se toma la cadencia MAS
    LENTA (`max(frecuencia_minutos)`) y los minutos habiles de la fuente que
    menos oportunidad tuvo de correr (`min(minutos_habiles)`): cerrar exige que
    NINGUNA de las que lo sostienen lo haya vuelto a nombrar teniendo cuando
    hacerlo. Un evento sin observaciones (residuo de `reprocess`) no tiene
    cadencia que mirar y se sigue rigiendo por el piso absoluto.

    La regla 3 tapa un agujero real: la 2 solo miraba los eventos **sin**
    `vigencia_hasta`, asi que cualquier fuente que declarara un fin lejano
    dejaba el evento activo hasta esa fecha aunque no lo reportara nunca mas.
    Caso medido: el evento 981 (TomTom, `endTime` 2026-09-30) se quedaba activo
    un mes y medio con una sola observacion del 15 de agosto.

    Por que 48 h y no 24: la fuente mas lenta del sistema corre cada 720 min
    (`inundacion`, `fadeeac`, `dvba`), asi que 48 h son **cuatro ciclos
    completos** de la fuente mas lenta sin que el hecho reaparezca. Con 24 h
    serian dos, y alcanzaria una corrida fallida mas una lenta para cerrar un
    evento vigente. Ademas el runner **no** refresca una observacion cuando el
    documento vuelve identico (dedupea por `contenido_hash`), asi que
    `ultima_actualizacion` avanza mas lento que la frecuencia de la fuente y
    conviene ser generoso.

    **Salvaguarda imprescindible** (`ocurrido_desde <= ahora`): la regla 3 NO se
    aplica a un evento cuya ventana todavia no empezo. Un feriado anunciado con
    dos semanas de anticipacion se publica una vez y no se vuelve a publicar
    (el documento repetido ni siquiera genera observacion nueva): sin esta
    condicion lo cerrariamos **antes de que ocurra**, que es exactamente el
    hecho que el observatorio existe para anticipar. Hoy hay 63 eventos activos
    con la ventana en el futuro (8 `anunciada` + 55 `pronosticada`) que la regla
    cruda habria matado.

    Ademas aplica la penalidad por desactualizacion a los que siguen activos
    (`recalcular_confianzas_desactualizadas`). Va aca, y no en un comando
    propio, porque es el unico punto del pipeline que ya corre periodicamente
    recorriendo los eventos activos. El orden importa: primero se cierran los
    vencidos y despues se recalcula, asi no se gasta en eventos que acaban de
    morir. El contador de confianzas recalculadas NO se suma al valor devuelto
    (que significa "eventos cerrados"): se loguea aparte.
    """
    cfg = config_por_defecto()
    horas = float(cfg.get("horas_vencimiento_sin_fin", 6))
    factor = float(cfg.get("factor_ciclos_sin_reporte", 2))
    horas_abandono = int(cfg.get("horas_abandono_sin_reporte", 48))
    momento = ahora or datetime.now(timezone.utc)
    corte = momento - timedelta(hours=horas)
    corte_abandono = momento - timedelta(hours=horas_abandono)

    filtro_ids = "AND e.id = ANY(%(event_ids)s)" if event_ids is not None else ""

    cur.execute(
        f"""
        UPDATE events e
           SET estado = 'vencido'
         -- `dudoso` entra igual que `activo`: es un evento VIVO (con una
         -- autoridad que lo contradice, ver `estado_por_contradiccion`), no un
         -- evento cerrado. Dejarlo fuera lo volvia inmortal: ninguna de las
         -- tres reglas de abajo lo alcanzaba y se quedaba en el dashboard para
         -- siempre. Un estado del que no se puede salir es una trampa.
         WHERE e.estado IN ('activo', 'dudoso')
           {filtro_ids}
           AND (
                (e.vigencia_hasta IS NOT NULL AND e.vigencia_hasta < %(momento)s)
             OR (e.vigencia_hasta IS NULL AND (
                    -- REGLA 2, relativa a la cadencia de las fuentes que lo
                    -- sostienen y contando solo el tiempo en que a cada una le
                    -- tocaba correr (`minutos_habiles`, migracion 073).
                    -- `min(...)` sobre los habiles y `max(...)` sobre la
                    -- cadencia: cerrar exige que la fuente MAS LENTA y la que
                    -- MENOS oportunidad tuvo de correr tampoco lo hayan vuelto
                    -- a nombrar.
                    (SELECT min(minutos_habiles(
                                e.ultima_actualizacion, %(momento)s,
                                s.ventana_desde, s.ventana_hasta))
                          > greatest(
                                %(piso_min)s::numeric,
                                %(factor)s::numeric
                                    * coalesce(max(s.frecuencia_minutos), 0))
                       FROM observations o
                       JOIN sources s ON s.id = o.source_id
                      WHERE o.event_id = e.id) IS TRUE
                 -- Sin observaciones no hay cadencia que mirar (residuo de
                 -- `reprocess`, ver `eliminar_eventos_huerfanos`): piso viejo.
                 OR (NOT EXISTS (SELECT 1 FROM observations o WHERE o.event_id = e.id)
                     AND e.ultima_actualizacion < %(corte)s)
                ))
             OR (
                    e.ultima_actualizacion < %(corte_abandono)s
                AND (e.ocurrido_desde IS NULL OR e.ocurrido_desde <= %(momento)s)
                )
           )
        """,
        {
            "momento": momento,
            "corte": corte,
            "corte_abandono": corte_abandono,
            "piso_min": horas * 60.0,
            "factor": factor,
            "event_ids": event_ids,
        },
    )
    vencidos = cur.rowcount or 0

    if event_ids is None:
        recalculados = recalcular_confianzas_desactualizadas(cur, momento)
        if recalculados:
            log.info("confianza recalculada por desactualizacion en %d evento(s)", recalculados)

    # Eventos que quedaron sin ninguna observacion (p.ej. tras `reprocess`): se
    # cierran si alguna `amenaza_evidencia` los apunta y se borran solo si no
    # los mira nadie. Ver `eliminar_eventos_huerfanos`.
    return vencidos + eliminar_eventos_huerfanos(cur, event_ids)


def reafirmar_eventos_del_crudo(cur, raw_document_id: int, excluir: list[int] | None = None) -> int:
    """Un documento que vuelve idéntico es la fuente diciendo lo mismo otra vez:
    los eventos que sostiene siguen vigentes. Adelanta `ultima_actualizacion`
    (que el trigger de `event_revisiones` excluye a propósito, migración 053) y
    nada más: `observations.creado_en` no se toca, así que la confianza no gana
    frescura. Devuelve cuántos tocó.

    **También revive un `vencido`, y esa parte se agregó midiendo una pérdida
    permanente.** Hasta el 2026-08-20 el `WHERE` era `estado IN ('activo',
    'dudoso')` y nada más, lo que abría un agujero sin salida para cualquier
    fuente de snapshot: si el scheduler se saltea corridas y el evento vence
    mientras tanto, el documento que vuelve idéntico ya no lo alcanza —y como
    el snapshot no cambia, ese documento **nunca va a volver a ser nuevo**, así
    que el evento queda muerto para siempre. Medido: `siname_eventos` corrió ok
    a las 20:04 del 19/8, falló a las 21:05, y no volvió a correr hasta las
    07:11; los eventos vencieron a las 06:56 y a las 07:11 llegó el mismo
    documento y los salteó. Cuatro hechos que el portal daba ACTIVOS —dos
    nevadas intensas (Neuquén y Río Negro), una crecida (Misiones) y un
    accidente vial (Buenos Aires)— quedaron en `vencido` sin forma de volver.

    **Por qué revivir no reabre lo que `_evento_por_clave_estable` protege.**
    El caso `snmf` —382 cambios de estado falsos en 42 eventos en 48 h por
    republicar una ventana rodante de incendios ya extinguidos— lo frena la
    MISMA función que allá: `evidencia_sostiene_el_evento`. La diferencia es
    UNA y está escrita abajo: se evalúa con `creado_en = ahora`, porque la
    llegada del documento repetido ES el reporte nuevo. Así la regla 1 (la
    fuente declaró un fin y ya pasó) sigue bloqueando —que es exactamente lo
    que mata al foco extinguido— y las reglas 2 y 3, que miden cuánto hace que
    no sabemos nada, dejan de aplicar: acabamos de saber.
    """
    # LOCK ACOTADO, PORQUE ESTO ES CONTABILIDAD Y NO EVIDENCIA.
    #
    # Este UPDATE dispara `tr_events_revision`, y esa funcion abre con
    # `SELECT ... FOR UPDATE` sobre la revision abierta del evento
    # (053_event_revisiones.sql:317) ANTES de saber si hay algo que escribir.
    # O sea que un update que solo adelanta `ultima_actualizacion` —campo que el
    # trigger excluye a proposito de los cambios significativos— igual pide el
    # lock. Con dos fuentes corriendo a la vez sobre eventos compartidos (pasos_ar
    # y pasos_gna sobre Cristo Redentor, rutas_ra y vialidad_nacional sobre las
    # nacionales), una espera a la otra; y como la unica cota era el
    # `statement_timeout` de 30 s, la corrida entera moria en `parcial`. Medido
    # el 2026-08-21: **17 corridas degradadas en 24 h**, repartidas entre
    # vialidad_nacional, rutas_ra, siname_eventos, pasos_ar, cordoba y
    # santa_cruz. Y un `parcial` NO cierra por ausencia (guarda 1 de
    # `cerrar_ausentes_del_snapshot`), asi que la espera se cobraba ademas el
    # mecanismo que mantiene el tablero al dia.
    #
    # Que se hace: se le pone al lock una cota propia y CORTA. Si no se consigue
    # en ese tiempo, se saltea la reafirmacion y se sigue. Es seguro porque lo
    # que se pierde es una marca de bookkeeping —`ultima_actualizacion` queda
    # atrasada un ciclo— y no un hecho: la evidencia ya esta en `raw_documents`,
    # y el proximo documento repetido la adelanta igual. Perder eso es mucho
    # mas barato que perder la corrida.
    #
    # Lo que esto NO hace: eliminar la contencion. La causa de fondo es que el
    # trigger pide el lock antes de saber si va a escribir; arreglarlo ahi
    # requiere tocar `event_revision_registrar`, y el latido depende de que el
    # trigger dispare tambien cuando no cambio nada. Queda en
    # `docs/salud-2026-08-21.md`.
    cur.execute("SAVEPOINT reafirmacion")
    # `SET LOCAL` no acepta parametros ligados: el valor se interpola, y por eso
    # la constante es un literal fijo del modulo y no algo que venga de afuera.
    cur.execute(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT_REAFIRMACION}'")
    try:
        cur.execute("""
            UPDATE events e SET ultima_actualizacion = now()
              FROM observations o
             WHERE o.raw_document_id = %s AND o.event_id = e.id
               AND NOT (e.id = ANY(%s::bigint[]))
               AND e.estado IN ('activo', 'dudoso')
        """, (raw_document_id, excluir or []))
        tocados = cur.rowcount or 0
        cur.execute("RELEASE SAVEPOINT reafirmacion")
    except psycopg.errors.LockNotAvailable:
        cur.execute("ROLLBACK TO SAVEPOINT reafirmacion")
        cur.execute("RELEASE SAVEPOINT reafirmacion")
        log.warning(
            "crudo %s: otra corrida tiene tomados los eventos; se saltea la "
            "reafirmacion de `ultima_actualizacion` (la evidencia no se pierde, "
            "el proximo documento repetido la adelanta).",
            raw_document_id,
        )
        tocados = 0

    ahora = datetime.now(timezone.utc)
    cur.execute("""
        SELECT o.id, o.event_id, o.source_id, o.vigencia_hasta, o.ocurrido_desde
          FROM observations o
          JOIN events e ON e.id = o.event_id
         WHERE o.raw_document_id = %s AND e.estado = 'vencido'
           AND NOT (e.id = ANY(%s::bigint[]))
    """, (raw_document_id, excluir or []))
    candidatos = cur.fetchall()
    revividos: list[int] = []
    for obs in candidatos:
        # `creado_en = ahora` a propósito: ver el docstring. El documento acaba
        # de llegar; lo que se pregunta es si la fuente, republicando esto hoy,
        # dejaría el evento activo.
        evidencia = {
            "creado_en": ahora,
            "source_id": obs["source_id"],
            "vigencia_hasta": obs["vigencia_hasta"],
            "ocurrido_desde": obs["ocurrido_desde"],
        }
        if evidencia_sostiene_el_evento(evidencia, ahora, cur=cur):
            revividos.append(obs["event_id"])

    if revividos:
        cur.execute("""
            UPDATE events SET estado = 'activo', ultima_actualizacion = now()
             WHERE id = ANY(%s) AND estado = 'vencido'
        """, (sorted(set(revividos)),))
        log.info(
            "crudo %d repetido: %d evento(s) vencidos reabiertos porque la fuente "
            "los sigue publicando: %s",
            raw_document_id, cur.rowcount or 0, sorted(set(revividos)),
        )
        tocados += cur.rowcount or 0

    return tocados


# --------------------------------------------------------------------------
# Cierre por ausencia en el snapshot
# --------------------------------------------------------------------------

SQL_CERRAR_AUSENTES = """
WITH sostenidos AS (
    -- Qué eventos sostiene ESTA fuente, y con qué ids externos.
    SELECT o.event_id, array_agg(DISTINCT o.id_externo) AS ids
      FROM observations o
     WHERE o.source_id = %(source_id)s
       AND o.id_externo IS NOT NULL
     GROUP BY o.event_id
),
ausentes AS (
    -- Ninguno de sus ids sigue en el snapshot de esta corrida.
    SELECT event_id FROM sostenidos
     WHERE NOT (ids && %(vistos)s::text[])
),
solos AS (
    -- Y nadie más lo sostiene: si otra fuente todavía lo afirma, no es nuestro
    -- silencio el que decide. Ese caso lo resuelve la contradicción o el
    -- vencimiento por cadencia, no este cierre.
    SELECT a.event_id
      FROM ausentes a
     WHERE NOT EXISTS (
        SELECT 1 FROM observations o2
         WHERE o2.event_id = a.event_id AND o2.source_id <> %(source_id)s
     )
)
UPDATE events e
   SET estado = 'vencido',
       ocurrido_hasta = LEAST(e.ocurrido_hasta, GREATEST(now(), e.ocurrido_desde)),
       vigencia_hasta = LEAST(e.vigencia_hasta, GREATEST(now(), e.ocurrido_desde)),
       ultima_actualizacion = now()
 WHERE e.id IN (SELECT event_id FROM solos)
   AND e.estado IN ('activo', 'dudoso')
   -- Salvaguarda innegociable, la misma de `marcar_vencidos`: no se cierra lo
   -- que todavía no ocurrió, o se borrarían los anuncios y pronósticos que
   -- sostienen toda la métrica de anticipación.
   AND (e.ocurrido_desde IS NULL OR e.ocurrido_desde <= now())
RETURNING e.id, e.clave_estable
"""


def cerrar_ausentes_del_snapshot(cur, *, source_id: int, ids_vistos: set[str]) -> list[int]:
    """Cierra los eventos de una fuente de snapshot que dejaron de estar en él.

    QUÉ ES UN SNAPSHOT Y POR QUÉ ESTO VIVE ACÁ Y NO EN CADA FUENTE
    --------------------------------------------------------------
    Una fuente de snapshot publica, en cada corrida, el ESTADO COMPLETO del
    mundo que cubre: los 98 pasos de Gendarmería, los tramos con estado de
    `Rutas_RA`, las 168 zonas del SMN. En una fuente así, **un hecho que estaba
    y ya no está terminó**, y la ausencia es tan informativa como la presencia.

    Hasta el 2026-08-20 eso lo implementaba a mano cada fuente que se acordó
    (`smn_alertas.cerrar_levantadas`, `shn`, `dnv_obras`), y las que no se
    acordaron goteaban en silencio. Medido contra el portal en vivo ese día:
    **29 pasos fronterizos que Gendarmería daba `abierto` figuraban como
    `frontera_cerrada` activos**, con hasta 4 h 12 min de atraso, y el único
    que los cerraba era `marcar_vencidos` con su regla de 6 h. No era un caso
    puntual: pasaba **cada vez que un paso reabría**. Por eso la regla subió al
    runner y ahora se DECLARA (`FuenteBase.es_snapshot`) en vez de escribirse.

    LAS TRES GUARDAS, Y POR QUÉ NINGUNA ES OPCIONAL
    -----------------------------------------------
    1. **Sólo con la corrida en `ok`.** Un `parcial` o un `error` no prueban
       ausencia: prueban que no pudimos mirar. Lo decide el runner.
    2. **`ids_vistos` vacío no cierra nada.** Es la generalización de la
       "guarda de servidor caído" de `smn_alertas`: un snapshot que vuelve
       vacío es indistinguible de un mundo sin novedades, y confundirlos borra
       el tablero entero de un saque. Se paga con que un mundo genuinamente sin
       novedades cae al vencimiento por cadencia, que es la falla segura.
    3. **No se cierra lo que otra fuente todavía sostiene.** Si GNA calla pero
       Vialidad de Chile sigue diciendo que el paso está cerrado, el hecho no
       terminó: terminó lo que nosotros vemos por un canal.

    LO QUE **NO** PUEDE DECLARARSE COMO SNAPSHOT
    --------------------------------------------
    Una fuente con VENTANA TEMPORAL. `siname_eventos` y `snmf` bajan los
    últimos 30 días del formulario: un hecho que sale de esa ventana está
    ausente sin haber terminado, y cerrarlo sería leer el borde de la consulta
    como un final. Para esas fuentes el arreglo es el otro
    (`reafirmar_eventos_del_crudo`), no éste.

    Devuelve los ids cerrados.
    """
    if not ids_vistos:
        return []
    cur.execute(SQL_CERRAR_AUSENTES, {
        "source_id": source_id,
        "vistos": sorted(ids_vistos),
    })
    filas = cur.fetchall()
    if filas:
        log.info(
            "snapshot: %d evento(s) cerrados porque la fuente dejó de publicarlos: %s",
            len(filas), sorted(f["clave_estable"] or str(f["id"]) for f in filas),
        )
    return [f["id"] for f in filas]
