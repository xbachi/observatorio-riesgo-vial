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
LAS DOS DECISIONES DE MODELADO QUE ESTABAN ABIERTAS (⚑) — CERRADAS
---------------------------------------------------------------------------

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

RESUELTO — `fenomeno` SE DERIVA DE LA CAUSA (2026-08-22). Ver `fenomeno_de`.
   Hasta hoy TODO entraba como `'vial'`, y eso volvía inútil la mitad del
   trabajo: el backtest arma episodios por `(tramo, fenomeno, desde)`, así que
   una inundación etiquetada `vial` **no aparea jamás** con las cinco señales
   de crecida del motor. Traer 175 crecidas y dejarlas en `vial` habría sido
   hacer el trabajo y tirarlo.
   Ahora `Inundación → crecida`, `Tormenta Severa → lluvia`, `Nevadas → nieve`,
   `Vientos/Tornado/Zonda → rafaga`, y `vial` **sólo cuando el parte no declara
   causa** — no se infiere del texto libre, mismo criterio que mantiene
   `restriccion` sin implementar.
   `magnitud`/`magnitud_unidad` siguen en NULL a propósito: el parte dice que el
   agua cortó la ruta, no a qué altura estaba el río. Cruzarlo con el limnímetro
   más cercano metería una inferencia NUESTRA adentro de la tabla de verdad de
   campo.

---------------------------------------------------------------------------
Deduplicación: NO hay un índice único hecho a medida para este caso
---------------------------------------------------------------------------
`impactos_unico_externo` (migración 043) ya es `UNIQUE (tramo_id, fenomeno,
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
   (`impactos_unico_externo`, más angosto: `(tramo_id, fenomeno, desde)` sin
   `magnitud_fuente` ni `id_evento`): el `INSERT` lleva
   `ON CONFLICT (tramo_id, fenomeno, desde) WHERE hecho_id IS NULL AND alerta_id IS NULL DO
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

#: Los `nivel1` que entran al corpus. Ver `_where_historico` para el porqué de
#: la lista blanca. `Transporte` es lo único que entraba antes; el resto son las
#: familias cuya causa es el clima o el agua, o sea las que tienen condiciones
#: reconstruibles con las series que el observatorio ya ingiere.
NIVEL1_DEL_CORPUS = frozenset({
    "Transporte",
    "Inundación",
    "Fenómeno Hidrometeorológico",
    "Nevadas",
})

#: `nivel1` -> `impactos.fenomeno`. El MISMO vocabulario que usa `core/impactos`
#: para la mitad automática (`lluvia | rafaga | nieve | visibilidad |
#: temperatura_min`), porque el backtest arma episodios por
#: `(tramo, fenomeno, desde)`: un impacto etiquetado con un nombre que ninguna
#: amenaza usa nunca aparea con nada y no calibra nada.
#:
#: `crecida` no está en el set de la mitad automática y se agrega acá a
#: propósito: es el fenómeno con CINCO señales en el motor (`rio`, `rio_umbral`,
#: `caudal`, `prior_crecida`, `rio_pronostico`) y cero filas de verdad de campo.
#: Era, literalmente, la afirmación menos verificable del sistema.
FENOMENO_POR_NIVEL1: dict[str, str] = {
    "Inundación": "crecida",
    "Nevadas": "nieve",
}

#: Dentro de `Fenómeno Hidrometeorológico` el `nivel1` no alcanza: una tormenta
#: y un zonda no se verifican con la misma variable. Se desempata por `nivel2`,
#: normalizado sin acentos ni mayúsculas.
FENOMENO_POR_NIVEL2: dict[str, str] = {
    "tormenta severa": "lluvia",
    "vientos intensos": "rafaga",
    "tornado": "rafaga",
    "viento zonda": "rafaga",
    "nevadas intensas": "nieve",
    "niebla": "visibilidad",
    # El portal usa el mismo `nivel2` bajo dos `nivel1` distintos: hay 2 hechos
    # "Crecida Fluvial" catalogados como Fenómeno Hidrometeorológico en vez de
    # como Inundación. Sin esta línea caían en `vial` y quedaban fuera del
    # desglose de crecida. Se vio en el dry-run ANTES de escribir, que es para
    # lo que el dry-run existe.
    "crecida fluvial": "crecida",
}

#: Cuando el parte no dice de qué fue. NO se infiere del texto libre: es el
#: mismo criterio que hace que `restriccion` siga sin implementarse.
FENOMENO_SIN_CAUSA = "vial"


