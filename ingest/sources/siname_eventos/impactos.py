"""CAPA 2 de `siname_eventos`: histórico del Formulario de Eventos SINAME v2
-> verdad de campo en `impactos` (migración 043; ver CLAUDE.md: "el catálogo
que vincula magnitud con consecuencia; es lo único que no se puede recuperar
después y sin él no hay calibración posible").

Esto NO es la fuente programada (`fuente.py`, capa 1: hecho reportado, corre
cada `frecuencia_minutos` del scheduler sobre eventos EN CURSO). Esto es un
backfill puntual: se le pasa una ventana `[desde, hasta]`, recorre los
eventos de Transporte YA CERRADOS de esa ventana (`fhinicio` Y `fhfin`
presentes -- un evento todavía abierto no tiene una consecuencia asentada
para calibrar nada) y los ubica en tramos de `red_vial` con la MISMA lógica
geométrica que `evento_tramo` (migración 074): `ST_DWithin` sobre
`geography` con el radio de `reglas_probabilidad.yaml: matching.radio_geom_m`
(no se reimplementa el número, se lee con `core.probabilidad.cargar_reglas`).
No se reutiliza la tabla `evento_tramo` en sí porque esa tabla es
específicamente evento<->tramo de `events`, y un feature histórico del
SINAME no es (necesariamente) un `events.id` nuestro: son universos
distintos con la misma regla espacial.

`--dry-run` (default) sólo CUENTA: no escribe nada. Se corre en dos pasos a
propósito (contar primero, escribir después con `dry_run=False`) porque
`impactos` es, por diseño, la tabla que NO se puede reconstruir si se ensucia.

---------------------------------------------------------------------------
UNA DECISIÓN DE MODELADO QUE QUEDA A CRITERIO DEL USUARIO (⚑)
---------------------------------------------------------------------------
   (La otra, `origen`, se resolvió el 2026-08-22: ver abajo.)

RESUELTO — `origen = 'parte_oficial'` (migración 133, 2026-08-22).
   Un parte de Defensa Civil / GNA / Bomberos cargado A MANO en un formulario
   oficial no encajaba en ninguno de los tres valores originales del enum
   (`automatico | corroborado | manual`): nadie DEL OBSERVATORIO lo
   "corroboró" -- ese verbo significa "un humano de acá revisó una fila
   automática y la firmó" -- pero tampoco es una derivación automática de una
   medición nuestra. Se implementaba con `corroborado` por instrucción
   explícita de un handoff previo, como solución provisoria.
   Hoy escribe **`parte_oficial`** (`verificado_por='siname_formulario'`,
   `verificado_en=fhinicio`, que satisface el CHECK
   `impactos_corroborado_firmado`, extendido por la 133 para exigir firma
   también a este valor).
   POR QUÉ IMPORTA: son las dos únicas poblaciones de etiquetas NO circulares
   que tiene el proyecto (medido el 2026-08-22: 4.636 de 4.843 "aciertos" del
   backtest son circulares), y mezclarlas impide medir por separado cuánto
   vale el testimonio de un tercero contra el de nuestra propia revisión.
   ⚠️ Las filas escritas ANTES de esta migración siguen en `corroborado`: no se
   reclasificaron, porque mover verdad de campo "porque tiene sentido" es justo
   lo que esta tabla no tolera.
   NOTA sobre el número: este docstring decía que la alternativa estaba
   "reservada como migración 092". Era falso y contradecía a
   `db/migrations/NUMEROS_RESERVADOS.md`, que declara el 092 libre (se había
   reservado para `incidentes_drift`, resuelto como vista en la 084). Se hizo
   en la **133** y el 092 sigue libre.

1. `fenomeno = 'vial'`. La columna es `text` libre (no enum), pero el set
   documentado hasta hoy en `core/impactos.py` es meteorológico (`lluvia |
   rafaga | nieve | visibilidad | temperatura_min | sin_medicion`) porque
   TODA fila de `impactos` nacía de cruzar una MAGNITUD medida contra una
   CONSECUENCIA. Este importador no mide nada -- el SINAME reporta la
   consecuencia DIRECTAMENTE (un accidente, un colapso de calzada), sin
   magnitud meteorológica de por medio: `magnitud`/`magnitud_unidad` quedan
   en NULL a propósito (el CHECK `impactos_magnitud_con_unidad` lo permite).
   Ningún valor del set actual describe "consecuencia sin magnitud medida"
   sin mentir, así que se usa `'vial'`, un valor NUEVO y aditivo (no
   requiere migración porque la columna no es enum). Es una decisión de
   modelado, no una corrección de bug: el usuario tiene que confirmarla o
   proponer otra.

---------------------------------------------------------------------------
Deduplicación: NO hay un índice único hecho a medida para este caso
---------------------------------------------------------------------------
`impactos_unico_sin_hecho` (migración 043) ya es `UNIQUE (tramo_id, fenomeno,
desde) WHERE hecho_id IS NULL`, y nuestras filas caen exactamente ahí
(`hecho_id` va siempre en NULL: no hay un `events.id` propio al que
enlazarlas). Agregar un índice a medida de `(tramo_id, desde, magnitud_fuente,
detalle->>'id_evento')` -- la clave que pide el handoff -- requeriría una
migración nueva, y no hay número asignado para eso (091 es sólo para el alta
de la fuente). Se resuelve en dos capas, sin tocar el esquema:

1. **Chequeo lógico por la clave pedida** (`tramo_id, desde, magnitud_fuente,
   detalle->>'id_evento'`), con un `SELECT` antes de insertar: es lo que hace
   que dos corridas del backfill sobre la MISMA ventana no dupliquen el MISMO
   evento SINAME.
2. **Red de seguridad contra el índice que YA existe**
   (`impactos_unico_sin_hecho`, más angosto: `(tramo_id, fenomeno, desde)` sin
   `magnitud_fuente` ni `id_evento`): el `INSERT` lleva
   `ON CONFLICT (tramo_id, fenomeno, desde) WHERE hecho_id IS NULL DO
   NOTHING` para que una colisión con esa clave más angosta (dos eventos
   SINAME distintos que matchean el mismo tramo al mismo `fhinicio` exacto, o
   cualquier otra fila `fenomeno='vial'` que ya exista ahí) no reviente la
   transacción con `UniqueViolation`. Se cuenta aparte
   (`resumen["colision_indice_existente"]`) para que quede visible si pasa,
   en vez de esconderse detrás de un `duplicados` que en realidad mide otra
   cosa.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

from core.probabilidad import cargar_reglas
from sources.siname.cliente import ClienteSiname, consultar_geojson
from sources.snmf.incendios import hay_dano_vial

from .fuente import CAMPOS, URL_CAPA, _plano, descripcion_de, punto_de

log = logging.getLogger(__name__)

RADIO_M_DEFAULT = 2000

# Mismos dos subtipos que `fuente.MAPEO_NIVEL2_TIPO` marca como corte vial
# inequívoco. No se reutiliza esa constante porque describe otra cosa
# (`tipo_evento`, no `consecuencia_impacto`), aunque el criterio de origen es
# el mismo dato (`nivel2`).
NIVEL2_CORTE_TOTAL = frozenset({"colapso sistema vial", "corte de ruta"})


def _radio_m(cfg: dict | None = None) -> int:
    cfg = cfg if cfg is not None else cargar_reglas()
    return int(cfg.get("matching", {}).get("radio_geom_m", RADIO_M_DEFAULT))


def consecuencia_de(props: dict) -> str:
    """`nivel2`/`danio_transporte` -> valor de `consecuencia_impacto`.

    - `corte_total`: el subtipo lo dice explícitamente (`Colapso Sistema
      Vial`/`Corte de Ruta`) o la propia fuente declaró interrupción del
      sistema VIAL en `danio_transporte`.
    - `restriccion`: NO IMPLEMENTADO. El handoff lo pide ("restringido =>
      restriccion") pero no hay, en los campos relevados, ninguna señal
      estructurada que distinga "restringido" de "con precaución" -- el
      formulario no tiene un campo de "carril reducido" o similar. Inventar
      esa distinción a partir del texto libre sería exactamente la clase de
      inferencia que CLAUDE.md prohíbe. Queda documentado como hueco, no
      como olvido.
    - `precaucion`: todo lo demás (el default seguro: un evento de Transporte
      reportado que no declaró corte total).
    """
    if _plano(props.get("nivel2")) in NIVEL2_CORTE_TOTAL:
        return "corte_total"
    if hay_dano_vial(props.get("danio_transporte")):
        return "corte_total"
    return "precaucion"


def _epoch_ms_a_utc(valor):
    if not isinstance(valor, (int, float)):
        return None
    try:
        return datetime.fromtimestamp(valor / 1000, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        log.warning("siname_eventos/impactos: fecha epoch ilegible %r", valor)
        return None


def _where_historico(desde: datetime, hasta: datetime) -> str:
    """`fhinicio`/`fhfin` AMBOS presentes: un evento sin cerrar no tiene una
    consecuencia asentada, y `impactos.hasta` es `NOT NULL` -- no hay valor
    honesto que inventarle."""
    return (
        "(nivel1 = 'Transporte' OR danio_transporte IS NOT NULL) "
        "AND fhinicio IS NOT NULL AND fhfin IS NOT NULL "
        f"AND fhinicio >= timestamp '{desde:%Y-%m-%d %H:%M:%S}' "
        f"AND fhinicio <= timestamp '{hasta:%Y-%m-%d %H:%M:%S}'"
    )


def _tramos_cercanos(cur, lon: float, lat: float, radio_m: int) -> list[int]:
    """Tramos de `red_vial` a menos de `radio_m` del punto.

    Misma regla que `evento_match_recalcular` (migración 074): TODOS los
    tramos dentro del radio, no sólo el más cercano -- un punto cerca de un
    límite de tramo puede matchear más de uno, y la migración 074 los cuenta
    a todos.
    """
    cur.execute(
        """
        SELECT r.id AS id
          FROM red_vial r
         WHERE r.geom IS NOT NULL
           AND ST_DWithin(
                   r.geom,
                   ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326)::geography,
                   %(radio)s
               )
        """,
        {"lon": lon, "lat": lat, "radio": radio_m},
    )
    return [f["id"] for f in cur.fetchall()]


def _ya_existe(cur, tramo_id: int, desde: datetime, id_evento: str) -> bool:
    cur.execute(
        """
        SELECT 1
          FROM impactos
         WHERE tramo_id = %(tramo)s
           AND desde = %(desde)s
           AND magnitud_fuente = 'siname_formulario'
           AND detalle ->> 'id_evento' = %(id_evento)s
         LIMIT 1
        """,
        {"tramo": tramo_id, "desde": desde, "id_evento": id_evento},
    )
    return cur.fetchone() is not None


def importar_impactos_siname(
    cur,
    desde: datetime,
    hasta: datetime,
    *,
    dry_run: bool = True,
    cliente: ClienteSiname | None = None,
    features: list[dict] | None = None,
    cfg: dict | None = None,
) -> dict:
    """Backfill de verdad de campo: histórico SINAME de Transporte -> `impactos`.

    `desde`/`hasta` acotan `fhinicio` (tz-aware, se comparan contra el
    servidor del portal como hora local del server -- ver `_where_historico`).
    `features`: para tests, una lista de features GeoJSON ya armada; si es
    `None` (uso normal) se consulta el portal con `cliente` (se abre y cierra
    uno propio si no se pasa ninguno).

    Devuelve un resumen contable, nunca lanza por una fila individual mal
    formada (se cuenta y se sigue: un backfill que aborta entero por un
    `fhinicio` corrupto en una fila de 900 pierde las otras 899 sin motivo).
    """
    radio_m = _radio_m(cfg)

    cliente_propio = False
    if features is None:
        cliente_propio = cliente is None
        cliente = cliente or ClienteSiname()
        try:
            coleccion = consultar_geojson(
                cliente, URL_CAPA, where=_where_historico(desde, hasta), campos=CAMPOS
            )
        finally:
            if cliente_propio:
                cliente.cerrar()
        features = coleccion.get("features") or []

    resumen = {
        "vistos": 0,
        "sin_geometria": 0,
        "fechas_invalidas": 0,
        "sin_tramo": 0,
        "duplicados": 0,
        "colision_indice_existente": 0,
        "a_insertar": 0,
        "insertados": 0,
        "dry_run": dry_run,
        "radio_m": radio_m,
    }

    for rasgo in features:
        props = rasgo.get("properties") or {}
        resumen["vistos"] += 1

        global_id = (props.get("globalid") or "").strip() or None
        lon, lat = punto_de(rasgo, props)
        if lon is None or lat is None:
            resumen["sin_geometria"] += 1
            continue

        inicio = _epoch_ms_a_utc(props.get("fhinicio"))
        fin = _epoch_ms_a_utc(props.get("fhfin"))
        if inicio is None or fin is None or fin < inicio:
            # No debería pasar (el `where` ya exige las dos fechas), pero un
            # epoch corrupto o un `fhfin` anterior a `fhinicio` no puede
            # escribir una fila: `impactos.hasta`/`desde` son NOT NULL y el
            # CHECK `impactos_ventana_ordenada` exige `hasta >= desde`.
            resumen["fechas_invalidas"] += 1
            continue

        tramos = _tramos_cercanos(cur, lon, lat, radio_m)
        if not tramos:
            resumen["sin_tramo"] += 1
            continue

        id_evento = (
            (props.get("id_evento") or "").strip()
            or (props.get("codigo_evento") or "").strip()
            or global_id
            or f"sin-id:{lon:.5f}:{lat:.5f}:{inicio.isoformat()}"
        )
        consecuencia = consecuencia_de(props)
        detalle = json.dumps(
            {
                "origen": "siname_formulario",
                "id_evento": id_evento,
                "codigo_evento": props.get("codigo_evento"),
                "globalid": global_id,
                "nivel1": props.get("nivel1"),
                "nivel2": props.get("nivel2"),
                "status": props.get("status"),
                "fuente_informante": props.get("fuente"),
            },
            ensure_ascii=False,
        )
        nota = descripcion_de(props)[:500]

        for tramo_id in tramos:
            if _ya_existe(cur, tramo_id, inicio, id_evento):
                resumen["duplicados"] += 1
                continue

            resumen["a_insertar"] += 1
            if dry_run:
                continue

            cur.execute(
                """
                INSERT INTO impactos
                    (tramo_id, hecho_id, fenomeno, desde, hasta,
                     magnitud, magnitud_unidad, magnitud_fuente,
                     consecuencia, origen, verificado_por, verificado_en,
                     nota, detalle)
                VALUES
                    (%(tramo)s, NULL, 'vial', %(desde)s, %(hasta)s,
                     NULL, NULL, 'siname_formulario',
                     %(consecuencia)s::consecuencia_impacto, 'parte_oficial',
                     'siname_formulario', %(verificado_en)s,
                     %(nota)s, %(detalle)s::jsonb)
                ON CONFLICT (tramo_id, fenomeno, desde) WHERE hecho_id IS NULL
                    DO NOTHING
                """,
                {
                    "tramo": tramo_id,
                    "desde": inicio,
                    "hasta": fin,
                    "consecuencia": consecuencia,
                    "verificado_en": inicio,
                    "nota": nota,
                    "detalle": detalle,
                },
            )
            if cur.rowcount:
                resumen["insertados"] += 1
            else:
                resumen["colision_indice_existente"] += 1

    return resumen


__all__ = [
    "NIVEL2_CORTE_TOTAL",
    "RADIO_M_DEFAULT",
    "consecuencia_de",
    "importar_impactos_siname",
]
