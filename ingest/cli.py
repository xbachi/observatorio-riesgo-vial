"""CLI del observatorio.  Uso: uv run cli.py <comando> ..."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date, datetime, time, timedelta, timezone

from core.db import aplicar_migraciones, obtener_conexion, revisar_migraciones
from core.geo import cargar_corredores
from core.registro import FuenteNoImplementada, fuentes_implementadas, obtener_fuente
from core.runner import ejecutar_fuente, reprocesar_raw_document
from sources.ina.catalogo import RADIO_RUTA_KM as RADIO_RUTA_KM_INA

log = logging.getLogger("cli")


def configurar_logging(verboso: bool = False) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verboso else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )


# --------------------------------------------------------------------------
# db
# --------------------------------------------------------------------------


def cmd_db_migrate(args) -> int:
    if getattr(args, "check", False):
        problemas = revisar_migraciones()
        if not problemas:
            print("secuencia de migraciones sana: sin pendientes, sin repetidos, "
                  "sin huecos no declarados")
            return 0
        print(f"{len(problemas)} problema(s) en la secuencia de migraciones:")
        for p in problemas:
            print(f"  - {p}")
        return 1
    aplicadas = aplicar_migraciones()
    if aplicadas:
        for nombre in aplicadas:
            print(f"aplicada: {nombre}")
    else:
        print("sin migraciones pendientes")
    return 0


# --------------------------------------------------------------------------
# corredores
# --------------------------------------------------------------------------


def _traza_a_wkt(traza) -> str | None:
    if not traza:
        return None
    lineas = ", ".join(
        "(" + ", ".join(f"{lon} {lat}" for lon, lat in linea) + ")"
        for linea in traza
        if linea
    )
    return f"MULTILINESTRING({lineas})" if lineas else None


def cmd_corredores_sync(_args) -> int:
    corredores = cargar_corredores()
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            for c in corredores:
                cur.execute(
                    """
                    INSERT INTO corredores (id, nombre, rutas, bboxes, traza, activo)
                    VALUES (%s, %s, %s, %s,
                            CASE WHEN %s::text IS NULL THEN NULL
                                 ELSE ST_GeogFromText('SRID=4326;' || %s::text) END,
                            %s)
                    ON CONFLICT (id) DO UPDATE SET
                        nombre = EXCLUDED.nombre,
                        rutas = EXCLUDED.rutas,
                        bboxes = EXCLUDED.bboxes,
                        traza = EXCLUDED.traza,
                        activo = EXCLUDED.activo
                    """,
                    (
                        c.id, c.nombre, list(c.rutas), json.dumps(list(c.bboxes)),
                        _traza_a_wkt(c.traza), _traza_a_wkt(c.traza), c.activo,
                    ),
                )
                print(f"sync: {c.id} ({c.nombre})")
        con.commit()
    finally:
        con.close()
    return 0


# --------------------------------------------------------------------------
# run / reprocess
# --------------------------------------------------------------------------


def _correr_una(clave: str, corredor: str | None, dry_run: bool) -> int:
    try:
        clase = obtener_fuente(clave)
    except FuenteNoImplementada as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    resultado = ejecutar_fuente(clase(), corredor=corredor, dry_run=dry_run)
    print(
        f"{clave}: estado={resultado['estado']} encontrados={resultado['encontrados']} "
        f"nuevos={resultado['nuevos']} repetidos={resultado['repetidos']} "
        f"costo_llm=${resultado['costo_llm_usd']:.6f}"
    )
    return 0 if resultado["estado"] != "error" else 1


def cmd_run(args) -> int:
    if args.all:
        con = obtener_conexion()
        try:
            with con.cursor() as cur:
                cur.execute("SELECT clave FROM sources WHERE activa ORDER BY clave")
                claves = [f["clave"] for f in cur.fetchall()]
        finally:
            con.close()
        implementadas = set(fuentes_implementadas())
        pendientes = [c for c in claves if c in implementadas]
        if not pendientes:
            print("error: no hay fuentes implementadas todavía", file=sys.stderr)
            return 1
        codigo = 0
        for clave in pendientes:
            codigo |= _correr_una(clave, args.corredor, args.dry_run)
        return codigo

    if not args.source:
        print("error: hace falta --source X o --all", file=sys.stderr)
        return 1
    return _correr_una(args.source, args.corredor, args.dry_run)


def cmd_reprocess(args) -> int:
    resultado = reprocesar_raw_document(args.raw_document, dry_run=args.dry_run)
    extra = resultado.get("extra")
    print(f"reprocesado raw_document={resultado['raw_document_id']} "
          f"observaciones={resultado['observaciones']}"
          + (f" series={extra}" if extra else ""))
    return 0


# --------------------------------------------------------------------------
# eventos: historial de revisiones (migración 053)
# --------------------------------------------------------------------------

# Campos que se muestran de una revisión. No están todos a propósito: son los
# que se vigilan para decidir si hubo cambio (ver la migración 053).
_CAMPOS_REVISION = (
    "tipo", "severidad", "estado", "naturaleza_ventana", "ruta",
    "km_desde", "km_hasta", "confianza", "probabilidad_ocurrencia",
    "cantidad_fuentes", "contradicho", "vigencia_desde", "vigencia_hasta",
    "ocurrido_desde", "ocurrido_hasta", "publicado_en",
)


def _imprimir_revision(r: dict) -> None:
    hasta = r["conocido_hasta"].isoformat() if r["conocido_hasta"] else "vigente"
    print(f"\n-- revisión #{r['id']}  [{r['conocido_desde'].isoformat()} → {hasta}]")
    print(f"   motivo={r['motivo']}  corrida={r['ingestion_run_id']}  "
          f"cambió={list(r['campos_cambiados']) or '—'}")
    print("   " + "  ".join(f"{c}={r[c]}" for c in _CAMPOS_REVISION))


def _instante(texto: str) -> datetime:
    momento = datetime.fromisoformat(texto)
    return momento if momento.tzinfo else momento.replace(tzinfo=timezone.utc)


def cmd_eventos_historial(args) -> int:
    from core.revisiones import historial

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            filas = historial(cur, args.evento)
    finally:
        con.close()
    if not filas:
        print(f"el evento {args.evento} no tiene revisiones")
        return 1
    print(f"evento {args.evento}: {len(filas)} revisión(es), de la más nueva a la más vieja")
    for fila in filas:
        _imprimir_revision(fila)
    return 0


def cmd_eventos_como_se_veia(args) -> int:
    from core.revisiones import como_se_veia

    instante = _instante(args.en)
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            fila = como_se_veia(cur, args.evento, instante)
    finally:
        con.close()
    if fila is None:
        print(f"el evento {args.evento} no existía para el sistema en {instante.isoformat()}")
        return 1
    print(f"evento {args.evento} tal como se veía en {instante.isoformat()}:")
    _imprimir_revision(fila)
    return 0


def cmd_eventos_verificar_revisiones(_args) -> int:
    from core.revisiones import verificar_continuidad

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            problemas = verificar_continuidad(cur)
            cur.execute("SELECT count(*) AS n FROM event_revisiones")
            total = cur.fetchone()["n"]
    finally:
        con.close()
    print(f"{total} revisión(es) revisadas")
    if not problemas:
        print("sin huecos ni solapes: toda cadena es contigua y termina abierta")
        return 0
    for p in problemas:
        print(f"evento {p['event_id']}: {p['problema']} "
              f"({p['conocido_desde']} → {p['conocido_hasta']}, sigue {p['siguiente']})")
    return 1


# --------------------------------------------------------------------------
# stats
# --------------------------------------------------------------------------


def _tabla(titulo: str, filas: list[dict]) -> None:
    print(f"\n== {titulo} ==")
    if not filas:
        print("(sin datos)")
        return
    columnas = list(filas[0].keys())
    print(" | ".join(c.ljust(18) for c in columnas))
    print("-" * (21 * len(columnas)))
    for fila in filas:
        print(" | ".join(str(fila[c]).ljust(18)[:18] for c in columnas))


# -----------------------------------------------------------------------------
# EL FILTRO DE ESTADO — la línea que habilita la identidad estable de eventos.
#
# `stats` agrupaba por día, tipo y corredor **sin filtrar `estado` y sin exigir
# que el evento estuviera sostenido por alguna observación**. Con eso, las
# cáscaras que dejaba `reprocess` se contaban como eventos y rompían toda tasa
# base (eran 970 sobre 1.144). La "solución" fue borrar esos eventos, y con
# ellos su identidad: ~37.000 ids quemados y 28.385 filas de `amenaza_evidencia`
# sin enlace. Se estaba pagando con el activo más caro del proyecto para no
# arreglar un `WHERE`. Este es el `WHERE`.
#
# Qué se excluye y por qué:
#   * `desmentido`: un humano dictaminó que el hecho es falso. Contarlo como
#     evento ocurrido es exactamente el falso positivo que la revisión existe
#     para sacar.
#   * eventos sin NINGUNA observación: no son hechos reportados sino residuo
#     técnico. Es la misma definición que usa `eliminar_eventos_huerfanos`, pero
#     acá alcanza con no contarlos: ya no hace falta borrarlos.
# `vencido` SÍ cuenta: un corte que terminó ayer pasó de verdad y sacarlo de
# "eventos por día" convertiría la métrica en "eventos que siguen abiertos".
EVENTOS_REALES = """
    SELECT e.*
      FROM events e
     WHERE e.primera_vez_visto >= %(desde)s
       AND e.estado <> 'desmentido'
       AND EXISTS (SELECT 1 FROM observations o WHERE o.event_id = e.id)
"""


def cmd_stats(args) -> int:
    desde = args.desde or date.today().replace(day=1).isoformat()
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            cur.execute(
                """
                SELECT count(*) AS eventos_en_periodo,
                       count(*) FILTER (WHERE estado = 'desmentido') AS desmentidos,
                       count(*) FILTER (
                           WHERE NOT EXISTS (
                               SELECT 1 FROM observations o WHERE o.event_id = events.id)
                       ) AS sin_observaciones
                  FROM events WHERE primera_vez_visto >= %s
                """,
                (desde,),
            )
            _tabla("eventos excluidos del conteo (ver EVENTOS_REALES)", cur.fetchall())

            cur.execute(
                f"""
                WITH eventos AS ({EVENTOS_REALES})
                SELECT date_trunc('day', primera_vez_visto)::date AS dia,
                       tipo::text AS tipo, count(*) AS eventos
                  FROM eventos
                 GROUP BY 1, 2 ORDER BY 1 DESC, 3 DESC
                """,
                {"desde": desde},
            )
            _tabla("eventos por día y tipo", cur.fetchall())

            cur.execute(
                f"""
                WITH eventos AS ({EVENTOS_REALES})
                SELECT corredor, count(*) AS eventos FROM (
                    SELECT unnest(corredores) AS corredor FROM eventos
                ) t GROUP BY 1 ORDER BY 2 DESC
                """,
                {"desde": desde},
            )
            _tabla("eventos por corredor", cur.fetchall())

            # -----------------------------------------------------------------
            # METRICA DE ANTICIPACION — la metrica del proyecto.
            #
            # Que mide: cuantas horas ANTES de que empiece el fenomeno nos
            # enteramos. Formula: `ocurrido_desde - primera_vez_visto`.
            #
            # Universo: SOLO observaciones cuya `naturaleza_ventana` es
            # `anunciada` o `pronosticada`, es decir las unicas donde la fuente
            # dice cuando VA A pasar algo que todavia no paso. Se excluye a
            # proposito:
            #   - `observada` (TomTom): el fenomeno ya esta pasando cuando lo
            #     vemos; medir "anticipacion" ahi da negativo por definicion.
            #   - `desconocida` (Vialidad Nacional, Cordoba, rutas.ar, GNA): esas
            #     fuentes solo publican la fecha del parte, que va a
            #     `publicado_en`. Restar eso a `primera_vez_visto` mide el LAG DE
            #     PUBLICACION, no anticipacion. Mezclarlo con lo anterior era lo
            #     que hacia esta metrica antes de la migracion 022 y por eso
            #     daba numeros sin sentido.
            #
            # El filtro va a nivel OBSERVACION (no `events.naturaleza_ventana`)
            # porque un evento sostenido por varias fuentes consolida la
            # naturaleza mas fuerte: si TomTom (`observada`) se suma a una
            # alerta del SMN (`pronosticada`), el evento queda `observada` y se
            # perderia la anticipacion que si aporto el SMN.
            #
            # `anticipados` cuenta los que efectivamente ganamos tiempo
            # (`ocurrido_desde > primera_vez_visto`); `con_ventana_futura`
            # es el universo evaluado, para poder leer el porcentaje.
            cur.execute(
                f"""
                WITH eventos AS ({EVENTOS_REALES}),
                candidatos AS (
                    SELECT e.id,
                           e.primera_vez_visto,
                           min(o.ocurrido_desde) AS ocurrido_desde
                      FROM eventos e
                      JOIN observations o ON o.event_id = e.id
                     WHERE o.ocurrido_desde IS NOT NULL
                       AND o.naturaleza_ventana IN ('anunciada', 'pronosticada')
                     GROUP BY e.id, e.primera_vez_visto
                )
                SELECT count(*) FILTER (
                           WHERE ocurrido_desde > primera_vez_visto
                       ) AS anticipados,
                       count(*) AS evaluados,
                       round(avg(
                           EXTRACT(EPOCH FROM (ocurrido_desde - primera_vez_visto)) / 3600
                       ) FILTER (
                           WHERE ocurrido_desde > primera_vez_visto
                       )::numeric, 2) AS horas_ventaja_prom
                  FROM candidatos
                """,
                {"desde": desde},
            )
            _tabla("eventos anticipados (ocurrido_desde − primera_vez_visto)", cur.fetchall())

            # Las corridas en seco NO cuentan como corridas de la fuente: son
            # pruebas, no ingesta, y sumarlas al conteo infla la salud aparente
            # de la fuente (`medios` tenia 13 corridas, 2 de ellas dry-run).
            # El COSTO sí suma todo: `ingestion_runs` registra los dry-run que
            # gastaron LLM porque la plata se gasto de verdad, y ocultarla seria
            # mentir sobre el gasto. Por eso la columna aparte: si una fila
            # muestra 0 corridas con costo > 0, todo ese gasto fue en seco.
            # UNA CORRIDA `parcial` ES UNA FALLA.
            #
            # Antes esto agrupaba por `estado` y listo, así que una corrida que
            # perdió documentos aparecía como una fila más al lado de las `ok` y
            # nadie la miraba. Es peor que un error franco: el error se ve, la
            # corrida parcial se disfraza de sana. Es además el modo de falla que
            # haría que `tiepre` (SMN) pierda días enteros sin aviso, y ese
            # archivo se borra al día siguiente: lo que no se ingiere hoy no se
            # recupera nunca.
            #
            # `error_mensaje IS NOT NULL` cuenta también aunque el estado diga
            # `ok`: el runner guarda el mensaje del último documento que falló, y
            # hubo corridas que terminaron con mensaje y estado sano.
            cur.execute(
                """
                SELECT s.clave,
                       count(*) FILTER (WHERE NOT r.dry_run) AS corridas,
                       count(*) FILTER (
                           WHERE NOT r.dry_run
                             AND (r.estado IN ('parcial', 'error')
                                  OR r.error_mensaje IS NOT NULL)
                       ) AS fallidas,
                       count(*) FILTER (WHERE NOT r.dry_run AND r.estado = 'parcial') AS parciales,
                       count(*) FILTER (WHERE r.dry_run) AS corridas_dry_run,
                       round(sum(r.costo_llm_usd), 6) AS costo_llm_usd
                  FROM ingestion_runs r JOIN sources s ON s.id = r.source_id
                 WHERE r.iniciada_en >= %s
                 GROUP BY 1 ORDER BY 3 DESC, 1
                """,
                (desde,),
            )
            _tabla("salud de corridas por fuente (parcial cuenta como falla)", cur.fetchall())
    finally:
        con.close()
    return 0


# --------------------------------------------------------------------------
# cobertura
# --------------------------------------------------------------------------

# Qué significa cada causa de "tiene ubicación y no cae en ningún tramo", en la
# línea que le cabe a una tabla de terminal. La definición canónica está en
# `core.probabilidad` (constantes `CAUSA_*`); esto es sólo el rótulo, y está acá
# porque es texto de presentación.
_EXPLICACION_CAUSA = {
    # Primera y con el rótulo distinto porque no es una falla: es la única de la
    # lista que no hay que arreglar (migración 077).
    "sin_continuidad_vial": "ABSTENCIÓN: cruce por agua, no hay ruta a la que llegar",
    "geom_lejos": "el tramo más cercano está a más de radio_geom_m (mirá dist_km)",
    "ruta_sin_km_oficial": "la ruta existe en red_vial pero ningún tramo tiene km_oficial",
    "ruta_desconocida": "ese nombre de ruta no existe en red_vial",
    "km_fuera_de_rango": "la ruta tiene km oficial y el km del evento cae fuera",
    "km_sin_ruta": "hay km_desde y no hay ruta donde colgarlo",
}


# ---------------------------------------------------------------------------
# Paridad: eventos activos que la fuente ya no reporta
# ---------------------------------------------------------------------------

SQL_PARIDAD = """
WITH ultima_ok AS (
    -- La última corrida que TERMINÓ BIEN, por su INICIO y no por su fin: las
    -- observaciones se escriben DURANTE la corrida, así que comparar contra
    -- `terminada_en` marcaba como "no reportado" todo lo que la corrida acababa
    -- de reportar (medido: `pasos_gna` daba 15 de 15 con un segundo de
    -- diferencia). Una corrida `parcial` o en `error` no entra: no prueba que
    -- la fuente dejó de publicar algo, prueba que no pudimos mirar.
    SELECT source_id, max(iniciada_en) AS en
      FROM ingestion_runs
     WHERE estado = 'ok' AND NOT dry_run AND terminada_en IS NOT NULL
     GROUP BY source_id
),
activos AS (
    -- `ultima_actualizacion` entra en el máximo porque un documento REPETIDO no
    -- crea observaciones: reafirma (`dedup.reafirmar_eventos_del_crudo`), y esa
    -- reafirmación es tan reporte como una observación nueva. Sin esto, toda
    -- fuente estable —la que publica lo mismo una y otra vez, que es
    -- justamente la sana— aparecería como residuo.
    SELECT o.source_id, e.id AS event_id,
           GREATEST(max(o.creado_en), max(e.ultima_actualizacion)) AS ultimo_reporte
      FROM events e
      JOIN observations o ON o.event_id = e.id
     WHERE e.estado = 'activo'
       -- Un hecho con FIN DECLARADO todavía por venir no necesita que nadie lo
       -- vuelva a mencionar para seguir vigente: la fuente ya dijo hasta
       -- cuándo. Es la regla 1 de `dedup.evidencia_sostiene_el_evento`, y sin
       -- ella este chequeo grita sobre las fuentes que MEJOR se portan: medido
       -- el 2026-08-20, `smn_cap` aparecía con 46 de 46 «sin reporte» y los 46
       -- eran avisos CAP con validez declarada hasta el día siguiente. Una
       -- marca que grita seguido se deja de mirar.
       AND (e.ocurrido_hasta IS NULL OR e.ocurrido_hasta <= now())
       AND (e.vigencia_hasta IS NULL OR e.vigencia_hasta <= now())
       -- Tampoco lo que todavía no empezó: un anuncio o un pronóstico no está
       -- "sin reportar", está esperando. Misma salvaguarda que `marcar_vencidos`.
       AND (e.ocurrido_desde IS NULL OR e.ocurrido_desde <= now())
     GROUP BY o.source_id, e.id
)
SELECT s.clave,
       s.frecuencia_minutos,
       u.en                                                     AS ultima_corrida_ok,
       count(*)::int                                            AS activos,
       count(*) FILTER (WHERE a.ultimo_reporte < u.en)::int      AS sin_reporte,
       -- De esos, los que OTRA fuente todavía sostiene. Es la guarda 3 de
       -- `dedup.cerrar_ausentes_del_snapshot`: si GNA calla pero Chile sigue
       -- diciendo que el paso está cerrado, el hecho no terminó, y el cierre por
       -- ausencia NO los toca a propósito. Sin esta columna, `paridad` los
       -- contaba como agujero y gritaba para siempre sobre un caso deliberado
       -- (medido el 2026-08-21: el único residuo real de `pasos_ar` era el
       -- Sistema Cristo Redentor, sostenido por pasos_ar + pasos_cl + pasos_gna).
       count(*) FILTER (
           WHERE a.ultimo_reporte < u.en
             AND EXISTS (SELECT 1 FROM observations o2
                          WHERE o2.event_id = a.event_id
                            AND o2.source_id <> a.source_id)
       )::int                                                   AS sostenidos_por_otra,
       min(a.ultimo_reporte) FILTER (WHERE a.ultimo_reporte < u.en) AS mas_viejo
  FROM activos a
  JOIN sources s ON s.id = a.source_id
  LEFT JOIN ultima_ok u ON u.source_id = a.source_id
 WHERE u.en IS NOT NULL
 GROUP BY s.clave, s.frecuencia_minutos, u.en
 ORDER BY 5 DESC, 4 DESC
