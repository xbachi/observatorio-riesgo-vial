"""Motor de corridas: descarga -> crudo -> observaciones -> consolidacion."""

from __future__ import annotations

import hashlib
import json
import logging
import time
from copy import copy
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from core.calidad import BalanceDescarga, CoberturaCorrida
from core.db import DIR_INGEST, obtener_conexion
from core.dedup import (
    cerrar_ausentes_del_snapshot,
    consolidar_observacion,
    reafirmar_eventos_del_crudo,
)
from core import geo
from core.partes import registrar_recepcion, revisar_tras_desmentido
from core.dlq import (
    alcanzo_tope_reintentos,
    fingerprint_forma_payload,
    registrar_fallo_parseo,
    resolver_fallos_parseo,
    tiene_fallo_pendiente,
)
from core.http import ClaseFallo, clasificar_fallo, pausa_indicada
from core.salud_fuentes import MOTIVO_PROVEEDOR, respetar_pausa_proveedor
from core.modelos import Observacion
from core.revisiones import marcar_contexto

log = logging.getLogger(__name__)

DIR_CRUDOS = DIR_INGEST / "data" / "raw"

EXTENSIONES = {
    "application/pdf": "pdf",
    "text/html": "html",
    "application/json": "json",
    "application/xml": "xml",
    "text/xml": "xml",
    "text/plain": "txt",
}

# `capturado_en` de una fila de serie escrita por `persistir_extra`. En una
# corrida normal es `now()`; en un reproceso, `raw_documents.capturado_en` del
# crudo que se relee, que el runner deja en un GUC local de la transaccion
# (`_marcar_capturado_en`). Es el mismo mecanismo que `revisiones.marcar_contexto`
# y por la misma razon: la fecha en que leimos algo no cambia porque lo releamos.
# `core/backtest.py` filtra `weather_samples.capturado_en <= T` para saber que
# filas existian en T: si un reproceso las fechara hoy, el backtest las perderia.
GUC_CAPTURADO_EN = "observatorio.capturado_en"
SQL_CAPTURADO_EN = (
    f"COALESCE(NULLIF(current_setting('{GUC_CAPTURADO_EN}', true), '')::timestamptz, now())"
)


def _marcar_capturado_en(cur, capturado_en: datetime | None) -> None:
    """GUC LOCAL (muere con la transaccion) que lee `SQL_CAPTURADO_EN`."""
    cur.execute(
        "SELECT set_config(%s, %s, true)",
        (GUC_CAPTURADO_EN, "" if capturado_en is None else capturado_en.isoformat()),
    )


@dataclass
class DocumentoCrudo:
    url: str | None = None
    contenido_texto: str | None = None
    contenido_bytes: bytes | None = None
    content_type: str | None = None
    id_externo: str | None = None
    metadatos: dict = field(default_factory=dict)
    # Cuando se bajo ESTE documento. `None` en una corrida normal (= ahora);
    # en un reproceso el runner lo carga con `raw_documents.capturado_en`, y es
    # lo que `persistir_extra` tiene que usar como `capturado_en` de sus filas
    # (ver `SQL_CAPTURADO_EN`): releer un crudo no cambia cuando lo leimos.
    capturado_en: datetime | None = None

    def hash(self) -> str:
        h = hashlib.sha256()
        if self.contenido_bytes is not None:
            h.update(self.contenido_bytes)
        else:
            h.update((self.contenido_texto or "").encode("utf-8"))
        h.update(b"|")
        h.update((self.url or "").encode("utf-8"))
        return h.hexdigest()


class FuenteBase:
    """Contrato que implementa cada fuente concreta.

    `itera_corredores` le dice al scheduler si tiene sentido disparar una
    corrida por cada corredor de `sources.corredores` (True) o una sola por
    ciclo (False, el default). Solo lo ponen en True las fuentes cuya descarga
    depende realmente del corredor: `tomtom` (consulta los bboxes del corredor)
    y `clima` (pide los puntos de muestreo de su traza). Las demas bajan
    siempre el mismo documento nacional o el mismo set de feeds, asi que
    iterar corredores solo repetiria descargas y gasto de LLM: con 20
    corredores serian 19 corridas de mas por ciclo.
    """

    clave: str = ""
    itera_corredores: bool = False
    # Una fuente de partes puede responder sin novedades. En una serie que
    # promete mediciones en cada entrega, cero filas es una anomalía.
    requiere_mediciones: bool = False
    balance_descarga: BalanceDescarga | None = None

    def cobertura_serie(
        self, doc: DocumentoCrudo, extra: dict | None, inicio: datetime
    ) -> tuple[int, int]:
        """Registros útiles y horas-celda incompletas, también en repetidos."""
        if extra is not None:
            return int(extra["encontrados"]), 0
        return len(self.filas(doc)), 0

    # Si `persistir_extra` escribe SERIES (mediciones, geografia: filas con
    # clave propia y upsert idempotente), `reprocess` lo vuelve a llamar sobre
    # el crudo, porque releer un documento tiene que reescribir tambien lo que
    # se derivo de el. Si en cambio el hook MUTA EVENTOS segun lo que hay (o
    # falta) en el snapshot —`smn_acp`, `shn`, `dnv_obras` cierran lo que ya
    # no aparece—, se pone en False: reprocesar un crudo de hace un mes
    # cerraria hoy lo que ese dia no estaba, y `reprocess` no cambia el estado
    # de ningun evento.
    persistir_extra_en_reproceso: bool = True

    # Un documento que vuelve idéntico (mismo `contenido_hash`) reafirma los
    # eventos que sostiene: `_procesar_documento` adelanta su
    # `ultima_actualizacion` para que `marcar_vencidos` no cierre lo que la
    # fuente sigue publicando igual. Vale para capas de ESTADO (Rutas_RA, GNA,
    # la Sheet de DNV: "sigue cortada" dicho de nuevo). Una fuente donde repetir
    # no reafirma nada lo apaga: un RSS que sigue listando la nota de hace tres
    # días no dice que el hecho siga vigente.
    repetido_reafirma: bool = True

    # ¿Cada corrida publica el ESTADO COMPLETO del mundo que esta fuente cubre?
    #
    # `True` sólo si la respuesta es "sí, y sin ventana temporal": los 98 pasos
    # de Gendarmería, los tramos con estado de Rutas_RA. En una fuente así un
    # hecho que estaba y ya no está TERMINÓ, y el runner lo cierra en la misma
    # corrida (`dedup.cerrar_ausentes_del_snapshot`). Sin esto el único que los
    # cierra es `marcar_vencidos` con su regla de horas, y ahí vive la ventana
    # en la que el tablero afirma lo contrario de lo que la fuente publica:
    # medido el 2026-08-20, 29 pasos que GNA daba `abierto` figuraban cerrados,
    # el más viejo con 4 h 12 min de atraso.
    #
    # **Una fuente con ventana temporal NO es un snapshot**, aunque lo parezca.
    # `siname_eventos` y `snmf` bajan los últimos 30 días del formulario: un
    # hecho que sale de la ventana está ausente sin haber terminado, y cerrarlo
    # sería leer el borde de la consulta como un final del mundo. Para ésas el
    # que las sostiene es `repetido_reafirma`, no esto. Ver la nota larga de
    # `dedup.cerrar_ausentes_del_snapshot` antes de prender esto en una fuente
    # nueva.
    es_snapshot: bool = False

    # Versión del PARSER de esta fuente (no del código en general). Se sube a
    # mano cuando alguien arregla `extraer()` tras un cambio de forma en el
    # HTML/JSON de la fuente. Sirve como parte de la clave única de
    # `parse_failures` (migración 079): una fila vieja con la forma que YA se
    # arregló no se confunde con una fila nueva de una versión sin arreglar
    # sobre el mismo crudo, y queda auditable qué versión falló contra qué
    # forma. No tiene relación con `raw_documents` (que no tiene esta
    # columna): vive en el código porque el parser es código.
    version_parser: str = "1"

    def snapshot_completo(self, corredor: str | None = None) -> bool:
        """¿Esta corrida cubrió TODO el dominio de la fuente?

        Sólo se pregunta si `es_snapshot`. Existe porque "publica el estado
        completo" es una propiedad de la FUENTE y "cubrí el estado completo" es
        una propiedad de la CORRIDA, y confundirlas cierra hechos vivos:

        - `tomtom` recorre 12 bboxes repartidas en 3 corredores. Una corrida con
          `--corredor c1` ve un pedazo del país, y **si se agota el tope mensual
          corta la descarga a la mitad y termina `ok` igual**: ahí la ausencia
          no dice que el incidente terminó, dice que dejamos de mirar.

        El default es `True` porque la mayoría de las fuentes bajan su dominio
        entero en una pasada. Quien tenga alcance parcial lo declara acá.
        """
        return True

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        raise NotImplementedError

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        raise NotImplementedError

    def persistir_extra(self, cur, doc: DocumentoCrudo) -> dict | None:
        """Hook opcional para series que no son observaciones (ej. `weather_samples`).

        El runner lo llama después de `extraer`, dentro de la misma transacción,
        tanto en la corrida normal como en `reprocess` (salvo que la fuente
        ponga `persistir_extra_en_reproceso = False`). Tiene que ser
        idempotente: upsert por la clave natural de la serie, con
        `emitido_en` derivado del documento (metadatos o `medido_en`) y nunca
        de la hora de la corrida, y `capturado_en = SQL_CAPTURADO_EN` para que
        un reproceso conserve cuándo se bajó realmente el crudo.
        En dry-run pasa `cur=None`: la fuente no debe escribir, sólo imprimir.
        Si devuelve un dict con claves `encontrados`/`nuevos`/`repetidos`, esos
        valores reemplazan al conteo por documento en `ingestion_runs`.
        """
        return None

    def finalizar(self) -> None:
        """Hook opcional que el runner llama al terminar la corrida (aun ante
        error), para que la fuente loguee su resumen propio."""
        return None

    def nota(self) -> str | None:
        """Hook opcional: texto libre que el runner guarda en
        `ingestion_runs.nota` (ej. cuantos tramos quedaron sin enriquecer
        porque se agoto el presupuesto de LLM)."""
        return None


