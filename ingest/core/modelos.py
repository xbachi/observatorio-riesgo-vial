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

    @model_validator(mode="after")
    def _validar_kms(self) -> "Observacion":
        if self.km_desde is not None and self.km_hasta is not None:
            if self.km_hasta < self.km_desde:
                raise ValueError("km_hasta no puede ser menor que km_desde")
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