"""


def cmd_paridad(args) -> int:
    """¿Seguimos afirmando algo que la fuente ya dejó de publicar?

    QUÉ MIDE, Y POR QUÉ ESTO NO NECESITA HABLAR CON NINGÚN PORTAL
    -------------------------------------------------------------
    Un evento `activo` cuya observación más nueva es ANTERIOR a la última
    corrida OK de su fuente significa una sola cosa: la fuente corrió bien y no
    lo volvió a mencionar. Para una fuente de SNAPSHOT —que publica el estado
    completo del mundo que cubre— eso es la definición de un hecho que terminó
    y nosotros seguimos afirmando. La columna tiene que ser 0.

    Es un chequeo local: no consulta upstreams, no gasta cuota y no necesita
    credenciales, así que puede correr después de cada ciclo del scheduler.

    POR QUÉ EXISTE
    --------------
    El 2026-08-20, comparando contra el portal de SINAME a mano, aparecieron
    **29 pasos fronterizos que Gendarmería daba `abierto` publicados como
    `frontera_cerrada` activos**, el más viejo con 4 h 12 min de atraso. La
    causa era genérica —`pasos_gna` sólo emite por paso CERRADO, así que
    reabrir no produce nada y el evento sobrevivía hasta la regla de horas de
    `marcar_vencidos`— y el arreglo también lo es (`FuenteBase.es_snapshot`).
    Lo que faltaba era esto: una forma de que la PRÓXIMA fuente con el mismo
    agujero se note sola, en vez de depender de que alguien se siente a
    comparar contra un portal.

    CÓMO SE LEE
    -----------
    - Fuente con `es_snapshot`: `sin reporte` **debe ser 0**. Si no lo es, o el
      cierre por ausencia falló, o la fuente no es realmente un snapshot.
    - Fuente sin `es_snapshot`: un número alto es la señal de que **debería**
      declararlo. No se prende solo: hay que verificar antes que la fuente
      publique el estado completo y **sin ventana temporal** (ver la nota de
      `dedup.cerrar_ausentes_del_snapshot`), y que una corrida cubra todo el
      dominio y no un pedazo (`tomtom` va por bbox: una corrida es parcial).
    """
    from core.registro import FUENTES
    from core.runner import FuenteBase

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            cur.execute(SQL_PARIDAD)
            filas = cur.fetchall()
    finally:
        con.close()

    if not filas:
        print("No hay eventos activos con fuente que haya corrido bien alguna vez.")
        return 0

    print(f"{'fuente':<20} {'snap':<5} {'activos':>8} {'sin reporte':>12}  más viejo sin reportar")
    print("-" * 88)
    problemas = 0
    for f in filas:
        clase = FUENTES.get(f["clave"])
        snap = getattr(clase, "es_snapshot", False) if clase else False
        reafirma = getattr(clase, "repetido_reafirma", True) if clase else True
        # Una fuente que SOBRESCRIBE `snapshot_completo` está declarando que sus
        # corridas pueden cubrir sólo un pedazo de su dominio, y entonces su
        # residuo es DELIBERADO: el runner no cierra por ausencia justamente
        # para no borrar hechos vivos. Hoy es sólo `tomtom` (12 bboxes en 3
        # corredores + corte por tope mensual), y aparecía en cada corrida como
        # `SNAPSHOT CON RESIDUO`. No era un dato mal calculado, pero una alarma
        # que suena siempre es una alarma que se ignora — y este chequeo existe
        # justamente porque un agujero se encontró comparando a mano contra un
        # portal. Se detecta por introspección y no con un flag nuevo: dos
        # lugares donde declarar lo mismo terminan diciendo cosas distintas.
        parcial_por_diseno = bool(clase) and (
            getattr(clase, "snapshot_completo", None)
            is not getattr(FuenteBase, "snapshot_completo", None)
        )
        marca = ("sí" if not parcial_por_diseno else "parc") if snap else "-"
        alerta = ""
        # El residuo que importa es el que el cierre por ausencia PODRÍA haber
        # cerrado y no cerró. Lo que otra fuente sostiene queda afuera por la
        # guarda 3, no por un agujero.
        residuo_real = f["sin_reporte"] - (f.get("sostenidos_por_otra") or 0)
        if snap and residuo_real > 0 and not parcial_por_diseno:
            alerta = "  <-- SNAPSHOT CON RESIDUO: el cierre por ausencia no lo alcanzó"
            problemas += 1
        elif snap and f["sin_reporte"] > 0 and parcial_por_diseno:
            alerta = "  (residuo esperado: declara corridas parciales)"
        elif snap and f["sin_reporte"] > 0:
            alerta = f"  ({f['sostenidos_por_otra']} sostenido(s) por otra fuente)"
        elif not snap and f["sin_reporte"] > 0 and not reafirma:
            # `repetido_reafirma = False` (hoy sólo `medios`) significa que
            # repetir NO es reafirmar: un RSS que relista una nota vieja no dice
            # que el hecho siga. Ahí el residuo es el comportamiento pedido.
            alerta = "  (repetir no reafirma: esperable)"
        elif not snap and f["sin_reporte"] > 0:
            alerta = "  <-- ¿es un snapshot sin declarar?"
        viejo = f["mas_viejo"].strftime("%Y-%m-%d %H:%M") if f["mas_viejo"] else "-"
        print(
            f"{f['clave']:<20} {marca:<5} {f['activos']:>8} {f['sin_reporte']:>12}  {viejo}{alerta}"
        )

    print()
    print(
        "«sin reporte» = eventos activos que la fuente NO volvió a mencionar en su\n"
        "última corrida OK. En una fuente de snapshot tiene que ser 0."
    )
    return 1 if problemas else 0


def cmd_cobertura(args) -> int:
    """Qué parte de la red y de las fuentes está efectivamente cubierta.

    La otra mitad del observatorio. "Ver qué devuelve cada fuente" ya se
    contesta con `stats` y `sources list`; esto contesta **sobre qué no sabemos
    nada**, que hasta ahora no existía como número. Un tramo sin geometría, sin
    mojones y sin ningún punto de clima cerca es un tramo sobre el que el motor
    de probabilidad no puede decir nada, y se veía igual que un tramo tranquilo.

    Lee las vistas `cobertura_red` y `cobertura_fuentes` (migración 039), las
    mismas que consume `/cobertura` en el dashboard: los dos números tienen que
    coincidir siempre.

    El otro hueco que reporta es el simétrico, y viene partido en dos porque
    son dos problemas distintos con arreglos distintos:

      * eventos sin ubicación utilizable — ni geometría ni progresiva, no hay
        dónde caer (`probabilidad.eventos_sin_ubicacion_utilizable`);
      * eventos CON ubicación que igual no caen en ningún tramo, desagregados
        por causa (`probabilidad.eventos_con_ubicacion_sin_tramo`).

    Los tres números cierran contra los eventos que alimentan el motor:
    matcheados + sin ubicación + con ubicación y sin tramo = total. Que cierre
    es la garantía de que no queda un cuarto grupo cayéndose en silencio.
    A ninguno se le inventa ubicación.
    """
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            cur.execute(
                """
                SELECT count(*) AS tramos,
                       count(*) FILTER (WHERE tiene_geom)     AS con_geom,
                       count(*) FILTER (WHERE tiene_mojones)  AS con_mojones,
                       count(*) FILTER (WHERE tiene_clima)    AS con_clima,
                       count(*) FILTER (WHERE tiene_tmda)     AS con_tmda,
                       count(*) FILTER (WHERE tuvo_senal)     AS con_senal,
                       count(*) FILTER (WHERE capas_presentes = 0) AS sin_ninguna_capa
                  FROM cobertura_red
                """
            )
            _tabla("cobertura de la red (tramos)", cur.fetchall())

            cur.execute(
                """
                SELECT ruta,
                       count(*) AS tramos,
                       count(*) FILTER (WHERE tiene_geom)    AS con_geom,
                       count(*) FILTER (WHERE tiene_mojones) AS con_mojones,
                       count(*) FILTER (WHERE tiene_clima)   AS con_clima,
                       count(*) FILTER (WHERE tuvo_senal)    AS con_senal
                  FROM cobertura_red
                 GROUP BY 1
                 ORDER BY count(*) FILTER (WHERE capas_presentes = 0) DESC, 2 DESC
                 LIMIT %s
                """,
                (args.limite,),
            )
            _tabla(f"peores {args.limite} rutas (más tramos sin ninguna capa)", cur.fetchall())

            cur.execute(
                """
                SELECT clave, activa, frecuencia_minutos AS frec_min,
                       atraso_min, atraso_ciclos, corridas, corridas_fallidas,
                       observaciones,
                       CASE WHEN observaciones = 0 THEN NULL
                            ELSE round(100.0 * observaciones_con_geom / observaciones, 1)
                       END AS pct_con_geom,
                       CASE WHEN observaciones = 0 THEN NULL
                            ELSE round(100.0 * observaciones_en_tramo / observaciones, 1)
                       END AS pct_en_tramo
                  FROM cobertura_fuentes
                 ORDER BY atraso_ciclos DESC NULLS FIRST, clave
                """
            )
            _tabla("cobertura por fuente (atraso_ciclos = atraso / frecuencia)", cur.fetchall())

            # Eventos que no llegan a NINGÚN tramo porque no tienen ni
            # geometría ni progresiva: no entran al índice espacial ni al
            # kilométrico del motor y se caían del cálculo sin dejar rastro.
            # No se les inventa ubicación (nunca inferir km): se cuentan y se
            # listan, que es lo que permite ir a mirar cuáles son. Mismo número
            # que muestra /cobertura.
            # El universo es el del motor (`ESTADOS_QUE_ALIMENTAN`: `activo` y
            # `dudoso`), no el de "eventos vigentes": lo que se mide acá es qué
            # quiso usar el motor y no pudo ubicar.
            from core.probabilidad import (
                CAUSAS_SIN_TRAMO,
                SQL_ESTADOS_QUE_ALIMENTAN,
                TOPE_DISTANCIA_DIAGNOSTICO_M,
                cargar_reglas,
                contar_por_causa,
                estado_match,
                eventos_con_ubicacion_sin_tramo,
                eventos_recuperados_por_frontera,
                eventos_sin_ubicacion_utilizable,
            )

            # De dónde sale el match que se lee abajo. No es decorativo: los tres
            # números que siguen (matcheados / sin ubicación / con ubicación y sin
            # tramo) se apoyan en `evento_tramo`, y si eso quedó calculado con otro
            # radio o antes de una recarga de `red_vial`, hay que enterarse ACÁ y no
            # deducirlo de un total que no cierra.
            match = estado_match(cur, cargar_reglas())
            if match["desactualizado"]:
                print(
                    f"\nAVISO: el match evento↔tramo está desactualizado "
                    f"({match['motivo']}): radio persistido={match['radio_m']} "
                    f"esperado={match['radio_esperado']}. Corré `amenazas calcular` "
                    "(lo reconstruye) antes de creerle a los números de abajo.",
                    file=sys.stderr,
                )

            sin_ubicacion = eventos_sin_ubicacion_utilizable(cur)
            cur.execute(
                f"SELECT count(*) AS n FROM events WHERE estado IN {SQL_ESTADOS_QUE_ALIMENTAN}"
            )
            activos = cur.fetchone()["n"]
            print(
                f"\n== eventos sin ubicación utilizable: "
                f"{len(sin_ubicacion)} de {activos} que alimentan el motor =="
            )
            print(
                "Sin `geom` y sin `km_desde` no hay match posible: el evento existe, "
                "está sostenido por una fuente y no aporta a ninguna amenaza."
            )
            _tabla(
                "cuáles (para ir a mirarlos; no se les asigna tramo)",
                [
                    {
                        "id": f["id"],
                        "tipo": f["tipo"],
                        "ruta": f["ruta"] or "—",
                        "fuentes": ", ".join(f["fuentes"]) or "—",
                        "ultima_actualizacion": f["ultima_actualizacion"],
                    }
                    for f in sin_ubicacion[: args.limite]
                ],
            )
            if len(sin_ubicacion) > args.limite:
                print(f"({len(sin_ubicacion) - args.limite} más; subí --limite para verlos)")

            # El OTRO hueco, y no es el mismo: acá el dato de ubicación SÍ
            # llegó —hay geometría, o hay ruta y kilómetro— y el evento igual
            # no cae en ningún tramo. Se muestra desagregado por causa porque
            # cada causa se arregla en otro lado, y el número agregado no dice
            # dónde mirar. Tampoco se arregla acá: no se agranda el radio, no
            # se normalizan nombres de ruta, no se inventa geometría.
            sin_tramo = eventos_con_ubicacion_sin_tramo(cur, cargar_reglas())
            print(
                f"\n== eventos CON ubicación que no llegan a ningún tramo: "
                f"{len(sin_tramo)} de {activos} que alimentan el motor =="
            )
            print(
                "El dato está (geom, o ruta + km) y el puente hacia `red_vial` falla. "
                "Con los de arriba cierra la resta: "
                f"{activos - len(sin_ubicacion) - len(sin_tramo)} matchean, "
                f"{len(sin_ubicacion)} sin ubicación, {len(sin_tramo)} con ubicación y sin tramo."
            )
            if match["reconstruido_en"] is None:
                print("(match geométrico sin construir: corré `db migrate`)")
            else:
                print(
                    f"(match geométrico persistido con radio {match['radio_m']} m, "
                    f"reconstruido por completo el "
                    f"{match['reconstruido_en']:%Y-%m-%d %H:%M} y mantenido al día "
                    "por trigger desde entonces)"
                )
            # Se imprime a mano y no con `_tabla` porque ésta recorta cada celda
            # a 18 caracteres y la explicación de la causa quedaba ilegible; la
            # causa sin su explicación no le sirve a nadie.
            por_causa = contar_por_causa(sin_tramo)
            print("\n-- por causa (cada una se arregla en otro lugar) --")
            for causa in CAUSAS_SIN_TRAMO:
                print(f"  {por_causa[causa]:>4}  {causa:<20} {_EXPLICACION_CAUSA[causa]}")
            _tabla(
                "cuáles (para ir a mirarlos; no se les asigna tramo)",
                [
                    {
                        "id": f["id"],
                        "causa": f["causa"],
                        "tipo": f["tipo"],
                        "ruta": f["ruta"] or "—",
                        "km": (
                            f"{f['km_desde']:g}–{f['km_hasta']:g}"
                            if f["km_desde"] is not None and f["km_hasta"] is not None
                            else f"{f['km_desde']:g}" if f["km_desde"] is not None else "—"
                        ),
                        # NULL con geometría presente = más lejos que el tope
                        # de medición, no "sin dato" (ver la constante).
                        "dist_km": (
                            round(f["distancia_m"] / 1000, 1)
                            if f["distancia_m"] is not None
                            else f">{TOPE_DISTANCIA_DIAGNOSTICO_M // 1000}" if f["tiene_geom"]
                            else "—"
                        ),
                        "fuentes": ", ".join(f["fuentes"]) or "—",
                    }
                    for f in sin_tramo[: args.limite]
                ],
            )
            if len(sin_tramo) > args.limite:
                print(f"({len(sin_tramo) - args.limite} más; subí --limite para verlos)")

            # El contrapeso, y va pegado a la tabla de arriba a propósito: la
            # migración 077 tomó UNA decisión partida en dos mitades, y publicar
            # sólo la abstención dejaría leer el radio de frontera como una
            # mejora sin costo. Acá está lo que se metió adentro, con el radio
            # que lo metió (`evento_match.radio_aplicado_m`), para poder
            # discutirlo evento por evento.
            recuperados = eventos_recuperados_por_frontera(cur)
            if recuperados:
                _tabla(
                    f"y los que llegaron a un tramo SÓLO por el radio de frontera "
                    f"({match['radio_frontera_m']} m, paso terrestre que no matcheó "
                    f"con {match['radio_m']} m)",
                    [
                        {
                            "id": f["id"],
                            "tipo": f["tipo"],
                            "localidad": f["localidad"] or "—",
                            "tramos": f["tramos"],
                            "radio_m": f["radio_aplicado_m"],
                            "fuentes": ", ".join(f["fuentes"]) or "—",
                        }
                        for f in recuperados
                    ],
                )
            else:
                print(
                    f"\n(ningún evento entró por el radio de frontera de "
                    f"{match['radio_frontera_m']} m; el recupero de la migración 077 "
                    "no está aportando nada hoy)"
                )

            # v4: la tabla fenomeno x rol VIVA, la metrica que ordena que fuente
            # sigue. Misma consulta que /cobertura (core.probabilidad); una
            # celda vacia es un fenomeno sin ese ojo.
            from core.probabilidad import FENOMENOS, ROLES, tabla_fenomeno_rol_vigente

            tabla = tabla_fenomeno_rol_vigente(cur)
            filas = []
            for fen in FENOMENOS:
                fila = {"fenomeno": fen}
                for rol in ROLES:
                    c = (tabla.get(fen) or {}).get(rol)
                    fila[rol] = (
                        f"{c['filas']}/{c['aportan']} · {len(c['fuentes'])} fte"
                        if c else "— VACIA —"
                    )
                filas.append(fila)
            _tabla(
                "fenomeno x rol (evidencia vigente: filas/aportan · fuentes; "
                "VACIA = ese fenomeno no tiene ese ojo)",
                filas,
            )
            fuentes = [
                {"fenomeno": fen, "rol": rol, "fuentes": ", ".join(c["fuentes"])}
                for fen in FENOMENOS
                for rol in ROLES
                if (c := (tabla.get(fen) or {}).get(rol))
            ]
            _tabla("quien alimenta cada celda", fuentes)

            # El hueco DECLARADO: estaciones de las que sabemos dónde están y
            # dónde publican, y de las que no leemos nada (vista
            # `estaciones_sin_ingesta`, migración 119). Va acá y no en un
            # informe aparte porque un hueco que no se muestra se lee como
            # cobertura completa.
            #
            # `activa = false` NO es hueco: es una abstención declarada, con el
            # motivo en `notas`. Se cuenta aparte por el mismo criterio que
            # `sin_continuidad_vial` en el bloque de eventos — sumar una
            # decisión bien tomada al saldo de faltantes empeora el semáforo por
            # haber decidido bien.
            cur.execute(
                """
                SELECT operador,
                       count(*) FILTER (WHERE activa)     AS sin_ingesta,
                       count(*) FILTER (WHERE NOT activa) AS abstenidas,
                       min(url_publicacion)               AS donde_publica
                  FROM estaciones_sin_ingesta
                 GROUP BY 1
                 ORDER BY 2 DESC, 1
                """
            )
            por_operador = cur.fetchall()
            if por_operador:
                huecos = sum(f["sin_ingesta"] for f in por_operador)
                abstenidas = sum(f["abstenidas"] for f in por_operador)
                print(
                    f"\n== estaciones conocidas sin ingesta: {huecos} =="
                )
                print(
                    "Sabemos dónde están y dónde publican; no leemos nada. Cada una se "
                    "vuelve fuente el día que alguien le verifique el endpoint, como se "
                    "hizo con `pna_web` y `dmh_py`."
                )
                if abstenidas:
                    print(
                        f"(y {abstenidas} más con `activa = false`, que NO son hueco "
                        "sino abstención declarada: el motivo está en `notas`)"
                    )
                _tabla("por operador (a quién hay que ir a verificarle el endpoint)", por_operador)

            # ------------------------------------------------------------
            # QUIÉN MIRA LA CALZADA, región por región
            # ------------------------------------------------------------
            # Va acá y no en un comando aparte porque es exactamente la pregunta
            # de `cobertura`: sobre qué no sabemos nada. Y contesta algo que
            # «cuántas fuentes distintas por región» contestaba mal —
            # `centro_buenos_aires` tiene 12 fuentes y 19 % de detección;
            # `patagonia_sur` tiene 8 y 94 %.
            from core.probabilidad import cobertura_por_autoridad_vial

            print()
            print(
                "AUTORIDAD VIAL POR REGIÓN — qué parte de la red tuvo a alguien "
                "CON POTESTAD SOBRE LA CALZADA mirándola (últimos 14 días).\n"
                "Una alerta del SMN no produce un cierre confirmado: una región "
                "puede estar llena de pronósticos y ciega a los cortes."
            )
            filas_aut = cobertura_por_autoridad_vial(cur)
            _tabla(
                "cobertura por autoridad vial",
                [
                    {
                        "region": f["region"],
                        "tramos": f["tramos"],
                        "con_autoridad": f["con_autoridad"],
                        "%": f"{100 * f['con_autoridad'] / f['tramos']:.1f}",
                    }
                    for f in filas_aut
                ],
            )
            tot = sum(f["tramos"] for f in filas_aut)
            cub = sum(f["con_autoridad"] for f in filas_aut)
            if tot:
                print(
                    f"total: {cub}/{tot} tramos ({100 * cub / tot:.1f} %). "
                    "La capacidad del sistema de saber que una ruta está cortada "
                    "es, esencialmente, las provincias con vialidad propia "
                    "publicando estado; el resto del país depende de que un "
                    "medio o un pronóstico lo insinúe."
                )
    finally:
        con.close()
    return 0


# --------------------------------------------------------------------------
# sources
# --------------------------------------------------------------------------


def cmd_sources_list(_args) -> int:
    from zoneinfo import ZoneInfo

    from sources.tomtom.contador import CLAVE_FUENTE as CLAVE_TOMTOM
    from sources.tomtom.contador import periodo_actual, tope_mensual

    tz_art = ZoneInfo("America/Argentina/Buenos_Aires")
    implementadas = set(fuentes_implementadas())
    periodo = periodo_actual()
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            cur.execute(
                """
                SELECT s.clave, s.nombre, s.tipo::text AS tipo,
                       s.categoria_confianza::text AS categoria,
                       s.frecuencia_minutos, s.activa, s.corredores,
                       s.licencia, s.requiere_atribucion,
                       s.pausada_hasta, s.pausada_motivo,
                       c.ultimo_crudo_en,
                       -- "Estancada": corre, no falla, y hace más de
                       -- max(3 ciclos, 12 h) que no trae ningún crudo nuevo.
                       -- No es un error: es la señal que escondió el bug de
                       -- hash de `rutas_ra` 68 h (2026-08-18). El piso de
                       -- 12 h es porque con 3 ciclos a secas marcaba 7 de 36
                       -- fuentes (`inpres` cada 15 min no tiene un sismo cada
                       -- 45 min). La MISMA regla vive en `web/lib/consultas.ts`
                       -- (`listarFuentes`): si se cambia acá, se cambia allá.
                       (s.activa
                        AND s.frecuencia_minutos < 1440
                        AND c.runs_ok_24h > 0
                        AND (c.ultimo_crudo_en IS NULL
                             OR c.ultimo_crudo_en < now() - make_interval(
                                    mins => GREATEST(3 * s.frecuencia_minutos, 720))))
                       AS estancada
                  FROM sources s
                  LEFT JOIN LATERAL (
                      SELECT (SELECT max(capturado_en) FROM raw_documents
                               WHERE source_id = s.id) AS ultimo_crudo_en,
                             (SELECT count(*) FROM ingestion_runs r
                               WHERE r.source_id = s.id AND r.estado = 'ok'
                                 AND r.iniciada_en > now() - interval '24 hours')
                             AS runs_ok_24h
                  ) c ON true
                 ORDER BY s.clave
                """
            )
            filas = cur.fetchall()
            cur.execute(
                "SELECT source_clave, llamadas, tope FROM api_call_counters WHERE periodo = %s",
                (periodo,),
            )
            contadores = {c["source_clave"]: c for c in cur.fetchall()}
    finally:
        con.close()

    # La columna del contador solo tiene sentido para las fuentes con tope.
    if CLAVE_TOMTOM not in contadores:
        contadores[CLAVE_TOMTOM] = {"llamadas": 0, "tope": tope_mensual()}

    print(
        f"{'clave':<24}{'tipo':<10}{'categoria':<12}{'min':>5}  {'activa':<7}{'impl':<6}"
        f"{f'llamadas {periodo}':<18}{'licencia':<19}{'corredores':<16}"
        f"{'último crudo':<14}pausada hasta / motivo"
    )
    print("-" * 170)
    for f in filas:
        cont = contadores.get(f["clave"])
        uso = f"{cont['llamadas']}/{cont['tope'] or tope_mensual()}" if cont else "-"
        # `licencia` NULL no es "sin licencia": es "no está documentado" (migración 071).
        lic = f["licencia"] or "-"
        if len(lic) > 17:
            lic = lic[:16] + "…"
        if f["requiere_atribucion"]:
            lic += "*"
        # Pausa AUTOMÁTICA y TEMPORAL del cortacircuito (migración 082),
        # distinta de `activa`: una fuente puede estar activa y pausada a la
        # vez. Vencida y sin limpiar todavía (el scheduler no corrió) no
        # cuenta como pausada acá.
        if f["pausada_hasta"] and f["pausada_hasta"] > datetime.now(timezone.utc):
            pausada = f"{f['pausada_hasta'].astimezone(tz_art):%d/%m %H:%M} · {f['pausada_motivo'] or '-'}"
        else:
            pausada = "-"
        # Hace cuánto trajo el último crudo NUEVO (no la última corrida: una
        # corrida "ok" que devuelve siempre `repetido` no es novedad).
        if f["ultimo_crudo_en"] is None:
            crudo = "nunca"
        else:
            horas = (datetime.now(timezone.utc) - f["ultimo_crudo_en"]).total_seconds() / 3600
            crudo = f"{horas:.0f} h" if horas >= 1 else f"{horas * 60:.0f} min"
        if f["estancada"]:
            crudo = f"⚠ {crudo}"
        print(
            f"{f['clave']:<24}{f['tipo']:<10}{f['categoria']:<12}"
            f"{f['frecuencia_minutos']:>5}  {'sí' if f['activa'] else 'no':<7}"
            f"{'sí' if f['clave'] in implementadas else 'no':<6}{uso:<18}{lic:<19}"
            f"{','.join(f['corredores']):<16}{crudo:<14}{pausada}"
        )
    print("\nlicencia: '-' = no relevada (no significa libre) · '*' = exige atribución")
    print("último crudo: hace cuánto la fuente trajo un documento NUEVO · '⚠' = estancada "
          "(corre ok pero hace más de max(3 ciclos, 12 h) que no trae nada nuevo)")
    return 0


def _cambiar_activa(clave: str, activa: bool, motivo: str | None = None) -> int:
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            cur.execute(
                "UPDATE sources SET activa = %s, motivo_desactivacion = %s WHERE clave = %s",
                (activa, None if activa else motivo, clave),
            )
            if cur.rowcount == 0:
                print(f"error: no existe la fuente '{clave}'", file=sys.stderr)
                return 1
        con.commit()
    finally:
        con.close()
    print(f"{clave}: {'activada' if activa else 'desactivada'}")
    return 0


# --------------------------------------------------------------------------
# siname
# --------------------------------------------------------------------------


def cmd_siname_descubrir(args) -> int:
    """Recorre el portal autenticado y escribe el detalle en un markdown."""
    from pathlib import Path

    from core.db import RAIZ_REPO
    from sources.siname.cliente import ErrorSiname
    from sources.siname.descubrir import descubrir

    salida = Path(args.salida) if args.salida else RAIZ_REPO / "docs" / "siname_capas.md"
    try:
        resumen = descubrir(salida)
    except ErrorSiname as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(
        f"items={resumen['item_ids']} webmaps={resumen['webmaps']} "
        f"servicios={resumen['servicios_ok']}/{resumen['servicios_ok'] + resumen['servicios_error']} "
        f"capas={resumen['capas']} "
        f"carpetas={resumen['carpetas_ok']}/{resumen['carpetas_ok'] + resumen['carpetas_error']}"
    )
    for error in resumen["errores"][:5]:
        print(f"  aviso: {error}")
    print(f"detalle: {resumen['salida']}")
    return 0


# --------------------------------------------------------------------------
# mojones
# --------------------------------------------------------------------------


def cmd_mojones_cargar(args) -> int:
    """Carga la capa publica de mojones km (dato estatico, una sola vez)."""
    from sources.siname.mojones import cargar_mojones

    resultado = cargar_mojones(forzar=args.forzar)
    if resultado["estado"] == "ya_cargada":
        print(
            f"mojones_km ya tiene {resultado['existentes']} filas: no hago nada. "
            "Usá --forzar para volver a descargar (es idempotente, no duplica)."
        )
        return 0
    print(
        f"mojones: descargados={resultado['descargados']} validos={resultado['validos']} "
        f"descartados={resultado['descartados']} insertados={resultado['insertados']} "
        f"total={resultado['total']}"
    )
    return 0


# --------------------------------------------------------------------------
# red vial
# --------------------------------------------------------------------------


def cmd_red_vial_cargar(args) -> int:
    """Arma `red_vial` (tramos fijos) desde mojones_km y la capa Rutas_RA."""
    from core.geo import LARGO_TRAMO_KM
    from sources.red_vial.carga import cargar_red_vial

    resultado = cargar_red_vial(
        forzar=args.forzar,
        largo_km=args.largo_km or LARGO_TRAMO_KM,
        incluir_provinciales=not args.solo_nacionales,
        origen_provinciales=args.provinciales_de,
    )
    if resultado["estado"] == "ya_cargada":
        print(
            f"red_vial ya tiene {resultado['existentes']} tramos: no hago nada. "
            "Usá --forzar para recalcular (es idempotente, conserva los id)."
        )
        return 0
    print(
        f"red_vial: largo={resultado['largo_km']} km nacionales={resultado['nacionales']} "
        f"provinciales={resultado['provinciales']} insertados={resultado['insertados']} "
        f"actualizados={resultado['actualizados']} total={resultado['total']} "
        f"rutas={resultado['rutas']} con_geometria={resultado['con_geom']}"
    )
    if resultado["tramos_otro_largo"]:
        print(
            f"aviso: {resultado['tramos_otro_largo']} tramos quedaron cargados con otro "
            "largo. Cambiar el largo del tramo pierde el histórico acumulado."
        )

    # El match geográfico persistido (migración 074) se calculó contra la traza
    # anterior: si la traza cambió, el match ya no es el match. El trigger de
    # `red_vial` marcó el cambio y el motor lo repararía en su próxima corrida,
    # pero se reconstruye acá para que `/cobertura` no muestre hasta 30 min un
    # match viejo con cara de actual.
    from core.probabilidad import cargar_reglas, reconstruir_match

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            eventos = reconstruir_match(cur, cargar_reglas())
        con.commit()
        print(
            f"match geográfico reconstruido: {eventos} eventos con geometría "
            "(y sus observaciones)"
        )
    except Exception as exc:  # noqa: BLE001 - la carga ya se hizo y no se pierde
        con.rollback()
        print(
            f"aviso: no se pudo reconstruir el match geográfico ({exc}). "
            "El motor lo reconstruye en su próxima corrida.",
            file=sys.stderr,
        )
    finally:
        con.close()
    return 0


def cmd_catalogos_cargar(args) -> int:
    """Carga catálogos congelados en el repo. SIN credencial SINAME.

    Son la geografía y la identidad de fuentes que hoy sólo bajan con
    credencial: dónde está cada presa, cada playa de camiones, cada puerto.
    Congelarlos es lo que permite levantar una base nueva sin la credencial —
    la medición sigue necesitándola, y eso no se disimula.
    """
    from sources.catalogos import CATALOGOS, cargar

    nombres = [args.catalogo] if args.catalogo else sorted(CATALOGOS)
    filas = []
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            for nombre in nombres:
                filas.append(cargar(cur, nombre))
        con.commit()
    finally:
        con.close()
    _tabla("catálogos cargados desde el repo (sin credencial)", [
        {"catalogo": f["catalogo"], "en_el_repo": f["en_el_repo"],
         "en_la_tabla": f["en_la_tabla"], "congelado": f["congelado_en"]}
        for f in filas
    ])
    return 0


def cmd_catalogos_listar(_args) -> int:
    """Qué catálogos hay congelados y de dónde salieron."""
    from sources.catalogos import CATALOGOS, SOLO_REFERENCIA, cargar_archivo

    for nombre in sorted(set(CATALOGOS) | set(SOLO_REFERENCIA)):
        d = cargar_archivo(nombre)
        print(f"\n== {nombre} ==")
        print(f"  filas      : {len(d.get('filas') or [])}")
        print(f"  congelado  : {d.get('_congelado_en')}")
        print(f"  origen     : {d.get('_origen')}")
        print(f"  qué es     : {d.get('_que_es')}")
        if nombre in SOLO_REFERENCIA:
            print(f"  ⚠️ NO se carga: {SOLO_REFERENCIA[nombre]}")
    return 0


def cmd_departamentos_cargar(args) -> int:
    """Los 529 departamentos del WFS público del IGN (`ign:departamento`).

    Mismo servidor y mismo patrón que `provincias cargar` (migración 095). Hacen
    falta porque la fuente C de las bases históricas no tiene coordenada: su
    unidad espacial ES el departamento.
    """
    from adapters.departamentos import cargar, descargar

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            r = cargar(cur, descargar(), dry_run=args.dry_run)
        if not args.dry_run:
            con.commit()
        print(f"departamentos: {r['escritas']} escritos, {r['descartadas']} descartados "
              f"de {r['recibidas']} recibidos; en la tabla: {r['en_tabla']}")
        if r["motivos"]:
            print(f"  descartes por motivo: {r['motivos']}")
        return 0
    finally:
        con.close()


def cmd_historicos_cargar(args) -> int:
    """ETL de las bases históricas de protección civil (fuentes A/B/C).

    Escribe `eventos_historicos`/`observaciones_historicas`, NO `events`: son un
    corpus de calibración, no hechos operativos. Ver la cabecera de la migración
    142 y `docs/dedupe_fuentes.md`.

    Necesita `uv sync --extra historicos` (pandas/openpyxl/xlrd).
    """
    from pathlib import Path

    from adapters.eventos_historicos import cargar

    directorio = Path(args.dir).expanduser()
    if not directorio.is_dir():
        print(f"no existe el directorio {directorio}")
        return 1
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            r = cargar(cur, directorio, dry_run=args.dry_run)
        if not args.dry_run:
            con.commit()
        print(f"leídas: A={r['leidas']['A']} B={r['leidas']['B']} C={r['leidas']['C']}")
        print(f"mojibake de departamento reparado: {r['mojibake_reparado']} filas")
        print(f"duplicados internos colapsados: {r['duplicados_colapsados']}")
        print(f"observaciones: {r['observaciones']} -> eventos: {r['eventos']}")
        print(f"nivel2 recuperado del KMZ temático: {r['nivel2_recuperado']} "
              f"(NO se usa para calibrar, ver docs/dedupe_fuentes.md 9.1)")
        if r["sin_mapeo"]:
            print(f"  ⚠ etiquetas SIN MAPEO en el YAML: {r['sin_mapeo']}")
        if not args.dry_run:
            print(f"cola de revisión humana: {r['cola_revision']}")
        return 0
    finally:
        con.close()


def cmd_historicos_corpus(args) -> int:
    """Entregable 2a: corpus de texto libre. Sin LLM."""
    from adapters.cortes_gold import escribir_corpus

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            r = escribir_corpus(cur)
        print(f"{r['total']} fragmentos -> {r['archivo']}")
        por_fuente = {}
        for (f, campo), n in r["por_fuente_campo"].items():
            por_fuente[f] = por_fuente.get(f, 0) + n
        print(f"  por fuente: {por_fuente}")
        return 0
    finally:
        con.close()


def cmd_historicos_gold(args) -> int:
    """Entregable 2b: set gold de cortes, extraído con Sonnet.

    Es para EVALUAR, no para entrenar: una vez validado a mano se congela.
    """
    from adapters.cortes_gold import escribir_gold

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            r = escribir_gold(cur, limite=args.limite, dry_run=args.dry_run,
                               rehacer=args.rehacer)
        print(f"candidatos: {r['candidatos']} | ya estaban: {r['ya_estaban']} "
              f"| pendientes: {r['pendientes']}")
        if r.get("dry_run"):
            print("  --dry-run: no se llamó al LLM y NO se escribió el .jsonl "
                  "(un gold lleno de null parece un entregable y no lo es)")
            return 0
        print(f"  extraídos: {r['extraidos']} | sin corte real: {r['sin_corte']} "
              f"| fallidos: {r['fallidos']}")
        print(f"  costo: US$ {r['costo_usd']:.3f}")
        if r.get("interrumpido"):
            print(f"  ⚠ INTERRUMPIDO por el proveedor: {r['interrumpido']}")
            print("    lo extraído quedó en disco; volvé a correr el comando "
                  "para retomar donde quedó")
        return 0
    finally:
        con.close()


def cmd_historicos_revision(args) -> int:
    """Lo que quedó sin resolver y espera a un humano."""
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            cur.execute("""
                SELECT motivo, count(*) FILTER (WHERE NOT resuelto) AS pendientes,
                       count(*) FILTER (WHERE resuelto) AS resueltos
                FROM historicos_revision GROUP BY motivo ORDER BY 2 DESC
            """)
            filas = cur.fetchall()
            if not filas:
                print("cola vacía (¿corriste `historicos cargar`?)")
                return 0
            for f in filas:
                print(f"  {f['motivo']:20s} pendientes={f['pendientes']:5d} "
                      f"resueltos={f['resueltos']}")
            if args.motivo:
                cur.execute("""
                    SELECT id, detalle FROM historicos_revision
                    WHERE motivo = %s AND NOT resuelto ORDER BY id LIMIT %s
                """, (args.motivo, args.limite))
                print()
                for f in cur.fetchall():
                    print(f"  #{f['id']} {json.dumps(f['detalle'], ensure_ascii=False)}")
        return 0
    finally:
        con.close()


def cmd_calibracion_era5(args) -> int:
    """Calibración contra ERA5 de eventos históricos.

    Descarga reanálisis ERA5 para puntos con eventos, extrae ventanas
    antecedentes (T-10 a T+2) y grupo de control (mismo mes sin evento),
    calcula umbrales candidatos por sensibilidad/especificidad/PPV.

    Genera CSV de eventos y controles, y documento de calibración.
    """
    from pathlib import Path

    from adapters.calibracion_era5 import correr_piloto

    configurar_logging(args.verboso)

    puntos_json = Path(
        "data/calibracion/puntos_piloto.json"
    )

    if not puntos_json.exists():
        print(f"ERROR: {puntos_json} no existe. Ejecutar primero el muestreo.")
        return 1

    out_dir = correr_piloto(
        puntos_json,
        fecha_desde=args.fecha_desde,
        fecha_hasta=args.fecha_hasta,
        dry_run=args.dry_run,
    )

    if out_dir:
        print(f"\n✓ Calibración completada")
        print(f"  CSV: {out_dir}/eventos_ventanas.csv")
        print(f"  CSV: {out_dir}/controles_dias.csv")
        print(f"  CSV: {out_dir}/umbrales_candidatos.csv")
        return 0

    return 1


def cmd_provincias_cargar(args) -> int:
    """Las 24 provincias del WFS público del IGN (migración 095). Sin credencial.

    Resuelve `red_vial.provincia` por GEOMETRÍA, que hasta ahora salía a medias
    de un diccionario de acrónimos de organismos (10 de 20 cubiertos).
    """
    from sources.red_vial.provincias import (
        asignar_a_red_vial,
        cargar,
        construir_partes,
        descargar,
        discrepancias_fdc_vs_geom,
    )

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            r = cargar(cur, descargar())
            print(f"provincias en la tabla: {r['provincias']} "
                  f"({r['escritas']} escritas, {r['descartadas']} descartadas)")
            if r["provincias"] != 24:
                print(f"⚠️  se esperaban 24 provincias y hay {r['provincias']}")

            if not args.solo_capa:
                # Sin las partes, el join contra el polígono de Tierra del Fuego
                # (3.269.176 vértices con el reclamo antártico) tardaba más de
                # 10 minutos. Ver migración 096.
                pr = construir_partes(cur)
                print(f"partes de provincia utilizables: {pr.get('partes')} "
                      f"(máx. {pr.get('max_vertices')} vértices cada una)")
                a = asignar_a_red_vial(cur, solo_faltantes=args.solo_faltantes)
                _tabla("provincia de cada tramo de red_vial", [{
                    "tramos": a.get("tramos"),
                    "por_geometria": a.get("por_geometria"),
                    "por_acronimo": a.get("por_acronimo"),
                    "sin_provincia": a.get("sin_provincia"),
                    "tocados_ahora": a.get("tocados"),
                }])
                # La pregunta que el modelo hace posible: ¿el acrónimo y el
                # polígono dicen lo mismo? Un UPDATE ciego la habría tapado.
                disc = discrepancias_fdc_vs_geom(cur)
                if disc:
                    _tabla(
                        "⚠️ tramos donde el acrónimo y la geometría discrepan",
                        [{"por_acronimo": d["por_acronimo"],
                          "por_geometria": d["por_geometria"],
                          "tramos": d["tramos"]} for d in disc],
                    )
                else:
                    print("\nel acrónimo y la geometría no discrepan en ningún tramo")
        con.commit()
    finally:
        con.close()
    return 0


def cmd_red_vial_ign_sombra(args) -> int:
    """La traza provincial del IGN al lado de la nuestra (migración 094).

    Es el paso que va ANTES de cualquier reemplazo: recargar `red_vial` reasigna
    `evento_tramo`, `tramo_zona_smn`, `tramo_celda_clima`, `tramo_vigilancia` y
    `amenazas`, así que descubrir después cuánto se movió es el orden equivocado.
    """
    from sources.red_vial.ign_sombra import (
        TOPE_BUSQUEDA_M,
        cargar,
        comparar,
        descargar,
        resumen,
    )

    tope = args.tope_m or TOPE_BUSQUEDA_M
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            if args.cargar:
                rasgos = descargar()
                r = cargar(cur, rasgos)
                con.commit()
                print(f"cargadas {r['cargadas']} líneas del IGN ({r['km']} km), "
                      f"{r['descartadas']} descartadas por venir sin geometría")

            cur.execute("SELECT count(*) AS n FROM red_vial_ign_sombra")
            if cur.fetchone()["n"] == 0:
                print("`red_vial_ign_sombra` está vacía: correr con `--cargar` primero")
                return 1

            if args.comparar:
                print("recalculando la cobertura (un KNN por tramo, ~4 min)…")
                res = comparar(cur, tope_m=tope)
                con.commit()
            else:
                # Leer NO recalcula: el paso caro se pide explícito.
                cur.execute("SELECT count(*) AS n FROM red_vial_ign_cobertura")
                if cur.fetchone()["n"] == 0:
                    print("`red_vial_ign_cobertura` está vacía: correr con `--comparar`")
                    return 1
                res = resumen(cur, tope_m=tope)
                con.rollback()
    finally:
        con.close()

    p = res["provincial"]
    total = p.get("tramos") or 0
    if not total:
        print("no hay tramos provinciales con geometría para comparar")
        return 0

    def _pct(n):
        return f"{100.0 * (n or 0) / total:5.1f}%"

    _tabla(
        f"nuestros {total} tramos provinciales contra la traza del IGN "
        f"(tope de búsqueda {res['tope_m']} m)",
        [
            {"distancia": "≤ 100 m", "tramos": p.get("a_100m"), "pct": _pct(p.get("a_100m"))},
            {"distancia": "≤ 250 m", "tramos": p.get("a_250m"), "pct": _pct(p.get("a_250m"))},
            {"distancia": "≤ 500 m", "tramos": p.get("a_500m"), "pct": _pct(p.get("a_500m"))},
            {"distancia": f"≤ {res['tope_m']} m",
             "tramos": p.get("con_linea_ign"), "pct": _pct(p.get("con_linea_ign"))},
            {"distancia": "el IGN NO lo tiene",
             "tramos": total - (p.get("con_linea_ign") or 0),
             "pct": _pct(total - (p.get("con_linea_ign") or 0))},
        ],
    )
    print(f"\nmediana de la distancia al IGN: {p.get('mediana_m')} m")

    _tabla(
        "por IDE de origen: cuántos de nuestros tramos reproduce el IGN (≤ 250 m)",
        [
            {
                "ide": f["ide"][:26],
                "tramos": f["tramos"],
                "cubiertos": f["cubiertos"],
                "pct": f"{100.0 * f['cubiertos'] / f['tramos']:.1f}%",
                "veredicto": "HUECO" if f["cubiertos"] / f["tramos"] < 0.5 else "",
            }
            for f in res["por_ide"]
        ],
    )

    _tabla(
        "por vialidad del IGN: qué trae que nuestra red NO cubre (sin tramo a ≤250 m)",
        [
            {
                "fdc": (f["fdc"] or "—")[:26],
                "features": f["features"],
                "km": f["km"],
                "sin_cubrir": f["sin_tramo_cerca"],
                "pct": f"{100.0 * f['sin_tramo_cerca'] / f['features']:.1f}%",
            }
            for f in res["por_fdc"]
        ],
    )
    print(
        "\nEsto NO decide el reemplazo: dice cuánto de nuestra traza reproduce el IGN "
        "y dónde no llega. Recargar `red_vial` reasigna evento_tramo, tramo_zona_smn, "
        "tramo_celda_clima, tramo_vigilancia y amenazas."
    )
    return 0


# --------------------------------------------------------------------------
# puentes
# --------------------------------------------------------------------------


def cmd_puentes_cargar(args) -> int:
    """Carga el listado de puentes limitados de la DNV (dato estructural)."""
    from sources.vialidad_nacional.puentes import ErrorPuentes, cargar_puentes, completar_geom_wfs

    try:
        resultado = cargar_puentes(forzar=args.forzar, url=args.url)
    except ErrorPuentes as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if resultado["estado"] == "ya_cargada":
        print(
            f"puentes_limitados ya tiene {resultado['existentes']} filas: no hago nada. "
            "Usá --forzar para volver a descargar (es idempotente, no duplica)."
        )
    else:
        print(
            f"puentes: filas={resultado['filas']} validas={resultado['validas']} "
            f"descartadas={resultado['descartadas']} insertadas={resultado['insertadas']} "
            f"con_geometria={resultado['con_geometria']} total={resultado['total']} "
            f"total_con_geometria={resultado['total_con_geometria']}"
        )
        print(f"pdf: {resultado['url']}")

    if args.wfs:
        wfs = completar_geom_wfs()
        print(
            f"wfs (dnv:Puentes_2024): sin_geom_antes={wfs['sin_geom_antes']} "
            f"matcheados={wfs['matcheados']} sin_geom_despues={wfs['sin_geom_despues']} "
            f"no_matcheados={wfs['no_matcheados']}"
        )
        if wfs["no_matcheados"]:
            print("no matcheados: ver docs/puentes_sin_geom.md")
    return 0


# --------------------------------------------------------------------------
# pronostico-pasado
# --------------------------------------------------------------------------


def cmd_pronostico_pasado_cargar(args) -> int:
    """Backfill de qué decía el pronóstico N días antes, para el backtest.

    No es una fuente del scheduler: el pasado no cambia. Ver
    sources/pronostico_pasado/carga.py."""
    from datetime import date

    from sources.pronostico_pasado.carga import cargar

    desde = date.fromisoformat(args.desde)
    hasta = date.fromisoformat(args.hasta) if args.hasta else date.today()
    variables = tuple(args.variables.split(",")) if args.variables else None

    try:
        r = cargar(
            desde, hasta,
            variables=variables or ("precipitation",),
            anticipos=args.anticipos,
            todas=args.todas,
            solo_verificados=args.solo_verificados,
            en_estaciones=args.en_estaciones,
            limite=args.limite,
            dry_run=args.dry_run,
        )
    except ValueError as exc:
        print(f"error: {exc}")
        return 2

    p = r.presupuesto
    print(f"celdas objetivo: {r.celdas} — días: {p.dias} — variables: {p.variables} — "
          f"anticipos: 0..{args.anticipos}")
    print(f"presupuesto: {p.llamadas} llamadas (1 por celda), hasta {p.filas:,} filas")
    if r.dry_run:
        print("[dry-run] no se pidió ni se escribió nada")
        return 0
    if not r.celdas:
        print("ninguna celda con hechos registrados en el rango: no hay contra qué "
              "comparar un pronóstico. Probá --todas o un rango con eventos.")
        return 0
    print(f"celdas pedidas: {r.celdas_pedidas} — filas leídas: {r.filas_leidas:,} — "
          f"escritas: {r.filas_escritas:,} ({r.filas_nuevas:,} nuevas)")
    if r.sin_cuota:
        print(f"AVISO: {r.sin_cuota} celdas quedaron SIN PEDIR por cuota agotada")
    if r.descartes:
        print("descartes: " + ", ".join(f"{k} {v}" for k, v in sorted(r.descartes.items())))
    return 0


# --------------------------------------------------------------------------
# subcuencas
# --------------------------------------------------------------------------


def cmd_red_vial_elevacion(args) -> int:
    """Carga la altura de cada tramo y de cada celda de clima.

    Es lo que después permite que un pronóstico de nieve distinga el paso
    cordillerano del camino del valle dentro de la misma celda de 30 km. Ver
    sources/red_vial/elevacion.py."""
    from sources.red_vial.elevacion import LOTE_PUNTOS, ErrorElevacion, cargar

    try:
        r = cargar(recargar=args.recargar, limite=args.limite, dry_run=args.dry_run)
    except ErrorElevacion as exc:
        print(f"error: {exc}")
        return 2

    llamadas = -(-r.tramos // LOTE_PUNTOS) + -(-r.celdas // LOTE_PUNTOS)
    print(f"tramos sin altura: {r.tramos:,} — celdas sin altura: {r.celdas:,} — "
          f"~{llamadas} llamadas de hasta {LOTE_PUNTOS} puntos")
    if r.dry_run:
        print("[dry-run] no se pidió ni se escribió nada")
        return 0
    print(f"escritos: {r.tramos_escritos:,} tramos, {r.celdas_escritas:,} celdas "
          f"({r.llamadas} llamadas)")
    if r.sin_dato or r.fuera_de_banda:
        print(f"descartados: {r.sin_dato} sin dato, {r.fuera_de_banda} fuera de banda")
    if r.sin_cuota:
        print(f"AVISO: {r.sin_cuota} quedaron SIN PEDIR por cuota agotada")
    if r.cuota_diaria_agotada:
        # No es un fallo: la carga es reanudable y volver mañana cuesta
        # exactamente lo que falta.
        print("La API no acepta más llamadas hoy (tope diario del plan gratuito).")
        print("La carga se corta acá y RETOMA SOLA desde donde quedó: "
              "volvé a correr el mismo comando mañana.")
    if r.muestra:
        print("los más altos (sanity check: el paso más alto tiene que estar arriba):")
        for m in r.muestra:
            print(f"  {m['ruta']:<8} km {m['km_desde']:<7} {m['elevacion_m']} m")
    return 0


def cmd_pronostico_pasado_verificar(args) -> int:
    """¿Acierta el pronóstico? Contra pluviómetros, no contra sí mismo.

    NO contesta si acierta el motor: eso es `cli.py backtest correr`. Ver
    sources/pronostico_pasado/verificacion.py."""
    from datetime import date

    from sources.pronostico_pasado.verificacion import (
        ObservacionNoComparable, imprimir, verificar,
    )

    desde = date.fromisoformat(args.desde)
    hasta = date.fromisoformat(args.hasta) if args.hasta else date.today()
    try:
        imprimir(verificar(desde, hasta, umbral_mm=args.umbral,
                           fuente_observacion=args.observacion))
    except ObservacionNoComparable as exc:
        print(f"error: {exc}")
        return 2
    return 0


def cmd_subcuencas_cargar(args) -> int:
    """Carga los 274 polígonos de subcuenca pluviométrica del INA (catálogo
    estático) y recalcula `tramo_subcuenca` contra `red_vial`.

    Es la geometría de la PMA. La serie la trae la fuente `ina_pma` con el
    scheduler; acá sólo va el catálogo, y aparte, porque la capa con la serie
    no se puede pedir con geometría (ver sources/ina_pma/FUENTE.md)."""
    from sources.ina_pma.carga import cargar_subcuencas

    r = cargar_subcuencas(dry_run=args.dry_run)
    if r["dry_run"]:
        print(f"[dry-run] subcuencas: {r['features']} polígonos "
              f"({r['sin_geometria']} sin geometría o sin sitecode), no se escribió nada")
        return 0
    print(f"subcuencas: {r['escritas']} polígonos ({r['nuevas']} nuevos) — "
          f"tramo_subcuenca: {r['pares']} pares sobre {r['tramos']} tramos")
    return 0


# --------------------------------------------------------------------------
# volcanes
# --------------------------------------------------------------------------


def cmd_volcanes_cargar(args) -> int:
    """Carga el inventario de volcanes de SEGEMAR (catálogo estático) y
    recalcula `tramo_volcan` contra `red_vial`. Con `--gvp`, además suma los
    volcanes chilenos/binacionales del GVP (Smithsonian) a ≤100 km de
    `red_vial`, sin duplicar lo que ya cargó SEGEMAR."""
    from sources.segemar.carga import cargar_volcanes

    resultado = cargar_volcanes(forzar=args.forzar)
    if resultado["estado"] == "ya_cargada":
        print(
            f"volcanes ya tiene {resultado['existentes']} filas: no descargo de nuevo. "
            "Usá --forzar para volver a bajar el WFS (es idempotente, no duplica). "
            f"tramo_volcan igual se recalculó: {resultado['tramos_asociados']} pares "
            f"({resultado['volcanes_con_tramo']} volcanes a menos de "
            f"{resultado['radio_m'] / 1000:.0f} km de algún tramo)."
        )
    else:
        print(
            f"volcanes: descargados={resultado['descargados']} total={resultado['total']} "
            f"tramo_volcan={resultado['tramos_asociados']} pares "
            f"({resultado['volcanes_con_tramo']} volcanes a menos de "
            f"{resultado['radio_m'] / 1000:.0f} km de algún tramo)"
        )

    if args.gvp:
        from sources.gvp.carga import cargar_volcanes_gvp

        gvp = cargar_volcanes_gvp()
        print(
            f"gvp: vistos={gvp['vistos']} relevantes(<={gvp['radio_relevancia_m'] / 1000:.0f}km)="
            f"{gvp['relevantes']} ya_existian={gvp['ya_existian']} insertados={gvp['insertados']} "
            f"tramo_volcan={gvp['tramos_asociados']} pares"
        )
    return 0


# --------------------------------------------------------------------------
# servicios de emergencia (CIPET)
# --------------------------------------------------------------------------


def cmd_servicios_cargar(args) -> int:
    """Carga los KMZ del CIPET (hospitales, comisarías, bomberos) a
    `servicios_emergencia`. Catálogo estático: no es una `source` y no produce
    `events`. Ver ingest/sources/cipet/FUENTE.md."""
    from sources.cipet.carga import cargar_directorio, cargar_kmz, dir_entrada

    if args.archivo:
        resultados = [cargar_kmz(args.archivo, dry_run=args.dry_run)]
    else:
        directorio = args.dir or dir_entrada()
        resultados = cargar_directorio(directorio, dry_run=args.dry_run, mover=args.mover)
        if not resultados:
            print(f"servicios: nada para cargar en {directorio}")
            return 0

    for r in resultados:
        if "error" in r:
            print(f"servicios: {r['archivo']}: FALLÓ: {r['error']}")
            continue
        if r["sin_novedad"]:
            print(
                f"servicios {r['categoria']}: sin_novedad (mismo contenido que la "
                f"última entrega con novedad) filas={r['filas']} "
                f"descartadas={r['descartadas']} archivo={r['archivo']}"
            )
        else:
            print(
                f"servicios {r['categoria']}: filas={r['filas']} altas={r['altas']} "
                f"cambios={r['cambios']} bajas={r['bajas']} "
                f"descartadas={r['descartadas']} "
                f"tramo_servicio={r['tramos_asociados']} pares "
                f"archivo={r['archivo']}" + ("  [dry-run]" if r["dry_run"] else "")
            )
    return 0


def cmd_servicios_estado(args) -> int:
    """Por categoría: última entrega, si trajo novedad y cuántas de todas las
    entregas la trajeron. Contesta la pregunta que motivó el catálogo: el
    archivo llega todos los días, ¿alguna vez cambia?"""
    from sources.cipet.carga import estado

    filas = estado()
    if not filas:
        print("servicios: sin cargas registradas todavía")
        return 0

    for f in filas:
        print(
            f"{f['categoria']:<10} vigentes={f['vigentes']:<6} "
            f"de_baja={f['dados_de_baja']:<4} "
            f"entregas={f['entregas']} (con novedad: {f['entregas_con_novedad']})"
        )
        print(
            f"           última: {f['cargado_en']:%Y-%m-%d %H:%M} "
            f"{'sin novedad' if f['sin_novedad'] else 'CON NOVEDAD'} "
            f"filas={f['filas']} altas={f['altas']} cambios={f['cambios']} "
            f"bajas={f['bajas']} descartadas={f['descartadas']}"
        )
        # El dato es de 2021-2023: se publica SIEMPRE, porque un catálogo de
        # 2022 presentado sin fecha se lee como si fuera de hoy.
        print(
            f"           archivo={f['archivo']} hash={f['contenido_hash'][:12]} "
            f"dato más nuevo: {f['dato_mas_nuevo'] or 's/d'}"
        )
    return 0


# --------------------------------------------------------------------------
# peligros (peligros_geologicos)
# --------------------------------------------------------------------------


def cmd_peligros_cargar(args) -> int:
    """Carga el inventario histórico de peligros geológicos de SEGEMAR
    (movimientos de ladera, inundaciones, sismos, erosión hídrica; catálogo
    estático, no una amenaza vigente) y recalcula `tramo_peligro` contra
    `red_vial`."""
    from sources.segemar.peligros import cargar_peligros

    resultado = cargar_peligros(forzar=args.forzar)
    if resultado["estado"] == "ya_cargada":
        print(
            f"peligros_geologicos ya tiene {resultado['existentes']} filas: no descargo "
            "de nuevo. Usá --forzar para volver a bajar las 4 capas (es idempotente, no "
            f"duplica). tramo_peligro igual se recalculó: {resultado['tramos_asociados']} "
            f"pares ({resultado['peligros_con_tramo']} peligros y "
            f"{resultado['tramos_con_peligro']} tramos a menos de "
            f"{resultado['radio_m'] / 1000:.0f} km entre sí)."
        )
    else:
        print(
            f"peligros_geologicos: descargados={resultado['descargados']} "
            f"{resultado['descargados_por_capa']} total={resultado['total']} "
            f"tramo_peligro={resultado['tramos_asociados']} pares "
            f"({resultado['peligros_con_tramo']} peligros y "
            f"{resultado['tramos_con_peligro']} tramos a menos de "
            f"{resultado['radio_m'] / 1000:.0f} km entre sí)"
        )
    return 0


# --------------------------------------------------------------------------
# pasos — reparación de los eventos fusionados por el objectid de GNA
# --------------------------------------------------------------------------
#
# `pasos_gna.id_externo` era el `objectid` de la capa ArcGIS. El 2026-08-18 el
# portal pasó de 99 a 98 registros y **renumeró la capa entera**: San Francisco
# dejó de ser el 89 y el 89 pasó a ser San Sebastián, a 2.900 km. Como
# `dedup._evento_por_id_externo` re-vincula por `(source_id, id_externo)`, cada
# paso heredó el evento del que antes tenía su número: **14 eventos
# `frontera_cerrada` con un MULTIPOINT que abarca dos pasos** (6 activos), y de
# ahí **4 tramos forzados a CRITICAL sobre pasos que GNA daba abiertos** (RN3 en
# Tierra del Fuego, RN7 en Mendoza).
#
# `sources/pasos/gna.py` ya no usa el objectid, pero eso arregla lo que viene,
# no lo que quedó: las observaciones viejas siguen colgadas del evento
# equivocado y su geometría sigue entrando en el `ST_Union` del evento. Esto lo
# separa.
#
# QUÉ HACE, EN ORDEN:
#   1. Reescribe `observations.id_externo` de TODA observación de `pasos_gna`
#      con el nombre canónico (`comun.clave_paso`). Sin esto la identidad vieja
#      sigue viva en la base y el próximo `_evento_por_id_externo` vuelve a
#      pegar por número de fila. Es idempotente: si ya está normalizado, no
#      escribe.
#   2. Para cada evento con observaciones de más de un paso, deja el paso
#      DOMINANTE (el que nombra `events.localidad`, o el de la observación más
#      reciente) y **mueve** las observaciones de los otros al evento que les
#      corresponde: el que ya tiene esa `clave_estable`, o uno nuevo.
#   3. Recalcula los dos lados (`recalcular_evento`) y corre `marcar_vencidos`
#      **sólo sobre los eventos tocados**: un evento creado a partir de
#      observaciones de hace tres días nace `vencido`, no `activo`, o la
#      reparación estaría inventando 14 cortes nuevos.
#
# LO QUE NO PUEDE SEPARAR, Y LO DICE: dos observaciones cuya `localidad` da la
# MISMA clave (el caso `Hua Hum` / `Hua Hum (Fluvial)`: la distinción está en el
# nombre publicado, que no se guardó). Esas se cuentan aparte como
# `no_separables`; el evento del cruce fluvial lo crea la primera corrida con el
# código nuevo y el resto envejece solo.


def _clave_de_paso_de_fila(fila: dict):
    """`(tipo, clave canónica del paso)` de una observación, o None.

    La identidad de un evento de frontera son las dos cosas: el dedup separa
    por `tipo` (Pino Hachado puede estar `frontera_cerrada` para GNA y
    `frontera_demora` para Chile: son dos eventos, y eso es a propósito).
    """
    from sources.pasos.comun import clave_paso

    clave = clave_paso(fila.get("localidad"))
    return (str(fila["tipo"]), clave) if clave else None


SQL_EVENTOS_CON_PASOS_GNA = """
    SELECT e.id, e.tipo::text AS tipo, e.localidad, e.estado::text AS estado,
           e.clave_estable
      FROM events e
     WHERE e.estado <> 'desmentido'
       AND EXISTS (
            SELECT 1 FROM observations o JOIN sources s ON s.id = o.source_id
             WHERE o.event_id = e.id AND s.clave = 'pasos_gna')
     ORDER BY e.id