def _nota_de_fuente(fuente: FuenteBase) -> str | None:
    try:
        return fuente.nota()
    except Exception:
        log.exception("Fallo la nota de %s", getattr(fuente, "clave", "?"))
        return None


# --------------------------------------------------------------------------


def _fila_fuente(cur, clave: str) -> dict:
    cur.execute("SELECT * FROM sources WHERE clave = %s", (clave,))
    fila = cur.fetchone()
    if fila is None:
        raise ValueError(f"La fuente '{clave}' no está en la tabla sources")
    return fila


def _guardar_binario(clave: str, hash_hex: str, contenido: bytes, content_type: str | None) -> str:
    ext = EXTENSIONES.get((content_type or "").split(";")[0].strip(), "bin")
    destino = DIR_CRUDOS / clave
    destino.mkdir(parents=True, exist_ok=True)
    archivo = destino / f"{hash_hex}.{ext}"
    archivo.write_bytes(contenido)
    return str(archivo)


def _insertar_observacion(
    cur,
    obs: Observacion,
    raw_id: int,
    source_id: int,
    creado_en: datetime | None = None,
) -> int:
    """Inserta una observacion cruda.

    `creado_en` es "cuando leimos esto". En una corrida normal se deja en
    `None` y lo pone el default de la columna (`now()`), que es correcto porque
    la lectura esta pasando en ese instante. En un REPROCESO hay que pasarlo:
    ver `reprocesar_raw_document`.

    **Todos los parametros sueltos van con cast explicito** (`::text`,
    `::numeric`). No es cosmetica y no es por el `prepare_threshold`: psycopg 3
    usa el protocolo extendido (Parse/Bind) en TODAS las ejecuciones, no solo a
    partir de la sexta, y manda la mayoria de los valores con OID 0
    (`unknown`) para que Postgres decida el tipo por contexto. Cuando un
    parametro cae en una posicion sin contexto de tipo, Parse falla con
    `IndeterminateDatatype: could not determine data type of parameter $N` — y
    falla en la PRIMERA ejecucion, no en la sexta.

    Eso ya rompio una corrida real (`ingestion_runs` id 1, tomtom, estado
    `parcial`). Reproducido: la version original de este INSERT tenia
    `CASE WHEN %s IS NULL OR %s IS NULL` sin cast, y con `lat`/`lon` en `None`
    revienta al primer intento porque `$19 IS NULL` no le da a Postgres ningun
    tipo del que agarrarse. Con `lat`/`lon` en float no fallaba nunca, porque
    ahi psycopg si manda el OID de `float8`: el bug dependia del DATO, no del
    numero de ejecuciones.

    Los casts de `%s::float8` ya estaban desde entonces. Se agregan ahora los de
    `modelo_llm`, `id_externo` y los tres numericos: hoy resuelven por la
    columna destino (estan dentro de un `INSERT ... VALUES`), pero cualquier
    reordenamiento que los mueva a una expresion los deja sin contexto, y el
    costo de blindarlos es cero.
    """
    cur.execute(
        """
        INSERT INTO observations (
            raw_document_id, source_id, tipo, ruta, jurisdiccion,
            km_desde, km_hasta, sentido, localidad, provincia, causa,
            descripcion_original, vigencia_desde, vigencia_hasta,
            ocurrido_desde, ocurrido_hasta, publicado_en, naturaleza_ventana,
            severidad,
            extraido_por, modelo_llm, confianza_extraccion,
            probabilidad_ocurrencia, geom, id_externo, creado_en,
            -- Restriccion vehicular estructurada (migracion 069). El respaldo
            -- textual completo sigue yendo a `causa`, arriba.
            restriccion_tonelaje_max_kg, restriccion_cadenas,
            restriccion_clase_vehiculo
        ) VALUES (
            %s, %s, %s::tipo_evento, %s, %s,
            %s::numeric, %s::numeric, COALESCE(%s::sentido, 'desconocido'), %s, %s, %s,
            %s, %s, %s,
            %s, %s, %s, COALESCE(%s::naturaleza_ventana, 'desconocida'),
            %s::severidad,
            COALESCE(%s::extraido_por, 'regla'), %s::text, %s::numeric,
            %s::numeric,
            CASE WHEN %s::text IS NOT NULL
                      THEN ST_GeogFromText('SRID=4326;' || %s::text)
                 WHEN %s::float8 IS NULL OR %s::float8 IS NULL THEN NULL
                 ELSE ST_SetSRID(ST_MakePoint(%s::float8, %s::float8), 4326)::geography END,
            %s::text,
            COALESCE(%s::timestamptz, now()),
            %s::integer, %s::boolean, %s::clase_vehiculo
        )
        RETURNING id
        """,
        (
            raw_id, source_id, str(obs.tipo), obs.ruta,
            # Pasada CENTRAL, no en cada fuente: `jurisdiccion` es texto libre
            # sin CHECK y por ahi entraron localidades y organismos
            # ('Rada Tilly', 'Vialidad Nacional'). Hay una fuente por parser y
            # ponerlo en cada una garantiza que la proxima se olvide -- mismo
            # criterio que `anotar_procedencias`. Lo invalido se reemplaza por
            # lo que dice el PREFIJO de la ruta, que no es una inferencia:
            # `RN9` es nacional por definicion del nombre, y sobre los 385
            # eventos donde coexisten prefijo y jurisdiccion declarada valida
            # se midieron CERO contradicciones. Sin prefijo resoluble -> NULL.
            geo.limpiar_jurisdiccion(obs.jurisdiccion, obs.ruta),
            obs.km_desde, obs.km_hasta,
            str(obs.sentido) if obs.sentido else None,
            obs.localidad, obs.provincia, obs.causa,
            obs.descripcion_original, obs.vigencia_desde, obs.vigencia_hasta,
            obs.ocurrido_desde, obs.ocurrido_hasta, obs.publicado_en,
            str(obs.naturaleza_ventana) if obs.naturaleza_ventana else None,
            str(obs.severidad) if obs.severidad else None,
            str(obs.extraido_por) if obs.extraido_por else None,
            obs.modelo_llm, obs.confianza_extraccion, obs.probabilidad_ocurrencia,
            obs.geom_wkt, obs.geom_wkt, obs.lat, obs.lon, obs.lon, obs.lat,
            obs.id_externo, creado_en,
            obs.restriccion_tonelaje_max_kg,
            obs.restriccion_cadenas,
            str(obs.restriccion_clase_vehiculo) if obs.restriccion_clase_vehiculo else None,
        ),
    )
    return cur.fetchone()["id"]


