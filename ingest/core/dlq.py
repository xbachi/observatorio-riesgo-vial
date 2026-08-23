"""Cola de fallos de parseo (DLQ) y fingerprint de forma del payload.

Port de `app/services/ingestion.py` (`_persist_parse_failure`,
`payload_schema_fingerprint`) de la app de referencia, en solo lectura
(`/Users/sebpelella/Desktop/LOGISTICA-APP`), ver CLAUDE.md. Traducido a
nuestro modelo: sin `raw_item`/`connector_run`, con `raw_documents`/
`ingestion_runs`. El esquema es la migración 079; este módulo es la lógica.

**Distinta de `extraction_failures`** (migración 009, tabla `db/migrations/
009_auxiliares.sql`). Verificado leyendo los tres sitios que la usan
(`sources/medios/fuente.py:_anotar_fallo`, `sources/dvba/fuente.py`,
`sources/vialidad_nacional/fuente.py`): esa tabla es del LLM — JSON inválido
que el modelo devuelve para UN ítem dentro de un documento, atrapado DENTRO
de `FuenteBase.extraer()` sin interrumpir el resto del documento.
`parse_failures` es el parseo DETERMINÍSTICO del scraper completo: `extraer()`
—o `persistir_extra()`, que es donde parsean las ocho fuentes de serie— tira una
excepción (`AttributeError`, `KeyError`, `IndexError`… porque cambió el HTML/JSON
de la fuente) y antes se perdía el documento entero. No se fusionan: miden fallos
de naturaleza distinta (un ítem vs. el documento completo) en puntos distintos
del pipeline.

**Ojo con un argumento que ya no vale.** Los comentarios de `_anotar_fallo`
decían que su `raw_document_id` es NULL porque "el runner recién inserta el crudo
después de `extraer`, así que todavía no existe", y esta docstring lo citaba como
justificación. Desde la 079 el crudo **sí** existe en ese punto: el runner lo
inserta antes. El motivo real de que la columna siga en NULL es otro y más
chico — `extraer(doc)` no recibe el id del crudo ni un cursor—, así que llenarla
es un pendiente y no una imposibilidad. La distinción entre las dos tablas se
sostiene igual, pero por el argumento de arriba (ítem vs. documento), no por éste.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from core.http import RUTA_CONFIG

if TYPE_CHECKING:
    from core.runner import DocumentoCrudo

log = logging.getLogger(__name__)

LIMITE_DETALLE_ERROR = 1000
DEFAULT_MAX_INTENTOS = 5

# ---------------------------------------------------------------------------
# Redacción de `detalle_error`
# ---------------------------------------------------------------------------
# `core.alertas.redactar` ya existe pero redacta por NOMBRE DE CLAVE dentro
# de un dict (el cuerpo del webhook); acá el insumo es texto libre —
# `str(excepcion)` de un cliente HTTP puede traer la URL completa con
# `?api_key=...` o un header `Authorization` pegado en el mensaje— así que
# hace falta un redactor de texto, no de dict. Adaptado de `redact_text`
# de la app de referencia (`app/services/logging_utils.py`): mismo criterio
# (recorta credenciales conocidas, nunca borra el resto del mensaje) para
# que el operador siga viendo qué tipo de error fue.
_BEARER = re.compile(r"(?i)(\bbearer\s+)[^\s,;&]+")
_CREDENCIALES_URL = re.compile(r"(?i)(https?://)([^\s/@:]+):([^\s/@]+)@")
_QUERY_SENSIBLE = re.compile(
    r"(?i)([?&](?:api[_-]?key|access[_-]?key|token|password|secret|"
    r"authorization|key|sig|signature|client[_-]?secret)=)[^&\s]+"
)
_CLAVE_SENSIBLE = re.compile(
    r"(?i)(api[_-]?key|access[_-]?key|access[_-]?token|client[_-]?secret|"
    r"token|password|secret|authorization|credential|key)(\s*[:=]\s*)[^\s,&]+"
)


def redactar_detalle_error(error: BaseException | str, *, limite: int = LIMITE_DETALLE_ERROR) -> str:
    """Mensaje de excepción sin credenciales conocidas, topeado a `limite`.

    Falla del lado seguro (redacta de más, nunca de menos), igual que
    `core.alertas.redactar`. Si `str(error)` viene vacío (pasa con algunas
    excepciones de librerías C) se usa el nombre de la clase para no dejar
    la fila sin ninguna pista.
    """
    if isinstance(error, BaseException):
        detalle = str(error).strip() or type(error).__name__
    else:
        detalle = str(error).strip()
    detalle = _BEARER.sub(r"\1[redactado]", detalle)
    detalle = _CREDENCIALES_URL.sub(r"\1[redactado]@", detalle)
    detalle = _QUERY_SENSIBLE.sub(r"\1[redactado]", detalle)
    detalle = _CLAVE_SENSIBLE.sub(r"\1\2[redactado]", detalle)
    return detalle[:limite]


# ---------------------------------------------------------------------------
# Fingerprint de FORMA del payload
# ---------------------------------------------------------------------------


def fingerprint_forma_payload(doc: "DocumentoCrudo") -> str:
    """SHA-256 estable de la FORMA del payload de un `DocumentoCrudo`.

    Port casi literal de `payload_schema_fingerprint`: hashea las CLAVES del
    payload (nivel superior, y las del primer elemento de cada lista de
    objetos), nunca el contenido. Es no sensible y estable ante
    reordenamiento de claves; agrupa fallos por forma para que un cambio de
    HTML/JSON de la fuente se vea como UN fingerprint nuevo en vez de una
    fila distinta por cada documento.

    La referencia parte de `RawPayload.payload_json`, ya estructurado por el
    connector. Nuestro `DocumentoCrudo` no trae ese campo: la mayoría de las
    fuentes son HTML/PDF/RSS, y las que hablan JSON lo dejan como texto en
    `contenido_texto`. Acá se intenta parsear ese texto sólo para sacar la
    forma; si no es JSON válido (HTML, PDF, texto libre) o no hay
    `contenido_texto`, cae exactamente al mismo fallback que la referencia:
    `{content_type, tipo_payload}`.
    """
    payload: Any = None
    if doc.contenido_texto:
        try:
            payload = json.loads(doc.contenido_texto)
        except (ValueError, TypeError):
            payload = None

    if isinstance(payload, dict):
        forma: dict[str, Any] = {
            "claves_raiz": sorted(str(clave) for clave in payload),
            "claves_listas": {
                str(clave): sorted(str(item) for item in valor[0])
                for clave, valor in payload.items()
                if isinstance(valor, list) and valor and isinstance(valor[0], dict)
            },
        }
    else:
        forma = {"content_type": doc.content_type, "tipo_payload": type(payload).__name__}
    return hashlib.sha256(
        json.dumps(forma, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()


# ---------------------------------------------------------------------------
# La cola: registrar / resolver
# ---------------------------------------------------------------------------


def registrar_fallo_parseo(
    cur,
    *,
    source_id: int,
    raw_document_id: int,
    ingestion_run_id: int | None,
    version_parser: str,
    fingerprint_forma: str,
    error: BaseException,
) -> int:
    """Upsert en `parse_failures`. Devuelve el `id` de la fila.

    La clave `(raw_document_id, version_parser, fingerprint_forma)` decide
    si esto es un intento MÁS del mismo fallo (`intentos` se incrementa,
    `primera_vez_visto` NO se toca) o un fallo nuevo (versión de parser o
    forma de payload distintas): en ese caso el `ON CONFLICT` no dispara y
    Postgres inserta una fila aparte, que es exactamente el comportamiento
    que documenta la migración 079.

    `source_id` se pasa pero **manda el del crudo**: el `contenido_hash` se
    calcula sobre contenido + URL sin el `source_id`, así que dos fuentes que
    bajen la misma URL con el mismo contenido comparten `raw_document`, y ahí el
    de la corrida puede no ser el del crudo — `listar_pendientes` mostraría la
    fuente equivocada. Sale de una subconsulta y no de un `SELECT` aparte para no
    pagar un round-trip por fallo. El argumento se conserva porque es el valor de
    respaldo si el crudo no existiera (no puede pasar: hay FK).
    """
    cur.execute(
        """
        INSERT INTO parse_failures (
            source_id, raw_document_id, ingestion_run_id,
            version_parser, fingerprint_forma, tipo_error, detalle_error
        ) SELECT coalesce(
                     (SELECT rd.source_id FROM raw_documents rd WHERE rd.id = %s),
                     %s),
                 %s, %s, %s, %s, %s, %s
        ON CONFLICT (raw_document_id, version_parser, fingerprint_forma)
        DO UPDATE SET
            ingestion_run_id = EXCLUDED.ingestion_run_id,
            tipo_error       = EXCLUDED.tipo_error,
            detalle_error    = EXCLUDED.detalle_error,
            estado           = 'pendiente',
            intentos         = parse_failures.intentos + 1,
            ultima_vez_visto = now(),
            resuelto_en      = NULL
        RETURNING id
        """,
        (
            raw_document_id, source_id,
            raw_document_id, ingestion_run_id,
            version_parser, fingerprint_forma,
            type(error).__name__, redactar_detalle_error(error),
        ),
    )
    return cur.fetchone()["id"]


def resolver_fallos_parseo(cur, *, raw_document_id: int) -> int:
    """Marca RESUELTOS todos los fallos pendientes de un `raw_document`.

    Se llama cuando `extraer()` funciona sobre un crudo que antes fallaba
    (arreglaron el parser, o la fuente volvió a andar sin que nadie tocara
    nada). No filtra por `version_parser`/`fingerprint_forma`: si el
    documento ya se pudo parsear, todos los intentos fallidos previos sobre
    ESE crudo quedan resueltos, sin importar con qué forma o versión
    fallaron. Devuelve cuántas filas resolvió (0 = no había nada pendiente,
    el caso normal para un documento que nunca falló).
    """
    cur.execute(
        """
        UPDATE parse_failures
           SET estado = 'resuelto', resuelto_en = now()
         WHERE raw_document_id = %s AND estado = 'pendiente'
        RETURNING id
        """,
        (raw_document_id,),
    )
    return len(cur.fetchall())


def tiene_fallo_pendiente(cur, *, raw_document_id: int) -> bool:
    """¿Este crudo quedó con un fallo de parseo SIN resolver?

    Es la condición del gancho de reintento de `runner._procesar_documento`, y
    tiene que ser ESTA y no "el crudo no tiene observaciones", que es la que
    parece equivalente y no lo es. Medido sobre la base: **5.336 de 5.519 crudos
    (96,7 %) no tienen ninguna observación**, y en la enorme mayoría eso es el
    resultado CORRECTO — 5.042 son de `medios`, donde el clasificador leyó el
    artículo y decidió que no era relevante. Reintentar sobre "no hay
    observaciones" volvería a extraer todos esos documentos cada vez que el RSS
    los vuelve a listar, y `medios` extrae con LLM: sería pagar de nuevo una
    clasificación ya hecha, en cada ciclo, para siempre.

    `parse_failures` es exactamente el registro de "acá el parseo se rompió", así
    que preguntarle a ella hace que el reintento cubra el caso que motivó el DLQ
    y nada más.
    """
    cur.execute(
        """
        SELECT 1 FROM parse_failures
         WHERE raw_document_id = %s AND estado = 'pendiente'
         LIMIT 1
        """,
        (raw_document_id,),
    )
    return cur.fetchone() is not None


def _leer_max_intentos(path: Path | str | None = None) -> int:
    """Tope de reintentos (`config/politicas_http.yaml["dlq"]["max_intentos"]`).

    Se lee a mano y no con `core.http.cargar_politicas`: ese bloque NO es una
    política HTTP (mismo motivo que `cortacircuito`, ver el comentario del
    YAML), y `core/http.py` está fuera de alcance para agregarlo a
    `_CLAVES_NO_POLITICA` en esta tarea. `RUTA_CONFIG` sí se importa: es sólo
    la ruta al archivo, no toca la lógica de `core.http.py`.
    """
    ruta = Path(path) if path else RUTA_CONFIG
    crudo: dict = {}
    if ruta.exists():
        crudo = yaml.safe_load(ruta.read_text(encoding="utf-8")) or {}
    bloque = crudo.get("dlq") or {}
    try:
        return int(bloque.get("max_intentos", DEFAULT_MAX_INTENTOS))
    except (TypeError, ValueError):
        log.warning("dlq.max_intentos invalido en %s; uso %d", ruta, DEFAULT_MAX_INTENTOS)
        return DEFAULT_MAX_INTENTOS


def alcanzo_tope_reintentos(
    cur, *, raw_document_id: int, version_parser: str, max_intentos: int | None = None
) -> bool:
    """¿Ya se gastó el tope de reintentos para ESTE crudo con ESTA versión de parser?

    La llama el gancho de reintento de `core/runner._procesar_documento`, que
    antes sólo miraba `tiene_fallo_pendiente` y reintentaba SIEMPRE que hubiera
    un fallo pendiente, sin tope — el problema que documenta la migración 079
    ("no hay backoff ni tope de intentos"). El tope **no se aplica en dry-run**:
    ver el comentario del call-site.

    Filtra por `version_parser` a propósito: si alguien sube
    `FuenteBase.version_parser` para arreglar el parser, los intentos viejos
    (con la versión rota) no cuentan para el tope de la versión nueva — el
    fix merece un reintento limpio, no hereda el castigo de la versión que
    fallaba. `max_intentos` explícito es para tests; en producción sale de
    `config/politicas_http.yaml["dlq"]["max_intentos"]` (default 5).
    """
    limite = max_intentos if max_intentos is not None else _leer_max_intentos()
    cur.execute(
        """
        SELECT intentos FROM parse_failures
         WHERE raw_document_id = %s AND version_parser = %s AND estado = 'pendiente'
        """,
        (raw_document_id, version_parser),
    )
    fila = cur.fetchone()
    return fila is not None and int(fila["intentos"]) >= limite


def listar_pendientes(cur, *, limite: int = 50) -> list[dict]:
    """Los fallos que siguen sin resolver, más recientes primero.

    La usa `cli.py fallos listar`. Junta el nombre de la fuente y la URL del
    crudo para que la fila sea legible sin tener que ir a buscarlas.
    """
    cur.execute(
        """
        SELECT pf.id, s.clave AS fuente, pf.raw_document_id, rd.url,
               pf.version_parser, pf.fingerprint_forma, pf.tipo_error,
               pf.detalle_error, pf.intentos,
               pf.primera_vez_visto, pf.ultima_vez_visto
          FROM parse_failures pf
          JOIN sources s ON s.id = pf.source_id
          JOIN raw_documents rd ON rd.id = pf.raw_document_id
         WHERE pf.estado = 'pendiente'
         ORDER BY pf.ultima_vez_visto DESC
         LIMIT %s
        """,
        (limite,),
    )
    return list(cur.fetchall())


def listar_incidentes(cur, *, solo_pendientes: bool = True, limite: int = 50) -> list[dict]:
    """Lee la vista `incidentes_drift` (migración 084), más recientes primero.

    La usa `cli.py fallos incidentes`. `solo_pendientes=True` (default) oculta
    los grupos ya resueltos del todo: es la vista que un operador quiere ver
    primero. `False` trae también los cerrados, para auditar el historial.
    """
    filtro = "WHERE NOT resuelto" if solo_pendientes else ""
    cur.execute(
        f"""
        SELECT fuente, fingerprint_forma, version_parser, desde, hasta,
               documentos, intentos, resuelto
          FROM incidentes_drift
          {filtro}
         ORDER BY hasta DESC
         LIMIT %s
        """,
        (limite,),
    )
    return list(cur.fetchall())


# ---------------------------------------------------------------------------
# El DLQ que nadie mira
# ---------------------------------------------------------------------------
# Un DLQ silencioso es una contradiccion: existe para que un parser roto no se
# lleve el documento puesto, pero si nadie lo lee, "no se perdio el documento"
# se convierte en "nadie noto que la fuente dejo de entrar".
#
# Medido el 2026-08-23: 23 fallos pendientes, y el mas nuevo era de hacia TRES
# MINUTOS --- un `CheckViolation` de `clima` que estaba tirando al DLQ cada lote
# con viento del norte. Se encontro de casualidad, buscando otra cosa. El unico
# `log.warning` de este modulo hablaba de su propio YAML.
#
# Mismo detector, mismo enganche y mismo motivo que `core/config_frescura.py` y
# `core/salud_alertas.py`: cuelga del latido, que es lo unico que corre siempre.

HORAS_AVISO_DLQ = 24


def aviso_de_fallos_pendientes(cur, horas: int = HORAS_AVISO_DLQ) -> str | None:
    """Una frase accionable si el DLQ crecio, o `None` si esta quieto.

    Avisa por lo NUEVO y no por el total acumulado: un pendiente viejo que ya se
    miro y se decidio no arreglar no puede seguir gritando todos los dias, o el
    aviso se vuelve ruido y se ignora justo cuando aparece uno de verdad.
    """
    cur.execute(
        """
        SELECT s.clave, pf.tipo_error, count(*) AS n, max(pf.ultima_vez_visto) AS ultimo
          FROM parse_failures pf
          JOIN sources s ON s.id = pf.source_id
         WHERE pf.estado = 'pendiente'
           AND pf.ultima_vez_visto >= now() - make_interval(hours => %s)
         GROUP BY 1, 2
         ORDER BY n DESC, ultimo DESC
        """,
        (horas,),
    )
    filas = list(cur.fetchall())
    if not filas:
        return None

    total = sum(f["n"] for f in filas)
    detalle = "; ".join(f"{f['clave']} {f['tipo_error']} x{f['n']}" for f in filas[:4])
    resto = f" (+{len(filas) - 4} formas mas)" if len(filas) > 4 else ""
    return (
        f"DLQ CON FALLOS NUEVOS: {total} documentos no se pudieron parsear en las "
        f"ultimas {horas} h --- {detalle}{resto}. El crudo esta a salvo en "
        f"`raw_documents`, pero esos documentos NO produjeron observaciones: la "
        f"fuente parece corriendo y no esta entrando. Ver `cli.py fallos incidentes` "
        f"y reprocesar con `cli.py reprocess --raw-document <id>` despues del fix."
    )