"""

SQL_OBS_DEL_EVENTO_DE_PASO = """
    SELECT o.id, o.localidad, o.id_externo, o.creado_en, o.tipo::text AS tipo,
           s.clave AS src_clave
      FROM observations o JOIN sources s ON s.id = o.source_id
     WHERE o.event_id = %s
     ORDER BY o.creado_en, o.id
"""


def _evento_canonico_del_paso(cur, tipo: str, clave: str, filas: list[dict]):
    """El evento que le corresponde a `(tipo, paso)`. Lo crea si no existe.

    Orden de búsqueda, y cada paso está por una razón distinta:

    1. **`clave_estable = 'pasos_gna:<clave>'`** — la identidad nueva. Si ya
       existe, es esa y no se discute (la columna es UNIQUE).
    2. **`localidad` normalizada + mismo tipo**, en CUALQUIER estado menos
       `desmentido`, prefiriendo los vivos y después el más reciente. Que un
       `vencido` sea elegible es deliberado: el evento de Cristo Redentor
       existía (10275, cerrado el 18/08) y crear uno nuevo al lado habría
       dejado dos identidades para el mismo paso, que es el bug que esto
       repara. Adoptarlo tampoco lo reabre: `recalcular_evento` sólo mueve
       entre `activo` y `dudoso`, y el estado se recalcula al final con las
       reglas de siempre.
    3. Crear uno, con la fecha real de las observaciones que lo van a sostener
       (no `now()`: el evento no nace hoy, nació cuando la fuente lo publicó).
    """
    from sources.pasos.comun import clave_paso, nombre_canonico

    estable = f"pasos_gna:{clave}"
    cur.execute("SELECT id FROM events WHERE clave_estable = %s", (estable,))
    fila = cur.fetchone()
    if fila is not None:
        return fila["id"], False

    cur.execute(
        """
        SELECT id, localidad FROM events
         WHERE tipo = %s::tipo_evento AND localidad IS NOT NULL
           AND estado <> 'desmentido'
         ORDER BY (estado IN ('activo', 'dudoso')) DESC, ultima_actualizacion DESC
        """,
        (tipo,),
    )
    for candidato in cur.fetchall():
        if clave_paso(candidato["localidad"]) == clave:
            return candidato["id"], False

    cur.execute(
        """
        INSERT INTO events (tipo, localidad, clave_estable,
                            primera_vez_visto, ultima_actualizacion)
        VALUES (%s::tipo_evento, %s, %s, %s, %s)
        ON CONFLICT (clave_estable) DO UPDATE
            SET ultima_actualizacion = events.ultima_actualizacion
        RETURNING id
        """,
        (
            tipo,
            nombre_canonico(clave),
            estable,
            min(f["creado_en"] for f in filas),
            max(f["creado_en"] for f in filas),
        ),
    )
    return cur.fetchone()["id"], True


def cmd_pasos_reparar_fusionados(args) -> int:
    """Separa los eventos de `pasos_gna` que el `objectid` inestable fusionó."""
    from core.dedup import marcar_vencidos, recalcular_evento
    from sources.pasos.comun import clave_paso

    con = obtener_conexion()
    tocados: set[int] = set()
    creados = 0
    movidas = 0
    mezclados = 0
    renombradas = 0
    reclaves = 0
    no_separables: list[int] = []
    detalle: list[str] = []
    try:
        with con.cursor() as cur:
            # ---------------------------------------------------------------
            # 1. La identidad vieja (el número de fila) sale de la base.
            #    Sin esto `_evento_por_id_externo` vuelve a pegar por objectid
            #    en la próxima corrida y deshace la reparación.
            # ---------------------------------------------------------------
            cur.execute(
                """
                SELECT o.id, o.localidad, o.id_externo
                  FROM observations o JOIN sources s ON s.id = o.source_id
                 WHERE s.clave = 'pasos_gna'
                """
            )
            for fila in cur.fetchall():
                nueva = clave_paso(fila["localidad"])
                if nueva and fila["id_externo"] != nueva:
                    cur.execute(
                        "UPDATE observations SET id_externo = %s WHERE id = %s",
                        (nueva, fila["id"]),
                    )
                    renombradas += 1

            # ---------------------------------------------------------------
            # 2. Qué observaciones habla de qué paso, por evento.
            # ---------------------------------------------------------------
            cur.execute(SQL_EVENTOS_CON_PASOS_GNA)
            eventos = cur.fetchall()
            grupos: dict[tuple[str, str], list[dict]] = {}
            origen_de: dict[tuple[str, str], set[int]] = {}
            for evento in eventos:
                cur.execute(SQL_OBS_DEL_EVENTO_DE_PASO, (evento["id"],))
                filas = cur.fetchall()
                claves_del_evento = set()
                for fila in filas:
                    llave = _clave_de_paso_de_fila(fila)
                    if llave is None:
                        continue
                    claves_del_evento.add(llave)
                    grupos.setdefault(llave, []).append(fila)
                    origen_de.setdefault(llave, set()).add(evento["id"])
                if len(claves_del_evento) > 1:
                    mezclados += 1

            # ---------------------------------------------------------------
            # 3. Cada paso a su evento. Un paso cuyas observaciones ya viven
            #    todas en un solo evento no se toca: la reparación tiene que
            #    poder correrse dos veces y no hacer nada la segunda.
            # ---------------------------------------------------------------
            for (tipo, clave), filas in sorted(grupos.items()):
                destino, es_nuevo = _evento_canonico_del_paso(cur, tipo, clave, filas)
                creados += int(es_nuevo)
                sueltas = [f for f in filas if f["id"] is not None]
                cur.execute(
                    "SELECT id FROM observations WHERE id = ANY(%s) AND event_id IS DISTINCT FROM %s",
                    ([f["id"] for f in sueltas], destino),
                )
                a_mover = [f["id"] for f in cur.fetchall()]
                if not a_mover and not es_nuevo:
                    continue
                if a_mover:
                    cur.execute(
                        "UPDATE observations SET event_id = %s WHERE id = ANY(%s)",
                        (destino, a_mover),
                    )
                    movidas += len(a_mover)
                tocados.add(destino)
                tocados.update(origen_de[(tipo, clave)])
                detalle.append(
                    f"  {tipo}/{clave}: {len(a_mover)} obs -> evento {destino}"
                    f"{' NUEVO' if es_nuevo else ''} (venían de "
                    f"{sorted(origen_de[(tipo, clave)])})"
                )

                # La clave estable deja de ser un número de fila. Sólo si está
                # libre: la columna es UNIQUE y una clave ya asignada no se
                # reescribe nunca (ver `dedup._adoptar_clave_estable`).
                cur.execute(
                    """
                    UPDATE events e SET clave_estable = %(nueva)s
                     WHERE e.id = %(id)s
                       AND (e.clave_estable IS NULL
                            OR e.clave_estable ~ '^pasos_gna:[0-9]+$')
                       AND NOT EXISTS (
                            SELECT 1 FROM events x WHERE x.clave_estable = %(nueva)s)
                    """,
                    {"nueva": f"pasos_gna:{clave}", "id": destino},
                )
                reclaves += cur.rowcount or 0

            # Dos observaciones cuyo nombre publicado difería pero cuya
            # `localidad` guardada da la MISMA clave no se pueden separar desde
            # la base: el dato que las distinguía (el paréntesis de modalidad)
            # no se guardó. Es el caso `Hua Hum` / `Hua Hum (Fluvial)`. Se
            # cuentan y se dicen; el evento del cruce fluvial lo crea la primera
            # corrida con el código nuevo.
            # La señal es que UN MISMO documento (una foto del padrón, donde
            # cada paso aparece una vez) produjo dos observaciones con la misma
            # clave: eso no es un re-reporte, es un choque de identidad.
            cur.execute(
                """
                SELECT DISTINCT o.event_id, o.id_externo
                  FROM observations o JOIN sources s ON s.id = o.source_id
                 WHERE s.clave = 'pasos_gna' AND o.event_id IS NOT NULL
                 GROUP BY o.event_id, o.id_externo, o.raw_document_id
                HAVING count(*) > 1
                """
            )
            no_separables = [(f["event_id"], f["id_externo"]) for f in cur.fetchall()]

            # ---------------------------------------------------------------
            # 4. Los dos lados quedan consistentes y en el estado que les toca.
            #    `marcar_vencidos` acotado a lo tocado: un evento reconstruido a
            #    partir de observaciones de hace tres días nace `vencido`, no
            #    `activo`, o la reparación estaría inventando cortes nuevos.
            # ---------------------------------------------------------------
            for event_id in sorted(tocados):
                cur.execute("SELECT 1 FROM events WHERE id = %s", (event_id,))
                if cur.fetchone() is not None:
                    recalcular_evento(cur, event_id, propagar=False)
            resueltos = marcar_vencidos(cur, event_ids=sorted(tocados)) if tocados else 0

            print(f"pasos reparar-fusionados ({'dry-run' if args.dry_run else 'EN FIRME'})")
            print(f"  observaciones de pasos_gna con id_externo normalizado: {renombradas}")
            print(f"  eventos que mezclaban más de un paso: {mezclados}")
            print(f"  observaciones re-vinculadas: {movidas}")
            print(f"  eventos creados: {creados}")
            print(f"  clave_estable que dejó de ser un objectid: {reclaves}")
            print(f"  eventos tocados: {len(tocados)}")
            print(f"  vencidos/huérfanos resueltos entre los tocados: {resueltos}")
            if no_separables:
                print(
                    "  NO separables desde la base (dos filas del MISMO parte con "
                    "la misma clave; el paréntesis de modalidad no se guardó en "
                    "`localidad`). Las separa la primera corrida con el código "
                    f"nuevo: {sorted(set(no_separables))}"
                )
            for linea in detalle:
                print(linea)

            if args.dry_run:
                con.rollback()
                print("\n[dry-run] nada escrito.")
            else:
                con.commit()
                print("\nlisto.")
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()
    return 0


# --------------------------------------------------------------------------
# pasos-ign
# --------------------------------------------------------------------------
#
# NO es una `source` ni toca `config/pasos_fronterizos.yaml`: ese YAML es
# config curada a mano (ver su cabecera) y esto sólo IMPRIME un diff para que
# un humano decida. La comparación de coordenadas no tiene con qué cotejar
# adentro del YAML (no declara lat/lon por paso): se usa como referencia la
# última observación con geometría de punto real de `pasos_ar`/`pasos_gna`/
# `pasos_cl` (las tres fuentes que sí reportan lat/lon), agrupada por el
# mismo id canónico que usa la dedup (`normalizar_nombre_paso`). Un paso sin
# esa referencia se reporta aparte como "sin_referencia", nunca se lo compara
# contra nada inventado.

UMBRAL_PASOS_IGN_KM = 2.0

SQL_COORDS_CONOCIDAS_PASOS = """
    SELECT DISTINCT ON (o.localidad) o.localidad,
           ST_Y(o.geom::geometry) AS lat, ST_X(o.geom::geometry) AS lon
      FROM observations o
      JOIN raw_documents rd ON rd.id = o.raw_document_id
      JOIN sources s ON s.id = rd.source_id
     WHERE s.clave IN ('pasos_ar', 'pasos_gna', 'pasos_cl')
       AND o.geom IS NOT NULL
       AND o.localidad IS NOT NULL
       AND ST_GeometryType(o.geom::geometry) = 'ST_Point'
     ORDER BY o.localidad, o.creado_en DESC