def _imprimir_resumen_dry_run(clave: str, corredor: str | None, resumen: list[tuple]) -> None:
    print(f"\n[dry-run] fuente={clave} corredor={corredor or '-'}")
    print(f"{'url/doc':<52} {'tipo':<22} {'ruta':<8} descripción")
    print("-" * 110)
    for url, tipo, ruta, descripcion in resumen:
        print(f"{(url or '')[:50]:<52} {tipo:<22} {(ruta or '-'):<8} {descripcion[:40]}")
    print(f"\nTotal observaciones: {len(resumen)}\n")


def _registrar_dry_run_con_costo(
    con,
    clave: str,
    corredor: str | None,
    contadores: dict,
    duracion_ms: int,
    costo: float,
    nota: str | None,
    estado: str,
    error_mensaje: str | None,
) -> None:
    """Deja constancia de un `--dry-run` que igual gastó plata en el LLM.

    Excepción deliberada a "`--dry-run` no escribe en la base", y la segunda de
    su clase: la primera es el contador mensual de TomTom, que se persiste
    porque la llamada a la API se hace igual y consume cuota (ver
    `sources/tomtom/MAPEO.md`). El criterio es el mismo y es de plata, no de
    datos: **el dry-run no escribe hechos del mundo, pero lo que ya se gastó no
    se puede "no gastar"**, y un gasto sin registro es exactamente la fuga que
    se tapó en `reprocess`. La fila va con `dry_run = true`, así que se puede
    filtrar en cualquier consulta que quiera ver sólo corridas reales.

    Sólo se escribe si hubo costo: un dry-run que no llamó al LLM sigue sin
    tocar la base.
    """
    fila = {
        "estado": estado,
        "items_encontrados": contadores.get("encontrados", 0),
        "items_nuevos": contadores.get("nuevos", 0),
        "items_repetidos": contadores.get("repetidos", 0),
    }
    texto_nota = f"dry-run (no persiste observaciones). {nota}" if nota else \
        "dry-run (no persiste observaciones)"
    try:
        with con.cursor() as cur:
            cur.execute(
                """
                INSERT INTO ingestion_runs
                    (source_id, corredor, dry_run, iniciada_en, terminada_en, estado,
                     items_encontrados, items_nuevos, items_repetidos,
                     duracion_ms, costo_llm_usd, nota, error_mensaje)
                SELECT id, %s, true, now(), now(), %s::estado_run, %s, %s, %s, %s, %s, %s, %s
                  FROM sources WHERE clave = %s
                """,
                (
                    corredor, fila["estado"], fila["items_encontrados"],
                    fila["items_nuevos"], fila["items_repetidos"],
                    duracion_ms, costo, texto_nota, error_mensaje, clave,
                ),
            )
        con.commit()
        log.warning(
            "dry-run de %s gastó US$%.6f en LLM: queda registrado en ingestion_runs",
            clave, costo,
        )
    except Exception:
        con.rollback()
        log.exception("No se pudo registrar el gasto del dry-run de %s", clave)


