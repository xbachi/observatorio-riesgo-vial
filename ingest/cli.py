"""CLI del observatorio.  Uso: uv run cli.py <comando> ..."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date

from core.db import aplicar_migraciones, obtener_conexion
from core.geo import cargar_corredores
from core.registro import FuenteNoImplementada, fuentes_implementadas, obtener_fuente
from core.runner import ejecutar_fuente, reprocesar_raw_document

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


def cmd_db_migrate(_args) -> int:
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
    print(f"reprocesado raw_document={resultado['raw_document_id']} "
          f"observaciones={resultado['observaciones']}")
    return 0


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


def cmd_stats(args) -> int:
    desde = args.desde or date.today().replace(day=1).isoformat()
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            cur.execute(
                """
                SELECT date_trunc('day', primera_vez_visto)::date AS dia,
                       tipo::text AS tipo, count(*) AS eventos
                  FROM events WHERE primera_vez_visto >= %s
                 GROUP BY 1, 2 ORDER BY 1 DESC, 3 DESC
                """,
                (desde,),
            )
            _tabla("eventos por día y tipo", cur.fetchall())

            cur.execute(
                """
                SELECT corredor, count(*) AS eventos FROM (
                    SELECT unnest(corredores) AS corredor FROM events
                     WHERE primera_vez_visto >= %s
                ) t GROUP BY 1 ORDER BY 2 DESC
                """,
                (desde,),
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
                """
                WITH candidatos AS (
                    SELECT e.id,
                           e.primera_vez_visto,
                           min(o.ocurrido_desde) AS ocurrido_desde
                      FROM events e
                      JOIN observations o ON o.event_id = e.id
                     WHERE e.primera_vez_visto >= %s
                       AND o.ocurrido_desde IS NOT NULL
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
                (desde,),
            )
            _tabla("eventos anticipados (ocurrido_desde − primera_vez_visto)", cur.fetchall())

            # Las corridas en seco NO cuentan como corridas de la fuente: son
            # pruebas, no ingesta, y sumarlas al conteo infla la salud aparente
            # de la fuente (`medios` tenia 13 corridas, 2 de ellas dry-run).
            # El COSTO sí suma todo: `ingestion_runs` registra los dry-run que
            # gastaron LLM porque la plata se gasto de verdad, y ocultarla seria
            # mentir sobre el gasto. Por eso la columna aparte: si una fila
            # muestra 0 corridas con costo > 0, todo ese gasto fue en seco.
            cur.execute(
                """
                SELECT s.clave, r.estado::text AS estado,
                       count(*) FILTER (WHERE NOT r.dry_run) AS corridas,
                       count(*) FILTER (WHERE r.dry_run) AS corridas_dry_run,
                       round(sum(r.costo_llm_usd), 6) AS costo_llm_usd
                  FROM ingestion_runs r JOIN sources s ON s.id = r.source_id
                 WHERE r.iniciada_en >= %s
                 GROUP BY 1, 2 ORDER BY 1, 2
                """,
                (desde,),
            )
            _tabla("corridas por fuente y estado", cur.fetchall())
    finally:
        con.close()
    return 0


# --------------------------------------------------------------------------
# sources
# --------------------------------------------------------------------------


def cmd_sources_list(_args) -> int:
    from sources.tomtom.contador import CLAVE_FUENTE as CLAVE_TOMTOM
    from sources.tomtom.contador import periodo_actual, tope_mensual

    implementadas = set(fuentes_implementadas())
    periodo = periodo_actual()
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            cur.execute(
                """
                SELECT clave, nombre, tipo::text AS tipo,
                       categoria_confianza::text AS categoria,
                       frecuencia_minutos, activa, corredores
                  FROM sources ORDER BY clave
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
        f"{f'llamadas {periodo}':<18}corredores"
    )
    print("-" * 114)
    for f in filas:
        cont = contadores.get(f["clave"])
        uso = f"{cont['llamadas']}/{cont['tope'] or tope_mensual()}" if cont else "-"
        print(
            f"{f['clave']:<24}{f['tipo']:<10}{f['categoria']:<12}"
            f"{f['frecuencia_minutos']:>5}  {'sí' if f['activa'] else 'no':<7}"
            f"{'sí' if f['clave'] in implementadas else 'no':<6}{uso:<18}"
            f"{','.join(f['corredores'])}"
        )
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
    return 0


# --------------------------------------------------------------------------
# puentes
# --------------------------------------------------------------------------


def cmd_puentes_cargar(args) -> int:
    """Carga el listado de puentes limitados de la DNV (dato estructural)."""
    from sources.vialidad_nacional.puentes import ErrorPuentes, cargar_puentes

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
        return 0
    print(
        f"puentes: filas={resultado['filas']} validas={resultado['validas']} "
        f"descartadas={resultado['descartadas']} insertadas={resultado['insertadas']} "
        f"con_geometria={resultado['con_geometria']} total={resultado['total']} "
        f"total_con_geometria={resultado['total_con_geometria']}"
    )
    print(f"pdf: {resultado['url']}")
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
        f"matching evento->tramo: {m['eventos_matcheados']}/{m['eventos_activos']} eventos activos "
        f"({m['pares']} pares, {m['tramos_con_evento']} tramos); "
        f"por km {m['eventos_por_km']}"
    )
    print(
        f"reglas v{resumen['version_reglas']} | historia {resumen['dias_historia']} d | "
        f"rutas con subida de río {resumen['estaciones_con_subida']}"
        + (" | DRY-RUN (no escribe)" if resumen["dry_run"] else "")
    )
    for ventana, datos in sorted(resumen["ventanas"].items()):
        dist = " ".join(f"{k}={v}" for k, v in datos["distribucion"].items())
        print(
            f"ventana {ventana}h: amenazas={datos['amenazas']} "
            f"escritas={datos['escritas']} crecida={datos['tramos_con_crecida']} "
            f"máx={datos['maxima']:.3f} "
            f"forzadas_por_cierre={datos['forzadas_por_cierre']} | {dist}"
        )
    return 0


def cmd_sources_activar(args) -> int:
    return _cambiar_activa(args.clave, True)


def cmd_sources_desactivar(args) -> int:
    return _cambiar_activa(args.clave, False, args.motivo)


# --------------------------------------------------------------------------


def construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="cli.py", description="Observatorio de riesgo vial")
    parser.add_argument("-v", "--verboso", action="store_true")
    sub = parser.add_subparsers(dest="comando", required=True)

    p_db = sub.add_parser("db", help="base de datos")
    sub_db = p_db.add_subparsers(dest="sub", required=True)
    sub_db.add_parser("migrate", help="aplicar migraciones pendientes").set_defaults(func=cmd_db_migrate)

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
        help="no bajar la capa provincial Rutas_RA (no requiere credenciales SINAME)",
    )
    p_red_car.set_defaults(func=cmd_red_vial_cargar)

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
    p_pue_car.set_defaults(func=cmd_puentes_cargar)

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

    p_sin = sub.add_parser("siname", help="portal SINAME (acceso autenticado)")
    sub_sin = p_sin.add_subparsers(dest="sub", required=True)
    p_desc = sub_sin.add_parser("descubrir", help="relevar app, webmaps, servicios y carpetas")
    p_desc.add_argument("--salida", help="ruta del markdown (default docs/siname_capas.md)")
    p_desc.set_defaults(func=cmd_siname_descubrir)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = construir_parser().parse_args(argv)
    configurar_logging(args.verboso)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
