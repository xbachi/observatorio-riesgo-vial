"""Calidad de la respuesta recibida. La disponibilidad del servicio se mide aparte."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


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
        if self.pendientes:
            return "Documento con fallo de extracción sin resolver"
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
            "serie": fuente.requiere_mediciones,
            "lotes_recibidos": len(self.lotes) if self.esperados is not None else None,
            "documentos_incompletos": self.parciales,
            "mediciones_repetidas": self.repetidos,
            "horas_celda_incompletas": self.horas_faltantes,
            "fallos_pendientes": self.pendientes,
        }