def _extraer_y_persistir(
    cur,
    fuente: FuenteBase,
    source: dict,
    run_id: int | None,
    doc: DocumentoCrudo,
    raw_id: int | None,
    dry_run: bool,
    capturado_en: datetime | None = None,
) -> dict:
    """Intenta `extraer()` sobre `doc` y, si funciona, persiste. No hace
    commit ni rollback: eso lo decide `ejecutar_fuente`, que es dueña de la
    conexión (mismo criterio que `_reprocesar_crudo`, para poder probar esto
    dentro de una transacción que se revierte).

    `raw_id` es `None` sólo en un dry-run de un documento nuevo (que nunca
    persiste el crudo). Si `extraer()` revienta y `raw_id` no es `None`, el
    fallo cae en `parse_failures` (DLQ, ver `core/dlq.py`): el crudo ya está
    guardado, así que no se pierde nada aunque el parseo falle.

    **`capturado_en` distingue las dos maneras de llegar acá, y no es un
    detalle.** `None` es un documento nuevo: la llegada del documento SÍ es la
    novedad, así que se marca contexto de corrida normal y las observaciones se
    insertan con `creado_en = now()`. Un valor es un REINTENTO del DLQ sobre un
    crudo viejo: el hash coincidió, el documento es el de hace días y lo único
    que cambió es que alguien arregló `extraer()`.

    En ese segundo caso vale palabra por palabra lo que `CLAUDE.md` dice de
    `reprocess`: **relee un documento; no es un hecho nuevo en el mundo**, con
    las tres consecuencias que el proyecto ya midió. Si el reintento entrara
    como ingesta normal: (a) reabriría un evento `vencido` sin pasar por
    `dedup.evidencia_sostiene_el_evento` —el caso del `raw_document` 25, que
    resucitaba los eventos 182, 439 y 441—; (b) `creado_en = now()` le
    devolvería la frescura al evento y con ella **+0,2 de confianza** al perder
    la penalidad por desactualización; y (c) la revisión quedaría con `motivo`
    en `alta`/`cambio`, o sea contada como cambio del mundo por un backtest que
    filtra justamente por eso. Por eso el reintento marca
    `motivo="reproceso"` y `capturado_en` igual que `_reprocesar_crudo`.

    Devuelve un dict con `resultado` (`'nuevo'` o `'fallo_parseo'`),
    `raw_document_id`, `observaciones` (lista, vacía si falló) y `extra` (lo
    que devolvió `persistir_extra`, o `None`). En `fallo_parseo` además trae
    `error`, la excepción original, para que el llamador arme el mensaje.
    """
    es_reintento = capturado_en is not None
    try:
        observaciones = fuente.extraer(doc)
    except Exception as exc:
        if raw_id is not None:
            registrar_fallo_parseo(
                cur,
                source_id=source["id"],
                raw_document_id=raw_id,
                ingestion_run_id=run_id,
                version_parser=fuente.version_parser,
                fingerprint_forma=fingerprint_forma_payload(doc),
                error=exc,
            )
        return {
            "resultado": "fallo_parseo",
            "raw_document_id": raw_id,
            "observaciones": [],
            "extra": None,
            "error": exc,
        }

    if raw_id is not None and not dry_run:
        # Si esto es un reintento sobre un crudo que antes fallaba, o
        # simplemente un crudo nuevo con fallos previos de otra versión del
        # parser, ya no aplican: acaba de andar.
        resolver_fallos_parseo(cur, raw_document_id=raw_id)

    # El contexto se marca ANTES de `persistir_extra`, igual que en
    # `_reprocesar_crudo` y por el mismo motivo: las series que escriba el hook
    # tienen que caer bajo el mismo contexto que las observaciones.
    if not dry_run:
        if es_reintento:
            marcar_contexto(cur, run_id=run_id, motivo="reproceso")
            _marcar_capturado_en(cur, capturado_en)
        else:
            # Contexto para el trigger de `event_revisiones` (migración 053): qué
            # corrida provocó cada revisión. Es GUC local, se muere con esta
            # transacción y no contamina el documento siguiente.
            marcar_contexto(cur, run_id=run_id)

    # `persistir_extra` va DENTRO del DLQ, con savepoint, y esto no es simetría
    # decorativa: para ocho fuentes es el único lugar donde se parsea.
    #
    # `clima`, `conae`, `ina`, `ana`, `tiepre`, `fwi`, `inundacion` y `snmf`
    # tienen `extraer()` que devuelve `[]` por contrato —no producen
    # observaciones, producen series— y todo su parseo vive en este hook. Sin
    # esto, la promesa de la migración 079 ("un crudo inmutable que sobrevive a un
    # fallo de parseo") es falsa justo para la mitad de las fuentes, y para la
    # mitad que más lo necesita: si Open-Meteo, ANA o GloFAS cambian de forma, la
    # excepción sale de acá, el `except` por documento de `ejecutar_fuente` hace
    # rollback y se lleva el INSERT del crudo, que es exactamente la pérdida que
    # el DLQ existe para evitar. Y `tiepre` **no tiene backfill posible**
    # (CLAUDE.md): lo que se pierde ahí no se recupera nunca.
    #
    # El SAVEPOINT es obligatorio y no una precaución: a diferencia de
    # `extraer(doc)`, que no recibe cursor, `persistir_extra` escribe. Una
    # excepción después de su primer `execute` deja la transacción ABORTADA, así
    # que `registrar_fallo_parseo` fallaría también y no quedaría ni el rastro del
    # fallo. Volver al savepoint devuelve la transacción a un estado usable con el
    # INSERT del crudo todavía dentro.
    if dry_run:
        extra = fuente.persistir_extra(None, doc)
        return {
            "resultado": "nuevo", "raw_document_id": raw_id,
            "observaciones": observaciones, "extra": extra,
        }

    cur.execute("SAVEPOINT antes_de_persistir_extra")
    try:
        extra = fuente.persistir_extra(cur, doc)
    except Exception as exc:
        cur.execute("ROLLBACK TO SAVEPOINT antes_de_persistir_extra")
        if raw_id is not None:
            registrar_fallo_parseo(
                cur,
                source_id=source["id"],
                raw_document_id=raw_id,
                ingestion_run_id=run_id,
                version_parser=fuente.version_parser,
                fingerprint_forma=fingerprint_forma_payload(doc),
                error=exc,
            )
        return {
            "resultado": "fallo_parseo",
            "raw_document_id": raw_id,
            "observaciones": [],
            "extra": None,
            "error": exc,
        }
    cur.execute("RELEASE SAVEPOINT antes_de_persistir_extra")

    for obs in observaciones:
        # En un reintento, `creado_en` es cuando bajamos el documento y no
        # cuando lo volvimos a parsear. Ver el docstring: sin esto el evento
        # recupera la frescura y con ella +0,2 de confianza.
        obs_id = _insertar_observacion(
            cur, obs, raw_id, source["id"], creado_en=capturado_en
        )
        consolidar_observacion(cur, obs_id)

    if observaciones and not es_reintento and raw_id is not None:
        revisar_tras_desmentido(cur, raw_id)
    return {
        "resultado": "nuevo", "raw_document_id": raw_id,
        "observaciones": observaciones, "extra": extra,
    }


def _procesar_documento(
    cur,
    fuente: FuenteBase,
    source: dict,
    run_id: int | None,
    doc: DocumentoCrudo,
    dry_run: bool,
) -> dict:
    """Procesa UN documento ya bajado: dedup por hash, extracción (con DLQ
    ante fallo) y persistencia. No hace commit ni rollback (ver
    `_extraer_y_persistir`).

    **El crudo se persiste ANTES de intentar `extraer()`**, a diferencia del
    pipeline anterior a la migración 079: es la pieza central del DLQ, un
    `raw_document` inmutable que sobrevive a un fallo de parseo en vez de
    perderse en un log que rota.

    **Gancho de reintento**: si el hash ya existe y ese `raw_document` tiene un
    fallo de parseo SIN RESOLVER (`dlq.tiene_fallo_pendiente`), se reintenta la
    normalización sobre el `doc` recién descargado — mismo contenido, el hash
    coincide — en vez de resignarse a perderlo. Si el reintento funciona, la fila
    de `parse_failures` queda resuelta.

    La condición es el fallo pendiente y **no** "el crudo no tiene
    observaciones", que parece equivalente y no lo es: medido, 5.336 de 5.519
    crudos (96,7 %) no tienen ninguna observación, y casi todos porque ése es el
    resultado correcto — 5.042 son de `medios`, donde el clasificador leyó el
    artículo y decidió que no era relevante. Con la otra condición, cada vez que
    el RSS vuelve a listar el mismo artículo se pagaría otra clasificación de
    LLM por algo ya decidido. Ver `dlq.tiene_fallo_pendiente`.

    **El reintento NO es una ingesta nueva**, y por eso pasa el `capturado_en`
    del crudo a `_extraer_y_persistir`: ahí está la explicación completa, con las
    tres consecuencias medidas de tratar una relectura como un hecho nuevo.

    **Un repetido sin fallo pendiente reafirma los eventos que sostiene**
    (`dedup.reafirmar_eventos_del_crudo`, si `fuente.repetido_reafirma`): la
    fuente volvió a publicar exactamente lo mismo, y eso es la fuente diciendo
    que el hecho sigue vigente, aunque el runner no inserte una observación
    nueva. Sin esto, `marcar_vencidos` cerraba cortes que la fuente seguía
    publicando idénticos porque nada tocaba `ultima_actualizacion` entre
    corrida y corrida. No corre en `--dry-run` (no escribe nada, mismo criterio
    que el resto del flujo) ni hace falta guardarlo contra un reproceso:
    `reprocesar_raw_document` no pasa por esta función (verificado al
    auditarlo, ver el comentario más abajo).

    El dry-run SÍ ejercita el reintento (llama a `extraer()` y no escribe nada),
    porque el flujo natural después de arreglar un parser es
    `run --source X --dry-run` para ver si anda. Si acá se saliera por "repetido",
    ese comando imprimiría "repetido" sin haber probado el arreglo ni una vez, que
    es lo contrario de para qué existe el dry-run.

    Devuelve el dict de `_extraer_y_persistir`, o
    `{"resultado": "repetido", ...}` si no había nada que hacer.
    """
    hash_hex = doc.hash()
    cur.execute(
        "SELECT id, capturado_en FROM raw_documents WHERE contenido_hash = %s",
        (hash_hex,),
    )
    existente = cur.fetchone()

    if existente is not None:
        raw_id = existente["id"]
        if not tiene_fallo_pendiente(cur, raw_document_id=raw_id):
            if not dry_run and fuente.repetido_reafirma:
                ambiguos = registrar_recepcion(cur, raw_id, run_id, fuente.es_snapshot)
                reafirmar_eventos_del_crudo(cur, raw_id, excluir=ambiguos)
                if ambiguos:
                    return {"resultado": "repetido", "raw_document_id": raw_id,
                            "observaciones": [], "extra": None, "ambiguos": ambiguos}
            return {"resultado": "repetido", "raw_document_id": raw_id, "observaciones": [], "extra": None}
        if not dry_run and alcanzo_tope_reintentos(
            cur, raw_document_id=raw_id, version_parser=fuente.version_parser
        ):
            # El tope NO se aplica en dry-run a propósito: el flujo natural
            # después de tocar un parser es `run --source X --dry-run` para ver
            # si anda, y ahí salir por "repetido" imprimiría eso sin haber
            # probado el arreglo (mismo motivo que el párrafo del dry-run
            # arriba). El tope filtra por `version_parser`, así que subir la
            # versión al arreglar el parser también libera el reintento real.
            # Verificado al auditarlo: `reprocesar_raw_document` NO pasa por
            # esta función, así que `cli.py reprocess --raw-document N` sigue
            # siendo la salida manual cuando el tope se agota. El tope frena el
            # reintento AUTOMÁTICO, no la posibilidad de reintentar.
            log.info(
                "%s: crudo %d con el tope de reintentos agotado para parser %s; no se "
                "reintenta solo (sigue disponible `cli.py reprocess --raw-document %d`)",
                fuente.clave, raw_id, fuente.version_parser, raw_id,
            )
            return {"resultado": "repetido", "raw_document_id": raw_id, "observaciones": [], "extra": None, "pendiente": True}
        return _extraer_y_persistir(
            cur, fuente, source, run_id, doc, raw_id, dry_run,
            capturado_en=existente["capturado_en"],
        )

    if dry_run:
        # El dry-run nunca persiste el crudo: es la única excepción real a
        # "el crudo se guarda antes de extraer" (ver docstring de la clase),
        # y es la misma invariante de siempre: dry-run no escribe hechos.
        return _extraer_y_persistir(cur, fuente, source, run_id, doc, None, dry_run)

    binario_path = None
    if doc.contenido_bytes is not None:
        binario_path = _guardar_binario(fuente.clave, hash_hex, doc.contenido_bytes, doc.content_type)

    cur.execute(
        """
        INSERT INTO raw_documents (
            source_id, ingestion_run_id, url, contenido_hash,
            contenido_texto, contenido_binario_path, content_type, metadatos
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING id
        """,
        (
            source["id"], run_id, doc.url, hash_hex,
            doc.contenido_texto, binario_path, doc.content_type,
            json.dumps(doc.metadatos or {}),
        ),
    )
    raw_id = cur.fetchone()["id"]
    return _extraer_y_persistir(cur, fuente, source, run_id, doc, raw_id, dry_run)


