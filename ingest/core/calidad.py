"""Calidad de la respuesta recibida. La disponibilidad del servicio se mide aparte."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime

from core.http import ClaseFallo, clasificar_fallo, pausa_indicada


@dataclass
class BalanceDescarga:
    """Universo de una fuente por lote. Desconocido y vacío son distintos.

    En una fuente de dos pasos el total de documentos sólo cubre los índices
    leídos. Los ya conocidos y los enlaces duplicados no se vuelven a pedir.
    """
    previstos: int | None = None
    indices_esperados: int | None = None
    indices_leidos: int = 0
    ya_vistos: int = 0
    duplicados: int = 0
    fallidos: int = 0
    sin_datos: int = 0
    cuota_agotada: bool = False
    ilegibles: int = 0
    clase_fallo: str | None = None

    @contextmanager
    def solicitud(self):
        """Un intento de entrega, aunque el cliente reintente internamente."""
        try:
            yield
        except Exception as exc:
            self.fallidos += 1
            self.clase_fallo = clasificar_fallo(exc).value
            raise

    def fallo(self, exc: Exception, *, indice: bool = False) -> None:
        if not indice:
            self.fallidos += 1
        self.clase_fallo = clasificar_fallo(exc).value
        if self.clase_fallo == ClaseFallo.RATE_LIMIT or pausa_indicada(exc):
            # Un fallo local puede afectar a un elemento. Un límite del
            # servidor abarca el lote entero y debe llegar al runner.
            raise exc

    def defecto(self, recibidos: int) -> str | None:
        if self.indices_esperados is not None and self.indices_leidos < self.indices_esperados:
            return f"Se leyeron {self.indices_leidos} de {self.indices_esperados} índices"
        if self.cuota_agotada:
            return f"Cuota agotada. Se recibieron {recibidos} de {self.previstos} documentos"
        if self.previstos is not None and recibidos < self.previstos:
            return f"Se recibieron {recibidos} de {self.previstos} documentos previstos"
        if self.ilegibles:
            return f"{self.ilegibles} documentos sin formato válido"
        return None

    def detalle(self, recibidos: int) -> dict:
        return {
            "indices_esperados": self.indices_esperados,
            "indices_leidos": self.indices_leidos,
            "previstos": self.previstos,
            "ya_vistos": self.ya_vistos,
            "duplicados": self.duplicados,
            "fallidos": self.fallidos,
            "sin_datos": self.sin_datos,
            "cuota_agotada": self.cuota_agotada,
            "pendientes": (max(0, self.previstos - recibidos - self.fallidos - self.sin_datos)
                           if self.previstos is not None else None),
            "ilegibles": self.ilegibles,
        }


@dataclass
class CoberturaCorrida:
    inicio: datetime
    documentos: int = 0
    lotes: set[int] = field(default_factory=set)
    esperados: int | None = None
    registros: int = 0
    repetidos: int = 0
    parciales: int = 0
    horas_faltantes: int = 0
    pendientes: int = 0
    tiene_serie: bool = False
    interrumpida: bool = False
    pausa_hasta: datetime | None = None

    def recibir(self, fuente, doc) -> None:
        self.documentos += 1
        meta = doc.metadatos or {}
        if fuente.requiere_mediciones and "lotes" in meta:
            self.esperados = max(self.esperados or 0, int(meta["lotes"]))
            if 1 <= int(meta.get("lote", 0)) <= self.esperados:
                self.lotes.add(int(meta["lote"]))

    def medir(self, fuente, doc, resultado: dict) -> None:
        if resultado.get("pendiente"):
            self.pendientes += 1
            return
        repetido = resultado["resultado"] == "repetido"
        if not fuente.requiere_mediciones:
            # Una serie condicional (p. ej. humo) puede no requerir ninguna
            # petición. Si procesó filas, sí cuentan como registros útiles.
            extra = resultado.get("extra") or {}
            if "encontrados" in extra and fuente.persistir_extra_en_reproceso:
                self.tiene_serie = True
                self.registros += int(extra["encontrados"])
            else:
                self.registros += len(resultado["observaciones"])
            return
        # Un crudo repetido puede ser válido o estar vacío. Se lee sin
        # reinsertar las muestras ni adelantar su fecha de captura.
        n, faltantes = fuente.cobertura_serie(doc, resultado.get("extra"), self.inicio)
        if repetido:
            self.repetidos += n
        self.registros += n
        self.horas_faltantes += faltantes
        if not n or faltantes:
            self.parciales += 1

    def defecto(self, fuente) -> str | None:
        if fuente.balance_descarga is not None:
            defecto = fuente.balance_descarga.defecto(self.documentos)
            if defecto:
                return defecto
        if self.pendientes:
            return "Documento con fallo de extracción sin resolver"
        if (not self.documentos and fuente.balance_descarga is not None
                and fuente.balance_descarga.previstos == 0 and not fuente.es_snapshot):
            return None
        if not self.documentos and (fuente.requiere_mediciones or fuente.es_snapshot):
            return "La fuente no entregó documentos"
        if self.esperados is not None and len(self.lotes) < self.esperados:
            return f"Se recibieron {len(self.lotes)} de {self.esperados} lotes"
        if fuente.requiere_mediciones and not self.registros:
            return "La descarga no contiene mediciones utilizables"
        if self.parciales:
            return f"{self.parciales} documentos sin mediciones o con horas incompletas"
        return None

    def detalle(self, fuente) -> dict:
        return {
            "serie": fuente.requiere_mediciones or self.tiene_serie,
            "interrumpida": self.interrumpida,
            "pausa_hasta": self.pausa_hasta.isoformat() if self.pausa_hasta else None,
            "descarga": (fuente.balance_descarga.detalle(self.documentos)
                         if fuente.balance_descarga is not None else None),
            "lotes_recibidos": len(self.lotes) if self.esperados is not None else None,
            "documentos_incompletos": self.parciales,
            "mediciones_repetidas": self.repetidos,
            "horas_celda_incompletas": self.horas_faltantes,
            "fallos_pendientes": self.pendientes,
        }