def fenomeno_de(props: dict) -> str:
    """Causa declarada por el parte -> `impactos.fenomeno`.

    POR QUÉ IMPORTA (medido el 2026-08-22): hasta hoy TODO entraba como `vial`,
    y el backtest arma episodios por `(tramo, fenomeno, desde)`. O sea que una
    inundación importada quedaba etiquetada con un fenómeno que **ninguna
    amenaza usa jamás**, y por lo tanto no aparearía nunca con las cinco señales
    de crecida del motor. Traer 175 crecidas y dejarlas en `vial` habría sido
    hacer el trabajo y tirarlo.

    Se lee `nivel2` primero porque es más específico: adentro de `Fenómeno
    Hidrometeorológico` conviven tormenta, viento y nieve, y verificar las tres
    contra la misma variable sería inventar.

    Ante la duda, `vial`: si el parte no declara causa, no se le adivina una.
    """
    n2 = _plano(props.get("nivel2"))
    if n2 in FENOMENO_POR_NIVEL2:
        return FENOMENO_POR_NIVEL2[n2]
    n1 = (props.get("nivel1") or "").strip()
    return FENOMENO_POR_NIVEL1.get(n1, FENOMENO_SIN_CAUSA)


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
    honesto que inventarle.

    EL FILTRO, Y POR QUE CAMBIO (2026-08-22)
    ========================================
    Hasta hoy decia `nivel1 = 'Transporte' OR danio_transporte IS NOT NULL`, que
    era el filtro que la fuente EN VIVO (`fuente.py`) ya habia abandonado el
    2026-08-19 al medir que dejaba afuera 25 hechos de cada 30 dias. El
    importador historico nunca se actualizo, asi que arrastraba el criterio
    viejo. Consecuencia medida: el backfill de 36 meses traia 92 hechos, de los
    cuales 63 eran choques y **CERO eran inundaciones**.

    Consultado el portal con el criterio de la fuente viva, esos mismos 36 meses
    tienen 1.179 hechos cerrados: 505 Tormenta Severa, **175 Crecida Fluvial**,
    77 Accidente Vial, 52 Vientos Intensos, **27 Inundacion Urbana**, 40 Nevadas
    Intensas, 21 Tornado, 13 Zonda... y tambien 72 sismos, 72 busquedas de
    personas y 39 simulacros.

    Por eso NO se copia el "todo menos Incendio" de `fuente.py`. Aca el destino
    es `impactos`, el catalogo de verdad de campo VIAL: un simulacro o una
    busqueda de personas no son un hecho de ruta, y meterlos ensuciaria la unica
    tabla del proyecto que no se puede reconstruir si se ensucia. Se traen los
    `nivel1` cuya causa es el clima o el agua -- que son los que tienen
    condiciones reconstruibles con las series que el observatorio ya ingiere --
    mas `Transporte`, que era lo unico que entraba antes.

    ES UNA LISTA BLANCA, y eso tiene un costo declarado: el `nivel1` que el
    portal invente maniana no entra hasta que alguien lo agregue. `fuente.py`
    eligio lo contrario (lista negra) justamente para no perder nada en
    silencio. Aca se acepta el costo al reves: perder un hecho es recuperable
    con otra corrida, ensuciar `impactos` no.
    """
    familias = "', '".join(sorted(NIVEL1_DEL_CORPUS))
    return (
        f"nivel1 IN ('{familias}') "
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
        # Desglose por causa declarada. Existe para poder MIRAR qué se va a
        # escribir antes de escribirlo: `impactos` no se puede reconstruir, así
        # que el dry-run tiene que decir algo más útil que un total.
        "por_causa": {},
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
        fenomeno = fenomeno_de(props)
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
            clave = (
                f"{(props.get('nivel1') or '—')} / {(props.get('nivel2') or '—')}"
                f" -> {fenomeno} / {consecuencia}"
            )
            resumen["por_causa"][clave] = resumen["por_causa"].get(clave, 0) + 1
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
                    (%(tramo)s, NULL, %(fenomeno)s, %(desde)s, %(hasta)s,
                     NULL, NULL, 'siname_formulario',
                     %(consecuencia)s::consecuencia_impacto, 'parte_oficial',
                     'siname_formulario', %(verificado_en)s,
                     %(nota)s, %(detalle)s::jsonb)
                ON CONFLICT (tramo_id, fenomeno, desde) WHERE hecho_id IS NULL AND alerta_id IS NULL
                    DO NOTHING
                """,
                {
                    "tramo": tramo_id,
                    "desde": inicio,
                    "hasta": fin,
                    "fenomeno": fenomeno,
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