class _SnapshotIncompleto(Exception):
    """Centinela interno: aborta el cierre por ausencia sin ensuciar el log de
    errores. No es una falla de la corrida — es la decisión de no afirmar una
    ausencia sobre un snapshot que no se leyó entero."""


def ejecutar_fuente(fuente: FuenteBase, corredor: str | None = None, dry_run: bool = False) -> dict:
    """Corre una fuente completa. Devuelve el resumen de la corrida."""
    inicio = time.monotonic()
    con = obtener_conexion()
    contadores = {"encontrados": 0, "nuevos": 0, "repetidos": 0}
    # Contadores que aporta `persistir_extra` (pisan al conteo por documento).
    contadores_extra: dict[str, int] = {}
    estado = "ok"
    error_mensaje: str | None = None
    # Clase de la ÚLTIMA excepción vista (`core.http.ClaseFallo`, como texto):
    # en una corrida `parcial` puede haber varias fallas de documentos
    # distintas, y se guarda la del último error, coherente con
    # `error_mensaje`, que hace lo mismo. La lee `core/salud_fuentes.py` para
    # decidir si pausar la fuente.
    clase_fallo: str | None = None
    resumen_dry: list[tuple] = []
    run_id: int | None = None
    # Los `id_externo` que esta corrida vio publicados. Sólo lo usa el cierre
    # por ausencia (`es_snapshot`), y por eso se junta siempre y no sólo cuando
    # la fuente lo declara: cuesta un set y evita que prender el flag en una
    # fuente nueva obligue a tocar el runner otra vez.
    ids_vistos: set[str] = set()
    # Los crudos que esta corrida tocó. Sólo sirve para la guarda 4 del cierre
    # por ausencia: si alguno dejó un `extraction_failures`, hubo algo en el
    # snapshot que no pudimos leer, y un snapshot que no se leyó entero no
    # puede afirmar que algo desapareció de él.
    raws_procesados: set[int] = set()
    inicio_utc = datetime.now(timezone.utc)
    cobertura = CoberturaCorrida(inicio_utc)
    fuente.balance_descarga = None
    interrupcion: BaseException | None = None
    cerrados_por_ausencia: list[int] = []

    # Las fuentes con LLM se construyen antes de saber el flag real de la
    # corrida (el CLI las instancia sin argumentos): se lo pasamos aca.
    cliente_llm = getattr(fuente, "llm", None)
    if cliente_llm is not None:
        cliente_llm.dry_run = dry_run

    try:
        with con.cursor() as cur:
            source = _fila_fuente(cur, fuente.clave)
            if (source.get("pausada_motivo") == MOTIVO_PROVEEDOR
                    and source.get("pausada_hasta") and source["pausada_hasta"] > inicio_utc):
                return {
                    "run_id": None, "estado": "error", "clase_fallo": "CIRCUIT_OPEN",
                    "error": f"{MOTIVO_PROVEEDOR} hasta {source['pausada_hasta'].isoformat()}",
                    "duracion_ms": 0, "costo_llm_usd": 0.0, **contadores,
                }
            if not dry_run:
                cur.execute(
                    """
                    INSERT INTO ingestion_runs (source_id, corredor, dry_run)
                    VALUES (%s, %s, %s) RETURNING id
                    """,
                    (source["id"], corredor, dry_run),
                )
                run_id = cur.fetchone()["id"]
                con.commit()

        for doc in fuente.descargar(corredor):
            contadores["encontrados"] += 1
            try:
                with con.cursor() as cur:
                    cobertura.recibir(fuente, doc)
                    resultado = _procesar_documento(cur, fuente, source, run_id, doc, dry_run)
                    # Recibir es distinto de persistir. Aplicar los contadores
                    # de lectura sólo si el documento llega a confirmarse.
                    medida = copy(cobertura)
                    if resultado["resultado"] != "fallo_parseo":
                        medida.medir(fuente, doc, resultado)

                    if resultado["resultado"] == "repetido":
                        if resultado.get("ambiguos"):
                            # Una copia anterior tampoco prueba la desaparición
                            # de otros elementos del último snapshot.
                            estado = "parcial"
                            error_mensaje = "Reaparición de un parte anterior con cambios pendientes de revisión"
                        # Un documento repetido SIGUE SIENDO el snapshot: dice
                        # lo mismo otra vez, no dice nada menos. Sus ids son
                        # los de las observaciones que ya cuelgan de ese crudo;
                        # sin esto, una corrida sin novedad cerraría todo lo
                        # que la fuente sigue publicando igual.
                        if resultado.get("raw_document_id") is not None:
                            raws_procesados.add(resultado["raw_document_id"])
                            cur.execute(
                                "SELECT DISTINCT id_externo FROM observations "
                                " WHERE raw_document_id = %s AND id_externo IS NOT NULL",
                                (resultado["raw_document_id"],),
                            )
                            ids_vistos.update(f["id_externo"] for f in cur.fetchall())
                        con.commit()
                        cobertura = medida
                        contadores["repetidos"] += 1
                        continue

                    if resultado["resultado"] == "fallo_parseo":
                        # No cuenta como nuevo ni como repetido, igual que
                        # antes de la 079: `encontrados` queda por encima de
                        # `nuevos + repetidos` para los documentos que
                        # fallaron, y así se sabe que faltó algo sin inventar
                        # una categoría en `ingestion_runs`. La diferencia es
                        # que ahora el crudo y el detalle del fallo NO se
                        # pierden: quedan en `raw_documents`/`parse_failures`.
                        estado = "parcial"
                        exc = resultado["error"]
                        clase_fallo = clasificar_fallo(exc).value
                        error_mensaje = (
                            f"{type(exc).__name__}: {exc} "
                            f"(raw_document {resultado['raw_document_id']}, ver parse_failures)"
                            if resultado["raw_document_id"] is not None
                            else f"{type(exc).__name__}: {exc}"
                        )
                        if dry_run:
                            con.rollback()
                        else:
                            con.commit()
                        log.warning(
                            "Fallo el parseo de %s (raw_document %s): %s",
                            fuente.clave, resultado["raw_document_id"], exc,
                        )
                        continue

                    # resultado == "nuevo"
                    if resultado.get("raw_document_id") is not None:
                        raws_procesados.add(resultado["raw_document_id"])
                    ids_vistos.update(
                        obs.id_externo for obs in resultado["observaciones"]
                        if getattr(obs, "id_externo", None)
                    )
                    extra = resultado["extra"]
                    if dry_run:
                        for obs in resultado["observaciones"]:
                            resumen_dry.append(
                                (doc.url, str(obs.tipo), obs.ruta, obs.descripcion_original)
                            )
                if dry_run:
                    con.rollback()
                else:
                    con.commit()
                cobertura = medida
                contadores["nuevos"] += 1
                for nombre, valor in (extra or {}).items():
                    contadores_extra[nombre] = contadores_extra.get(nombre, 0) + valor
            except Exception as exc:  # una falla por documento no tira la corrida
                con.rollback()
                if clasificar_fallo(exc) == ClaseFallo.RATE_LIMIT or pausa_indicada(exc):
                    raise
                estado = "parcial"
                clase_fallo = clasificar_fallo(exc).value
                error_mensaje = f"{type(exc).__name__}: {exc}"
                log.exception("Fallo procesando documento de %s", fuente.clave)

        # ------------------------------------------------ cierre por ausencia
        # Va DESPUÉS del bucle y no dentro: la ausencia se afirma sobre el
        # snapshot COMPLETO, y a mitad del bucle todavía faltan documentos.
        #
        # `estado == "ok"` es la guarda 1 de `cerrar_ausentes_del_snapshot`: un
        # `parcial` o un `error` no prueban que un hecho terminó, prueban que no
        # pudimos mirar. Y no se ejecuta en `--dry-run`, que no escribe hechos.
        defecto = cobertura.defecto(fuente)
        if estado == "ok" and defecto:
            balance = fuente.balance_descarga
            estado = ("error" if balance and not cobertura.documentos
                      and not balance.indices_leidos and balance.clase_fallo else "parcial")
            clase_fallo = balance.clase_fallo if balance else None
            error_mensaje = defecto

        if (
            fuente.es_snapshot
            and not dry_run
            and estado == "ok"
            # Guarda 3: la corrida tiene que haber cubierto TODO el dominio.
            # `tomtom` por corredor, o cortada por el tope mensual, no lo cubre.
            and fuente.snapshot_completo(corredor)
        ):
            try:
                with con.cursor() as cur:
                    # Guarda 4: si algo del snapshot no se pudo leer, el
                    # snapshot no está completo aunque la corrida diga `ok`. Un
                    # `fallo_parseo` ya degrada a `parcial` y lo frena la guarda
                    # 1, pero un fallo de EXTRACCIÓN (JSON del LLM inválido, ver
                    # `extraction_failures`) no toca el estado de la corrida:
                    # `vialidad_nacional` produce parte de sus observaciones por
                    # LLM, y sin esto un mal día del modelo cerraría tramos que
                    # la Sheet sigue publicando —y la corrida siguiente los
                    # recrearía, que es flapping puro.
                    if raws_procesados:
                        cur.execute(
                            "SELECT count(*) AS n FROM extraction_failures "
                            " WHERE raw_document_id = ANY(%s) AND creado_en >= %s",
                            (sorted(raws_procesados), inicio_utc),
                        )
                        fallos = cur.fetchone()["n"]
                        if fallos:
                            log.warning(
                                "%s: %d fallo(s) de extracción en esta corrida; no se "
                                "cierra por ausencia (el snapshot no se leyó entero)",
                                fuente.clave, fallos,
                            )
                            raise _SnapshotIncompleto
                    # Sin `motivo`: el trigger decide `alta`/`cambio` solo. Acá
                    # se pasa el `run_id` para que la revisión quede atada a la
                    # corrida que la causó.
                    marcar_contexto(cur, run_id=run_id)
                    cerrados_por_ausencia = cerrar_ausentes_del_snapshot(
                        cur, source_id=source["id"], ids_vistos=ids_vistos
                    )
                con.commit()
            except _SnapshotIncompleto:
                con.rollback()
                estado = "parcial"
                error_mensaje = "Extracción incompleta. Se conservan los eventos anteriores."
            except Exception:
                con.rollback()
                # No degrada la corrida a `parcial`: la ingesta salió bien y los
                # hechos entraron. Lo que falló es el cierre, y para eso está el
                # vencimiento por cadencia como red.
                log.exception("Falló el cierre por ausencia de %s", fuente.clave)

    except Exception as exc:
        con.rollback()
        estado = "parcial" if contadores["nuevos"] or contadores["repetidos"] else "error"
        clase_fallo = clasificar_fallo(exc).value
        cobertura.pausa_hasta = pausa_indicada(exc)
        if clase_fallo == ClaseFallo.RATE_LIMIT or cobertura.pausa_hasta:
            error_mensaje = ("El proveedor limitó la descarga (429)"
                             if clase_fallo == ClaseFallo.RATE_LIMIT
                             else "El proveedor pidió pausar la descarga")
            log.warning("%s: %s", fuente.clave, error_mensaje)
        else:
            error_mensaje = f"{type(exc).__name__}: {exc}"
            log.exception("Fallo la corrida de %s", fuente.clave)
    except BaseException as exc:
        # KeyboardInterrupt/SystemExit no pasan por Exception. No confirmar
        # con el UPDATE final la transacción que estaba a medio escribir.
        con.rollback()
        interrupcion = exc
    finally:
        contadores.update(contadores_extra)
        if cerrados_por_ausencia:
            contadores["cerrados_por_ausencia"] = len(cerrados_por_ausencia)
        try:
            fuente.finalizar()
        except Exception:
            log.exception("Fallo el cierre de %s", fuente.clave)
        except BaseException as exc:
            interrupcion = interrupcion or exc
        if interrupcion is not None:
            cobertura.interrumpida = True
            estado = "parcial" if contadores["nuevos"] or contadores["repetidos"] else "error"
            error_mensaje = f"Corrida interrumpida ({type(interrupcion).__name__})"
            clase_fallo = None
        duracion_ms = int((time.monotonic() - inicio) * 1000)
        costo = getattr(getattr(fuente, "llm", None), "costo_acumulado_usd", 0.0) or 0.0
        detalle_cobertura = cobertura.detalle(fuente) | {"clase_fallo": clase_fallo}
        nota = _nota_de_fuente(fuente)
        if dry_run and getattr(cliente_llm, "presupuesto_dry_run_agotado", False):
            aviso = (
                f"dry-run: tope de gasto LLM alcanzado "
                f"(US${getattr(cliente_llm, 'tope_dry_run', 0.0):.4f}); "
                "el resto de los documentos quedó sin clasificar"
            )
            nota = f"{nota} — {aviso}" if nota else aviso
        if dry_run and costo:
            _registrar_dry_run_con_costo(
                con, fuente.clave, corredor, contadores, duracion_ms, costo, nota, estado, error_mensaje
            )
        if not dry_run and run_id is not None:
            try:
                with con.cursor() as cur:
                    cur.execute(
                        """
                        UPDATE ingestion_runs SET
                            terminada_en = now(), estado = %s,
                            items_encontrados = %s, items_nuevos = %s, items_repetidos = %s,
                            error_mensaje = %s, duracion_ms = %s, costo_llm_usd = %s,
                            nota = %s, clase_fallo = %s,
                            documentos_recibidos = %s, lotes_esperados = %s,
                            registros_utiles = %s, detalle_cobertura = %s::jsonb
                        WHERE id = %s
                        """,
                        (
                            estado, contadores["encontrados"], contadores["nuevos"],
                            contadores["repetidos"], error_mensaje, duracion_ms, costo,
                            nota, clase_fallo, cobertura.documentos, cobertura.esperados,
                            cobertura.registros, json.dumps(detalle_cobertura), run_id,
                        ),
                    )
                    if cobertura.pausa_hasta:
                        respetar_pausa_proveedor(cur, fuente.clave, cobertura.pausa_hasta)
                con.commit()
            except Exception:
                con.rollback()
                log.exception("No se pudo cerrar la corrida %s", run_id)
        con.close()

    if interrupcion is not None:
        raise interrupcion
    if dry_run:
        _imprimir_resumen_dry_run(fuente.clave, corredor, resumen_dry)

    return {
        "run_id": run_id,
        "estado": estado,
        "error": error_mensaje,
        "clase_fallo": clase_fallo,
        "pausa_hasta": cobertura.pausa_hasta,
        "detalle_cobertura": detalle_cobertura,
        "duracion_ms": duracion_ms,
        "costo_llm_usd": costo,
        **contadores,
    }


