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
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from core.confianza import calcular_confianza, config_por_defecto
from core.geo import (
    UMBRAL_MOJON_KM,
    corredores_para_punto,
    geom_por_ruta_km,
    normalizar_ruta,
)

log = logging.getLogger(__name__)

CATEGORIA_OFICIAL = "oficial"

# Tipos que describen un LUGAR (un paso fronterizo) y no un tramo de ruta: se
# deduplican por `localidad` normalizada. Ver el docstring del modulo.
TIPOS_POR_LOCALIDAD = frozenset({"frontera_cerrada", "frontera_demora"})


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


def son_mismo_evento(a: Any, b: Any, tolerancia_km: float = 15.0) -> bool:
    """True si `a` y `b` describen el mismo hecho vial."""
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

    km_a, km_b = _rango_km(a), _rango_km(b)
    if km_a is None or km_b is None:
        prov_a = _normalizar_texto(_leer(a, "provincia"))
        prov_b = _normalizar_texto(_leer(b, "provincia"))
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

    cur.execute(
        """
        SELECT id, tipo, ruta, km_desde, km_hasta, provincia, localidad,
               vigencia_desde, vigencia_hasta, primera_vez_visto, estado
          FROM events
         WHERE estado IN ('activo', 'dudoso')
           AND ruta = %s
           AND tipo = %s::tipo_evento
         ORDER BY ultima_actualizacion DESC
        """,
        (ruta, str(tipo)),
    )
    for candidato in cur.fetchall():
        if son_mismo_evento(candidato, obs, tol):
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


def consolidar_observacion(cur, obs_id: int) -> int:
    """Enlaza la observacion a un evento (o lo crea) y recalcula el evento."""
    cur.execute(
        """
        SELECT o.*, s.categoria_confianza
          FROM observations o
          JOIN sources s ON s.id = o.source_id
         WHERE o.id = %s
        """,
        (obs_id,),
    )
    obs = cur.fetchone()
    if obs is None:
        raise ValueError(f"No existe la observación {obs_id}")

    evento = buscar_evento_candidato(cur, obs)
    if evento is None:
        cur.execute(
            """
            INSERT INTO events (tipo, ruta, primera_vez_visto, ultima_actualizacion)
            VALUES (%s::tipo_evento, %s, now(), now())
            RETURNING id
            """,
            (obs["tipo"], normalizar_ruta(obs.get("ruta"))),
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


def recalcular_evento(cur, event_id: int) -> None:
    """Recalcula campos derivados del evento a partir de sus observaciones."""
    cur.execute(
        """
        SELECT o.*, s.categoria_confianza, s.id AS src_id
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

    source_ids = {f["src_id"] for f in filas}
    # una entrada por fuente independiente (no por observacion repetida)
    categorias_unicas: list[str] = []
    vistos: set[int] = set()
    for fila in filas:
        if fila["src_id"] not in vistos:
            vistos.add(fila["src_id"])
            categorias_unicas.append(fila["categoria_confianza"])

    ahora = datetime.now(timezone.utc)
    ultima = max(f["creado_en"] for f in filas)
    confianza = calcular_confianza(categorias_unicas, ultima, ahora, contradicha=False)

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
            cantidad_fuentes = %s,
            corredores = %s,
            -- Si ninguna observacion trae geometria, se conserva la que
            -- derivamos de `mojones_km` (ver `completar_geom_derivada`); si
            -- alguna la trae, la informada gana y deja de ser derivada.
            geom = COALESCE(
                (
                    SELECT ST_Union(o.geom::geometry)::geography
                      FROM observations o
                     WHERE o.event_id = %s AND o.geom IS NOT NULL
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
            min((f["km_desde"] for f in filas if f["km_desde"] is not None), default=None),
            max((f["km_hasta"] for f in filas if f["km_hasta"] is not None), default=None),
            _primero_no_nulo(filas, "sentido"),
            _primero_no_nulo(filas, "localidad"),
            _primero_no_nulo(filas, "provincia"),
            _primero_no_nulo(filas, "causa"),
            _resumen_preferido(filas),
            min((f["vigencia_desde"] for f in filas if f["vigencia_desde"] is not None), default=None),
            max((f["vigencia_hasta"] for f in filas if f["vigencia_hasta"] is not None), default=None),
            ejes["ocurrido_desde"],
            ejes["ocurrido_hasta"],
            ejes["publicado_en"],
            ejes["naturaleza_ventana"],
            _primero_no_nulo(filas, "severidad"),
            confianza,
            len(source_ids),
            corredores,
            event_id,
            event_id,
            min(f["creado_en"] for f in filas),
            ultima,
            event_id,
        ),
    )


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


def marcar_vencidos(cur, ahora: datetime | None = None) -> int:
    """Marca como vencidos los eventos con vigencia pasada o sin reportes."""
    cfg = config_por_defecto()
    horas = int(cfg.get("horas_vencimiento_sin_fin", 6))
    momento = ahora or datetime.now(timezone.utc)
    corte = momento - timedelta(hours=horas)

    cur.execute(
        """
        UPDATE events
           SET estado = 'vencido'
         WHERE estado = 'activo'
           AND (
                (vigencia_hasta IS NOT NULL AND vigencia_hasta < %s)
             OR (vigencia_hasta IS NULL AND ultima_actualizacion < %s)
           )
        """,
        (momento, corte),
    )
    vencidos = cur.rowcount or 0

    # Eventos que quedaron sin ninguna observacion (p.ej. tras `reprocess` con un
    # prompt o una regla mejor): no se borran nunca, pero se cierran para que no
    # ensucien el feed. `cantidad_fuentes` refleja que ya no los sostiene nadie.
    cur.execute(
        """
        UPDATE events e
           SET estado = 'vencido',
               cantidad_fuentes = 0,
               notas_revision = coalesce(e.notas_revision || ' | ', '')
                                || 'Cerrado automaticamente: quedo sin observaciones.'
         WHERE e.estado <> 'vencido'
           AND NOT EXISTS (SELECT 1 FROM observations o WHERE o.event_id = e.id)
        """
    )
    return vencidos + (cur.rowcount or 0)
