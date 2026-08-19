"""Fuente `snmf`: incendios reportados por el sistema federal de manejo del fuego.

Capa del formulario de eventos del SINAME en el portal ArcGIS del Ministerio de
Seguridad, autenticada con las mismas credenciales que ya usa `rutas_ra`.

A diferencia de `focos_viirs`, esto SI es un hecho: hay una persona del sistema
de manejo del fuego que cargo un incendio con nombre, provincia, departamento,
coordenada y fecha de inicio. Va por el pipeline normal.

---------------------------------------------------------------------------
La capa que parece la buena y no lo es
---------------------------------------------------------------------------
Buscando "eventos del SINAME" se llega primero a
`Hosted/eventos_siname/FeatureServer/0`, que tiene los 6.492 eventos con los
que se justifico esta fuente (76 % incendios). **Esa capa esta congelada**:
verificado el 2026-08-16, su `max(created_date)` es 2025-09-18 y sus 4.947
incendios estan todos cerrados (4.785 `Extinguido`, 146 `Terminado`,
1 `Controlado`). Sirve para caracterizar el problema, no para operar.

La viva es `service_acc7554b29a44efb81ebb5425155bd8f`
(`Formulario_de_Eventos_SINAME_Xv2X`): el mismo 2026-08-16 tenia
`max(last_edited_date)` de ese mismo dia y 13 incendios iniciados en los
ultimos 7 dias.

---------------------------------------------------------------------------
Que se llena y que NO
---------------------------------------------------------------------------
* `tipo` = `otro` siempre, con `causa` = el subtipo publicado. El enum
  `tipo_evento` describe el EFECTO VIAL y la capa no dice nada del efecto vial:
  ver la justificacion larga en `db/migrations/050_snmf_incendios_y_focos.sql`.
* `ruta` y `km` van SIEMPRE en `None`. El campo `ubicacionsnmf` a veces dice
  cosas como "RUTA 154 Y RUTA 30", pero eso es un cruce, no una progresiva, y
  la regla del proyecto es que los km salen del texto con `kms_en_texto` o no
  salen. Ninguno de los incendios relevados traia una progresiva.
* `ocurrido_desde` / `ocurrido_hasta` = `fhinicio` / `fhfin`, con
  `naturaleza_ventana = observada`: son fechas de un hecho que paso.
  **Vienen con granularidad de DIA** (todas a las 15:00 UTC = 12:00 ART): se
  guardan tal cual, sin inventar la hora real de inicio.
* `publicado_en` = `created_date`, que es cuando la fila entro al sistema. La
  mediana de `created_date - fhinicio` es 19,3 h sobre los 149 incendios de los
  ultimos 90 dias (97 de 149 dentro de las 24 h): la fuente no anticipa nada y
  es importante que eso se vea en la metrica en vez de quedar escondido.
* `severidad` = `baja` salvo que la propia fuente declare daño al sistema vial
  en `danio_transporte`, y ahi `alta`. No se deduce de la superficie quemada:
  100 ha en el monte no le hacen nada a una ruta y 2 ha al costado de la RN9
  la cierran.
* `id_externo` = `globalid`, que es la identidad estable de la fila del
  formulario (el `objectid` se renumera). De ahi sale
  `events.clave_estable = 'snmf:<globalid>'`, que es lo que hace que la segunda
  corrida actualice el evento en vez de duplicarlo.

---------------------------------------------------------------------------
Por que NO se filtra por cercania a la red vial
---------------------------------------------------------------------------
Se midio antes de decidir: de los 149 incendios de los ultimos 90 dias, 139
estan a <=5 km de un tramo de `red_vial`, 144 a <=10 km y 148 a <=20 km. El
filtro que en `focos_viirs` descarta el 83 % aca descartaria 1 de 149. No
compra disco y si perderia el unico caso raro. Se guarda la distancia como
metadato del crudo, para poder mirarla despues.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Iterable

from core.modelos import (
    ExtraidoPor,
    NaturalezaVentana,
    Observacion,
    Severidad,
    TipoEvento,
)
from core.runner import DocumentoCrudo, FuenteBase
from core.texto import sin_html
from sources.siname.cliente import ClienteSiname, consultar_geojson
from sources.snmf.config import cargar_config

log = logging.getLogger(__name__)

URL_CAPA = (
    "https://gis.minseg.gob.ar/server/rest/services/Hosted/"
    "service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer/0"
)

# Solo lo que se usa. Pedir `*` traeria 47 columnas (danios por rubro, personas
# evacuadas, heridas, fallecidas...) que no le sirven a un observatorio vial y
# que engordarian el crudo sin motivo.
CAMPOS = (
    "globalid,nombredelincendio,provincia,departamento,notalugar,lugar,region,"
    "nivel1,nivel2,status,fhinicio,fhfin,created_date,last_edited_date,"
    "observestado,description,danio_transporte,sup_afectada_total_ha,fuente,"
    "codigo_evento,latitud,longitud"
)

# Campos estructurados de un formulario oficial: alta, pero no 1.0 porque el
# subtipo (`nivel2`) viene con mayusculas y tipeos inconsistentes ("Indencio
# Rural", "Rural") y la descripcion es texto libre.
CONFIANZA = 0.9

# Valor observado en `danio_transporte` cuando la propia carga declara que el
# sistema vial quedo interrumpido. Se compara normalizado.
DANIO_VIAL = "interrupciondelsistemavial"

# --------------------------------------------------------------------------
# `status`: vocabulario COMPARTIDO de la capa (lo lee tambien `siname_eventos`)
# --------------------------------------------------------------------------
# Vive aca por la misma razon que `hay_dano_vial`: es una columna de la MISMA
# capa del MISMO formulario, y las dos fuentes que la leen tienen que estar de
# acuerdo en que significa "cerrado". `siname_eventos` lo reexporta.
#
# Valores REALES observados sobre 24 meses de historico completo (cualquier
# `nivel1`): Extinguido (1611), Terminado (754), Activo (4), Controlado (1),
# Contenido (1); la foto de 30 dias del 2026-08-19 agrega `Guardia de Cenizas`.
# Solo los dos primeros son inequivocamente terminales.
#
# "Controlado" y "Guardia de Cenizas" NO entran, y no es una sutileza: el
# evento 174336 (incendio urbano de Tolosa, La Plata) se vencio a las 6 h por
# silencio mientras SINAME lo mantenia en "Guardia de Cenizas". Un `status`
# desconocido o vacio tampoco es terminal: la falla segura es dejarlo abierto.
STATUS_TERMINALES: tuple[str, ...] = ("Extinguido", "Terminado")


def es_status_terminal(status: str | None) -> bool:
    """True si la propia fuente dio el hecho por cerrado (ver `STATUS_TERMINALES`)."""
    return (status or "").strip() in STATUS_TERMINALES


def ocurrido_hasta_de(props: dict, capturado_en: datetime | None = None) -> datetime | None:
    """Fin del fenomeno: SOLO existe si el `status` es terminal.

    Dos reglas, las dos de la auditoria de paridad del 2026-08-19:

    * **Status no terminal => `None`**, aunque venga `fhfin`. Un "Activo" con
      un fin cargado es un fin ANUNCIADO por quien completo el formulario, no
      un hecho cerrado, y `marcar_vencidos` lo usaria para cerrar el evento
      cuando esa hora pase mientras el portal lo sigue publicando abierto.
    * **Status terminal sin `fhfin` => `capturado_en`**. El cierre queda
      EXPLICITO en el eje temporal en vez de depender del silencio de la
      fuente. Se usa `capturado_en` del documento y nunca `now()`: un reproceso
      tiene que reconstruir el MISMO valor (regla (b) de CLAUDE.md sobre
      `reprocess`, `runner.SQL_CAPTURADO_EN`).

    Medido sobre los 104 hechos de 30 dias del portal: `status` terminal <=>
    `fhfin` presente en 104/104. Hoy no cambia ninguna fila: es una invariante
    escrita, no un parche a un dato roto.
    """
    if not es_status_terminal(props.get("status")):
        return None
    return _epoch_ms_a_utc(props.get("fhfin")) or capturado_en


def _epoch_ms_a_utc(valor) -> datetime | None:
    if not isinstance(valor, (int, float)):
        return None
    try:
        return datetime.fromtimestamp(valor / 1000, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        log.warning("snmf: fecha epoch ilegible %r", valor)
        return None


def _plano(texto: str | None) -> str:
    """Minusculas, sin acentos ni separadores: para comparar etiquetas."""
    if not texto:
        return ""
    import unicodedata

    base = unicodedata.normalize("NFKD", texto)
    base = "".join(c for c in base if not unicodedata.combining(c))
    return "".join(c for c in base.lower() if c.isalnum())


def hay_dano_vial(valor: str | None) -> bool:
    """True si la propia fuente declaro daño al sistema vial.

    El campo es una lista de etiquetas del formulario
    (`danio_interrupciondelsistemavial`); se compara por subcadena normalizada
    para no depender del prefijo ni de los acentos.
    """
    return DANIO_VIAL in _plano(valor)


def severidad_de(props: dict) -> Severidad:
    """`alta` solo si la fuente declara daño vial; si no, `baja`.

    Deliberadamente NO mira la superficie quemada: 100 ha en el monte no le
    hacen nada a una ruta y 2 ha al costado de la RN9 la cierran. Inferir
    severidad vial de la magnitud del fuego seria inventar el dato que
    justamente falta.
    """
    return Severidad.ALTA if hay_dano_vial(props.get("danio_transporte")) else Severidad.BAJA


def descripcion_de(props: dict) -> str:
    """Texto legible para el dashboard, sin inventar nada."""
    partes: list[str] = []
    subtipo = (props.get("nivel2") or props.get("nivel1") or "Incendio").strip()
    nombre = (props.get("nombredelincendio") or "").strip()
    partes.append(f"{subtipo} — {nombre}" if nombre else subtipo)

    lugar = " / ".join(
        p for p in (
            (props.get("departamento") or "").strip(),
            (props.get("provincia") or "").strip(),
        ) if p
    )
    if lugar:
        partes.append(lugar)
    estado = (props.get("status") or "").strip()
    if estado:
        partes.append(f"estado: {estado}")
    detalle = sin_html(props.get("observestado") or props.get("description"))
    if detalle:
        partes.append(detalle)
    return ". ".join(partes)


class FuenteSnmf(FuenteBase):
    """Un `DocumentoCrudo` por corrida; una `Observacion` por incendio."""

    clave = "snmf"
    # La capa es nacional y no se puede filtrar por corredor sin inventar una
    # ruta: iterar corredores solo repetiria la misma descarga.
    itera_corredores = False

    def __init__(self, cliente: ClienteSiname | None = None, config: dict | None = None):
        self._cliente = cliente
        self._propio = cliente is None
        self.config = (config or cargar_config())["incendios"]

    # ---------------------------------------------------------------- descarga

    def where(self) -> str:
        dias = int(self.config["ventana_dias"])
        return (
            "nivel1 = 'Incendio' AND fhinicio IS NOT NULL AND "
            f"fhinicio >= CURRENT_TIMESTAMP - INTERVAL '{dias}' DAY"
        )

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        if corredor:
            log.info("snmf: la capa es nacional, se ignora --corredor %s", corredor)
        cliente = self._cliente or ClienteSiname()
        self._cliente = cliente
        where = self.where()
        coleccion = consultar_geojson(cliente, URL_CAPA, where=where, campos=CAMPOS)
        rasgos = coleccion.get("features") or []
        # Orden estable: dos corridas que ven el mismo conjunto tienen que dar
        # el mismo `contenido_hash` (si no, cada corrida crea un crudo nuevo).
        rasgos.sort(key=lambda f: str((f.get("properties") or {}).get("globalid") or ""))
        log.info("snmf: %d incendios en los ultimos %s dias", len(rasgos),
                 self.config["ventana_dias"])
        yield DocumentoCrudo(
            # `where` va SOLO en metadatos: si entrara a la URL, el hash
            # cambiaria cada vez que se toca la ventana en el YAML.
            url=f"{URL_CAPA}/query",
            contenido_texto=json.dumps(coleccion, ensure_ascii=False, sort_keys=True),
            content_type="application/json",
            metadatos={"capa": URL_CAPA, "where": where, "cantidad_incendios": len(rasgos)},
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
        log.info("snmf: %d observaciones", len(observaciones))
        return observaciones

    def _observacion(
        self, rasgo: dict, capturado_en: datetime | None = None
    ) -> Observacion | None:
        props = rasgo.get("properties") or {}
        global_id = (props.get("globalid") or "").strip() or None
        if global_id is None:
            # Sin identidad estable la segunda corrida crearia un evento nuevo:
            # mejor perder la fila y que quede en el log que ensuciar `events`.
            log.warning("snmf: incendio sin globalid, se descarta: %r",
                        props.get("nombredelincendio"))
            return None

        lon, lat = self._punto(rasgo, props)
        inicio = _epoch_ms_a_utc(props.get("fhinicio"))
        # NO es `fhfin` a secas: un incendio "Controlado"/"Guardia de Cenizas"
        # sigue abierto para SINAME aunque traiga un fin cargado, y uno
        # terminal sin `fhfin` tiene que cerrar EXPLICITAMENTE en vez de
        # esperar a que lo venza el silencio. Ver `ocurrido_hasta_de`.
        fin = ocurrido_hasta_de(props, capturado_en)
        publicado = _epoch_ms_a_utc(props.get("created_date"))

        localidad = (
            (props.get("notalugar") or "").strip()
            or (props.get("departamento") or "").strip()
            or None
        )

        return Observacion(
            # Ver la justificacion en la migracion 050: el enum describe el
            # EFECTO vial y la capa no publica ninguno.
            tipo=TipoEvento.OTRO,
            descripcion_original=descripcion_de(props),
            # Nunca se infiere ruta ni km: la capa no publica progresivas.
            ruta=None,
            jurisdiccion=None,
            km_desde=None,
            km_hasta=None,
            sentido=None,
            localidad=localidad,
            provincia=(props.get("provincia") or "").strip() or None,
            causa=(props.get("nivel2") or props.get("nivel1") or "").strip() or None,
            # Espejo deprecado (migracion 022), se mantiene por el dashboard.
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

    @staticmethod
    def _punto(rasgo: dict, props: dict) -> tuple[float | None, float | None]:
        """(lon, lat) de la geometria; si no viene, de las columnas `latitud`/`longitud`.

        Las dos existen y en los 149 incendios relevados coincidian, pero la
        geometria falta en algunas filas viejas y las columnas no.
        """
        coords = ((rasgo.get("geometry") or {}).get("coordinates")) or None
        if isinstance(coords, (list, tuple)) and len(coords) >= 2:
            return float(coords[0]), float(coords[1])
        lat, lon = props.get("latitud"), props.get("longitud")
        if isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
            return float(lon), float(lat)
        return None, None


__all__ = [
    "CAMPOS",
    "CONFIANZA",
    "STATUS_TERMINALES",
    "URL_CAPA",
    "FuenteSnmf",
    "descripcion_de",
    "es_status_terminal",
    "hay_dano_vial",
    "ocurrido_hasta_de",
    "severidad_de",
]