def reprocesar_raw_document(raw_document_id: int, dry_run: bool = False) -> dict:
    """Vuelve a extraer sobre un crudo ya guardado.

    Documentado a propósito: se BORRAN las observaciones previas de ese
    raw_document y se vuelven a insertar las nuevas, reconsolidando. Los
    `raw_documents` nunca se tocan.

    **Los eventos se RE-VINCULAN, no se recrean.** Este era el peor bug del
    proyecto y está medido: reprocesar el crudo 493 (`smn_alertas`, 83
    observaciones) regeneraba los 83 eventos de golpe, ids 36.956-37.038 →
    43.377-43.459. El mecanismo: hasta la migración 038 la identidad del evento
    vivía en `observations.id_externo`, y el DELETE de acá arriba la borraba
    **antes** de que `consolidar_observacion` pudiera usarla. La observación
    nueva no encontraba a qué engancharse, se creaba un evento nuevo y el viejo
    quedaba huérfano. Ahí se quemaron los ~37.000 ids y ahí se cortó el enlace
    de 28.385 filas de `amenaza_evidencia`.

    Ahora la identidad vive en `events.clave_estable`, que es del evento y no de
    sus observaciones: borrarlas todas ya no borra la identidad. Este método
    verifica el re-enganche y avisa si algún evento se perdió igual, porque un
    reproceso que crea eventos nuevos es exactamente la falla que hay que ver
    apenas pasa y no tres semanas después en un backtest.

    Los eventos que igual quedan sin NINGUNA observación se resuelven en la
    misma transacción (`core.dedup.eliminar_eventos_huerfanos`): se cierran como
    `vencido` si alguna `amenaza_evidencia` los apunta y solo se borran si no
    los mira nadie.

    **Un reproceso no toca el reloj del evento.** Las observaciones se
    reinsertan con `creado_en = raw_documents.capturado_en`, o sea el momento en
    que realmente leímos ese documento por primera vez, y no `now()`. Sin esto,
    releer un documento de tres días le devolvía la frescura al evento: la
    penalidad de −0,2 por más de 24 h sin actualizar desaparecía y **la
    confianza saltaba 0,2 sin que nadie hubiera reportado nada**. De paso, con
    esto "cuándo leímos esto por primera vez" vuelve a ser reconstruible: antes
    se pisaba en cada reproceso y el dato se perdía para siempre.

    Ojo con lo que NO se recupera: `events.ultima_actualizacion` se escribe con
    `GREATEST`, así que un evento al que un reproceso viejo ya le adelantó el
    reloj se queda con esa marca. El arreglo evita el daño nuevo, no revierte el
    hecho.

    **Y no cambia el estado de un evento por el solo hecho de releer**: ver
    `dedup._evento_por_clave_estable`, que en un reproceso sólo reabre un
    `vencido` si la evidencia releída, con su fecha real, alcanzaría para
    sostenerlo (`dedup.evidencia_sostiene_el_evento`).

    Un reproceso que usa el LLM gasta tokens igual que una corrida normal, así
    que **registra su propio `ingestion_run`** (con `items_encontrados = 1`, el
    crudo reprocesado) para que el costo aparezca en la salud de fuentes y en
    métricas. Sin esto el gasto de `reprocess` quedaba invisible.

    **También reescribe las series.** Las fuentes de medición (`clima` →
    `weather_samples`, `conae` → `condicion_antecedente`, `tiepre`, `fwi`,
    `snmf`, `ina`, `ana`, `inundacion`…) no producen observaciones: escriben
    por `persistir_extra`. Hasta acá `reprocess` sólo llamaba a `extraer`, así
    que releer un crudo de esas fuentes no reescribía ni una fila (medido:
    reproceso del crudo 5338 de `conae`, 145 celdas, 0 filas tocadas). Ahora
    llama al mismo hook que la corrida normal, con `doc.capturado_en` =
    `raw_documents.capturado_en` (no `now()`, ver `SQL_CAPTURADO_EN`) y dentro
    de la misma transacción marcada `reproceso`. Quedan afuera, por
    `persistir_extra_en_reproceso = False`, los hooks que cierran eventos según
    lo que falta en el snapshot (`smn_acp`, `shn`, `dnv_obras`): con ellos un
    crudo viejo cerraría hoy lo que ese día no existía.

    La lógica vive en `_reprocesar_crudo(cur, crudo, dry_run)` para poder
    probarla dentro de una transacción que se revierte; esta función sólo abre
    la conexión, carga el crudo y decide commit/rollback.
    """
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            crudo = _cargar_crudo(cur, raw_document_id)
            resultado = _reprocesar_crudo(cur, crudo, dry_run=dry_run)
            if dry_run:
                con.rollback()
                # Un reproceso en dry-run no llama a Sonnet, pero sí puede haber
                # llamado a Haiku (con tope, ver `core.llm.ClienteLLM`). Si gastó,
                # se registra: mismo criterio que en `ejecutar_fuente`.
                if resultado["costo_llm_usd"]:
                    _registrar_dry_run_con_costo(
                        con, crudo["clave"], None,
                        {"encontrados": 1, "nuevos": resultado["observaciones"], "repetidos": 0},
                        0, resultado["costo_llm_usd"],
                        f"reproceso del raw_document {raw_document_id}",
                    )
            else:
                con.commit()
        return {k: v for k, v in resultado.items() if k != "costo_llm_usd"}
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def _cargar_crudo(cur, raw_document_id: int) -> dict:
    cur.execute(
        """
        SELECT r.*, s.clave
          FROM raw_documents r JOIN sources s ON s.id = r.source_id
         WHERE r.id = %s
        """,
        (raw_document_id,),
    )
    crudo = cur.fetchone()
    if crudo is None:
        raise ValueError(f"No existe el raw_document {raw_document_id}")
    return crudo