"""


def _pasos_ign_filas(features) -> list[dict]:
    """Features del IGN -> filas planas. Lógica pura, testeable."""
    filas: list[dict] = []
    for feature in features or []:
        props = feature.get("properties") or {}
        geometria = feature.get("geometry") or {}
        if geometria.get("type") != "Point":
            continue
        coords = geometria.get("coordinates") or []
        if len(coords) < 2:
            continue
        nombre = (props.get("nom_pfi") or "").strip()
        if not nombre:
            continue
        cruce = (props.get("cruce_pfi") or "").strip().upper() or None
        filas.append(
            {
                "gid": props.get("gid"),
                "nombre": nombre,
                "prov": props.get("prov"),
                "lat": float(coords[1]),
                "lon": float(coords[0]),
                "cruce_pfi": cruce,
            }
        )
    return filas


def _pasos_ign_continuidad_de(cruce_pfi: str | None) -> str | None:
    """`cruce_pfi` del IGN -> `continuidad_vial` de la migración 077.

    Un caso combinado ("TERRESTRE, FLUVIAL") es ambiguo y no se traduce: no
    hay forma de decidir cuál de las dos declara el IGN sin inventar.
    """
    if not cruce_pfi or "," in cruce_pfi:
        return None
    return {"TERRESTRE": "terrestre", "FLUVIAL": "fluvial", "LACUSTRE": "fluvial"}.get(cruce_pfi)


def _pasos_ign_diff(filas_ign: list[dict], cfg: dict, coords_conocidas: dict,
                     continuidad_conocida: dict) -> dict:
    """El diff en sí. Lógica pura: no toca red ni base, sólo compara dicts."""
    from sources.pasos.comun import normalizar_nombre_paso

    conocidos = (
        set(cfg.get("nombres") or {})
        | set(cfg.get("alias") or {})
        | set((cfg.get("alias") or {}).values())
        | set(cfg.get("regimen") or {})
    )

    faltantes: list[dict] = []
    coords_distintas: list[dict] = []
    continuidad_distinta: list[dict] = []
    sin_referencia: list[dict] = []

    for fila in filas_ign:
        canonico = normalizar_nombre_paso(fila["nombre"], cfg)
        if canonico is None:
            continue
        base = {**fila, "canonico": canonico}

        if canonico not in conocidos:
            faltantes.append(base)
            continue

        ref = coords_conocidas.get(canonico)
        if ref is None:
            sin_referencia.append(base)
        else:
            from core.geo import haversine_km

            dist_km = haversine_km(fila["lat"], fila["lon"], ref[0], ref[1])
            if dist_km > UMBRAL_PASOS_IGN_KM:
                coords_distintas.append(
                    {**base, "lat_conocido": ref[0], "lon_conocido": ref[1],
                     "distancia_km": round(dist_km, 2)}
                )

        continuidad_ign = _pasos_ign_continuidad_de(fila["cruce_pfi"])
        continuidad_yaml = continuidad_conocida.get(canonico)
        if continuidad_ign and continuidad_yaml and continuidad_ign != continuidad_yaml:
            continuidad_distinta.append(
                {**base, "continuidad_ign": continuidad_ign,
                 "continuidad_catalogo": continuidad_yaml}
            )

    return {
        "faltantes": faltantes,
        "coordenadas_distintas": coords_distintas,
        "continuidad_distinta": continuidad_distinta,
        "sin_referencia": sin_referencia,
    }


def _pasos_ign_markdown(diff: dict, total_ign: int) -> str:
    lineas = [
        "# Diff pasos del IGN vs. catálogo propio",
        "",
        f"{total_ign} pasos en la capa IGN "
        "`ign:pasos_de_fronteras_internacionales`. Generado por "
        "`cli.py pasos-ign cargar` — NO modifica `config/pasos_fronterizos.yaml` "
        "ni `paso_continuidad_vial`: es sólo para que un humano decida.",
        "",
        f"## Pasos del IGN que faltan en el YAML ({len(diff['faltantes'])})",
        "",
        "| nombre IGN | prov | canónico | lat | lon | cruce_pfi |",
        "|---|---|---|---|---|---|",
    ]
    for f in diff["faltantes"]:
        lineas.append(
            f"| {f['nombre']} | {f['prov']} | {f['canonico']} | {f['lat']:.5f} | "
            f"{f['lon']:.5f} | {f['cruce_pfi']} |"
        )
    lineas += [
        "",
        f"## Coordenadas que difieren > {UMBRAL_PASOS_IGN_KM:g} km "
        f"({len(diff['coordenadas_distintas'])})",
        "",
        "Referencia: última observación con geometría de punto de "
        "`pasos_ar`/`pasos_gna`/`pasos_cl` para el mismo paso canónico.",
        "",
        "| canónico | lat/lon IGN | lat/lon conocido | distancia (km) |",
        "|---|---|---|---|",
    ]
    for f in diff["coordenadas_distintas"]:
        lineas.append(
            f"| {f['canonico']} | {f['lat']:.5f}, {f['lon']:.5f} | "
            f"{f['lat_conocido']:.5f}, {f['lon_conocido']:.5f} | {f['distancia_km']:g} |"
        )
    lineas += [
        "",
        f"## Continuidad vial: IGN vs. `paso_continuidad_vial` "
        f"({len(diff['continuidad_distinta'])})",
        "",
        "El IGN publica `cruce_pfi` (TERRESTRE/FLUVIAL/LACUSTRE) para cada paso: "
        "es una fuente que la migración 077 no tenía cuando clasificó el catálogo "
        "a mano. Estas filas son candidatas a revisar, no una corrección automática.",
        "",
        "| canónico | cruce_pfi (IGN) | continuidad (catálogo) |",
        "|---|---|---|",
    ]
    for f in diff["continuidad_distinta"]:
        lineas.append(
            f"| {f['canonico']} | {f['cruce_pfi']} | {f['continuidad_catalogo']} |"
        )
    lineas += [
        "",
        f"## Sin referencia de coordenadas ({len(diff['sin_referencia'])})",
        "",
        "Pasos conocidos por el YAML para los que ninguna fuente con lat/lon "
        "real (`pasos_ar`/`pasos_gna`/`pasos_cl`) tiene todavía una observación: "
        "no se comparó ninguna coordenada contra la nada.",
        "",
        "| nombre IGN | canónico |",
        "|---|---|",
    ]
    for f in diff["sin_referencia"]:
        lineas.append(f"| {f['nombre']} | {f['canonico']} |")
    lineas.append("")
    return "\n".join(lineas)


def cmd_pasos_ign_cargar(args) -> int:
    """Diff de pasos del IGN contra `config/pasos_fronterizos.yaml` y
    `paso_continuidad_vial`. Nunca escribe en ninguno de los dos: sólo
    imprime (y, sin --dry-run, deja una muestra + un reporte en docs/)."""
    from sources.pasos.comun import cargar_config
    from sources.red_vial.ign import descargar_pasos

    datos = descargar_pasos()
    features = datos.get("features") or []
    filas = _pasos_ign_filas(features)
    cfg = cargar_config()

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            cur.execute(SQL_COORDS_CONOCIDAS_PASOS)
            coords_por_localidad = {f["localidad"]: (f["lat"], f["lon"]) for f in cur.fetchall()}
            cur.execute("SELECT paso, continuidad::text AS continuidad FROM paso_continuidad_vial")
            continuidad_conocida = {f["paso"]: f["continuidad"] for f in cur.fetchall()}
    finally:
        con.close()

    from sources.pasos.comun import normalizar_nombre_paso

    coords_conocidas: dict[str, tuple[float, float]] = {}
    for localidad, punto in coords_por_localidad.items():
        canonico = normalizar_nombre_paso(localidad, cfg)
        if canonico and canonico not in coords_conocidas:
            coords_conocidas[canonico] = punto

    diff = _pasos_ign_diff(filas, cfg, coords_conocidas, continuidad_conocida)

    print(f"pasos-ign: {len(filas)} features con geometría de punto (de {len(features)} totales)")
    print(f"  faltan en el YAML: {len(diff['faltantes'])}")
    for f in diff["faltantes"][:10]:
        print(f"    - {f['nombre']} ({f['prov']}) -> {f['canonico']}")
    print(f"  coordenadas > {UMBRAL_PASOS_IGN_KM:g} km de la referencia: {len(diff['coordenadas_distintas'])}")
    for f in diff["coordenadas_distintas"][:10]:
        print(f"    - {f['canonico']}: {f['distancia_km']} km")
    print(f"  continuidad IGN distinta del catálogo: {len(diff['continuidad_distinta'])}")
    for f in diff["continuidad_distinta"][:10]:
        print(f"    - {f['canonico']}: IGN={f['cruce_pfi']} catálogo={f['continuidad_catalogo']}")
    print(f"  sin referencia de coordenadas: {len(diff['sin_referencia'])}")

    if args.dry_run:
        print("\n[dry-run] no se escribió ningún archivo.")
        return 0

    from core.db import RAIZ_REPO, DIR_INGEST

    muestra = DIR_INGEST / "sources" / "red_vial" / "muestras" / "pasos_ign.geojson"
    muestra.parent.mkdir(parents=True, exist_ok=True)
    muestra.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")

    reporte = RAIZ_REPO / "docs" / "pasos_ign_diff.md"
    reporte.parent.mkdir(parents=True, exist_ok=True)
    reporte.write_text(_pasos_ign_markdown(diff, len(filas)), encoding="utf-8")

    print(f"\nmuestra: {muestra}")
    print(f"reporte: {reporte}")
    return 0


# --------------------------------------------------------------------------
# amenazas
# --------------------------------------------------------------------------


def cmd_amenazas_calcular(args) -> int:
    """Motor de probabilidad por tramo (ver core/probabilidad.py)."""
    from core.probabilidad import calcular_amenazas

    con = obtener_conexion()
    try:
        resumen = calcular_amenazas(
            con,
            ventanas=[args.ventana] if args.ventana else None,
            dry_run=args.dry_run,
        )
    finally:
        con.close()

    m = resumen["matching"]
    print(
        # `eventos_activos` es el universo del motor: `activo` + `dudoso`.
        f"matching evento->tramo: {m['eventos_matcheados']}/{m['eventos_activos']} eventos vivos "
        f"({m['pares']} pares, {m['tramos_con_evento']} tramos); "
        f"por km {m['eventos_por_km']}"
    )
    print(
        f"reglas v{resumen['version_reglas']} | historia {resumen['dias_historia']} d | "
        f"rutas con subida de río {resumen['estaciones_con_subida']}"
        + (" | DRY-RUN (no escribe)" if resumen["dry_run"] else "")
    )
    # COBERTURA: qué fuentes estaban ciegas mientras se calculaba. Se imprime
    # siempre, también cuando no hay ninguna: "ninguna fuente atrasada" es una
    # afirmación, y no decirla convierte el silencio en ambiguo.
    cob = resumen["cobertura"]
    if cob["fuentes_degradadas"]:
        print(
            f"cobertura: {len(cob['fuentes_degradadas'])} de {cob['fuentes_evaluadas']} "
            f"fuentes con más de {cob['tope_ciclos']:g} ciclos de atraso — "
            "las amenazas que alimentan se calculan a ciegas:"
        )
        for clave, d in sorted(cob["detalle"].items()):
            ciclos = (
                f"{d['atraso_ciclos']:.2f} ciclos"
                if d["atraso_ciclos"] is not None
                else "nunca corrió"
            )
            print(f"  {clave:<22} {ciclos} (cada {d['frecuencia_minutos']} min)")
    else:
        print(
            f"cobertura: ninguna de las {cob['fuentes_evaluadas']} fuentes supera "
            f"los {cob['tope_ciclos']:g} ciclos de atraso"
        )
    for ventana, datos in sorted(resumen["ventanas"].items()):
        dist = " ".join(f"{k}={v}" for k, v in datos["distribucion"].items())
        print(
            f"ventana {ventana}h: amenazas={datos['amenazas']} "
            f"escritas={datos['escritas']} crecida={datos['tramos_con_crecida']} "
            f"máx={datos['maxima']:.3f} "
            f"forzadas_por_cierre={datos['forzadas_por_cierre']} | {dist}"
        )
        # El techo de la INFERENCIA, aparte del atajo de cierre confirmado. Sin
        # esto, un CRITICAL se lee como "el modelo cree que se va a cortar"
        # cuando en la practica significa "una autoridad ya lo cerro".
        m = datos.get("modelo_solo") or {}
        if m.get("n"):
            techo = "—" if m["techo"] is None else f"{m['techo']:.3f}"
            print(
                f"  modelo solo (sin cierre forzado): techo {techo} | "
                f"WARNING {m['warning']} | CRITICAL {m['critical']} de {m['n']:,}"
            )
        if datos["cobertura_degradada"]:
            print(
                f"  a ciegas: {datos['cobertura_degradada']} amenazas "
                f"({datos['cobertura_degradada_watch_o_peor']} de WATCH o peor) "
                f"por {', '.join(datos['fuentes_degradadas_en_uso'])}. "
                "El estado NO cambia por esto: es lo que no se pudo mirar."
            )
    return 0


# --------------------------------------------------------------------------
# impactos
# --------------------------------------------------------------------------


def _imprimir_resumen_impactos(resumen: dict, cur) -> None:
    from core.impactos import dias_de_catalogo, resumen_catalogo

    print(
        f"hechos: {resumen['hechos_catalogados']}/{resumen['hechos_considerados']} "
        f"catalogados | descartes: sin consecuencia derivable "
        f"{resumen['descartados_sin_consecuencia']}, sin tramo "
        f"{resumen['descartados_sin_tramo']}"
    )
    print(
        f"filas: nuevas={resumen['filas_nuevas']} "
        f"actualizadas={resumen['filas_actualizadas']} "
        f"sin cambio={resumen['filas_intactas']} "
        f"obsoletas borradas={resumen['filas_obsoletas_borradas']}"
    )
    if resumen["por_fenomeno"]:
        detalle = " ".join(f"{k}={v}" for k, v in sorted(resumen["por_fenomeno"].items()))
        print(f"por fenómeno: {detalle}")
    if resumen["por_consecuencia"]:
        detalle = " ".join(f"{k}={v}" for k, v in sorted(resumen["por_consecuencia"].items()))
        print(f"por consecuencia: {detalle}")
    if resumen["tramos_sin_medicion"]:
        print(
            f"tramos sin ninguna medición en su ventana: {resumen['tramos_sin_medicion']} "
            "(se catalogan como `sin_medicion`: hueco contable, no fenómeno)"
        )
    for tipo in resumen["tipos_sin_mapear"]:
        print(f"AVISO: tipo_evento '{tipo}' sin mapeo de consecuencia; sus hechos quedaron afuera")

    filas = resumen_catalogo(cur)
    total = sum(f["filas"] for f in filas)
    verificadas = sum(f["verificadas"] for f in filas)
    dias = dias_de_catalogo(cur)
    print(f"catálogo: {total} filas, {verificadas} verificadas por un humano, {dias:.2f} días")
    # El número que define si esto ya sirve para algo. Se imprime siempre y no
    # sólo cuando es malo: un catálogo corto que no avisa que es corto invita a
    # calibrar umbrales con ruido.
    if dias < 42:
        print(
            f"  todavía NO alcanza para calibrar nada: {dias:.1f} días de historia. "
            "Hacen falta ~6 semanas de catálogo antes de que un umbral derivado "
            "de acá diga algo que no sea ruido."
        )
    for f in filas:
        rango = (
            f"{f['magnitud_min']}–{f['magnitud_max']}"
            if f["magnitud_min"] is not None
            else "sin magnitud"
        )
        print(
            f"  {f['fenomeno']:<16} {f['consecuencia']:<14} filas={f['filas']:<4} "
            f"con_magnitud={f['con_magnitud']:<4} verificadas={f['verificadas']:<4} {rango}"
        )


# --------------------------------------------------------------------------
# alertas
# --------------------------------------------------------------------------


def cmd_alertas_evaluar(args) -> int:
    """Emite las alertas de las corridas de `amenazas` todavía sin evaluar."""
    from core.alertas import evaluar, texto_de_alerta

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            resumen = evaluar(
                cur,
                dry_run=args.dry_run,
                enviar=not args.sin_webhook,
            )
        if not args.dry_run:
            con.commit()
    finally:
        con.close()

    print(
        f"umbral {resumen['estado_minimo']} · ventanas {resumen['ventanas']} · "
        f"corridas evaluadas {resumen['corridas_evaluadas']} "
        f"(salteadas por antigüedad {resumen['corridas_salteadas']})"
        + (" | DRY-RUN (no escribe)" if resumen["dry_run"] else "")
    )
    print(
        f"candidatos {resumen['candidatos']} → grupos {resumen['grupos']} → "
        f"emitidas {resumen['emitidas']} | suprimidas: "
        f"sin corroborar {resumen['suprimidas']['sin_corroborar']}, "
        f"silencio {resumen['suprimidas']['silencio']}, tope {resumen['suprimidas']['tope']}"
    )
    if resumen["por_estado"]:
        print("por estado: " + " ".join(f"{k}={v}" for k, v in sorted(resumen["por_estado"].items())))
    if resumen["por_fenomeno"]:
        print(
            "por fenómeno: "
            + " ".join(f"{k}={v}" for k, v in sorted(resumen["por_fenomeno"].items()))
        )
    if not resumen["dry_run"]:
        print("entrega: " + " ".join(f"{k}={v}" for k, v in sorted(resumen["entrega"].items())))
    for cuerpo in resumen["alertas"]:
        print("  " + texto_de_alerta(cuerpo))
    if resumen["emitidas"] == 0:
        # Cero alertas es un RESULTADO, no un fallo, y hay que decirlo: con el
        # umbral elegido puede que hoy no haya nada que amerite molestar a nadie.
        print(
            "  (ninguna alerta: o no hubo ascensos de estado por encima del umbral, "
            "o el silencio las cubrió. No significa que las rutas estén bien.)"
        )
    return 0


def cmd_alertas_cap(args) -> int:
    """Regenera el CAP 1.2 de una alerta ya emitida.

    Se REGENERA, no se lee de ninguna columna: el XML es una proyección del
    cuerpo congelado en `alertas.cuerpo` y guardarlo sería tener dos copias de
    la misma verdad. Por eso tampoco lo sirve la web (`docs/cap_salida.md`).

    Lo único que no está en el cuerpo es la geometría, que sale de `red_vial`:
    el grupo es ruta + rango de km, así que los tramos se resuelven por eso.
    Cuando la alerta trae provincias se filtra además por ellas, porque `ruta`
    NO incluye la provincia y "RP2" nombra la RP2 de cada una (ver CLAUDE.md).
    """
    from pathlib import Path

    from core.alertas import config_por_defecto
    from core.cap import serializar_alerta_cap

    cfg = config_por_defecto()
    ccap = (cfg or {}).get("cap") or {}
    sender = str(ccap.get("sender") or "observatorio")
    prefijo = str(ccap.get("prefijo_identifier") or "observatorio")

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            cur.execute(
                """
                SELECT id, clave, emitida_en, ruta, km_desde, km_hasta,
                       provincias, tramo_id, cuerpo
                  FROM alertas WHERE id = %s
                """,
                (args.alerta,),
            )
            fila = cur.fetchone()
            if not fila:
                print(f"no existe la alerta {args.alerta}")
                return 1

            # `references` = el mensaje anterior del MISMO episodio. Sin esto un
            # `Update` no se puede encadenar con lo que se dijo antes y el
            # receptor recibe dos alertas sueltas del mismo temporal.
            cur.execute(
                """
                SELECT id, emitida_en FROM alertas
                 WHERE clave = %s AND emitida_en < %s
                 ORDER BY emitida_en DESC LIMIT 1
                """,
                (fila["clave"], fila["emitida_en"]),
            )
            previa = cur.fetchone()

            # Los tramos del grupo. `ST_DWithin` no entra acá: es una selección
            # por atributos sobre la unidad espacial estable, no un cruce
            # geométrico.
            criterio = {
                "r": fila["ruta"],
                "kd": fila["km_desde"],
                "kh": fila["km_hasta"],
                "prov": list(fila["provincias"] or []),
            }
            filtro = """
                 WHERE ruta = %(r)s
                   AND km_hasta > %(kd)s AND km_desde < %(kh)s
                   AND (cardinality(%(prov)s::text[]) = 0
                        OR provincia = ANY(%(prov)s::text[]))
            """
            cur.execute(f"SELECT id FROM red_vial {filtro} ORDER BY km_desde", criterio)
            tramos = cur.fetchall()
            # La envolvente de los tramos del grupo. CAP publica un polígono, no
            # una polilínea: la caja es la afirmación honesta —"el aviso cae acá
            # adentro"— y no una traza que no medimos. El cast a `geometry` no
            # rompe ningún índice acá: es una agregación sobre un puñado de
            # filas ya filtradas por atributo, no un predicado espacial.
            cur.execute(
                f"""
                SELECT ST_AsGeoJSON(ST_Envelope(ST_Union(geom::geometry)))::text
                       AS caja
                  FROM red_vial {filtro}
                """,
                criterio,
            )
            envolvente = cur.fetchone()
    finally:
        con.close()

    tramo_ids = [t["id"] for t in tramos] or [fila["tramo_id"]]
    poligono = None
    caja = (envolvente or {}).get("caja")
    if caja:
        geo = json.loads(caja)
        if geo.get("type") == "Polygon" and geo.get("coordinates"):
            poligono = [(float(x), float(y)) for x, y in geo["coordinates"][0]]

    referencia = None
    if previa:
        referencia = (
            f"{sender},{prefijo}:{previa['id']},"
            f"{previa['emitida_en'].isoformat(timespec='seconds')}"
        )

    xml = serializar_alerta_cap(
        fila["cuerpo"],
        sender=sender,
        identifier=f"{prefijo}:{fila['id']}",
        referencia=referencia,
        poligono=poligono,
        tramo_ids=tramo_ids,
        prueba=args.prueba,
    )

    if args.salida:
        Path(args.salida).write_text(xml + "\n", encoding="utf-8")
        print(f"escrito {args.salida} ({len(xml)} bytes)")
    else:
        print(xml)
    return 0


def cmd_alertas_listar(args) -> int:
    """Por defecto, sólo las VIGENTES. El histórico sigue estando, con el flag.

    Una alerta expirada no se borra ni se esconde para siempre: se saca del
    listado por defecto porque una cola que sólo crece se deja de mirar, y una
    cola que nadie mira no produce respuestas —o sea ninguna verdad de campo—.
    """
    from core.alertas import expiradas_sin_responder, listar, rendimiento

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            filas = listar(
                cur,
                limite=args.limite,
                solo_sin_responder=args.pendientes,
                incluir_expiradas=args.incluir_expiradas,
            )
            r = rendimiento(cur)
            vencidas = expiradas_sin_responder(cur)
    finally:
        con.close()

    for f in filas:
        marca = "·" if not f["respondida"] else ("✓" if f["con_verdad_de_campo"] else "~")
        # `sin_vencimiento` NO es "vigente para siempre" ni "expirada": es una
        # fila cuyo vencimiento no se pudo calcular, y se dice con su propia
        # marca en vez de fundirla con ninguno de los dos estados.
        vigencia = {"expirada": " VENCIDA", "sin_vencimiento": " sin vencimiento"}.get(
            f["vigencia"], ""
        )
        print(
            f"{marca} #{f['id']:<5} {f['emitida_en']:%d/%m %H:%M} {f['ruta']:<8} "
            f"km {float(f['km_desde']):.0f}–{float(f['km_hasta']):.0f} "
            f"{f['estado']:<8} ({f['estado_previo'] or 'nuevo'}→{f['estado']}) "
            f"{f['tramos']}t p={float(f['probabilidad_max']):.2f} "
            f"[{','.join(f['fenomenos'] or []) or '-'}] entrega={f['entrega']}"
            + (f" vence {f['expira_en']:%d/%m %H:%M}" if f["expira_en"] else "")
            + vigencia
            + (f" decisión={f['decision']}" if f["decision"] else "")
            + (f" qué pasó={f['que_paso']}" if f["que_paso"] else "")
        )
    if not args.incluir_expiradas:
        print("(sólo alertas vigentes; el histórico completo con --incluir-expiradas)")
    # El número que mide si esta pieza sirve. No es cuántas alertas mandamos.
    print(
        f"emitidas={r.get('emitidas', 0)} respondidas={r.get('respondidas', 0)} "
        f"con verdad de campo={r.get('con_verdad_de_campo', 0)} "
        f"impactos manuales={r.get('impactos_manuales', 0)} | "
        f"entrega: entregadas={r.get('entregadas', 0)} fallidas={r.get('fallidas', 0)} "
        f"sin canal={r.get('sin_canal', 0)}"
    )
    # El costo de filtrar por vigencia, dicho y no escondido: cada una de éstas
    # es verdad de campo que se perdió. Se pueden seguir respondiendo.
    if vencidas.get("alertas"):
        print(
            f"expiradas sin responder: {vencidas['alertas']} "
            "(verdad de campo perdida; se ven con --incluir-expiradas y "
            "todavía se pueden responder)"
        )
    return 0


def cmd_alertas_responder(args) -> int:
    """El cierre del círculo: la respuesta escribe verdad de campo en `impactos`."""
    from core.alertas import responder

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            salida = responder(
                cur,
                alerta_id=args.alerta,
                decision=args.decision,
                respondido_por=args.por,
                que_paso=args.que_paso,
                nota=args.nota,
            )
            cur.execute(
                "SELECT count(*) AS n FROM impactos WHERE origen = 'manual'"
            )
            manuales = cur.fetchone()["n"]
        con.commit()
    finally:
        con.close()

    print(
        f"alerta {salida['alerta_id']}: decisión={salida['decision']} "
        f"qué pasó={salida['que_paso'] or '(todavía no se sabe)'} "
        f"impacto={salida['impacto_id'] or '—'}"
    )
    print(f"impactos con origen='manual': {manuales}")
    return 0


def cmd_impactos_registrar(args) -> int:
    """Deriva el catálogo de impactos desde los hechos ya cerrados."""
    from core.impactos import registrar_impactos_de_hechos_cerrados

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            resumen = registrar_impactos_de_hechos_cerrados(cur, solo_nuevos=True)
            _imprimir_resumen_impactos(resumen, cur)
        con.commit()
    finally:
        con.close()
    return 0


def cmd_impactos_backfill(args) -> int:
    """Re-deriva el catálogo desde una fecha, incluidos los hechos ya catalogados.

    Distinto de `registrar`: éste NO saltea los hechos que ya tienen filas. Es
    lo que hay que correr cuando llegan mediciones tarde (el hecho se cerró
    antes que la corrida de clima que cubre su ventana) o cuando cambia el mapeo
    de consecuencias. Nunca pisa una fila que un humano firmó.
    """
    from core.impactos import registrar_impactos_de_hechos_cerrados

    desde = datetime.combine(args.desde, time.min, tzinfo=timezone.utc)
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            resumen = registrar_impactos_de_hechos_cerrados(cur, desde=desde, solo_nuevos=False)
            print(f"backfill desde {args.desde.isoformat()}")
            _imprimir_resumen_impactos(resumen, cur)
        con.commit()
    finally:
        con.close()
    return 0


def cmd_impactos_vigilancia(args) -> int:
    """Recalcula `tramo_vigilancia`: qué fuentes VIALES cubren cada tramo.

    Es la precondición de la mitad negativa del catálogo. Sin esto,
    `impactos no-impactos` no escribe nada (y hace bien).

    A mano SIEMPRE es el rebuild COMPLETO (~20 s): el scheduler ya hace el
    incremental cada 30 min, así que el único motivo para correr esto a mano es
    querer el entero. `--incremental` deja pedir el rápido para comparar.
    """
    from core.impactos import refrescar_vigilancia

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            r = refrescar_vigilancia(cur, completo=not args.incremental)
        con.commit()
    finally:
        con.close()

    obs, tot = r["tramos_observables"], r["tramos_totales"]
    pct = (100.0 * obs / tot) if tot else 0.0
    print(
        f"modo: {r['modo']}"
        + (f" ({r['motivo_completo']})" if r["motivo_completo"] else "")
        + f" — {r['pares_tocados']} pares escritos, observaciones "
          f"{r['desde_observacion_id']}→{r['hasta_observacion_id']}"
    )
    print(f"vigilancia vial: {r['pares']} pares (tramo, fuente) de {r['fuentes']} fuentes")
    print(f"tramos observables: {obs}/{tot} ({pct:.1f}%), "
          f"de los cuales {r['tramos_declarados']} por cobertura declarada")
    print(f"tramos ciegos: {tot - obs} ({100 - pct:.1f}%) — ahí un 'sin_impacto' "
          "sería falso y por eso NO se registra")
    print(f"fuentes viales consideradas: {', '.join(r['fuentes_viales'])}")
    return 0


def cmd_impactos_no_impactos(args) -> int:
    """LA MITAD NEGATIVA: registra "se cruzó el umbral del SMN y no pasó nada".

    Sólo donde había quién mirara. Con `--dry-run` recorre todo y cuenta sin
    escribir, que es como hay que estimar el volumen antes de llenar la tabla.
    """
    from core.impactos import registrar_no_impactos

    desde = (
        datetime.combine(args.desde, time.min, tzinfo=timezone.utc)
        if args.desde else None
    )
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            r = registrar_no_impactos(cur, desde=desde, dry_run=args.dry_run)
        if args.dry_run:
            con.rollback()
        else:
            con.commit()
    finally:
        con.close()

    print(f"ventana {r['ventana'][0]} .. {r['ventana'][1]}"
          + ("  [dry-run: no escribe]" if r["dry_run"] else ""))
    print(f"tramos observables: {r['tramos_observables']}/{r['tramos_totales']} | "
          f"EXCLUIDOS por no ser observables: {r['tramos_excluidos_sin_observabilidad']}")
    print(f"celdas con serie observada: {r['celdas']} | episodios sobre umbral: {r['episodios']} "
          f"| candidatos (tramo × episodio): {r['candidatos']}")
    print(f"filas negativas: nuevas={r['filas_nuevas']} actualizadas={r['filas_actualizadas']} "
          f"sin cambio={r['filas_intactas']}")
    if r["por_fenomeno"]:
        print("  por fenómeno: " + " ".join(f"{k}={v}" for k, v in sorted(r["por_fenomeno"].items())))
    if r["por_nivel"]:
        print("  por nivel SMN: " + " ".join(f"{k}={v}" for k, v in sorted(r["por_nivel"].items())))
    if r["por_region"]:
        print("  por región SMN: " + " ".join(f"{k}={v}" for k, v in sorted(r["por_region"].items())))
    print("descartes: "
          f"hecho reportado={r['descartados_por_hecho']} "
          f"ruta bloqueada={r['descartados_por_ruta_bloqueada']} "
          f"hecho sin ubicar={r['descartados_por_hecho_sin_ubicar']} "
          f"sin fuente andando={r['descartados_sin_fuente_andando']} "
          f"episodio abierto={r['descartados_episodio_abierto']}")
    if r["tope_alcanzado"]:
        print("AVISO: se alcanzó el tope de filas por corrida; la mitad negativa quedó incompleta")
    return 0


def cmd_impactos_importar_siname(args) -> int:
    """Backfill de verdad de campo CORROBORADA desde el histórico del SINAME.

    Es la única función del proyecto que produce etiquetas no circulares de
    origen externo, y hasta hoy no tenía entrada de CLI: corrió una sola vez a
    mano (2026-08-19, 140 filas) y por eso el catálogo quedó con 268.534 filas
    `automatico` derivadas de nuestros propios eventos contra 142 de terceros.

    NO ESCRIBE por default, y no es simetría con el resto del CLI: `impactos`
    es la tabla que no se puede reconstruir si se ensucia, así que el modo
    contable es el default y escribir se pide con `--escribir`.
    """
    from sources.siname_eventos.impactos import importar_impactos_siname

    desde = datetime.combine(args.desde, time.min, tzinfo=timezone.utc)
    hasta = datetime.combine(
        args.hasta or datetime.now(timezone.utc).date(), time.max, tzinfo=timezone.utc
    )
    if hasta <= desde:
        print("error: --hasta tiene que ser posterior a --desde")
        return 2

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            r = importar_impactos_siname(cur, desde, hasta, dry_run=not args.escribir)
        if args.escribir:
            con.commit()
        else:
            con.rollback()
    finally:
        con.close()

    print(f"ventana {args.desde.isoformat()} .. {hasta.date().isoformat()}"
          + ("" if args.escribir else "  [sin --escribir: no escribe]"))
    print(f"eventos cerrados vistos en el portal: {r['vistos']}")
    print(f"filas de impacto: a_insertar={r['a_insertar']} insertadas={r['insertados']}")
    print("descartes: "
          f"sin geometría={r['sin_geometria']} "
          f"fechas inválidas={r['fechas_invalidas']} "
          f"sin tramo={r['sin_tramo']} "
          f"duplicados={r['duplicados']} "
          f"colisión con fila existente={r['colision_indice_existente']}")
    if r.get("por_causa"):
        print("por causa declarada (nivel1 / nivel2 -> fenomeno / consecuencia):")
        for clave, n in sorted(r["por_causa"].items(), key=lambda kv: -kv[1]):
            print(f"  {n:5d}  {clave}")
    if not args.escribir:
        print("Para escribir: repetir con --escribir. Se escribe como "
              "origen='parte_oficial' (migración 133): lo atestigua un organismo, "
              "no lo firmó nadie del observatorio.")
    return 0


def cmd_verificar_senales(args) -> int:
    """¿La señal que emitió el motor se correspondió con lo que midió el instrumento?

    Es el eslabón que SÍ se puede verificar de la cadena
    `pronóstico -> fenómeno -> la ruta se corta`: el pluviómetro es un
    instrumento de un tercero, no una salida nuestra, así que este número NO es
    circular — al revés del backtest, donde 4.636 de 4.843 aciertos lo son.

    ⚠️ Un par sólo existe si HABÍA un instrumento mirando. La ausencia de
    estación no es "llovió 0 mm": con esa confusión la primera versión reportó
    158 pares y falsas alarmas en todos, cuando los pares reales eran 8.
    """
    from core.verificacion_senales import RADIO_ESTACION_M, UMBRAL_MM, verificar

    desde = datetime.combine(args.desde, time.min, tzinfo=timezone.utc)
    hasta = datetime.combine(
        args.hasta or datetime.now(timezone.utc).date(), time.max, tzinfo=timezone.utc
    )
    if hasta <= desde:
        print("error: --hasta tiene que ser posterior a --desde")
        return 2

    r = verificar(
        desde, hasta,
        umbral_mm=args.umbral if args.umbral is not None else UMBRAL_MM,
        ventana_horas=args.ventana,
        radio_estacion_m=(
            args.radio_estacion if args.radio_estacion is not None else RADIO_ESTACION_M
        ),
    )

    print(f"{args.desde.isoformat()} .. {hasta.date().isoformat()} | ventana {args.ventana} h "
          f"| umbral {r.umbral_mm} mm | radio estación "
          f"{args.radio_estacion or RADIO_ESTACION_M} m")
    print(f"pares CON instrumento mirando: {r.pares}   "
          "(sin estación no hay par: una ausencia de medición no es un cero)")

    for region, t in sorted(r.por_region.items()):
        pod, far, csi = getattr(t, "pod", None), getattr(t, "far", None), getattr(t, "csi", None)
        marca = "" if getattr(t, "suficiente", False) else f"  [n<{CASOS_MINIMOS_VS}: no publicable]"
        print(f"  {region:20s} aciertos={getattr(t, 'aciertos', '?'):>4} "
              f"falsas={getattr(t, 'falsas_alarmas', '?'):>4} "
              f"fallos={getattr(t, 'fallos', '?'):>4} "
              f"POD={_num(pod)} FAR={_num(far)} CSI={_num(csi)}{marca}")

    if r.motivos:
        print("NO CALCULABLE  motivos=" + ",".join(r.motivos))
        print("  Los números de arriba están igual, y no se usan para decidir nada.")
    return 0


def _num(v) -> str:
    """Un número con 2 decimales, o un guion si no hay."""
    return "—" if v is None else f"{v:.2f}"


CASOS_MINIMOS_VS = 30


def cmd_patrones(args) -> int:
    """Qué condiciones había cuando el hecho pasó, contra la tasa base del lugar.

    NO evalúa al motor —por eso no lo bloquea la historia de `amenazas`, que son
    6,9 días—: estudia el fenómeno contra la historia del INSTRUMENTO, que en
    `niveles_rio` son 711.583 filas desde 1996.
    """
    from core.patrones import MOTIVOS, estudiar_crecida

    desde = datetime.combine(args.desde, time.min, tzinfo=timezone.utc)
    hasta = datetime.combine(
        args.hasta or datetime.now(timezone.utc).date(), time.max, tzinfo=timezone.utc
    )
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            r = estudiar_crecida(cur, desde, hasta, radio_m=args.radio)
    finally:
        con.rollback()   # sólo tablas temporales y lecturas: nada que persistir
        con.close()

    print(f"crecida · {args.desde.isoformat()} .. {hasta.date().isoformat()} "
          f"· estacion a {r.radio_m} m")
    print(f"hechos: {r.casos} | con estacion cerca: {r.con_estacion} | "
          f"CON LECTURA EN LA FECHA: {r.con_lectura} (en {r.estaciones} estaciones)")
    if r.con_lectura:
        print("\ndonde estaba el rio, contra la propia historia de esa estacion:")
        print(f"  {'umbral':8} {'casos':>7} {'observado':>10} {'por azar':>9} {'veces':>7}")
        for u in ("p99", "p95", "p90", "p50"):
            n = r.sobre.get(u, 0)
            obs = 100.0 * n / r.con_lectura
            esp = 100.0 * r.ESPERADO[u]
            veces = r.enriquecimiento(u)
            print(f"  >= {u:5} {n:7} {obs:9.1f}% {esp:8.1f}% {veces:6.1f}x")
        if r.por_subtipo:
            print("\npor subtipo declarado en el parte:")
            for sub, d in r.por_subtipo.items():
                pct = 100.0 * d["sobre_p95"] / d["casos"] if d["casos"] else 0
                print(f"  {sub:20} n={d['casos']:4} est={d['estaciones']:3} "
                      f"sobre p95={d['sobre_p95']:4} ({pct:.1f}%) "
                      f"bajo la mediana={d['bajo_mediana']}")
    for m in r.motivos:
        print(f"NO PUBLICABLE  {m}: {MOTIVOS[m]}")
    if r.motivos:
        print("  Los numeros de arriba estan igual, y no se usan para decidir nada.")
    return 0


def cmd_reanalisis_backfill(args) -> int:
    """Gasta el SOBRANTE de cuota del día en bajar el pasado de ERA5.

    Pensado para correr todos los días: retoma solo, nunca pide dos veces lo
    mismo, y NUNCA toca la reserva del scheduler --- sus fuentes en vivo
    publican datos que desaparecen, el reanálisis sigue estando mañana.
    """
    from sources.reanalisis.backfill import RESERVA_PARA_EL_SCHEDULER, backfill

    # El default sale del modulo, no se repite aca: dos lugares donde declarar
    # el mismo numero terminan diciendo cosas distintas.
    reserva = args.reserva if args.reserva is not None else RESERVA_PARA_EL_SCHEDULER
    hasta = args.hasta or datetime.now(timezone.utc).date()
    desde = args.desde or (hasta - timedelta(days=int(365.25 * args.anios)))

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            p = backfill(cur, desde, hasta, reserva=reserva,
                         dry_run=args.dry_run, con=None if args.dry_run else con)
        if args.dry_run:
            con.rollback()
        else:
            con.commit()
    finally:
        con.close()

    print(f"ERA5 backfill {p.desde} .. {p.hasta}"
          + ("  [dry-run: no escribe]" if p.dry_run else ""))
    print(f"corpus: {p.celdas} celdas · {p.meses_totales:,} pares (celda, mes)")
    print(f"cobertura: {p.meses_hechos:,} hechos ({p.pct:.1f}%) · "
          f"faltan {p.meses_faltantes:,}")
    print(f"cuota de hoy: disponible {p.unidades_disponibles:,} "
          f"(reserva intocable del scheduler: {reserva:,}) · "
          f"usada ahora {p.unidades_gastadas:,}")
    if not p.dry_run:
        print(f"filas escritas: {p.filas_escritas:,}")
    # La estimacion va contra el presupuesto DIARIO completo, no contra lo que
    # queda ahora: si hoy ya se gasto todo, `disponible` es 0 y dividir por eso
    # da un numero absurdo ("faltan 14.477 corridas"). Lo que se quiere saber es
    # cuantos dias mas a ritmo normal.
    from core.cuotas import tope_diario as _tope
    por_dia = max(1, (_tope("open_meteo", por_defecto=10_000) or 10_000) - reserva)
    dias = p.dias_restantes(por_dia)
    if dias:
        print(f"a este ritmo faltan ~{dias:.0f} corridas diarias mas")
    for linea in p.detalle:
        print(f"  {linea}")
    if p.meses_faltantes == 0:
        print("COMPLETO: no falta nada en esa ventana")
    return 0


def cmd_rios_propagacion(args) -> int:
    """Mide cuanto tarda el agua entre estaciones y reescribe `propagacion_rio`.

    Es el primer parametro del sistema ajustado contra datos en vez de elegido a
    ojo: sale de correlacionar 30 anios de serie, no de un manual.
    """
    from core.rios import calcular

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            r = calcular(cur, maximo=args.maximo)
        if args.dry_run:
            con.rollback()
        else:
            con.commit()
    finally:
        con.close()

    print(f"pares probados: {r['pares_probados']}"
          + ("  [dry-run: no escribe]" if args.dry_run else ""))
    print(f"con desfase identificable: {r['guardados']} "
          f"(de esos, {r['con_anticipacion']} dan MAS de 0 dias de aviso)")
    if r["dias_mediana"] is not None:
        print(f"anticipacion: mediana {r['dias_mediana']} dias, maxima {r['dias_maximo']}")
    print(f"sin dias en comun: {r['sin_dias_en_comun']}")
    if r["descartes"]:
        print("descartados (un desfase inventado es peor que ninguno):")
        for motivo, n in sorted(r["descartes"].items(), key=lambda kv: -kv[1]):
            print(f"  {n:5d}  {motivo}")
    return 0


def _dist(d: dict, unidad: str) -> str:
    """Una distribución en una línea, o el n si está bloqueada."""
    o = d.get("observado") or {}
    if d.get("mediana") is None:
        return (f"n={d.get('n', o.get('n', 0))} no calculable "
                f"(observado p10={o.get('p10')} mediana={o.get('mediana')} "
                f"p90={o.get('p90')} {unidad}, y no significa lo que parece)")
    return (f"n={d['n']} p10={d['p10']} mediana={d['mediana']} p90={d['p90']} "
            f"{unidad}")


def _imprimir_metricas_de_calidad(r: dict) -> None:
    """Lead time, error espacial y Brier: cuándo, dónde y con qué confianza.

    Las tres se imprimen con su `n` adelante y sus motivos abajo. Una métrica
    bloqueada no muestra el número como si fuera válido: muestra el observado
    con la advertencia pegada, porque el bloqueo vive en el tipo de retorno
    (`None`) y no en una nota al pie que se pierde al copiar.
    """
    lead = r.get("lead_time") or {}
    esp = r.get("error_espacial") or {}
    br = r.get("brier") or {}
    if not lead and not esp and not br:
        return

    print(f"LEAD TIME  (¿cuánta anticipación real dio?): {_dist(lead, 'h')}")
    lect = (lead.get("de_nuestra_lectura") or {}).get("observado") or {}
    print(f"    ventanas declaradas por la fuente: "
          f"{lead.get('episodios_con_inicio_declarado')} de "
          f"{(r.get('prediccion') or {}).get('total')} episodios; "
          f"sin aviso previo: {lead.get('episodios_sin_aviso_previo')}")
    if lect.get("n"):
        print(f"    NO es lead time (distancia a NUESTRA ingesta, ventana no "
              f"declarada): n={lect['n']} mediana={lect['mediana']} h")
    h = lead.get("horizonte") or {}
    if h.get("censurado"):
        print(f"    horizonte censurado: {h['horas_de_historia_de_amenazas']} h de "
              f"historia contra ventanas de hasta "
              f"{h['ventana_maxima_emitida_horas']} h")
    for eje in ("por_fenomeno", "por_rol"):
        datos = lead.get(eje) or {}
        if datos:
            print(f"    {eje[4:]}: " + " ".join(
                f"{k}=n{v['n']}/{(v['observado'] or {}).get('mediana')}h"
                for k, v in datos.items()))

    print(f"ERROR ESPACIAL (¿le pegó al tramo?): {_dist(esp, 'km')}")
    print(f"    exactos (0 km): {esp.get('exactos')}; sin aviso en "
          f"{esp.get('radio_km')} km: {esp.get('sin_aviso_en_el_radio')}; "
          f"tramos marcados por episodio: mediana="
          f"{(esp.get('tramos_marcados') or {}).get('mediana')}")

    puntaje = br.get("brier")
    print(f"BRIER      (¿está calibrada la probabilidad?): "
          + (f"{puntaje:.4f}" if puntaje is not None
             else f"no calculable (observado {br.get('brier_sobre_pares_resueltos')}, "
                  f"sesgo {br.get('sesgo')})"))
    print(f"    pares resueltos: {br.get('pares_resueltos')} "
          f"({br.get('positivos')} unos, {br.get('negativos_observados')} ceros "
          f"observados), sin resolver: {br.get('sin_resolver')} "
          f"(la ausencia de impacto NO es un cero)")
    circ = br.get("circulares") or {}
    print(f"    de los unos, circulares: {circ.get('total')} "
          f"(forzados por cierre {circ.get('forzados_por_cierre')}, "
          f"del mismo hecho de su evidencia {circ.get('del_mismo_hecho')})")
    # Y el Brier de lo que NO es circular, que es el único que dice algo sobre
    # calibración. Va pegado al de arriba y con su propio conteo: un Brier sobre
    # 269 pares y uno sobre 7.513 no son comparables aunque los dos sean números
    # entre 0 y 1.
    nc = br.get("no_circular") or {}
    if nc.get("pares"):
        v_nc = nc.get("brier")
        print(f"    └─ Brier NO CIRCULAR (lo único que habla de calibración): "
              + (f"{v_nc:.4f}" if v_nc is not None
                 else f"no calculable ({nc.get('brier_sobre_pares_resueltos'):.4f} crudo)")
              + f" sobre {nc['pares']} pares ({nc['unos']} unos, {nc['ceros']} ceros)")
    bins = br.get("por_bin") or {}
    if bins:
        print("    por bin de probabilidad: " + " ".join(
            f"{k}=n{v['n']}/{v['positivos']}" for k, v in bins.items()))

    for etiqueta, bloque in (("lead time", lead), ("error espacial", esp),
                             ("brier", br)):
        if bloque.get("motivos"):
            print(f"    {etiqueta} no calculable: {','.join(bloque['motivos'])}")


# --------------------------------------------------------------------------
# itinerarios
# --------------------------------------------------------------------------


def cmd_itinerarios_listar(args) -> int:
    """Los itinerarios cargados, con sus tramos y sus HUECOS.

    El hueco se muestra siempre y no detrás de un flag: un itinerario con un
    hueco no es inválido, es un itinerario con un hueco declarado, y esconderlo
    haría creer que la ruta es continua cuando la red cargada no lo es.
    """
    from core.itinerarios import tramos_de_itinerario

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            cur.execute(
                """
                SELECT i.id, i.nombre, i.corredor_id, i.definido_por, i.creado_en,
                       count(t.tramo_id) AS tramos
                  FROM itinerarios i
                  LEFT JOIN itinerario_tramo t ON t.itinerario_id = i.id
                 GROUP BY i.id ORDER BY i.id
                """
            )
            filas = cur.fetchall()
            if not filas:
                print("no hay itinerarios cargados "
                      "(probá `cli.py itinerarios sembrar-corredores`)")
                return 0
            detalle = {f["id"]: tramos_de_itinerario(cur, f["id"]) for f in filas}
    finally:
        con.close()

    _tabla(
        "itinerarios",
        [
            {
                "id": f["id"],
                "nombre": f["nombre"],
                "corredor": f["corredor_id"] or "—",
                "tramos": f["tramos"],
                "huecos": sum(1 for t in detalle[f["id"]] if t.get("hueco_antes")),
                # Cuántos tramos del itinerario NO tienen progresiva oficial. Es
                # el número que dice cuánto de la respuesta se apoya en un km que
                # es desplazamiento sobre la traza y no progresiva de DNV.
                "sin_km_of": sum(
                    1 for t in detalle[f["id"]] if not t.get("km_oficial")
                ),
                "definido_por": f["definido_por"],
            }
            for f in filas
        ],
    )
    if args.itinerario:
        tramos = detalle.get(args.itinerario) or []
        _tabla(
            f"tramos del itinerario {args.itinerario} (en orden de recorrido)",
            [
                {
                    "orden": t["orden"],
                    "tramo": t["tramo_id"],
                    "ruta": t.get("ruta") or "—",
                    "km": f"{t.get('km_desde')}–{t.get('km_hasta')}",
                    "offset_km": t.get("offset_desde_km"),
                    "km_of": "sí" if t.get("km_oficial") else "NO",
                    "hueco": (
                        f"{round((t.get('distancia_hueco_m') or 0) / 1000, 1)} km"
                        if t.get("hueco_antes") else "—"
                    ),
                }
                for t in tramos
            ],
        )
    return 0


def cmd_itinerarios_sembrar(args) -> int:
    """Da de alta un itinerario por cada corredor de `corredores`.

    Idempotente: si el itinerario del corredor ya existe, no lo duplica.
    """
    from core.itinerarios import sembrar_corredores

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            resultado = sembrar_corredores(cur)
        con.commit()
    finally:
        con.close()

    _tabla(
        "corredores sembrados como itinerarios",
        [
            {
                "corredor": r.get("corredor_id"),
                "itinerario": r.get("itinerario_id"),
                "nombre": r.get("nombre"),
                "tramos": r.get("tramos"),
                "huecos": r.get("huecos"),
                "estado": r.get("estado", "—"),
            }
            for r in resultado
        ],
    )
    return 0


# --------------------------------------------------------------------------
# ruta: la consulta que el cliente compra
# --------------------------------------------------------------------------


def cmd_ruta_consultar(args) -> int:
    """Itinerario + salida + duración ⇒ una decisión, con sus razones.

    Es la cadena completa en un comando: `itinerarios` da los tramos en orden,
    `consulta_ruta` cruza esos tramos con la ventana y trae la evidencia sin fuga
    de futuro, y `decision` convierte eso en un estado cerrado.

    NO existe un "salir" y no es un pendiente: sería la afirmación más fuerte
    posible sostenida con la evidencia más débil disponible. El estado más benigno
    (`sin_amenazas_consolidadas`) lleva la leyenda de que una ausencia de alerta
    no autoriza el despacho, y eso es todo lo que el sistema puede decir hoy.
    """
    from core.consulta_ruta import consultar_ruta
    from core.decision import decidir
    from core.itinerarios import tramos_de_itinerario

    salida = args.salida
    if salida.tzinfo is None:
        salida = salida.replace(tzinfo=timezone.utc)
    llegada = salida + timedelta(hours=args.duracion)

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            filas = tramos_de_itinerario(cur, args.itinerario)
            if not filas:
                print(f"el itinerario {args.itinerario} no existe o no tiene tramos")
                return 1
            tramos = [f["tramo_id"] for f in filas]
            consulta = consultar_ruta(cur, tramos, salida, llegada)
        con.rollback()  # es una LECTURA: no escribe nada
    finally:
        con.close()

    decision = decidir(consulta)

    if args.json:
        from dataclasses import asdict

        print(json.dumps(
            {"consulta": consulta, "decision": asdict(decision)},
            indent=2, ensure_ascii=False, default=str,
        ))
        return 0

    print(f"itinerario {args.itinerario}: {len(tramos)} tramos · "
          f"salida {salida:%Y-%m-%d %H:%M} UTC · {args.duracion} h "
          f"· llegada {llegada:%Y-%m-%d %H:%M} UTC")
    print(f"\n>>> {decision.estado.upper()}")
    print(f"    {decision.glosa}")
    print(f"    vigente hasta {decision.vigente_hasta:%Y-%m-%d %H:%M} UTC")

    if decision.razones:
        print(f"\n-- razones ({len(decision.razones)}) --")
        for r in decision.razones:
            # El ORIGEN va primero y en mayúsculas: una razón que viene de una
            # autoridad vial y una que sale del modelo son afirmaciones de
            # naturaleza distinta, y hasta hoy se mezclaban en el mismo CRITICAL.
            print(f"  [{r.origen.upper():9}] {r.tipo:28} {r.texto}")

    if decision.limitaciones:
        # Se AGRUPAN por tipo, con el conteo y los tramos. Sin esto, un itinerario
        # con 15 tramos que nadie mira imprime 15 veces la misma frase: eso es
        # ruido, y el ruido esconde igual que el silencio. El conteo es el dato
        # ("15 de 49") y la frase se dice una vez.
        print(f"\n-- limitaciones ({len(decision.limitaciones)}) --")
        vistas: dict[str, dict] = {}
        for lim in decision.limitaciones:
            g = vistas.setdefault(lim.tipo, {"n": 0, "texto": lim.texto, "tramos": []})
            g["n"] += 1
            if lim.tramo_id is not None:
                g["tramos"].append(lim.tramo_id)
        for tipo, g in vistas.items():
            cuantos = f" ×{g['n']}" if g["n"] > 1 else ""
            print(f"  {tipo}{cuantos}")
            print(f"      {g['texto']}")
            if g["tramos"]:
                muestra = ", ".join(str(t) for t in g["tramos"][:8])
                resto = "" if len(g["tramos"]) <= 8 else f" (+{len(g['tramos']) - 8})"
                print(f"      tramos: {muestra}{resto}")

    # La cobertura va SIEMPRE, incluso cuando no hay nada que reportar: es la
    # pieza que distingue "no encontramos nada" de "nadie miró", y sin ella las
    # dos se leen igual.
    cob = decision.cobertura
    print("\n-- cobertura del itinerario --")
    sin_fuente = cob.tramos_sin_ninguna_fuente
    total = cob.tramos_itinerario or len(tramos)
    print(f"  tramos que nadie mira: {sin_fuente if sin_fuente is not None else '?'}"
          f" de {total}"
          + (f"  ({100 * sin_fuente / total:.1f} %)"
             if sin_fuente is not None and total else ""))
    print(f"  fuentes ciegas al calcular: "
          f"{', '.join(cob.fuentes_ciegas) if cob.fuentes_ciegas else 'ninguna'}")
    print(f"  alguna amenaza con cobertura degradada: {cob.cobertura_degradada}")
    print(f"  backtest calibrado: {cob.backtest_calibrado}"
          + ("" if cob.backtest_calibrado
             else "  <- ninguna de estas recomendaciones está validada contra la realidad"))

    print(f"\n{decision.leyenda}")
    return 0


# --------------------------------------------------------------------------
# fallos de parseo (DLQ, migración 079)
# --------------------------------------------------------------------------


def cmd_fallos_listar(args) -> int:
    """Los documentos cuyo parseo se rompió y todavía nadie arregló.

    Sin esto la cola es invisible: el único aviso era un `log.warning` y el
    `estado = 'parcial'` de la corrida, o sea lo mismo que la migración 079 cita
    como insuficiente en su propia motivación.
    """
    from core.dlq import listar_pendientes

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            filas = listar_pendientes(cur, limite=args.limite)
        con.rollback()
    finally:
        con.close()

    if not filas:
        print("no hay fallos de parseo pendientes")
        return 0
    _tabla(
        f"fallos de parseo pendientes (los {len(filas)} más recientes)",
        [
            {
                "id": f["id"],
                "fuente": f.get("clave") or f.get("fuente") or "—",
                "crudo": f["raw_document_id"],
                "parser": f.get("version_parser"),
                "tipo": f.get("tipo_error"),
                "intentos": f.get("intentos"),
                "visto": f.get("ultima_vez_visto"),
                "detalle": (f.get("detalle_error") or "")[:60],
            }
            for f in filas
        ],
    )
    print("\nPara reintentar uno: `cli.py reprocess --raw-document <crudo>`. "
          "Si anda, el fallo queda resuelto solo.")
    return 0


def cmd_backtest_correr(args) -> int:
    """Precisión y recall del motor contra el catálogo de impactos.

    Reporta por separado detección, predicción y acierto, y excluye siempre las
    revisiones `backfill` salvo que se pida la contraprueba con
    `--incluir-backfill`.
    """
    from core.backtest import correr, guardar

    desde = datetime.combine(args.desde, time.min, tzinfo=timezone.utc)
    hasta = (
        datetime.combine(args.hasta, time.min, tzinfo=timezone.utc)
        if args.hasta else None
    )
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            r = correr(cur, desde=desde, hasta=hasta,
                       incluir_backfill=args.incluir_backfill,
                       alcance=args.alcance)
            if not args.no_guardar:
                r["id_corrida"] = guardar(cur, r)
        con.commit()
    finally:
        con.close()

    if args.json:
        print(json.dumps(r, indent=2, ensure_ascii=False, default=str))
        return 0

    print(f"backtest {r['ventana'][0]} .. {r['ventana'][1]} "
          f"({r['dias_ventana']} d pedidos, {r['dias_historia_amenazas']} d de historia real)")
    h = r["honestidad"]
    print(f"honestidad: amenazas WATCH+ {h['amenazas_aviso']}, admisibles {h['amenazas_admisibles']}, "
          f"descartadas por apoyarse sólo en backfill {h['amenazas_solo_con_backfill']}, "
          f"con revisión del futuro {h['amenazas_con_revision_del_futuro']}")
    print(f"  revisiones en base por motivo: {h['revisiones_backfill_en_base']}")
    v = r["verdad_de_campo"]
    print(f"verdad de campo: {v['episodios']} episodios ({v['filas_de_impactos']} filas), "
          f"de los cuales {v['restriccion_o_peor']} de restricción o peor "
          f"({v['verificados_por_humano']} firmados por un humano) y "
          f"{v['sin_impacto']} negativos")

    for clave, etiqueta, num, den, tasa in (
        ("deteccion", "DETECCIÓN  (¿supimos que existía?)", "detectados", "total", "tasa"),
        ("prediccion", "PREDICCIÓN (¿lo anticipamos en ese tramo?)", "anticipados", "total", "recall"),
        ("acierto", "ACIERTO    (¿de lo que avisamos, cuánto ocurrió?)", "aciertos", "total", "precision"),
    ):
        bloque = r[clave]
        valor = bloque[tasa]
        print(f"{etiqueta}: {bloque[num]}/{bloque[den]} = "
              + (f"{valor:.3f}" if valor is not None
                 else ("no calculable (sin denominador)" if not bloque[den]
                       else "no calculable (ver motivos abajo)")))
        # El recall sobre lo que `probabilidad` de verdad afirma va PEGADO al
        # global y no en un desglose: si queda abajo entre los ejes, se lee como
        # un corte más y no como lo que es —la mitad de la pregunta que el
        # número de arriba mezcla—. Ver `backtest.CONSECUENCIA_NO_TRANSITABLE`.
        nt = bloque.get("no_transitable") or {}
        if nt.get("total"):
            v_nt = nt["recall"]
            print(
                f"    └─ sobre lo que NO SE PASABA (`corte_total`), que es lo "
                f"que `probabilidad` afirma: {nt['anticipados']}/{nt['total']} = "
                + (f"{v_nt:.3f}" if v_nt is not None else "no calculable")
            )
        for eje in ("por_ventana", "por_fenomeno", "por_tipo_de_hecho",
                    "por_consecuencia", "por_region"):
            datos = bloque.get(eje) or {}
            if datos:
                detalle = " ".join(
                    f"{k}={d['aciertos']}/{d['total']}" for k, d in datos.items()
                )
                print(f"    {eje[4:]}: {detalle}")

    _imprimir_metricas_de_calidad(r)

    if r["calculable"]:
        print("resultado CALCULABLE")
    else:
        print(f"resultado NO CALCULABLE  motivos={','.join(r['motivos'])}")
        for m in r["motivos"]:
            print(f"  - {m}: {r['glosa_motivos'][m]}")
        print("  (los números de arriba están igual, y están mal: no los uses para decidir nada)")
    if r.get("id_corrida"):
        print(f"guardado en backtest_corridas id={r['id_corrida']}")
    return 0


def _instante_o_medianoche(d: date) -> datetime:
    """Un `date` de argparse -> `datetime` UTC a medianoche.

    Mismo criterio que `cmd_backtest_correr`/`cmd_impactos_backfill`: lo que
    tipea un operador es un DIA, no un instante, y se ancla a medianoche UTC
    para que `--desde 2026-08-01 --hasta 2026-08-08` cubra la semana entera
    sin depender de en qué huso corre la CLI.
    """
    return datetime.combine(d, time.min, tzinfo=timezone.utc)


def _imprimir_afirmacion(fila: dict) -> None:
    aviso = ""
    if fila.get("consumida_hoy") is False:
        aviso = (
            "  ADVERTENCIA: backtest.completitud_afirmada hoy sólo lee "
            "alcance='global' — esta fila NO desbloquea ningún backtest todavía"
        )
    print(
        f"afirmación #{fila['id']}  [{fila['desde'].isoformat()} .. "
        f"{fila['hasta'].isoformat()})  alcance={fila['alcance']}  "
        f"completo={fila['completo']}{aviso}"
    )
    print(f"  afirmado_por={fila['afirmado_por']}  afirmado_en={fila['afirmado_en'].isoformat()}")
    print(f"  método: {fila['metodo']}")
    if fila.get("nota"):
        print(f"  nota: {fila['nota']}")


def cmd_completitud_afirmar(args) -> int:
    """Firma que el catálogo de impactos está (o no está) completo en una ventana.

    Desbloquea `backtest.completitud_afirmada` y con eso las SEIS métricas del
    backtest, no sólo el recall (`core/backtest.py`, `core/completitud.py`).
    Ningún argumento tiene default: firmar sin querer no puede pasar por
    accidente. Con `--alcance` distinto de `global` la fila queda escrita
    igual, pero HOY no desbloquea nada (el consumidor sólo lee
    `alcance='global'`); el comando avisa si eso pasa.
    """
    from core.completitud import afirmar

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            fila = afirmar(
                cur,
                desde=_instante_o_medianoche(args.desde),
                hasta=_instante_o_medianoche(args.hasta),
                alcance=args.alcance,
                completo=(args.completo == "true"),
                afirmado_por=args.afirmado_por,
                metodo=args.metodo,
                nota=args.nota,
            )
        con.commit()
    finally:
        con.close()
    _imprimir_afirmacion(fila)
    return 0


def cmd_senales(args) -> int:
    """Cuánto llegó a aportar cada señal, y en cuántos avisos participó.

    Existe porque me equivoqué sin él: midiendo a mano sobre 48 h concluí que
    `alerta_smn` era «prácticamente inerte» (techo 0,073). Sobre 7 días su techo
    es 0,346 y participó en 12.371 avisos. Esas 48 h no tenían ni una alerta
    naranja, y el 99,3 % de las del SMN son amarillas.

    El techo de una señal es una propiedad de LA VENTANA tanto como de la señal.
    """
    from core.probabilidad import cargar_reglas, senales_en_sombra, techo_por_senal

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            filas = techo_por_senal(cur, dias=args.dias)
    finally:
        con.close()

    cfg = cargar_reglas()
    sombra = senales_en_sombra(cfg)
    umb = cfg.get("umbrales") or {}
    watch = float(umb.get("watch", 0.40))

    print(f"TECHO POR SEÑAL — ventana de {args.dias} días\n")
    _tabla(
        "aporte máximo y participación",
        [
            {
                "senal": f["senal"] + (" (sombra)" if f["senal"] in sombra else ""),
                "veces": f["veces"],
                "techo": f"{float(f['techo']):.3f}",
                "en_aviso": f["en_aviso"],
            }
            for f in filas
        ],
    )
    mudas = [f["senal"] for f in filas
             if f["en_aviso"] == 0 and f["senal"] not in sombra]
    if mudas:
        print(
            f"\nNunca participaron de un aviso en esta ventana: {', '.join(mudas)}.\n"
            f"Eso NO prueba que estén rotas: puede ser que el fenómeno no haya "
            f"ocurrido.\nAntes de tocarles el peso, ampliá `--dias` y fijate si "
            f"siguen en cero."
        )
    print(
        f"\nUmbral WATCH: {watch:.2f}. Una señal cuyo techo no lo alcanza no puede "
        f"disparar un aviso por sí sola\n(la combinación dentro del fenómeno es el "
        f"MÁXIMO), pero sí puede sumar por corroboración entre roles."
    )
    return 0


def cmd_licencias(args) -> int:
    """Qué permite cada fuente, y cuánto de lo que publicamos depende de eso.

    NO bloquea nada. Hoy el observatorio es interno, y mirar datos públicos para
    uso interno no es lo mismo que redistribuirlos: la línea se cruza el día que
    algo de esto se publique o se venda, y para entonces hay que poder contestar
    «de dónde salió cada dato y qué permite su fuente» sin reconstruirlo a mano.

    Es un reporte y no una alarma a propósito: es una condición estando, no un
    evento. Un WARNING por corrida sobre algo que no cambia tapa a los que sí son
    novedad.
    """
    from core.licencias import postura, sin_relevar

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            filas = postura(cur, dias=args.dias)
            faltan = sin_relevar(cur)
    finally:
        con.close()

    total_ev = sum(f["eventos"] for f in filas)
    print(f"EXPOSICIÓN POR LICENCIA — eventos de los últimos {args.dias} días\n")
    _tabla(
        "reuso comercial × redistribución",
        [
            {
                "reuso_comercial": f["reuso"],
                "redistribucion": f["redistribucion"],
                "fuentes": f["fuentes"],
                "eventos": f["eventos"],
                "%": f"{100 * f['eventos'] / total_ev:.1f}" if total_ev else "—",
            }
            for f in filas
        ],
    )
    permitido = sum(f["eventos"] for f in filas if f["reuso"] == "permitido")
    prohibido = sum(f["eventos"] for f in filas if f["reuso"] == "prohibido")
    if total_ev:
        print(
            f"\nDe {total_ev} eventos, {permitido} ({100 * permitido / total_ev:.0f} %) "
            f"vienen de una fuente con reuso comercial PERMITIDO y {prohibido} "
            f"({100 * prohibido / total_ev:.0f} %) de una donde está PROHIBIDO."
        )
    print(
        f"\n`desconocido` NO es `permitido`: es el default de la columna "
        f"(migración 085).\nSin relevar hoy: {len(faltan)} fuentes activas — "
        f"{', '.join(faltan)}.\nEl relevamiento vive en `docs/licencias_fuentes.md`; "
        f"la auditoría (`pytest -m auditoria`) falla si aparece una nueva."
    )
    return 0


def cmd_completitud_evidencia(args) -> int:
    """Qué mirar antes de firmar que el corpus está completo.

    NO firma ni recomienda firmar: junta la evidencia. La pregunta que contesta
    es «si una ruta de este alcance hubiera estado cortada en esta ventana,
    ¿alguna fuente lo habría dicho?», que es lo único que hace verificable una
    afirmación de completitud en vez de un acto de fe.
    """
    from core.completitud import evidencia_para_firmar

    desde = datetime.combine(args.desde, time.min, tzinfo=timezone.utc)
    hasta = (
        datetime.combine(args.hasta, time.min, tzinfo=timezone.utc)
        if args.hasta else datetime.now(timezone.utc)
    )
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            r = evidencia_para_firmar(cur, args.alcance, desde, hasta)
    finally:
        con.close()

    tramos = "toda la red" if r["tramos"] is None else f"{r['tramos']} tramos"
    print(f"alcance {r['alcance']} ({tramos})")
    print(f"ventana {desde.date()} → {hasta.date()}")
    print(f"fuentes que tocaron el alcance: {', '.join(r['fuentes_que_tocaron_el_alcance']) or '—'}")
    print()
    if r["sin_snapshot"]:
        print("⛔ NINGUNA fuente de snapshot cubrió este alcance en esta ventana.")
        print("   Una fuente que publica sólo lo que hay no dice NADA por omisión,")
        print("   así que no hay con qué sostener un «no pasó nada». No firmes")
        print("   `completo=True` acá; si querés dejar constancia, firmá")
        print("   `completo=False` con el motivo en --nota.")
        return 0

    print("fuentes de SNAPSHOT (las únicas que pueden sostener un «no pasó nada»,")
    print("porque publican el estado COMPLETO del dominio que cubren):")
    for clave in r["fuentes_snapshot"]:
        f = r["corridas"].get(clave) or {}
        hueco = f.get("hueco_max_horas")
        print(
            f"  {clave:28} {f.get('ok', 0)}/{f.get('corridas', 0)} corridas ok"
            + (f"  ·  hueco máximo {hueco:.1f} h" if hueco is not None else "")
        )
    print()
    print("Qué falta que mires vos, y que esto NO puede contestar:")
    print("  · `cli.py paridad` — en una fuente de snapshot tiene que dar 0.")
    print("  · Si el hueco máximo es más largo que un corte típico, durante ese")
    print("    hueco «no pasó nada» y «no lo vimos» son indistinguibles.")
    print("  · Que la fuente cubra de verdad TODO el alcance y no una parte")
    print("    (una vialidad provincial no publica las rutas nacionales).")
    return 0


def cmd_completitud_listar(args) -> int:
    """Todas las afirmaciones, de la más nueva a la más vieja. Nunca se borran."""
    from core.completitud import esta_vigente, listar

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            filas = listar(cur, alcance=args.alcance, limite=args.limite)
            vigentes = {f["id"]: esta_vigente(cur, f) for f in filas}
    finally:
        con.close()

    if not filas:
        print("no hay ninguna afirmación de completitud todavía")
        return 0
    for f in filas:
        _imprimir_afirmacion(f)
        v = vigentes[f["id"]]
        print(
            "  vigente hoy para su propia ventana: "
            + ("—" if v is None else ("sí" if v else "NO (una fila más nueva la reemplaza)"))
        )
    return 0


def cmd_smn_comparar(_args) -> int:
    """Cobertura del camino con credencial contra la del camino público.

    Es el número que hay que tener ANTES de migrar `alertas_smn.fuente`, y la
    razón por la que existe está en el encabezado de `core/comparar_smn.py`.
    """
    from core.comparar_smn import CLAVE_PORTAL, CLAVE_PUBLICA, comparar, glosa

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            r = comparar(cur)
        con.rollback()
    finally:
        con.close()

    _tabla(
        "corridas de cada camino",
        [
            {
                "fuente": clave,
                "corridas_ok": (r["corridas"].get(clave) or {}).get("corridas_ok", 0),
                "ultima_ok": (r["corridas"].get(clave) or {}).get("ultima_ok") or "nunca",
            }
            for clave in (CLAVE_PORTAL, CLAVE_PUBLICA)
        ],
    )

    if not r["por_tipo"]:
        print("\nninguno de los dos tiene eventos activos con tramos: la foto no dice nada")
        return 0

    _tabla(
        "tramos cubiertos ahora, por fenómeno",
        [
            {
                "tipo": f["tipo"],
                "portal": f["tramos_portal"],
                "publico": f["tramos_publica"],
                "ev_portal": f["eventos_portal"],
                "ev_publico": f["eventos_publica"],
            }
            for f in r["por_tipo"]
        ],
    )

    c = r["conjuntos"]
    _tabla(
        "los dos conjuntos de tramos",
        [{
            "solo_portal": c.get("solo_portal"),
            "ambos": c.get("ambos"),
            "solo_publico": c.get("solo_publica"),
            "total_portal": c.get("solo_o_ambos_portal"),
            "total_publico": c.get("solo_o_ambos_publica"),
        }],
    )

    print(f"\nforma de la diferencia: {r['forma']}")
    print(f"  {glosa(r['forma'])}")
    print(
        f"\nSi hoy se migrara a `{CLAVE_PUBLICA}`: "
        f"{r['perdida_al_migrar_tramos']} tramo(s) dejarían de estar marcados, "
        f"{r['ganancia_al_migrar_tramos']} pasarían a estarlo."
    )
    print(
        "Una foto no decide: correr esto varios días. Y la pregunta de fondo "
        "—cuál de los dos acierta— es de precisión y necesita verdad de campo, "
        "que hoy no hay (1 fila `sin_impacto` sobre 38.006 impactos)."
    )
    return 0


def cmd_completitud_corregir(args) -> int:
    """Revoca o corrige una afirmación agregando OTRA fila: nunca pisa ni borra la vieja."""
    from core.completitud import corregir

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            fila = corregir(
                cur,
                corrige_id=args.corrige,
                desde=_instante_o_medianoche(args.desde) if args.desde else None,
                hasta=_instante_o_medianoche(args.hasta) if args.hasta else None,
                alcance=args.alcance,
                completo=(args.completo == "true"),
                afirmado_por=args.afirmado_por,
                metodo=args.metodo,
                nota=args.nota,
            )
        con.commit()
    finally:
        con.close()
    print(f"afirmación #{args.corrige} corregida por la nueva fila #{fila['id']}")
    _imprimir_afirmacion(fila)
    return 0


def cmd_reanalisis_cargar(args) -> int:
    """Reconstruye el clima del pasado (ERA5) sobre las celdas de la grilla.

    Es un backfill manual y no una fuente periódica: el pasado no cambia. Ver
    `ingest/sources/reanalisis/FUENTE.md` y la migración 045 para por qué estas
    filas quedan marcadas (`es_reanalisis`) y con `emitido_en` corrido cinco
    días — sirven para calibrar umbrales, no para medir anticipación.
    """
    from core.probabilidad import reglas_por_defecto
    from sources.reanalisis.carga import cargar, presupuestar

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            resultado = cargar(
                cur,
                desde=args.desde,
                hasta=args.hasta,
                limite_celdas=args.celdas,
                todas=args.todas,
                dry_run=args.dry_run,
                permitir_solape=args.permitir_solape,
                cfg=reglas_por_defecto(),
            )
        if args.dry_run:
            con.rollback()
        else:
            con.commit()
    finally:
        con.close()

    p = resultado.presupuesto
    print(f"\nreanálisis {args.desde.isoformat()} .. {args.hasta.isoformat()}"
          f"{'  [dry-run]' if args.dry_run else ''}")
    p.imprimir("  presupuesto: ")
    if not resultado.celdas:
        print("  sin celdas objetivo: no hay hechos cerrados en esa ventana con tramo "
              "y celda de clima cerca (probá --todas o corré `impactos registrar` antes)")
        return 0
    print(f"  lotes ok={resultado.lotes_ok} fallados={resultado.lotes_fallados}")
    print(f"  filas {'que se escribirían' if args.dry_run else 'escritas'}: "
          f"{resultado.filas_escritas:,}"
          + (f" (nuevas {resultado.filas_nuevas:,})" if not args.dry_run else ""))
    if resultado.muestra:
        print("  celda            medido_en                  lluvia_mm  ráfaga  viento  nieve  temp")
        for fila in resultado.muestra:
            print("  " + " ".join(str(c)[:16].ljust(16) for c in
                                  (fila[0], fila[3].isoformat(), *fila[5:])))
    if args.dry_run and p.lotes > 1:
        print(f"  (dry-run: se bajó 1 lote de {p.lotes}; el resto no se pidió)")

    # El presupuesto de la grilla ENTERA se imprime siempre: es el número que
    # decide si esto escala o no, y no tenerlo a la vista es cómo alguien pide
    # 2.145 celdas por un año sin querer.
    total = presupuestar(2145, args.desde, args.hasta)
    total.imprimir("  si fueran las 2.145 celdas: ")
    return 0


def cmd_ina_catalogo(args) -> int:
    """Barrido único del catálogo del INA -> `estaciones_hidro`.

    Se queda sólo con las estaciones que tienen NIVEL DE ALERTA OFICIAL y están
    a menos de `--radio-km` de un tramo de `red_vial`. Ver
    `ingest/sources/ina/FUENTE.md` para por qué esos dos filtros y por qué 15 km.
    """
    from sources.ina.catalogo import RADIO_RUTA_KM, sincronizar

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            res = sincronizar(cur, radio_km=args.radio_km, dry_run=args.dry_run)
        if args.dry_run:
            con.rollback()
        else:
            con.commit()
    finally:
        con.close()

    print(f"\ncatálogo INA{'  [dry-run]' if args.dry_run else ''}")
    print(f"  series de altura en el catálogo: {res.series_catalogo:,}")
    print(f"  estaciones con nivel de alerta oficial: {res.estaciones_con_umbral}")
    print(f"  ... y a menos de {args.radio_km:g} km de un tramo de red_vial: {res.cerca_de_ruta}")
    if not args.dry_run:
        print(f"  escritas en estaciones_hidro: {res.escritas} (nuevas {res.nuevas}) "
              f"+ {res.ana_escritas} de ANA desde el YAML")

    descartadas = res.estaciones_con_umbral - res.cerca_de_ruta
    if descartadas:
        print(f"  descartadas por lejanía: {descartadas}")

    # El único error de esta fuente que NO se ve mirando el dato: umbral y serie
    # referidos a ceros distintos. Ver `umbrales_sospechosos` en catalogo.py.
    if res.sospechosas:
        print("  UMBRAL SOSPECHOSO (la mediana histórica ya supera el nivel de alerta:")
        print("  el umbral no corresponde al cero que hoy publica la estación):")
        for f in res.sospechosas:
            print(f"    {f['codigo']:>6}  {str(f['nombre'])[:26]:<28} "
                  f"alerta {f['nivel_alerta_cm']} cm / mediana {f['mediana_cm']} cm "
                  f"-> {f['pct_en_alerta']}% de los días")

    por_red: dict[str, int] = {}
    por_prov: dict[str, int] = {}
    for e in res.estaciones:
        por_red[e.red or "?"] = por_red.get(e.red or "?", 0) + 1
        por_prov[e.provincia or "?"] = por_prov.get(e.provincia or "?", 0) + 1
    if por_red:
        print("  por red:")
        for k, v in sorted(por_red.items(), key=lambda kv: -kv[1]):
            print(f"    {v:>4}  {k}")
    if por_prov:
        print("  por provincia:")
        for k, v in sorted(por_prov.items(), key=lambda kv: -kv[1]):
            print(f"    {v:>4}  {k}")
    return 0


def cmd_ina_cargar(args) -> int:
    """Carga histórica de nivel de río del INA (backfill manual).

    No la corre el scheduler: el pasado no cambia. Las filas quedan marcadas
    `carga = 'historico'` con `emitido_en` en la hora de la carga, así que no
    pueden colarse en un backtest de anticipación. Ver la migración 047 y
    `ingest/sources/ina/FUENTE.md`.
    """
    from sources.ina.carga import SolapeConVivo, cargar

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            try:
                res = cargar(
                    cur,
                    desde=args.desde,
                    hasta=args.hasta,
                    limite=args.estaciones,
                    solo=args.solo,
                    nativa=args.nativa,
                    dry_run=args.dry_run,
                    permitir_solape=args.permitir_solape,
                    # Commit por estación: la carga completa son ~25 min y no
                    # tiene sentido que un timeout en la ultima tire todo.
                    con=None if args.dry_run else con,
                )
            except (SolapeConVivo, ValueError) as exc:
                print(f"\ncarga histórica INA: {exc}")
                return 2
        if args.dry_run:
            con.rollback()
        else:
            con.commit()
    finally:
        con.close()

    print(f"\nINA histórico {args.desde.isoformat()} .. {args.hasta.isoformat()}"
          f"{'  [dry-run]' if args.dry_run else ''}"
          f"{'  [resolución nativa]' if args.nativa else '  [pico diario]'}")
    res.presupuesto.imprimir("  presupuesto: ")
    if not res.estaciones:
        print("  sin estaciones objetivo: correr primero `uv run cli.py ina catalogo`")
        return 0
    if args.dry_run:
        print("  (dry-run: no se pidió nada a la API)")
        return 0
    print(f"  estaciones ok={res.estaciones_ok} con error={res.estaciones_con_error}")
    print(f"  observaciones leídas: {res.observaciones_leidas:,}")
    print(f"  filas escritas: {res.filas_escritas:,} (nuevas {res.filas_nuevas:,})")
    if res.detalle:
        peores = sorted(res.detalle, key=lambda d: -d["escritas"])[:5]
        print("  estación                       leídas    filas")
        for d in peores:
            print(f"  {str(d['nombre'])[:28]:<30} {d['leidas']:>7,} {d['escritas']:>8,}")
    return 0


def cmd_ina_validar_pronostico(args) -> int:
    """Contrasta el pronóstico de nivel del INA contra lo que efectivamente pasó.

    NO enciende nada: produce la evidencia con la que se decide si
    `rio_pronostico.habilitada` pasa a `true`. Ver
    `sources/ina_pronostico/validacion.py` para por qué se mide contra
    persistencia y por qué la contingencia va separada del error medio.
    """
    from sources.ina_pronostico.validacion import validar

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            res = validar(cur, args.desde, args.hasta)
    finally:
        con.close()

    print(f"\nvalidación del pronóstico del INA  [{args.desde.date()} → {args.hasta.date()}]")
    print(f"  corridas: {res.corridas}   series: {res.series}   estaciones: {res.estaciones}")
    print(f"  puntos pronosticados: {res.puntos:,}")
    print(f"    de los cuales hindcast (valido_en < emitido_en): {res.puntos_hindcast:,}"
          "   <- el motor ya los excluye")
    print(f"    todavía en el futuro (aún no verificables): {res.puntos_futuros:,}")
    print(f"    huecos de la serie observada: {res.puntos_sin_observacion:,}")
    if res.puntos_unidad_desconocida:
        print(f"    descartados por unidad desconocida: {res.puntos_unidad_desconocida:,}")

    print("\n  error por horizonte (cm), y la persistencia al lado:")
    print(f"    {'horizonte':<14}{'N':>6}{'EAM':>8}{'sesgo':>8}"
          f"{'EAM pers.':>11}{'mejora':>9}")
    for b in res.bins:
        if not b.n:
            continue
        etiqueta = f"{b.desde_h}-{b.hasta_h} h" if b.hasta_h < 10_000 else f">{b.desde_h} h"
        mejora = b.mejora_pct
        print(f"    {etiqueta:<14}{b.n:>6}"
              f"{b.eam_prono_cm:>8.1f}{b.sesgo_prono_cm:>+8.1f}"
              f"{(b.eam_persist_cm if b.eam_persist_cm is not None else float('nan')):>11.1f}"
              f"{(f'{mejora:+.1f}%' if mejora is not None else '—'):>9}")
    print("    (mejora negativa = el pronóstico es PEOR que decir 'sigue igual')")

    c = res.contingencia
    print("\n  cruce del umbral oficial, una fila por corrida y estación:")
    print(f"    aciertos             {c.aciertos:>4}   (dijo que cruza y cruzó)")
    print(f"    falsas alarmas       {c.falsas_alarmas:>4}   (dijo que cruza y no cruzó)")
    print(f"    sorpresas            {c.sorpresas:>4}   (no lo dijo y cruzó)")
    print(f"    correctos negativos  {c.correctos_negativos:>4}")
    print(f"    total clasificado    {c.n:>4}   con {c.eventos_observados} cruce(s) observado(s)")
    print(f"    pendientes           {res.corridas_pendientes:>4}   (tramo verificado < 24 h)")
    print(f"    sin cobertura        {res.corridas_mal_cubiertas:>4}   (serie observada con demasiados huecos)")
    if c.n and not c.eventos_observados:
        print("    SIN NINGUN CRUCE OBSERVADO: la contingencia no dice nada todavía.")
    for caso in c.casos:
        print(f"      {str(caso['estacion'])[:26]:<28} emitido {caso['emitido_en']:%Y-%m-%d %H:%M}  "
              f"alerta {caso['alerta_cm']:.0f}  pronosticó {caso['pico_prono_cm']:.0f}  "
              f"observó {caso['pico_obs_cm']:.0f}  "
              f"{'ACIERTO' if caso['dijo'] and caso['paso'] else ('FALSA ALARMA' if caso['dijo'] else 'SORPRESA')}")
    return 0


def cmd_sources_activar(args) -> int:
    return _cambiar_activa(args.clave, True)


def cmd_sources_desactivar(args) -> int:
    return _cambiar_activa(args.clave, False, args.motivo)


def cmd_sources_reanudar(args) -> int:
    """Limpia a mano la pausa AUTOMÁTICA del cortacircuito (`sources.pausada_hasta`).

    Distinto de `sources activar`: no toca `activa`. Sirve para el caso en
    que ya se corrigió lo que causó la racha de errores (por ejemplo, se
    actualizó la credencial en `.env` tras una pausa por AUTH) y no hace
    falta esperar a que venza el cooldown para que la fuente vuelva a correr.
    """
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            cur.execute(
                "UPDATE sources SET pausada_hasta = NULL, pausada_motivo = NULL WHERE clave = %s",
                (args.clave,),
            )
            if cur.rowcount == 0:
                print(f"error: no existe la fuente '{args.clave}'", file=sys.stderr)
                return 1
        con.commit()
    finally:
        con.close()
    print(f"{args.clave}: pausa levantada")
    return 0


# --------------------------------------------------------------------------
# cuotas (`api_call_counters`)
# --------------------------------------------------------------------------


def _imprimir_cuota(clave: str, d: dict, real: float | None = None) -> None:
    tope = d["tope_usd"]
    pct = f" ({100.0 * d['total'] / tope:.0f}% del tope)" if tope else ""
    print(f"{clave} {d.get('periodo', '')}: US${d['total']:.6f} gastado{pct}")
    print(f"  medido en vivo por el contador : US${d['medido']:.6f}")
    print(f"  semilla (reconstruida)         : US${d['semilla']:.6f}")
    if d["semilla_hasta"]:
        print(f"    corte de la semilla: {d['semilla_hasta'].isoformat()}")
    if d["semilla_motivo"]:
        print(f"    motivo: {d['semilla_motivo']}")
    print(f"  tope mensual                   : "
          f"{'US$%.2f' % tope if tope else 'sin tope configurado'}")
    if real is not None:
        # El contraste que descubrió el bug: el contador decía US$1,31 y las
        # corridas sumaban US$6,98. La diferencia LEGÍTIMA es al revés (el
        # contador ve además el gasto del CLI, que no escribe `ingestion_runs`);
        # si el contador quedara por DEBAJO, falta sembrar.
        print(f"  suma de ingestion_runs del mes : US${real:.6f}"
              f"  → diferencia US${d['total'] - real:+.6f}")
        if d["total"] + 1e-9 < real:
            print("  AVISO: el contador va por DEBAJO de lo que registraron las "
                  "corridas: el tope está mirando menos gasto del real. "
                  "Correr `cli.py cuotas sembrar`.")


def _suma_corridas_del_mes(cur, periodo: str) -> float:
    cur.execute(
        """SELECT coalesce(sum(costo_llm_usd), 0) AS t FROM ingestion_runs
            WHERE costo_llm_usd IS NOT NULL
              AND to_char(iniciada_en AT TIME ZONE 'America/Argentina/Buenos_Aires',
                          'YYYY-MM') = %s""",
        (periodo,),
    )
    return float((cur.fetchone() or {}).get("t") or 0)


def cmd_cuotas_estado(args) -> int:
    """Cuánto lleva gastado el mes y contra qué tope se está comparando."""
    from core import cuotas

    periodo = args.periodo or cuotas.periodo_actual()
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            d = cuotas.desglose_gasto(cur, args.clave, periodo)
            d["periodo"] = periodo
            real = _suma_corridas_del_mes(cur, periodo) if args.clave == "llm" else None
    finally:
        con.close()
    _imprimir_cuota(args.clave, d, real)
    return 0


def cmd_cuotas_sembrar(args) -> int:
    """Reconstruye desde `ingestion_runs` el gasto que el contador no vio.

    El contador de gasto (`api_call_counters.gasto_usd`, migración 100) nació el
    2026-08-18 19:28 y arrancó de cero a mitad de mes: el tope de US$15 se
    comparaba contra US$1,31 cuando `ingestion_runs` ya sumaba US$6,98 de
    agosto. Sembrar deja esa parte en `gasto_semilla_usd`, separada de lo
    medido, y es idempotente (setea, no acumula).
    """
    from core import cuotas

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            d = cuotas.sembrar_gasto_desde_corridas(
                cur, args.clave, periodo=args.periodo, corte=args.corte
            )
            real = _suma_corridas_del_mes(cur, d["periodo"]) if args.clave == "llm" else None
        if args.dry_run:
            con.rollback()
        else:
            con.commit()
    finally:
        con.close()
    if args.dry_run:
        print("[dry-run] nada escrito")
    _imprimir_cuota(args.clave, d, real)
    return 0


# --------------------------------------------------------------------------
# fallos, segunda mitad: los incidentes de drift (migración 084)
#
# `cmd_fallos_listar` vive arriba y es UNO SOLO a propósito: las dos sesiones
# que trabajaron en paralelo escribieron su propia versión, y como quedaron a
# 106 líneas de distancia git las mergeó sin marcar conflicto — `add_parser`
# duplicado levanta `ArgumentError: conflicting subparser` y se lleva puesto
# el CLI entero, no sólo `fallos`.
# --------------------------------------------------------------------------


def cmd_fallos_incidentes(args) -> int:
    """Los fallos agrupados por FORMA de payload, no por documento.

    96 documentos que revientan el mismo día con el mismo `fingerprint_forma`
    son un incidente, no 96 filas: es la lectura que agrega la vista
    `incidentes_drift`.
    """
    from core.dlq import listar_incidentes

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            filas = listar_incidentes(cur, solo_pendientes=not args.todos, limite=args.limite)
        con.rollback()
    finally:
        con.close()

    if not filas:
        print("no hay incidentes de drift" + ("" if args.todos else " pendientes"))
        return 0
    _tabla(
        f"incidentes de drift por forma de payload ({len(filas)})",
        [
            {
                "fuente": f.get("fuente") or "—",
                "parser": f.get("version_parser"),
                "forma": (f.get("fingerprint_forma") or "")[:16],
                "documentos": f.get("documentos"),
                "intentos": f.get("intentos"),
                "desde": f.get("desde"),
                "hasta": f.get("hasta"),
                "estado": "resuelto" if f.get("resuelto") else "pendiente",
            }
            for f in filas
        ],
    )
    return 0


# --------------------------------------------------------------------------
# martin: elicitación de reglas de tránsito
# --------------------------------------------------------------------------


def cmd_martin_iniciar(args) -> int:
    """Inicia una conversación interactiva para capturar una regla."""
    from core.elicitacion_martin import ElicitadorRegla, marcar_confirmacion

    tramo_id = args.tramo_martin_id
    elicitador = ElicitadorRegla(tramo_martin_id=tramo_id)

    print(elicitador.primer_turno())
    while True:
        respuesta = input("\nMartin: ").strip()
        if not respuesta:
            continue
        if respuesta.lower() in ("salir", "exit", "q"):
            print("Cancelado.")
            return 0

        pregunta_siguiente, fin = elicitador.procesar_turno(respuesta)
        print(f"\nSistema: {pregunta_siguiente}")
        if fin:
            break

        # Confirmación especial
        if "¿Eso es" in pregunta_siguiente or "¿Eso es correcto?" in pregunta_siguiente:
            confirmacion = input("\nMartin: ").strip().lower()
            if confirmacion in ("sí", "si", "s", "yes", "y"):
                marcar_confirmacion(elicitador)
                if elicitador.confirmar_y_persistir():
                    print("Regla guardada exitosamente.")
                    return 0
                else:
                    print("Error al guardar la regla.")
                    return 1
            else:
                print("Volvamos a empezar.")
                return 0

    return 0


# --------------------------------------------------------------------------


def construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="cli.py", description="Observatorio de riesgo vial")
    parser.add_argument("-v", "--verboso", action="store_true")
    sub = parser.add_subparsers(dest="comando", required=True)

    p_db = sub.add_parser("db", help="base de datos")
    sub_db = p_db.add_subparsers(dest="sub", required=True)
    p_db_mig = sub_db.add_parser("migrate", help="aplicar migraciones pendientes")
    p_db_mig.add_argument(
        "--check", action="store_true",
        help="no aplica nada: revisa la secuencia (pendientes, numeros repetidos, "
             "huecos no declarados, aplicadas sin archivo) y sale != 0 si hay algo",
    )
    p_db_mig.set_defaults(func=cmd_db_migrate)

    p_cor = sub.add_parser("corredores", help="corredores")
    sub_cor = p_cor.add_subparsers(dest="sub", required=True)
    sub_cor.add_parser("sync", help="upsert desde corredores.yaml").set_defaults(func=cmd_corredores_sync)

    p_run = sub.add_parser("run", help="correr una fuente")
    p_run.add_argument("--source")
    p_run.add_argument("--all", action="store_true")
    p_run.add_argument("--corredor")
    p_run.add_argument("--dry-run", action="store_true")
    p_run.set_defaults(func=cmd_run)

    p_rep = sub.add_parser("reprocess", help="reprocesar un documento crudo")
    p_rep.add_argument("--raw-document", dest="raw_document", type=int, required=True)
    p_rep.add_argument("--dry-run", action="store_true")
    p_rep.set_defaults(func=cmd_reprocess)

    p_stats = sub.add_parser("stats", help="métricas")
    p_stats.add_argument("--desde", help="YYYY-MM-DD")
    p_stats.set_defaults(func=cmd_stats)

    p_cob = sub.add_parser("cobertura", help="qué datos faltan (red y fuentes)")
    p_cob.add_argument(
        "--limite", type=int, default=15,
        help="cuántas filas listar en los detalles (rutas, eventos sin ubicación; default 15)",
    )
    p_cob.set_defaults(func=cmd_cobertura)

    p_par = sub.add_parser(
        "paridad",
        help="eventos activos que su fuente ya dejó de publicar (chequeo local)",
    )
    p_par.set_defaults(func=cmd_paridad)

    p_src = sub.add_parser("sources", help="fuentes")
    sub_src = p_src.add_subparsers(dest="sub", required=True)
    sub_src.add_parser("list", help="listar fuentes").set_defaults(func=cmd_sources_list)
    p_act = sub_src.add_parser("activar")
    p_act.add_argument("--clave", required=True)
    p_act.set_defaults(func=cmd_sources_activar)
    p_des = sub_src.add_parser("desactivar")
    p_des.add_argument("--clave", required=True)
    p_des.add_argument("--motivo")
    p_des.set_defaults(func=cmd_sources_desactivar)
    p_rea = sub_src.add_parser(
        "reanudar", help="limpiar a mano la pausa automática del cortacircuito"
    )
    p_rea.add_argument("--clave", required=True)
    p_rea.set_defaults(func=cmd_sources_reanudar)

    p_cuo = sub.add_parser("cuotas", help="topes de gasto y de llamadas (`api_call_counters`)")
    sub_cuo = p_cuo.add_subparsers(dest="sub", required=True)
    p_cuo_est = sub_cuo.add_parser("estado", help="cuánto lleva el mes y contra qué tope")
    p_cuo_est.add_argument("--clave", default="llm", help="clave de cuota (default: llm)")
    p_cuo_est.add_argument("--periodo", default=None, metavar="YYYY-MM",
                           help="período (default: el mes en curso, hora ART)")
    p_cuo_est.set_defaults(func=cmd_cuotas_estado)
    p_cuo_sem = sub_cuo.add_parser(
        "sembrar",
        help="reconstruir desde ingestion_runs el gasto anterior al contador (idempotente)",
    )
    p_cuo_sem.add_argument("--clave", default="llm", help="clave de cuota (default: llm)")
    p_cuo_sem.add_argument("--periodo", default=None, metavar="YYYY-MM",
                           help="período (default: el mes en curso, hora ART)")
    p_cuo_sem.add_argument(
        "--corte", default=None, type=datetime.fromisoformat, metavar="ISO8601",
        help="hasta qué `iniciada_en` cubre la semilla (default: el corte ya guardado, "
             "o cuándo se aplicó la migración 100)",
    )
    p_cuo_sem.add_argument("--dry-run", action="store_true", help="calcular sin escribir")
    p_cuo_sem.set_defaults(func=cmd_cuotas_sembrar)

    p_moj = sub.add_parser("mojones", help="mojones km de rutas nacionales (dato estático)")
    sub_moj = p_moj.add_subparsers(dest="sub", required=True)
    p_moj_car = sub_moj.add_parser("cargar", help="descargar la capa kmRutaNacionales")
    p_moj_car.add_argument(
        "--forzar", action="store_true",
        help="recargar aunque la tabla ya tenga datos (no duplica)",
    )
    p_moj_car.set_defaults(func=cmd_mojones_cargar)

    p_red = sub.add_parser("red-vial", help="tramos fijos de la red vial (dato derivado)")
    sub_red = p_red.add_subparsers(dest="sub", required=True)
    p_red_elev = sub_red.add_parser(
        "elevacion",
        help="altura de cada tramo y de cada celda de clima (carga estática, una vez)",
    )
    p_red_elev.add_argument(
        "--recargar", action="store_true",
        help="volver a pedir la altura de los que ya la tienen",
    )
    p_red_elev.add_argument("--limite", type=int, help="cortar en N tramos y N celdas")
    p_red_elev.add_argument(
        "--dry-run", action="store_true",
        help="contar cuántos faltan y cuántas llamadas cuesta, sin pedir nada",
    )
    p_red_elev.set_defaults(func=cmd_red_vial_elevacion)

    p_red_car = sub_red.add_parser("cargar", help="armar los tramos desde mojones_km y Rutas_RA")
    p_red_car.add_argument(
        "--forzar", action="store_true",
        help="recalcular aunque la tabla ya tenga datos (upsert, conserva los id)",
    )
    p_red_car.add_argument(
        "--largo-km", dest="largo_km", type=float,
        help="largo del tramo en km (default RED_VIAL_LARGO_KM o 10). "
             "Cambiarlo pierde el histórico acumulado por tramo",
    )
    p_red_car.add_argument(
        "--solo-nacionales", action="store_true",
        help="no cargar la red provincial (sólo mojones de la DNV)",
    )
    p_red_car.add_argument(
        "--provinciales-de", choices=("ign", "rutas_ra"), default="ign",
        help="de dónde sale la traza provincial (82,2 %% de la red). `ign` es el "
             "WFS público del IGN y NO requiere credencial SINAME (default); "
             "`rutas_ra` es la capa del portal del MinSeg y sí la requiere. "
             "Cambiar de origen sobre una base ya cargada corta con un error: la "
             "clave única incluye el origen y duplicaría la red provincial",
    )
    p_red_car.set_defaults(func=cmd_red_vial_cargar)

    p_red_ign = sub_red.add_parser(
        "ign-sombra",
        help="la traza provincial del IGN (WFS público) al lado de la nuestra, para "
             "poder decidir si se puede dejar de depender de la credencial SINAME",
    )
    p_red_ign.add_argument(
        "--cargar", action="store_true",
        help="bajar `ign:vial_provincial` del IGN y llenar red_vial_ign_sombra",
    )
    p_red_ign.add_argument(
        "--comparar", action="store_true",
        help="recalcular red_vial_ign_cobertura (tramo -> línea del IGN más cercana)",
    )
    p_red_ign.add_argument(
        "--tope-m", type=int, default=None, metavar="M",
        help="hasta dónde buscar la línea más cercana (default 2000). No es una "
             "tolerancia de coincidencia: más lejos que esto es «el IGN no lo tiene»",
    )
    p_red_ign.set_defaults(func=cmd_red_vial_ign_sombra)

    p_cat = sub.add_parser(
        "catalogos",
        help="catálogos congelados en el repo (presas, aparcaderos, puertos de "
             "Prefectura): se cargan SIN credencial SINAME",
    )
    sub_cat = p_cat.add_subparsers(dest="sub", required=True)
    p_cat_car = sub_cat.add_parser("cargar", help="escribir los catálogos en sus tablas")
    p_cat_car.add_argument(
        "--catalogo", help="uno solo, en vez de todos",
    )
    p_cat_car.set_defaults(func=cmd_catalogos_cargar)
    sub_cat.add_parser(
        "listar", help="qué hay congelado, de dónde salió y cuándo",
    ).set_defaults(func=cmd_catalogos_listar)

    p_prov = sub.add_parser(
        "provincias",
        help="las 24 provincias del WFS público del IGN (sin credencial) y la "
             "provincia de cada tramo, resuelta por geometría",
    )
    sub_prov = p_prov.add_subparsers(dest="sub", required=True)
    p_prov_car = sub_prov.add_parser("cargar", help="bajar del IGN y asignar a red_vial")
    p_prov_car.add_argument(
        "--solo-capa", action="store_true",
        help="cargar las provincias y no tocar `red_vial.provincia`",
    )
    p_prov_car.add_argument(
        "--solo-faltantes", action="store_true",
        help="completar sólo los tramos sin provincia, en vez de resolver TODOS "
             "por geometría. Es más rápido pero deja la columna con dos métodos "
             "mezclados: la provincia del acrónimo dice quién publica la traza, "
             "no dónde está, y 14 tramos medidos difieren",
    )
    p_prov_car.set_defaults(func=cmd_provincias_cargar)

    p_dep = sub.add_parser("departamentos", help="los 529 departamentos del IGN (dato estático)")
    sub_dep = p_dep.add_subparsers(dest="sub", required=True)
    p_dep_car = sub_dep.add_parser("cargar", help="bajar `ign:departamento` del WFS público")
    p_dep_car.add_argument("--dry-run", action="store_true", help="no escribe en la DB")
    p_dep_car.set_defaults(func=cmd_departamentos_cargar)

    p_hist = sub.add_parser(
        "historicos",
        help="bases históricas de protección civil (corpus de calibración, NO entra al motor)",
    )
    sub_hist = p_hist.add_subparsers(dest="sub", required=True)
    p_hist_car = sub_hist.add_parser("cargar", help="ETL de las fuentes A/B/C")
    p_hist_car.add_argument(
        "--dir", required=True,
        help="directorio con los 5 archivos (los 3 de datos, parse_kmz.py y "
             "taxonomia_nivel2.csv)",
    )
    p_hist_car.add_argument("--dry-run", action="store_true", help="no escribe en la DB")
    p_hist_car.set_defaults(func=cmd_historicos_cargar)
    p_hist_cor = sub_hist.add_parser("corpus", help="Entregable 2a: corpus de texto libre (sin LLM)")
    p_hist_cor.set_defaults(func=cmd_historicos_corpus)
    p_hist_gold = sub_hist.add_parser("gold", help="Entregable 2b: set gold de cortes (con LLM)")
    p_hist_gold.add_argument("--limite", type=int, help="extraer sólo las primeras N")
    p_hist_gold.add_argument("--dry-run", action="store_true",
                             help="cuenta candidatos y no llama al LLM")
    p_hist_gold.add_argument("--rehacer", action="store_true",
                             help="reextrae TODO desde cero en vez de retomar. "
                                  "Usar sólo si cambió el prompt o el esquema")
    p_hist_gold.set_defaults(func=cmd_historicos_gold)

    p_hist_rev = sub_hist.add_parser("revision", help="cola de casos sin resolver")
    p_hist_rev.add_argument("--motivo", choices=["desfase_temporal", "gemelo_sin_codigo",
                                                 "nivel2_ambiguo"])
    p_hist_rev.add_argument("--limite", type=int, default=20)
    p_hist_rev.set_defaults(func=cmd_historicos_revision)

    p_cal = sub.add_parser("calibracion", help="calibración contra ERA5 (corpus histórico)")
    sub_cal = p_cal.add_subparsers(dest="sub", required=True)
    p_cal_era5 = sub_cal.add_parser(
        "era5",
        help="descargar reanálisis, extraer ventanas y grupo de control, calibrar umbrales"
    )
    p_cal_era5.add_argument(
        "--fecha-desde", default="2005-01-01", metavar="YYYY-MM-DD",
        help="inicio de la serie ERA5 a descargar"
    )
    p_cal_era5.add_argument(
        "--fecha-hasta", default="2015-12-31", metavar="YYYY-MM-DD",
        help="fin de la serie ERA5"
    )
    p_cal_era5.add_argument("--dry-run", action="store_true", help="no descarga ERA5")
    p_cal_era5.set_defaults(func=cmd_calibracion_era5)

    p_pue = sub.add_parser("puentes", help="puentes limitados de la red nacional (dato estático)")
    sub_pue = p_pue.add_subparsers(dest="sub", required=True)
    p_pue_car = sub_pue.add_parser("cargar", help="descargar el PDF de puentes limitados")
    p_pue_car.add_argument(
        "--forzar", action="store_true",
        help="recargar aunque la tabla ya tenga datos (no duplica)",
    )
    p_pue_car.add_argument(
        "--url", help="URL del PDF (por defecto se descubre desde la página de la DNV)",
    )
    p_pue_car.add_argument(
        "--wfs", action="store_true",
        help="además, completar geom de los puentes sin geometría con el WFS "
             "dnv:Puentes_2024 (ruta + km, tolerancia 2 km)",
    )
    p_pue_car.set_defaults(func=cmd_puentes_cargar)

    p_pp = sub.add_parser(
        "pronostico-pasado",
        help="qué decía el pronóstico N días antes (backfill para el backtest)",
    )
    sub_pp = p_pp.add_subparsers(dest="sub", required=True)
    p_pp_car = sub_pp.add_parser("cargar", help="bajar y guardar en pronostico_pasado")
    p_pp_car.add_argument("--desde", required=True, help="YYYY-MM-DD")
    p_pp_car.add_argument("--hasta", help="YYYY-MM-DD (default: hoy)")
    p_pp_car.add_argument(
        "--anticipos", type=int, default=8,
        help="hasta cuántos días de anticipo pedir (0-8, default 8)",
    )
    p_pp_car.add_argument(
        "--variables", help="lista separada por comas (default: precipitation)",
    )
    p_pp_car.add_argument(
        "--todas", action="store_true",
        help="todas las celdas de la grilla, no sólo donde hubo hechos "
             "(cuidado con el volumen: ver el presupuesto que imprime --dry-run)",
    )
    p_pp_car.add_argument(
        "--solo-verificados", action="store_true", dest="solo_verificados",
        help="sólo las celdas con impactos verificados por una persona",
    )
    p_pp_car.add_argument(
        "--en-estaciones", action="store_true", dest="en_estaciones",
        help="pedirlo EN las estaciones que midieron lluvia en el rango "
             "(pluviómetros del INA, OHMC…): es lo que permite verificar el "
             "pronóstico contra un instrumento real, sin depender de la verdad "
             "de campo vial",
    )
    p_pp_car.add_argument("--limite", type=int, help="cortar en N celdas")
    p_pp_car.add_argument(
        "--dry-run", action="store_true",
        help="imprimir el presupuesto (llamadas y filas) sin pedir nada",
    )
    p_pp_car.set_defaults(func=cmd_pronostico_pasado_cargar)

    p_pp_ver = sub_pp.add_parser(
        "verificar",
        help="¿acierta el pronóstico? POD/FAR/CSI contra pluviómetros reales, "
             "por día de anticipo",
    )
    p_pp_ver.add_argument("--desde", required=True, help="YYYY-MM-DD")
    p_pp_ver.add_argument("--hasta", help="YYYY-MM-DD (default: hoy)")
    p_pp_ver.add_argument(
        "--umbral", type=float, default=10.0,
        help="mm en 24 h que separan 'llovió' de 'no llovió' (default 10)",
    )
    p_pp_ver.add_argument(
        "--observacion", default="ina-pluviometro-diario",
        help="serie de weather_samples con la que comparar. Sólo se aceptan "
             "series de acumulado DIARIO (hoy: ina-pluviometro-diario): una "
             "serie horaria daría 1 h medida contra 24 h pronosticadas",
    )
    p_pp_ver.set_defaults(func=cmd_pronostico_pasado_verificar)

    p_sub = sub.add_parser(
        "subcuencas",
        help="polígonos de subcuenca pluviométrica del INA (catálogo estático, geometría de la PMA)",
    )
    sub_sub = p_sub.add_subparsers(dest="sub", required=True)
    p_sub_car = sub_sub.add_parser(
        "cargar", help="descargar public2:areas_pluvio y recalcular tramo_subcuenca"
    )
    p_sub_car.add_argument(
        "--dry-run", action="store_true",
        help="bajar y contar, sin escribir en la base",
    )
    p_sub_car.set_defaults(func=cmd_subcuencas_cargar)

    p_vol = sub.add_parser("volcanes", help="inventario de volcanes de SEGEMAR (catálogo estático)")
    sub_vol = p_vol.add_subparsers(dest="sub", required=True)
    p_vol_car = sub_vol.add_parser(
        "cargar", help="descargar el WFS de SEGEMAR y recalcular tramo_volcan"
    )
    p_vol_car.add_argument(
        "--forzar", action="store_true",
        help="volver a descargar aunque la tabla ya tenga datos (no duplica; "
             "tramo_volcan se recalcula siempre)",
    )
    p_vol_car.add_argument(
        "--gvp", action="store_true",
        help="además, sumar volcanes chilenos/binacionales del GVP (Smithsonian) "
             "a <=100 km de red_vial, sin duplicar lo que ya cargó SEGEMAR",
    )
    p_vol_car.set_defaults(func=cmd_volcanes_cargar)

    p_srv = sub.add_parser(
        "servicios",
        help="hospitales, comisarías y bomberos del CIPET (catálogo estático, "
             "no es una `source` y no produce events)",
    )
    sub_srv = p_srv.add_subparsers(dest="sub", required=True)
    p_srv_car = sub_srv.add_parser(
        "cargar", help="cargar los KMZ del CIPET y recalcular tramo_servicio"
    )
    p_srv_car.add_argument("--archivo", help="un KMZ/KML puntual")
    p_srv_car.add_argument(
        "--dir",
        help="directorio con los KMZ (por defecto ingest/data/entradas/cipet, "
             "o CIPET_ENTRADA_DIR)",
    )
    p_srv_car.add_argument(
        "--mover", action="store_true",
        help="mover cada archivo a procesados/AAAA-MM-DD (o fallidos/) después "
             "de cargarlo; es lo que hace el job del scheduler",
    )
    p_srv_car.add_argument(
        "--dry-run", action="store_true",
        help="parsear y contar sin escribir en la base",
    )
    p_srv_car.set_defaults(func=cmd_servicios_cargar)
    p_srv_est = sub_srv.add_parser(
        "estado",
        help="por categoría: última entrega, si trajo novedad y cuántas la trajeron",
    )
    p_srv_est.set_defaults(func=cmd_servicios_estado)

    p_pel = sub.add_parser(
        "peligros", help="inventario histórico de peligros geológicos de SEGEMAR (catálogo estático)"
    )
    sub_pel = p_pel.add_subparsers(dest="sub", required=True)
    p_pel_car = sub_pel.add_parser(
        "cargar",
        help="descargar las 4 capas WFS de SEGEMAR (movimientos de ladera, "
             "inundaciones, sismos, erosión hídrica) y recalcular tramo_peligro",
    )
    p_pel_car.add_argument(
        "--forzar", action="store_true",
        help="volver a descargar aunque la tabla ya tenga datos (no duplica; "
             "tramo_peligro se recalcula siempre)",
    )
    p_pel_car.set_defaults(func=cmd_peligros_cargar)

    p_pas = sub.add_parser("pasos", help="reparaciones sobre eventos de pasos fronterizos")
    sub_pas = p_pas.add_subparsers(dest="sub", required=True)
    p_pas_rep = sub_pas.add_parser(
        "reparar-fusionados",
        help="separar los eventos que el objectid inestable de GNA fusionó",
    )
    p_pas_rep.add_argument(
        "--dry-run", action="store_true",
        help="contar qué se movería y hacer rollback (no escribe nada)",
    )
    p_pas_rep.set_defaults(func=cmd_pasos_reparar_fusionados)

    p_pig = sub.add_parser(
        "pasos-ign", help="diff de pasos fronterizos del IGN contra el catálogo propio"
    )
    sub_pig = p_pig.add_subparsers(dest="sub", required=True)
    p_pig_car = sub_pig.add_parser(
        "cargar",
        help="bajar la capa del IGN e imprimir el diff (nunca escribe el YAML)",
    )
    p_pig_car.add_argument(
        "--dry-run", action="store_true",
        help="sólo imprimir el diff, no escribir muestra ni docs/pasos_ign_diff.md",
    )
    p_pig_car.set_defaults(func=cmd_pasos_ign_cargar)

    p_ame = sub.add_parser("amenazas", help="motor de probabilidad por tramo (inferencia propia)")
    sub_ame = p_ame.add_subparsers(dest="sub", required=True)
    p_ame_cal = sub_ame.add_parser("calcular", help="calcular amenazas por tramo y ventana")
    # Sin `choices`: la lista de ventanas es config, no codigo. El default son
    # las de `ventanas_horas` en reglas_probabilidad.yaml (6/12/24/72/168).
    p_ame_cal.add_argument(
        "--ventana", type=int, metavar="HORAS",
        help="horizonte en horas (default: todos los de reglas_probabilidad.yaml)",
    )
    p_ame_cal.add_argument("--dry-run", action="store_true", help="calcular sin escribir en DB")
    p_ame_cal.set_defaults(func=cmd_amenazas_calcular)

    p_ale = sub.add_parser(
        "alertas", help="avisos por cambio de estado y respuesta del operador"
    )
    sub_ale = p_ale.add_subparsers(dest="sub", required=True)
    p_ale_ev = sub_ale.add_parser(
        "evaluar", help="emitir alertas de las corridas de amenazas sin evaluar"
    )
    p_ale_ev.add_argument("--dry-run", action="store_true", help="no escribe ni envía")
    p_ale_ev.add_argument(
        "--sin-webhook", action="store_true",
        help="registra las alertas pero no intenta entregarlas (el registro no depende del canal)",
    )
    p_ale_ev.set_defaults(func=cmd_alertas_evaluar)
    p_ale_ls = sub_ale.add_parser(
        "listar", help="alertas vigentes y su respuesta (histórico con --incluir-expiradas)"
    )
    p_ale_ls.add_argument("--limite", type=int, default=20)
    p_ale_ls.add_argument(
        "--pendientes", action="store_true", help="solo las que nadie respondió"
    )
    p_ale_ls.add_argument(
        "--incluir-expiradas", dest="incluir_expiradas", action="store_true",
        help="también las vencidas (por defecto solo vigentes; nunca se borran)",
    )
    p_ale_ls.set_defaults(func=cmd_alertas_listar)
    p_ale_cap = sub_ale.add_parser(
        "cap", help="una alerta ya emitida como XML CAP 1.2 (OASIS)"
    )
    p_ale_cap.add_argument("--alerta", type=int, required=True)
    p_ale_cap.add_argument(
        "--salida", help="archivo donde escribir el XML (por defecto, stdout)"
    )
    p_ale_cap.add_argument(
        "--prueba", action="store_true",
        help="marca el CAP como status=Test (un CAP de prueba con status=Actual "
             "hace que el receptor actúe sobre algo que nunca ocurrió)",
    )
    p_ale_cap.set_defaults(func=cmd_alertas_cap)
    p_ale_rs = sub_ale.add_parser(
        "responder", help="qué decidí y qué pasó (escribe impactos con origen=manual)"
    )
    p_ale_rs.add_argument("--alerta", type=int, required=True)
    p_ale_rs.add_argument(
        "--decision", required=True,
        choices=["sin_accion", "despacho", "demora", "desvia", "cancela"],
        help="qué hizo el operador con el aviso",
    )
    p_ale_rs.add_argument(
        "--que-paso", dest="que_paso",
        choices=["sin_impacto", "precaucion", "restriccion", "corte_parcial", "corte_total"],
        help="qué pasó REALMENTE en la calzada (opcional: puede saberse después)",
    )
    p_ale_rs.add_argument("--por", default="cli", help="quién responde")
    p_ale_rs.add_argument("--nota")
    p_ale_rs.set_defaults(func=cmd_alertas_responder)

    p_imp = sub.add_parser(
        "impactos", help="catálogo histórico magnitud → consecuencia (verdad de campo)"
    )
    sub_imp = p_imp.add_subparsers(dest="sub", required=True)
    sub_imp.add_parser(
        "registrar", help="derivar impactos de los hechos cerrados que aún no están"
    ).set_defaults(func=cmd_impactos_registrar)
    p_imp_bf = sub_imp.add_parser(
        "backfill", help="re-derivar desde una fecha, incluidos los ya catalogados"
    )
    p_imp_bf.add_argument(
        "--desde", type=date.fromisoformat, required=True, metavar="YYYY-MM-DD",
        help="fecha desde la que re-derivar (por fin de la ventana del hecho)",
    )
    p_imp_bf.set_defaults(func=cmd_impactos_backfill)
    p_imp_vig = sub_imp.add_parser(
        "vigilancia",
        help="recalcular qué fuentes VIALES cubren cada tramo (precondición de la mitad negativa)",
    )
    p_imp_vig.add_argument(
        "--incremental", action="store_true",
        help="sólo las observaciones nuevas (lo que hace el scheduler); default: completo",
    )
    p_imp_vig.set_defaults(func=cmd_impactos_vigilancia)
    p_imp_ni = sub_imp.add_parser(
        "no-impactos",
        help="mitad NEGATIVA: se cruzó el umbral oficial del SMN y no pasó nada",
    )
    p_imp_ni.add_argument(
        "--desde", type=date.fromisoformat, default=None, metavar="YYYY-MM-DD",
        help="desde cuándo buscar episodios (default: los últimos 7 días)",
    )
    p_imp_ni.add_argument(
        "--dry-run", action="store_true",
        help="recorrer y contar sin escribir: así se estima el volumen antes de llenar la tabla",
    )
    p_imp_ni.set_defaults(func=cmd_impactos_no_impactos)
    p_imp_si = sub_imp.add_parser(
        "importar-siname",
        help="verdad de campo CORROBORADA: histórico del formulario SINAME (origen parte_oficial)",
    )
    p_imp_si.add_argument(
        "--desde", type=date.fromisoformat, required=True, metavar="YYYY-MM-DD",
        help="inicio de la ventana (acota `fhinicio` del evento en el portal)",
    )
    p_imp_si.add_argument(
        "--hasta", type=date.fromisoformat, default=None, metavar="YYYY-MM-DD",
        help="fin de la ventana (default: hoy)",
    )
    p_imp_si.add_argument(
        "--escribir", action="store_true",
        help="escribir de verdad; SIN esto sólo cuenta (el default es no escribir)",
    )
    p_imp_si.set_defaults(func=cmd_impactos_importar_siname)

    p_vs = sub.add_parser(
        "verificar-senales",
        help="¿acierta la señal del motor? POD/FAR/CSI contra pluviómetros, por región SMN",
    )
    p_vs.add_argument(
        "--desde", type=date.fromisoformat, required=True, metavar="YYYY-MM-DD",
        help="inicio del rango de amenazas a verificar",
    )
    p_vs.add_argument(
        "--hasta", type=date.fromisoformat, default=None, metavar="YYYY-MM-DD",
        help="fin del rango, exclusivo (default: hoy)",
    )
    p_vs.add_argument(
        "--ventana", type=int, default=12, choices=[6, 12, 24, 72, 168],
        help="ventana de la amenaza (default 12)",
    )
    p_vs.add_argument(
        "--umbral", type=float, default=None, metavar="MM",
        help="mm acumulados que cuentan como lluvia (default: el del módulo)",
    )
    p_vs.add_argument(
        "--radio-estacion", type=int, default=None, metavar="M",
        help="radio para buscar el pluviómetro que verifica (default 25000 m)",
    )
    p_vs.set_defaults(func=cmd_verificar_senales)

    p_pat = sub.add_parser(
        "patrones",
        help="que condiciones habia cuando el hecho paso (caso-control contra la serie del lugar)",
    )
    p_pat.add_argument("--desde", type=date.fromisoformat, required=True, metavar="YYYY-MM-DD")
    p_pat.add_argument("--hasta", type=date.fromisoformat, default=None, metavar="YYYY-MM-DD")
    p_pat.add_argument(
        "--radio", type=int, default=25000, metavar="M",
        help="radio para buscar la estacion que verifica (default 25000 m)",
    )
    p_pat.set_defaults(func=cmd_patrones)

    p_rios = sub.add_parser(
        "rios", help="catalogos derivados de las series de altura de rio",
    )
    sub_rios = p_rios.add_subparsers(dest="sub", required=True)
    p_rios_pr = sub_rios.add_parser(
        "propagacion",
        help="cuanto tarda el agua entre estaciones (correlacion cruzada, 30 anios)",
    )
    p_rios_pr.add_argument("--maximo", type=int, default=20, metavar="DIAS",
                           help="hasta cuantos dias de desfase probar (default 20)")
    p_rios_pr.add_argument("--dry-run", action="store_true")
    p_rios_pr.set_defaults(func=cmd_rios_propagacion)


    # ----------------------------------------------------------------------
    # itinerarios · ruta · fallos
    # ----------------------------------------------------------------------
    p_iti = sub.add_parser(
        "itinerarios", help="rutas como secuencia ordenada de tramos (migración 081)"
    )
    sub_iti = p_iti.add_subparsers(dest="accion", required=True)
    p_iti_lis = sub_iti.add_parser("listar", help="los itinerarios cargados y sus huecos")
    p_iti_lis.add_argument(
        "--itinerario", type=int, default=None, metavar="N",
        help="además, el detalle tramo por tramo de este itinerario",
    )
    p_iti_lis.set_defaults(func=cmd_itinerarios_listar)
    sub_iti.add_parser(
        "sembrar-corredores",
        help="dar de alta un itinerario por cada corredor (idempotente)",
    ).set_defaults(func=cmd_itinerarios_sembrar)

    p_ruta = sub.add_parser(
        "ruta", help="la consulta que compra el cliente: itinerario × ventana ⇒ decisión"
    )
    sub_ruta = p_ruta.add_subparsers(dest="accion", required=True)
    p_ruta_con = sub_ruta.add_parser(
        "consultar", help="qué se cruza un viaje por este itinerario en esta ventana"
    )
    p_ruta_con.add_argument("--itinerario", type=int, required=True, metavar="N")
    p_ruta_con.add_argument(
        "--salida", type=datetime.fromisoformat, required=True,
        metavar="YYYY-MM-DDTHH:MM",
        help="cuándo sale (sin zona = UTC)",
    )
    p_ruta_con.add_argument(
        "--duracion", type=float, required=True, metavar="HORAS",
        help="cuánto dura el viaje, en horas",
    )
    p_ruta_con.add_argument("--json", action="store_true")
    p_ruta_con.set_defaults(func=cmd_ruta_consultar)

    p_bt = sub.add_parser(
        "backtest", help="precisión y recall del motor contra el catálogo de impactos"
    )
    sub_bt = p_bt.add_subparsers(dest="sub", required=True)
    p_sen = sub.add_parser(
        "senales",
        help="techo de aporte de cada señal y en cuántos avisos participó",
    )
    p_sen.add_argument(
        "--dias", type=int, default=7,
        help="OJO: pedir más días que `retencion.dias_senales_info` subestima "
             "`veces`, porque el jsonb de los INFO viejos se purga (migración 141)",
    )
    p_sen.set_defaults(func=cmd_senales)

    p_lic = sub.add_parser(
        "licencias",
        help="qué permite cada fuente y cuánto de lo que publicamos depende de eso",
    )
    p_lic.add_argument("--dias", type=int, default=14)
    p_lic.set_defaults(func=cmd_licencias)

    p_bt_cor = sub_bt.add_parser("correr", help="correr el backtest sobre una ventana")
    p_bt_cor.add_argument(
        "--desde", type=date.fromisoformat, required=True, metavar="YYYY-MM-DD"
    )
    p_bt_cor.add_argument(
        "--hasta", type=date.fromisoformat, default=None, metavar="YYYY-MM-DD",
        help="default: ahora",
    )
    p_bt_cor.add_argument(
        "--incluir-backfill", action="store_true",
        help="CONTRAPRUEBA: deja entrar las revisiones `backfill` (el conocimiento de "
             "hoy proyectado hacia atrás). Sirve para medir cuánto mentiría el backtest, "
             "no para sacar conclusiones",
    )
    p_bt_cor.add_argument(
        "--alcance", default="global", metavar="ALCANCE",
        help="acota el corpus: 'global' (default), 'provincia:<nombre>', "
             "'corredor:<clave>' o 'tramo:<id>'. Tiene que coincidir EXACTO con "
             "el de la afirmación de completitud: una firma global no habilita "
             "una provincia ni al revés",
    )
    p_bt_cor.add_argument("--json", action="store_true", help="salida cruda")
    p_bt_cor.add_argument(
        "--no-guardar", action="store_true", help="no persistir en backtest_corridas"
    )
    p_bt_cor.set_defaults(func=cmd_backtest_correr)

    p_com = sub.add_parser(
        "completitud",
        help="afirmación HUMANA de que `impactos` está completo (desbloquea el backtest)",
    )
    sub_com = p_com.add_subparsers(dest="sub", required=True)

    p_com_af = sub_com.add_parser(
        "afirmar",
        help="firmar completitud de una ventana — sin defaults: hay que decidir todo",
    )
    p_com_af.add_argument(
        "--desde", type=date.fromisoformat, required=True, metavar="YYYY-MM-DD",
    )
    p_com_af.add_argument(
        "--hasta", type=date.fromisoformat, required=True, metavar="YYYY-MM-DD",
    )
    p_com_af.add_argument(
        "--completo", required=True, choices=["true", "false"],
        help="'true' = revisé y el catálogo cubre todo lo que pasó; 'false' = "
             "revisé y NO lo cubre (distinto de no afirmar nada)",
    )
    p_com_af.add_argument(
        "--afirmado-por", dest="afirmado_por", required=True,
        help="nombre de la PERSONA que firma; el sistema no puede firmar por sí mismo",
    )
    p_com_af.add_argument(
        "--metodo", required=True,
        help="cómo se verificó (partes cruzados a mano, llamado a la concesionaria...)",
    )
    p_com_af.add_argument(
        "--alcance", required=True,
        help="'global', 'provincia:<nombre>', 'corredor:<clave>' o 'tramo:<id>' — "
             "geográfico; no hay alcance por tipo de fenómeno. El backtest lo "
             "respeta con `--alcance` y compara EXACTO: una firma global no "
             "habilita una provincia ni al revés",
    )
    p_com_af.add_argument("--nota")
    p_com_af.set_defaults(func=cmd_completitud_afirmar)

    p_com_ev = sub_com.add_parser(
        "evidencia",
        help="qué mirar ANTES de firmar: qué fuentes de snapshot cubrieron el "
             "alcance y con qué continuidad",
    )
    p_com_ev.add_argument("--alcance", default="global")
    p_com_ev.add_argument(
        "--desde", type=date.fromisoformat, required=True, metavar="YYYY-MM-DD"
    )
    p_com_ev.add_argument(
        "--hasta", type=date.fromisoformat, default=None, metavar="YYYY-MM-DD",
        help="default: ahora",
    )
    p_com_ev.set_defaults(func=cmd_completitud_evidencia)

    p_com_ls = sub_com.add_parser("listar", help="todas las afirmaciones (nunca se borran)")
    p_com_ls.add_argument("--alcance", default=None, help="default: todas")
    p_com_ls.add_argument("--limite", type=int, default=50)
    p_com_ls.set_defaults(func=cmd_completitud_listar)

    p_com_cor = sub_com.add_parser(
        "corregir",
        help="revocar/corregir una afirmación agregando OTRA fila (nunca se pisa la vieja)",
    )
    p_com_cor.add_argument(
        "--corrige", type=int, required=True, metavar="ID",
        help="id de la afirmación que se corrige",
    )
    p_com_cor.add_argument("--completo", required=True, choices=["true", "false"])
    p_com_cor.add_argument("--afirmado-por", dest="afirmado_por", required=True)
    p_com_cor.add_argument("--metodo", required=True)
    p_com_cor.add_argument(
        "--nota", required=True,
        help="por qué se corrige — obligatoria acá, a diferencia de 'afirmar'",
    )
    p_com_cor.add_argument(
        "--desde", type=date.fromisoformat, default=None, metavar="YYYY-MM-DD",
        help="default: la ventana de la afirmación original. Si se pasa, tiene "
             "que ser IGUAL o MÁS ANCHA, nunca más chica",
    )
    p_com_cor.add_argument(
        "--hasta", type=date.fromisoformat, default=None, metavar="YYYY-MM-DD",
    )
    p_com_cor.add_argument("--alcance", default=None, help="default: el mismo de la original")
    p_com_cor.set_defaults(func=cmd_completitud_corregir)

    p_smn = sub.add_parser(
        "smn", help="los dos caminos al SMN: el del portal (credencial) y el público",
    )
    sub_smn = p_smn.add_subparsers(dest="sub", required=True)
    p_smn_cmp = sub_smn.add_parser(
        "comparar",
        help="cobertura de `smn_alertas` (portal) contra `smn_cap` (CAP público), por tramo",
    )
    p_smn_cmp.set_defaults(func=cmd_smn_comparar)

    p_rea = sub.add_parser(
        "reanalisis",
        help="reconstrucción histórica del clima (ERA5) para calibrar umbrales",
    )
    sub_rea = p_rea.add_subparsers(dest="sub", required=True)
    p_rea_car = sub_rea.add_parser(
        "cargar", help="bajar la serie horaria pasada sobre las celdas de la grilla"
    )
    p_rea_car.add_argument(
        "--desde", type=date.fromisoformat, required=True, metavar="YYYY-MM-DD"
    )
    p_rea_car.add_argument(
        "--hasta", type=date.fromisoformat, required=True, metavar="YYYY-MM-DD"
    )
    p_rea_car.add_argument(
        "--celdas", type=int, default=None, metavar="N",
        help="tope de celdas (las que cubren más hechos cerrados primero)",
    )
    p_rea_car.add_argument(
        "--todas", action="store_true",
        help="la grilla entera (2.145 celdas) en vez de sólo las que tuvieron hechos; "
             "es lo que hace falta para la mitad NEGATIVA del catálogo y cuesta ~26x",
    )
    p_rea_car.add_argument(
        "--permitir-solape", action="store_true",
        help="dejar que la ventana pise horas que ya medimos en vivo (por defecto se "
             "rechaza: donde hay observación propia, ésa es la buena)",
    )
    p_rea_car.add_argument("--dry-run", action="store_true")
    p_rea_car.set_defaults(func=cmd_reanalisis_cargar)

    p_re_bf = sub_rea.add_parser(
        "backfill",
        help="bajar el pasado de ERA5 con el sobrante de cuota; retoma solo, corre todos los dias",
    )
    p_re_bf.add_argument("--anios", type=float, default=2.0,
                         help="cuantos anios hacia atras (default 2)")
    p_re_bf.add_argument("--desde", type=date.fromisoformat, default=None, metavar="YYYY-MM-DD")
    p_re_bf.add_argument("--hasta", type=date.fromisoformat, default=None, metavar="YYYY-MM-DD")
    p_re_bf.add_argument(
        "--reserva", type=int, default=None, metavar="N",
        help="llamadas que NUNCA se tocan, para el scheduler (default: 4000)",
    )
    p_re_bf.add_argument("--dry-run", action="store_true")
    p_re_bf.set_defaults(func=cmd_reanalisis_backfill)

    p_ina = sub.add_parser(
        "ina",
        help="INA: catálogo de estaciones con umbral oficial y carga histórica",
    )
    sub_ina = p_ina.add_subparsers(dest="sub", required=True)
    p_ina_cat = sub_ina.add_parser(
        "catalogo",
        help="barrer el catálogo del INA y sincronizar estaciones_hidro",
    )
    p_ina_cat.add_argument(
        "--radio-km", type=float, default=RADIO_RUTA_KM_INA, metavar="KM",
        help="distancia máxima a un tramo de red_vial para quedarse con la estación "
             f"(default {RADIO_RUTA_KM_INA:g}, la misma tolerancia que el dedup)",
    )
    p_ina_cat.add_argument("--dry-run", action="store_true")
    p_ina_cat.set_defaults(func=cmd_ina_catalogo)

    p_ina_car = sub_ina.add_parser(
        "cargar", help="bajar la serie histórica de nivel de las estaciones con umbral"
    )
    p_ina_car.add_argument(
        "--desde", type=date.fromisoformat, required=True, metavar="YYYY-MM-DD"
    )
    p_ina_car.add_argument(
        "--hasta", type=date.fromisoformat, required=True, metavar="YYYY-MM-DD"
    )
    p_ina_car.add_argument(
        "--estaciones", type=int, default=None, metavar="N",
        help="tope de estaciones (las más cerca de una ruta primero)",
    )
    p_ina_car.add_argument(
        "--solo", nargs="+", default=None, metavar="CODIGO",
        help="cargar sólo estas estaciones (código del catálogo del INA)",
    )
    p_ina_car.add_argument(
        "--nativa", action="store_true",
        help="guardar TODAS las lecturas en vez de un pico diario por estación; "
             "cuesta ~2,2x el disco y sólo aporta la forma intradiaria de la onda",
    )
    p_ina_car.add_argument(
        "--permitir-solape", action="store_true",
        help="dejar que la ventana pise lo que ya medimos en vivo (por defecto se "
             "rechaza: donde hay observación propia, ésa es la buena)",
    )
    p_ina_car.add_argument("--dry-run", action="store_true")
    p_ina_car.set_defaults(func=cmd_ina_cargar)

    p_ina_val = sub_ina.add_parser(
        "validar-pronostico",
        help="contrastar el pronóstico de nivel del INA contra lo observado",
    )
    p_ina_val.add_argument(
        "--desde", type=_instante, required=True, metavar="ISO8601",
        help="primera emisión a validar",
    )
    p_ina_val.add_argument(
        "--hasta", type=_instante, required=True, metavar="ISO8601",
        help="última emisión a validar",
    )
    p_ina_val.set_defaults(func=cmd_ina_validar_pronostico)

    p_evt = sub.add_parser("eventos", help="historial de revisiones de eventos")
    sub_evt = p_evt.add_subparsers(dest="sub", required=True)
    p_evt_hist = sub_evt.add_parser(
        "historial", help="revisiones de un evento con sus ventanas de conocimiento"
    )
    p_evt_hist.add_argument("--evento", type=int, required=True)
    p_evt_hist.set_defaults(func=cmd_eventos_historial)
    p_evt_asof = sub_evt.add_parser(
        "como-se-veia", help="qué sabía el sistema de un evento en un instante"
    )
    p_evt_asof.add_argument("--evento", type=int, required=True)
    p_evt_asof.add_argument(
        "--en", required=True,
        help="instante ISO 8601 (sin zona se asume UTC), ej. 2026-08-15T08:00:00-03:00",
    )
    p_evt_asof.set_defaults(func=cmd_eventos_como_se_veia)
    p_evt_chk = sub_evt.add_parser(
        "verificar-revisiones",
        help="buscar huecos o solapes en las ventanas de conocimiento",
    )
    p_evt_chk.set_defaults(func=cmd_eventos_verificar_revisiones)

    p_sin = sub.add_parser("siname", help="portal SINAME (acceso autenticado)")
    sub_sin = p_sin.add_subparsers(dest="sub", required=True)
    p_desc = sub_sin.add_parser("descubrir", help="relevar app, webmaps, servicios y carpetas")
    p_desc.add_argument("--salida", help="ruta del markdown (default docs/siname_capas.md)")
    p_desc.set_defaults(func=cmd_siname_descubrir)

    p_fal = sub.add_parser("fallos", help="DLQ de fallos de parseo (parse_failures)")
    sub_fal = p_fal.add_subparsers(dest="sub", required=True)
    p_fal_ls = sub_fal.add_parser("listar", help="fallos pendientes, documento por documento")
    p_fal_ls.add_argument("--limite", type=int, default=50, metavar="N")
    p_fal_ls.set_defaults(func=cmd_fallos_listar)
    p_fal_inc = sub_fal.add_parser(
        "incidentes", help="fallos agrupados por forma de payload (vista incidentes_drift)"
    )
    p_fal_inc.add_argument("--limite", type=int, default=50)
    p_fal_inc.add_argument(
        "--todos", action="store_true", help="incluir también los incidentes ya resueltos"
    )
    p_fal_inc.set_defaults(func=cmd_fallos_incidentes)

    p_martin = sub.add_parser("martin", help="elicitación de reglas de tránsito")
    sub_martin = p_martin.add_subparsers(dest="sub", required=True)
    p_martin_ini = sub_martin.add_parser("iniciar", help="inicia conversación para capturar regla")
    p_martin_ini.add_argument("--tramo-martin-id", type=int, required=True, dest="tramo_martin_id")
    p_martin_ini.set_defaults(func=cmd_martin_iniciar)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = construir_parser().parse_args(argv)
    configurar_logging(args.verboso)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
