"""Fuente `siname_eventos`: el Formulario de Eventos SINAME v2 completo, menos
los incendios (portal ArcGIS del Ministerio de Seguridad).

Misma capa que `snmf` (`service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer/0`,
ver `sources/snmf/incendios.py`) y mismas credenciales (`ClienteSiname`). El
reparto entre las dos fuentes es por `nivel1` y **no se solapa**: `snmf` lee
`nivel1='Incendio'` y ésta lee **todo el resto** (ver `where`).

---------------------------------------------------------------------------
Por qué dejó de ser sólo "Transporte" (auditoría de paridad, 2026-08-19)
---------------------------------------------------------------------------
Hasta acá el filtro era `nivel1='Transporte' OR danio_transporte IS NOT NULL`.
Medido contra el portal en vivo sobre los últimos 30 días (104 hechos):

| `nivel1` | hechos | entraban antes |
|---|---:|---|
| Incendio | 78 | no (los trae `snmf`) |
| Fenómeno Hidrometeorológico (Nevadas Intensas, Viento Zonda, Tormenta Severa) | 15 | **no** |
| Inundación (Crecida Fluvial) | 10 | **no** |
| Transporte (Accidente Vial) | 1 | sí |

O sea: **25 hechos de 30 días quedaban afuera**, y 5 de los 6 no terminales
que el portal tenía abiertos ese día eran de esos dos `nivel1`. El caso que lo
disparó: "Nevadas Intensas" en El Bolsón, cargado por VIALIDAD NACIONAL,
activo desde el 13/08, del que no teníamos absolutamente nada (lo más cercano,
un corte de la RN40 por nieve a 69 km).

El `where` nuevo **excluye `Incendio` y nada más**. No se enumeran los `nivel1`
que sí entran a propósito: la capa tiene 12 valores y sólo relevamos algunos,
así que una lista blanca perdería en silencio el `nivel1` que aparezca mañana.
Un `nivel2` que no conocemos entra igual, como `otro` con `causa=nivel2`
(mismo criterio que `rutas_ra.mapear_estado`).

También desaparece el `OR danio_transporte IS NOT NULL`: sólo servía para
recuperar incendios y tormentas con daño vial, y los incendios ahora son de
`snmf` (que ya mira `danio_transporte` para su severidad) y las tormentas
entran por `nivel1`. Dejarlo duplicaría cada incendio con daño vial en dos
fuentes distintas del MISMO formulario, con dos `clave_estable` distintas
sobre el mismo `globalid`.

`status` observado en TODO el histórico (24 meses, cualquier `nivel1`):
`Extinguido` (1611), `Terminado` (754), `Activo` (4), `Controlado` (1),
`Contenido` (1); la foto de 30 días agrega `Guardia de Cenizas`. El filtro de
`status` no terminado se mantiene (ver `WHERE`): sin él la fuente traería
accidentes resueltos hace semanas, que no aportan nada a la métrica de
anticipación y ensuciarían `events` con "cortes" que para cuando entran ya
terminaron.

`id_evento` está SIEMPRE vacío (0 de >21.500 filas en todo el histórico);
`codigo_evento` sólo en ~474 de 21.518. La identidad estable es `globalid`
(GUID de ArcGIS, nunca vacío, mismo criterio que `snmf`).

---------------------------------------------------------------------------
`latitud`/`longitud` vienen INVERTIDOS en las columnas (verificado, no
documentado en ningún lado del portal)
---------------------------------------------------------------------------
Comparando la geometría (GeoJSON, `[lon, lat]`, siempre correcta) contra las
columnas `latitud`/`longitud` de la MISMA fila, en los 34 casos de Transporte
de 12 meses: la columna `latitud` trae el valor de la LONGITUD real y la
columna `longitud` trae el valor de la LATITUD real. Ejemplos (geometría vs.
columnas, mismo evento):

| lugar | geometría `[lon, lat]` | `properties.latitud` | `properties.longitud` |
|---|---|---|---|
| Campana, Bs. As. | `[-58.905, -34.255]` | `-58.905` (= lon) | `-34.255` (= lat) |
| San C. de Bariloche | `[-71.326, -41.131]` | `-71.326` (= lon) | `-41.131` (= lat) |
| Río Segundo, Córdoba | `[-63.865, -31.666]` | `-63.865` (= lon) | `-31.666` (= lat) |

Es un defecto del formulario Survey123 (el widget de mapa parece haber
volcado el punto a los dos campos numéricos en el orden equivocado), no un
error de esta fuente. `punto_de()` usa la geometría siempre que está
presente (lo estuvo en el 100 % de los 34 casos medidos) y sólo cae a las
columnas, YA COMPENSANDO el intercambio, si falta.

---------------------------------------------------------------------------
Qué se llena y qué NO
---------------------------------------------------------------------------
* `tipo`: mapeo conservador de `nivel2`, en DOS tablas que no significan lo
  mismo (`MAPEO_NIVEL2_TIPO` y `MAPEO_NIVEL2_TIPO_CON_DANIO_VIAL`, ver
  `tipo_de`). Todo lo que no esté en ninguna entra como `otro` con
  `causa=nivel2`, igual que `snmf`. Nunca se inventan valores nuevos del enum
  (`sismo`, `volcan`, `remocion_masa`...).
* `ocurrido_hasta`: **sólo si el `status` es terminal** (ver
  `ocurrido_hasta_de`). Un hecho que la fuente sigue declarando abierto no
  tiene fin, aunque traiga `fhfin`.
* `ruta`/`km_desde`/`km_hasta`/`sentido`: SÓLO si el texto libre
  (`observestado`/`description`/`notaafectacion`) los dice explícitamente.
  `normalizar_ruta` no se llama nunca sobre el párrafo entero (su fallback
  cuando no matchea es devolver el texto tal cual, mayúsculas y sin
  espacios: pasarle un párrafo largo devolvería el párrafo entero como si
  fuera una ruta). `_ruta_en_texto` aísla la mención antes de normalizarla.
* `severidad`: `alta` sólo si `danio_transporte` declara interrupción del
  sistema VIAL (no ferroviario: ver `hay_dano_vial`, importado de `snmf`
  porque es la misma columna de la misma capa); `media` si no hay esa
  declaración pero sí heridos o fallecidos; si no, `baja`. Nunca se deduce de
  la superficie afectada ni de adjetivos del texto libre.
* `id_externo` = `globalid` (no `id_evento`, que está siempre vacío en la
  práctica, ni `codigo_evento`, que falta en el 98 % de las filas).
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from datetime import datetime, timezone
from typing import Iterable

from core.geo import normalizar_ruta
from core.modelos import (
    ExtraidoPor,
    NaturalezaVentana,
    Observacion,
    Severidad,
    TipoEvento,
)
from core.runner import DocumentoCrudo, FuenteBase
from core.texto import kms_en_texto, sentido_en_texto, sin_html
from sources.siname.cliente import ClienteSiname, consultar_geojson
from sources.snmf.incendios import (
    STATUS_TERMINALES,
    es_status_terminal,
    hay_dano_vial,
    ocurrido_hasta_de,
)

log = logging.getLogger(__name__)

URL_CAPA = (
    "https://gis.minseg.gob.ar/server/rest/services/Hosted/"
    "service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer/0"
)

# Sólo lo que se usa. La capa tiene ~47 columnas de afectación (evacuados,
# heridos, daños por rubro) que no le sirven a un observatorio vial.
CAMPOS = (
    "globalid,id_evento,codigo_evento,nivel1,nivel2,provincia,departamento,"
    "lugar,otro_lugar,notalugar,region,latitud,longitud,status,fhinicio,fhfin,"
    "danio_transporte,observestado,description,notaafectacion,"
    "fuente,created_date,last_edited_date"
)

# Ventana de descarga: 30 días de `fhinicio`, la misma que el portal usa para
# su vista "últimos 30 días".
VENTANA_DIAS = 30

# El único `nivel1` que esta fuente NO trae, porque lo trae `snmf` (misma capa,
# mismo `globalid`). Es una lista NEGRA a propósito: ver el docstring.
NIVEL1_EXCLUIDOS = ("Incendio",)

# `STATUS_TERMINALES`, `es_status_terminal` y `ocurrido_hasta_de` se importan
# de `sources.snmf.incendios` y se reexportan acá: es la MISMA columna de la
# MISMA capa que lee `snmf`, y las dos fuentes tienen que estar de acuerdo en
# qué significa "cerrado" (mismo motivo que `hay_dano_vial`). Ver el bloque de
# `status` de ese módulo para los valores medidos y el caso 174336.

CONFIANZA = 0.9

# `nivel2` -> `tipo_evento` INCONDICIONAL. Sólo entra acá el subtipo cuyo
# nombre YA nombra el efecto sobre la calzada: un "Colapso Sistema Vial" es un
# corte, un "Accidente Vial" es un accidente y una "Nevada Intensa" es nieve
# sobre la ruta -- el mismo mapeo que `sources/smn` hace con el fenómeno 42 del
# SMN (`TIPOS_FIJOS`), así que no es una lectura nueva del proyecto.
#
# Regla dura del handoff: nada de tipos nuevos (`sismo`, `volcan`,
# `remocion_masa` no existen en el enum y no se inventan).
MAPEO_NIVEL2_TIPO: dict[str, TipoEvento] = {
    "colapso sistema vial": TipoEvento.CORTE_TOTAL,
    "corte de ruta": TipoEvento.CORTE_TOTAL,
    "accidente vial": TipoEvento.ACCIDENTE,
    "nevadas intensas": TipoEvento.NIEVE_HIELO,
    "nevadas": TipoEvento.NIEVE_HIELO,
}

# `nivel2` -> `tipo_evento` CONDICIONADO a que la propia fuente declare daño al
# sistema vial (`danio_transporte`). La diferencia con la tabla de arriba no es
# de grado: una crecida del Paraná y un zonda en Jáchal son hechos reales que
# pueden no tocar ninguna ruta, así que afirmar `agua_sobre_calzada` o
# `viento_fuerte` por el solo nombre del subtipo sería inventar el efecto vial
# que es justamente lo que falta. Sin `danio_transporte` entran como `otro` con
# `causa=nivel2`, que es lo que el FUENTE.md ya prometía para Tormenta Severa,
# Avalancha, Vientos Intensos y Viento Zonda.
#
# La condición es el campo ESTRUCTURADO y NO el texto libre, por la misma razón
# por la que `severidad_de` no lo lee: "obstrucción total" en una prosa es
# lectura de prosa, no un dato declarado (ver la nota de `severidad_de`).
MAPEO_NIVEL2_TIPO_CON_DANIO_VIAL: dict[str, TipoEvento] = {
    "crecida fluvial": TipoEvento.AGUA_SOBRE_CALZADA,
    "inundacion": TipoEvento.AGUA_SOBRE_CALZADA,
    "anegamiento": TipoEvento.AGUA_SOBRE_CALZADA,
    "viento zonda": TipoEvento.VIENTO_FUERTE,
    "vientos intensos": TipoEvento.VIENTO_FUERTE,
    "tormenta severa": TipoEvento.VIENTO_FUERTE,
}

# Mención de ruta dentro de texto libre. Réplica reducida de
# `core.geo._RE_RUTA` (privado, no se importa): se usa SOLO para detectar SI
# hay una mención reconocible antes de llamarlo, porque `normalizar_ruta`
# sobre un párrafo entero sin mención cae a un fallback que devuelve el
# párrafo completo mayusculizado como si fuera una ruta.
_RE_RUTA_MENCION = re.compile(
    r"""(?ix)
    \b(ruta\s+nacional|ruta\s+provincial|autopista|rn|rp|au|ruta)
    [\s\-\.]*
    (?:n(?:ro|º|°)?[\s\.]*[°º]?[\s\.]*)?
    (\d{1,3})[a-z]?\b
    """
)


def _plano(texto: str | None) -> str:
    """Minúsculas, sin acentos, espacios colapsados: para comparar etiquetas.

    A diferencia de `snmf._plano` (que además saca los espacios), acá se
    conservan: las claves de `MAPEO_NIVEL2_TIPO`/`NIVEL2_CORTE_TOTAL` son
    "colapso sistema vial", no "colapsosistemavial".
    """
    if not texto:
        return ""
    base = unicodedata.normalize("NFKD", texto)
    base = "".join(c for c in base if not unicodedata.combining(c))
    return " ".join(base.split()).lower()


def ruta_en_texto(texto: str | None) -> str | None:
    """Ruta normalizada SÓLO si el texto trae una mención reconocible.

    Ver el comentario de `_RE_RUTA_MENCION`: primero se aísla la mención, y
    sólo esa mención chica se le pasa a `normalizar_ruta`. Así "Ruta
    Panamericana, km 74" (que no trae número de ruta explícito) da `None` en
    vez de inventar "RN9" a partir del nombre común de la vía.
    """
    if not texto:
        return None
    m = _RE_RUTA_MENCION.search(texto)
    if not m:
        return None
    return normalizar_ruta(m.group(0))


def where() -> str:
    """Todo el formulario de los últimos `VENTANA_DIAS` días MENOS los
    incendios (que trae `snmf`), y sólo lo que la fuente no dio por terminado.

    `nivel1 IS NULL` entra: una fila sin clasificar no es un incendio conocido,
    y descartarla sería perder un hecho por un campo vacío.
    """
    excluidos = ", ".join(f"'{n}'" for n in NIVEL1_EXCLUIDOS)
    terminales = ", ".join(f"'{s}'" for s in STATUS_TERMINALES)
    return (
        f"(nivel1 IS NULL OR nivel1 NOT IN ({excluidos})) "
        f"AND fhinicio >= CURRENT_TIMESTAMP - INTERVAL '{VENTANA_DIAS}' DAY "
        f"AND (status IS NULL OR status NOT IN ({terminales}))"
    )


def tipo_de(nivel2: str | None, props: dict | None = None) -> TipoEvento:
    """`nivel2` -> `tipo_evento`, en dos pasos (ver las dos tablas de mapeo).

    `props` es opcional para que el mapeo incondicional se pueda consultar (y
    probar) sin una fila entera; sin él la tabla condicionada nunca aplica, que
    es el lado seguro.
    """
    clave = _plano(nivel2)
    fijo = MAPEO_NIVEL2_TIPO.get(clave)
    if fijo is not None:
        return fijo
    condicionado = MAPEO_NIVEL2_TIPO_CON_DANIO_VIAL.get(clave)
    if condicionado is not None and props is not None and hay_dano_vial(
        props.get("danio_transporte")
    ):
        return condicionado
    return TipoEvento.OTRO


def severidad_de(props: dict) -> Severidad:
    """`alta` sólo si la propia fuente declara daño VIAL (no ferroviario);
    `media` si hay heridos o fallecidos sin esa declaración; si no, `baja`.

    Deliberadamente NO mira adjetivos del texto libre ("obstrucción total",
    "corte") ni la cantidad de vehículos involucrados: son lectura de prosa,
    no un campo estructurado, y ese es exactamente el tipo de inferencia que
    CLAUDE.md prohíbe.
    """
    if hay_dano_vial(props.get("danio_transporte")):
        return Severidad.ALTA
    return Severidad.BAJA


# NOTA — POR QUE NO SE MIRAN HERIDOS NI FALLECIDOS
# ------------------------------------------------
# La capa publica `personas_heridas_total`, `personas_fallecidas_total` y
# `personas_aisladas_total`, y una version anterior de esta funcion graduaba
# `MEDIA` cuando habia victimas. Se saco, y ya no se piden en `CAMPOS`:
#
# 1. **Es dato de emergencia, no de disrupcion vial**, y el alcance de este
#    observatorio excluye la parte de emergencia y rescate. Un choque con un
#    herido y uno sin heridos cortan la ruta igual o distinto por razones que no
#    tienen que ver con la cantidad de victimas.
# 2. **Son datos personales sensibles** que no aportan a ninguna decision de
#    despacho: pedirlos los mete en `raw_documents`, que no se borra nunca.
# 3. `danio_transporte` ya contesta la pregunta que importa —si el hecho daño
#    la infraestructura vial— y es un campo estructurado, no una lectura de
#    prosa.
#
# Efecto medido al sacarlo: `siname_eventos` produce 0 observaciones hoy, asi
# que no cambia ningun estado vigente. Si algun dia produce, un evento sin
# `danio_transporte` queda en `BAJA` en vez de `MEDIA`.


def descripcion_de(props: dict) -> str:
    """Texto legible para el dashboard, sin inventar nada."""
    partes: list[str] = []
    subtipo = (props.get("nivel2") or props.get("nivel1") or "Evento").strip()
    partes.append(subtipo)

    lugar = " / ".join(
        p
        for p in (
            (props.get("lugar") or props.get("notalugar") or "").strip(),
            (props.get("departamento") or "").strip(),
            (props.get("provincia") or "").strip(),
        )
        if p
    )
    if lugar:
        partes.append(lugar)

    estado = (props.get("status") or "").strip()
    if estado:
        partes.append(f"estado: {estado}")

    detalle = sin_html(props.get("observestado") or props.get("description"))
    if detalle:
        partes.append(detalle)

    nota = sin_html(props.get("notaafectacion"))
    if nota and nota not in detalle:
        partes.append(nota)

    return ". ".join(partes)


def texto_libre(props: dict) -> str:
    """Todo el texto en prosa de la fila, concatenado, para buscar ruta/km/sentido."""
    return " ".join(
        p
        for p in (
            sin_html(props.get("observestado")),
            sin_html(props.get("description")),
            sin_html(props.get("notaafectacion")),
        )
        if p
    )


def punto_de(rasgo: dict, props: dict) -> tuple[float | None, float | None]:
    """(lon, lat) de la geometría; si falta, de las columnas -- YA COMPENSANDO
    el intercambio lat/lon verificado (ver el docstring del módulo)."""
    coords = ((rasgo.get("geometry") or {}).get("coordinates")) or None
    if isinstance(coords, (list, tuple)) and len(coords) >= 2:
        return float(coords[0]), float(coords[1])
    campo_lat, campo_lon = props.get("latitud"), props.get("longitud")
    if isinstance(campo_lat, (int, float)) and isinstance(campo_lon, (int, float)):
        # Intercambiados: `latitud` trae la longitud real y viceversa.
        return float(campo_lat), float(campo_lon)
    return None, None


def _epoch_ms_a_utc(valor) -> datetime | None:
    if not isinstance(valor, (int, float)):
        return None
    try:
        return datetime.fromtimestamp(valor / 1000, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        log.warning("siname_eventos: fecha epoch ilegible %r", valor)
        return None


class FuenteSinameEventos(FuenteBase):
    """Un `DocumentoCrudo` por corrida; una `Observacion` por evento de Transporte."""

    clave = "siname_eventos"
    # La capa es nacional y el filtro no depende del corredor.
    itera_corredores = False

    def __init__(self, cliente: ClienteSiname | None = None):
        self._cliente = cliente
        self._propio = cliente is None

    # ---------------------------------------------------------------- descarga

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        if corredor:
            log.info("siname_eventos: la capa es nacional, se ignora --corredor %s", corredor)
        cliente = self._cliente or ClienteSiname()
        self._cliente = cliente
        clausula = where()
        coleccion = consultar_geojson(cliente, URL_CAPA, where=clausula, campos=CAMPOS)
        rasgos = coleccion.get("features") or []
        # Orden estable: dos corridas que ven el mismo conjunto tienen que dar
        # el mismo `contenido_hash`.
        rasgos.sort(key=lambda f: str((f.get("properties") or {}).get("globalid") or ""))
        log.info(
            "siname_eventos: %d hechos no terminados en %d dias (todo `nivel1` menos %s)",
            len(rasgos), VENTANA_DIAS, ", ".join(NIVEL1_EXCLUIDOS),
        )
        yield DocumentoCrudo(
            # `where` va en metadatos, no en la URL: si entrara ahí el hash
            # cambiaría cada vez que se toca `VENTANA_DIAS`.
            url=f"{URL_CAPA}/query",
            contenido_texto=json.dumps(coleccion, ensure_ascii=False, sort_keys=True),
            content_type="application/json",
            metadatos={"capa": URL_CAPA, "where": clausula, "cantidad_eventos": len(rasgos)},
        )

    def finalizar(self) -> None:
        if self._propio and self._cliente is not None:
            self._cliente.cerrar()
            self._cliente = None

    # -------------------------------------------------------------- extraccion

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        if not doc.contenido_texto:
            return []
        datos = json.loads(doc.contenido_texto)
        observaciones = [
            obs
            for rasgo in (datos.get("features") or [])
            if (obs := self._observacion(rasgo, doc.capturado_en)) is not None
        ]
        if observaciones:
            reparto: dict[str, int] = {}
            for obs in observaciones:
                reparto[obs.tipo.value] = reparto.get(obs.tipo.value, 0) + 1
            log.info(
                "siname_eventos: %d observaciones (%s)",
                len(observaciones),
                ", ".join(f"{t}={n}" for t, n in sorted(reparto.items())),
            )
        else:
            log.info("siname_eventos: 0 observaciones")
        return observaciones

    def _observacion(
        self, rasgo: dict, capturado_en: datetime | None = None
    ) -> Observacion | None:
        props = rasgo.get("properties") or {}
        global_id = (props.get("globalid") or "").strip() or None
        if global_id is None:
            log.warning(
                "siname_eventos: evento sin globalid, se descarta: %r",
                props.get("codigo_evento"),
            )
            return None

        lon, lat = punto_de(rasgo, props)
        inicio = _epoch_ms_a_utc(props.get("fhinicio"))
        fin = ocurrido_hasta_de(props, capturado_en)
        publicado = _epoch_ms_a_utc(props.get("created_date"))
        texto = texto_libre(props)
        km_desde, km_hasta = kms_en_texto(texto)

        return Observacion(
            tipo=tipo_de(props.get("nivel2"), props),
            descripcion_original=descripcion_de(props),
            ruta=ruta_en_texto(texto),
            jurisdiccion=None,
            km_desde=km_desde,
            km_hasta=km_hasta,
            sentido=sentido_en_texto(texto),
            localidad=(
                (props.get("lugar") or props.get("notalugar") or props.get("departamento") or "")
                .strip()
                or None
            ),
            provincia=(props.get("provincia") or "").strip() or None,
            causa=(props.get("nivel2") or props.get("nivel1") or "").strip() or None,
            vigencia_desde=inicio,
            vigencia_hasta=fin,
            ocurrido_desde=inicio,
            ocurrido_hasta=fin,
            publicado_en=publicado,
            naturaleza_ventana=NaturalezaVentana.OBSERVADA,
            severidad=severidad_de(props),
            extraido_por=ExtraidoPor.REGLA,
            confianza_extraccion=CONFIANZA,
            id_externo=global_id,
            lat=lat,
            lon=lon,
        )


__all__ = [
    "CAMPOS",
    "CONFIANZA",
    "MAPEO_NIVEL2_TIPO",
    "MAPEO_NIVEL2_TIPO_CON_DANIO_VIAL",
    "NIVEL1_EXCLUIDOS",
    "STATUS_TERMINALES",
    "URL_CAPA",
    "VENTANA_DIAS",
    "FuenteSinameEventos",
    "descripcion_de",
    "es_status_terminal",
    "ocurrido_hasta_de",
    "punto_de",
    "ruta_en_texto",
    "severidad_de",
    "texto_libre",
    "tipo_de",
    "where",
]