# Hooks `persistir_extra` que MUTAN EVENTOS y no pueden correr en un reproceso
# aunque su clase no lo declare (ver `FuenteBase.persistir_extra_en_reproceso`).
# Hoy vacio: `dnv_obras`, `smn_acp` y `shn` lo declaran en su clase. Queda como
# red de seguridad para una fuente que se olvide de declararlo.
_EXTRA_QUE_MUTA_EVENTOS: frozenset[str] = frozenset()


def _reprocesar_crudo(cur, crudo: dict, dry_run: bool = False) -> dict:
    """Relee un crudo ya cargado dentro de la transaccion de `cur`.

    No hace commit ni rollback: eso lo decide quien llama (en dry-run,
    rollback). Devuelve `raw_document_id`, `observaciones`, `extra` (lo que
    devolvio `persistir_extra`, o None) y `costo_llm_usd`.
    """
    from core.registro import obtener_fuente

    raw_document_id = crudo["id"]
    fuente = obtener_fuente(crudo["clave"])()
    # Sin esto un `reprocess --dry-run` llamaba igual a Sonnet y gastaba.
    cliente_llm = getattr(fuente, "llm", None)
    if cliente_llm is not None:
        cliente_llm.dry_run = dry_run

    contenido_bytes = None
    if crudo["contenido_binario_path"]:
        ruta = Path(crudo["contenido_binario_path"])
        if ruta.exists():
            contenido_bytes = ruta.read_bytes()

    doc = DocumentoCrudo(
        url=crudo["url"],
        contenido_texto=crudo["contenido_texto"],
        contenido_bytes=contenido_bytes,
        content_type=crudo["content_type"],
        metadatos=crudo["metadatos"] or {},
        capturado_en=crudo["capturado_en"],
    )
    observaciones = fuente.extraer(doc)

    # Un reproceso NO es un cambio del hecho en el mundo: es que
    # volvimos a leer el mismo documento. El trigger de
    # `event_revisiones` (migración 053) necesita saberlo para no
    # inflar el historial: sin esta marca, cada reproceso parecería un
    # cambio de la realidad y el backtest mediría volatilidad nuestra
    # en vez de volatilidad de las rutas. Con ella, un reproceso que da
    # los mismos valores no deja ninguna fila, y uno que cambia algo
    # (cambió el extractor, cambió el prompt) la deja marcada
    # `reproceso` para poder excluirla. Se marca ANTES de las series
    # para que todo lo que escriba el hook caiga bajo el mismo contexto.
    marcar_contexto(cur, motivo="reproceso")
    _marcar_capturado_en(cur, crudo["capturado_en"])

    # Las series derivadas del crudo (`weather_samples`, `condicion_antecedente`,
    # `niveles_rio`...) se reescriben con el mismo hook que la corrida normal.
    # En dry-run el hook recibe `cur=None` y solo imprime, igual que en
    # `ejecutar_fuente`.
    extra = None
    if (
        getattr(fuente, "persistir_extra_en_reproceso", True)
        and fuente.clave not in _EXTRA_QUE_MUTA_EVENTOS
    ):
        extra = fuente.persistir_extra(None if dry_run else cur, doc)
        if extra and not dry_run:
            log.info("reproceso %s: series reescritas: %s", raw_document_id, extra)
    else:
        log.info(
            "reproceso %s: `persistir_extra` de %s muta eventos, no se llama en un reproceso",
            raw_document_id, fuente.clave,
        )

    costo = getattr(cliente_llm, "costo_acumulado_usd", 0.0) or 0.0
    resultado = {
        "raw_document_id": raw_document_id,
        "observaciones": len(observaciones),
        "extra": extra,
        "costo_llm_usd": costo,
    }

    if dry_run:
        _imprimir_resumen_dry_run(
            crudo["clave"],
            None,
            [(crudo["url"], str(o.tipo), o.ruta, o.descripcion_original) for o in observaciones],
        )
        return resultado

    # El reproceso ANDUVO, así que los fallos de parseo pendientes de este crudo
    # dejan de aplicar. No es cosmético: si la fila queda `pendiente`, la próxima
    # vez que la fuente republique el mismo documento el gancho de reintento de
    # `_procesar_documento` se dispara e inserta OTRA copia de estas mismas
    # observaciones —el camino de reintento no borra, sólo el de reproceso— y
    # `observations` no tiene ningún índice único que lo frene. Se duplicarían en
    # silencio, inflando `observacion_match`, la cobertura por tramo y el
    # `max(creado_en)` con el que `dedup.recalcular_evento` fija
    # `ultima_actualizacion`.
    resolver_fallos_parseo(cur, raw_document_id=raw_document_id)

    cur.execute(
        "SELECT DISTINCT event_id FROM observations WHERE raw_document_id = %s AND event_id IS NOT NULL",
        (raw_document_id,),
    )
    eventos_afectados = [f["event_id"] for f in cur.fetchall()]

    cur.execute("DELETE FROM observations WHERE raw_document_id = %s", (raw_document_id,))

    # `creado_en` = cuando leimos ESTE documento, no cuando lo
    # releimos. Ver el docstring: sin esto un reproceso le devolvia la
    # frescura al evento y le regalaba +0,2 de confianza.
    eventos_nuevos: list[int] = []
    for obs in observaciones:
        obs_id = _insertar_observacion(
            cur, obs, raw_document_id, crudo["source_id"],
            creado_en=crudo["capturado_en"],
        )
        eventos_nuevos.append(consolidar_observacion(cur, obs_id))

    from core.dedup import eliminar_eventos_huerfanos, recalcular_evento

    # Control de identidad. Si el reproceso hizo bien su trabajo, los
    # eventos que quedan son los mismos de antes; cualquier id que
    # aparezca aca y no estuviera en `eventos_afectados` es un evento
    # recreado, o sea identidad perdida. Se avisa fuerte porque el
    # sintoma es invisible hasta que alguien quiere calibrar.
    recreados = sorted(set(eventos_nuevos) - set(eventos_afectados))
    perdidos = sorted(set(eventos_afectados) - set(eventos_nuevos))
    if recreados:
        log.warning(
            "reproceso %s: %d evento(s) creados de nuevo en vez de re-vinculados "
            "(%s%s). Falta `clave_estable` para esta fuente.",
            raw_document_id, len(recreados), recreados[:5],
            "..." if len(recreados) > 5 else "",
        )
    else:
        log.info(
            "reproceso %s: %d observacion(es) re-vinculadas a %d evento(s) existentes",
            raw_document_id, len(observaciones), len(set(eventos_nuevos)),
        )

    # Los eventos que se quedaron sin ninguna observacion al borrar las
    # del crudo se resuelven ACA, en la misma transaccion: si no, el
    # reproceso deja cascarones sin sostener. Se limita a los eventos
    # que este reproceso pudo dejar huerfanos.
    huerfanos = eliminar_eventos_huerfanos(cur, perdidos)
    if huerfanos:
        log.info("reproceso %s: %s evento(s) huerfano(s) resueltos",
                 raw_document_id, huerfanos)
    for event_id in eventos_afectados:
        recalcular_evento(cur, event_id)

    # El reproceso puede haber gastado tokens: queda registrado como corrida
    # propia para que el costo no se pierda (ver docstring).
    nota = f"reproceso del raw_document {raw_document_id}"
    nota_fuente = _nota_de_fuente(fuente)
    if nota_fuente:
        nota = f"{nota} — {nota_fuente}"
    # Si no hubo gasto pero la fuente tiene algo que decir (ej. se agoto
    # el presupuesto antes de empezar), la corrida se registra igual.
    if costo or nota_fuente:
        cur.execute(
            """
            INSERT INTO ingestion_runs
                (source_id, iniciada_en, terminada_en, estado,
                 items_encontrados, items_nuevos, items_repetidos,
                 duracion_ms, costo_llm_usd, nota)
            VALUES (%s, now(), now(), 'ok', 1, %s, 0, 0, %s, %s)
            """,
            (crudo["source_id"], len(observaciones), costo, nota),
        )
    return resultado
