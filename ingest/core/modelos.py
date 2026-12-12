"""Modelo de dominio (Pydantic v2). Espejo de los enums de Postgres."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, model_validator


class TipoEvento(StrEnum):
    CORTE_TOTAL = "corte_total"
    CORTE_PARCIAL = "corte_parcial"
    RESTRICCION_VEHICULAR = "restriccion_vehicular"
    OBRA = "obra"
    AGUA_SOBRE_CALZADA = "agua_sobre_calzada"
    NIEVE_HIELO = "nieve_hielo"
    VIENTO_FUERTE = "viento_fuerte"
    VISIBILIDAD_REDUCIDA = "visibilidad_reducida"
    ACCIDENTE = "accidente"
    FRONTERA_CERRADA = "frontera_cerrada"
    FRONTERA_DEMORA = "frontera_demora"
    CONFLICTO_ANUNCIADO = "conflicto_anunciado"
    MANIFESTACION_EN_CURSO = "manifestacion_en_curso"
    OTRO = "otro"
    LLUVIA = "lluvia"
    TORMENTA = "tormenta"
    CRECIDA = "crecida"


class Severidad(StrEnum):
    BAJA = "baja"
    MEDIA = "media"
    ALTA = "alta"
    CRITICA = "critica"


class Sentido(StrEnum):
    AMBOS = "ambos"
    ASCENDENTE = "ascendente"
    DESCENDENTE = "descendente"
    DESCONOCIDO = "desconocido"


class EstadoEvento(StrEnum):
    ACTIVO = "activo"
    VENCIDO = "vencido"
    DESMENTIDO = "desmentido"
    DUDOSO = "dudoso"


class EstadoRun(StrEnum):
    OK = "ok"
    ERROR = "error"
    PARCIAL = "parcial"


class TipoFuente(StrEnum):
    API = "api"
    SCRAPER = "scraper"
    RSS = "rss"
    PDF = "pdf"


class ExtraidoPor(StrEnum):
    REGLA = "regla"
    LLM = "llm"


class VeredictoHumano(StrEnum):
    CORRECTO = "correcto"
    INCORRECTO = "incorrecto"
    NO_ES_VIAL = "no_es_vial"


class CategoriaConfianza(StrEnum):
    OFICIAL = "oficial"
    TOMTOM = "tomtom"
    MEDIO = "medio"
    GREMIAL = "gremial"


class NaturalezaVentana(StrEnum):
    """Que representa la ventana `ocurrido_desde` / `ocurrido_hasta` (ver
    `db/migrations/022_ejes_temporales.sql`).

    - `OBSERVADA`: el fenomeno esta pasando o ya paso; la ventana es un hecho.
    - `ANUNCIADA`: ventana oficial anunciada de antemano (feriados, cortes).
    - `PRONOSTICADA`: ventana de pronostico, puede no cumplirse (alertas SMN).
    - `DESCONOCIDA`: la fuente no permite saberlo (o solo publica el parte).
    """

    OBSERVADA = "observada"
    ANUNCIADA = "anunciada"
    PRONOSTICADA = "pronosticada"
    DESCONOCIDA = "desconocida"


class ClaseVehiculo(StrEnum):
    """A que clase de vehiculo ALCANZA una restriccion (a quien limita), no cual
    queda habilitada (ver `db/migrations/069_restriccion_vehicular.sql`).

    Vocabulario CERRADO de tres valores, tan acotado como `sentido`, y cada uno
    salido de texto real de las fuentes que ya ingerimos:

    - `PESADO`: FADEEAC, "vehiculos de transporte de cargas de peso bruto mayor
      a 7 toneladas". Tambien `pasos_cl` en Hua Hum ("habilitado para vehiculos
      livianos y buses"): lo que la restriccion alcanza es lo pesado.
    - `LIVIANO`: `pasos_cl` en Icalma y Pino Hachado ("habilitado para vehiculos
      pesados"): el liviano es el que no pasa.
    - `AMBOS`: `vialidad_nacional`, "Transitable con extrema precaucion para
      todo tipo de vehiculos"; tambien "Solo vehiculos 4x4 traccion simple con
      cadenas", que alcanza a las dos clases y se califica con
      `restriccion_cadenas`, no con la clase.

    Si el texto no se reduce a estos tres valores, el campo va en `None`: no se
    fuerza una clase para no dejarlo vacio. El respaldo textual completo sigue
    en `causa`.

    Esto NO es un modelo de vehiculo ni el comienzo de uno: el observatorio no
    conoce vehiculos y no decide si un camion concreto puede pasar (fuera de
    alcance, ver CLAUDE.md). Es el dato que la fuente declaro, en un tipo
    consultable.

    El extractor determinista y unico de este campo (junto con
    `restriccion_tonelaje_max_kg` y `restriccion_cadenas`) es
    `core/restricciones.py:restriccion_explicita`; las fuentes con vocabulario
    propio mas fino (p. ej. `sources/fadeeac/fuente.py`) lo usan como red de
    resguardo, no lo reemplazan.
    """

    LIVIANO = "liviano"
    PESADO = "pesado"
    AMBOS = "ambos"


class Observacion(BaseModel):
    """Lo que una fuente dice de un hecho. Solo `tipo` y `descripcion_original`
    son obligatorios: todo lo que falte va en null (nunca se infiere)."""

    model_config = ConfigDict(extra="forbid")

    tipo: TipoEvento
    descripcion_original: str

    ruta: str | None = None
    jurisdiccion: str | None = None
    km_desde: float | None = None
    km_hasta: float | None = None
    sentido: Sentido | None = None
    localidad: str | None = None
    provincia: str | None = None
    causa: str | None = None
    # DEPRECADOS: semantica ambigua (cada fuente escribia una cosa distinta).
    # Se conservan por compatibilidad con el dashboard. Usar los tres ejes de
    # abajo.
    vigencia_desde: datetime | None = None
    vigencia_hasta: datetime | None = None
    # Cuando pasa (o va a pasar) el fenomeno.
    ocurrido_desde: datetime | None = None
    ocurrido_hasta: datetime | None = None
    # Cuando lo publico la fuente (no cuando lo capturamos: eso es `creado_en`).
    publicado_en: datetime | None = None
    naturaleza_ventana: NaturalezaVentana = NaturalezaVentana.DESCONOCIDA
    severidad: Severidad | None = None
    extraido_por: ExtraidoPor | None = None
    modelo_llm: str | None = None
    # OJO: dos magnitudes distintas, no las mezcles (migracion 029).
    # `confianza_extraccion`: que tan seguro esta el extractor de haber LEIDO
    #   bien el dato. Una API estructurada es 1.0; un LLM sobre texto libre, menos.
    # `probabilidad_ocurrencia`: que chance hay de que el hecho OCURRA o persista,
    #   segun la fuente. Hoy solo TomTom la informa (`probabilityOfOccurrence`).
    #   `None` = la fuente no informa probabilidad, que NO es lo mismo que 0.
    confianza_extraccion: float | None = None
    probabilidad_ocurrencia: float | None = None
    id_externo: str | None = None
    lat: float | None = None
    lon: float | None = None
    # WKT opcional (LINESTRING, POLYGON...) cuando la fuente da mas que un punto.
    # Si viene, tiene prioridad sobre lat/lon al escribir `observations.geom`.
    geom_wkt: str | None = None
    # --- Restriccion vehicular estructurada (migracion 069) -----------------
    # Lo que hoy la fuente declara en una oracion y terminaba entero adentro de
    # `causa`, que es prosa y no se puede consultar ni agregar. `causa` NO se
    # reemplaza: sigue llevando el respaldo textual completo, estos campos lo
    # complementan.
    #
    # Tope de peso DECLARADO, en kilogramos enteros ("mayor a 7 toneladas" =>
    # 7000). Convertir de toneladas a kilogramos es aritmetica sobre un dato
    # declarado, no inferencia. "Camiones pesados" sin cifra es `None`: nunca se
    # inventa un numero.
    restriccion_tonelaje_max_kg: int | None = None
    # TRES estados, no dos: `True` = la fuente exige cadenas, `False` = dice
    # explicitamente que no hacen falta, `None` = no dice nada. `None` no es
    # `False` (mismo criterio que `probabilidad_ocurrencia`, migracion 029).
    restriccion_cadenas: bool | None = None
    # Vocabulario cerrado, validado por el enum (ver `ClaseVehiculo`).
    restriccion_clase_vehiculo: ClaseVehiculo | None = None

    @model_validator(mode="after")
    def _validar_kms(self) -> "Observacion":
        if self.km_desde is not None and self.km_hasta is not None:
            if self.km_hasta < self.km_desde:
                raise ValueError("km_hasta no puede ser menor que km_desde")
        return self

    @model_validator(mode="after")
    def _validar_restriccion(self) -> "Observacion":
        """Un tope de 0 kg (o negativo) no es una restriccion, es un error de
        parseo o de unidad: la fuente mas baja que conocemos declara 7.000 kg.
        Que reviente aca y no seis meses despues en una consulta."""
        if (
            self.restriccion_tonelaje_max_kg is not None
            and self.restriccion_tonelaje_max_kg <= 0
        ):
            raise ValueError("restriccion_tonelaje_max_kg tiene que ser mayor que 0")
        return self


class Evento(BaseModel):
    """Hecho consolidado a partir de una o mas observaciones."""

    model_config = ConfigDict(extra="forbid")

    id: int | None = None
    tipo: TipoEvento
    ruta: str | None = None
    jurisdiccion: str | None = None
    km_desde: float | None = None
    km_hasta: float | None = None
    sentido: Sentido = Sentido.DESCONOCIDO
    localidad: str | None = None
    provincia: str | None = None
    causa: str | None = None
    resumen: str | None = None
    # DEPRECADOS (ver `Observacion`): solo compatibilidad con el dashboard.
    vigencia_desde: datetime | None = None
    vigencia_hasta: datetime | None = None
    ocurrido_desde: datetime | None = None
    ocurrido_hasta: datetime | None = None
    publicado_en: datetime | None = None
    naturaleza_ventana: NaturalezaVentana = NaturalezaVentana.DESCONOCIDA
    severidad: Severidad | None = None
    estado: EstadoEvento = EstadoEvento.ACTIVO
    # `confianza` = cuanto le creemos al reporte; `probabilidad_ocurrencia` =
    # que chance hay de que el hecho pase. Son magnitudes distintas (029).
    confianza: float = 0.0
    probabilidad_ocurrencia: float | None = None
    cantidad_fuentes: int = 0
    corredores: list[str] = []
    primera_vez_visto: datetime | None = None
    ultima_actualizacion: datetime | None = None
    revisado_por_humano: bool = False
    veredicto_humano: VeredictoHumano | None = None
    notas_revision: str | None = None
    revisado_en: datetime | None = None
    # Consolidados de las observaciones por `dedup.recalcular_evento` con el
    # mismo COALESCE que `causa`: los fija la primera fuente que los declara y
    # una fuente posterior que calla no los borra (migracion 069).
    restriccion_tonelaje_max_kg: int | None = None
    restriccion_cadenas: bool | None = None
    restriccion_clase_vehiculo: ClaseVehiculo | None = None


class ResultadoClasificacion(BaseModel):
    """Salida del paso de clasificacion (Haiku)."""

    model_config = ConfigDict(extra="forbid")

    es_evento_vial: bool
    confianza: float
    motivo: str | None = None


class ResultadoExtraccion(BaseModel):
    """Salida del paso de extraccion (Sonnet)."""

    model_config = ConfigDict(extra="forbid")

    observaciones: list[Observacion]
