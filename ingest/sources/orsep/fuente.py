"""Fuente `orsep`: estado operativo de presas (caudal erogado, nivel de
embalse, tendencia), capa `Hosted/ORSEP_Presas/FeatureServer/0` del portal
SINAME.

Ver FUENTE.md por la historia completa: esta fuente estuvo `activa = false`
(migración 051, "no existe en la web") hasta que un spike del portal SINAME
(2026-08-17) encontró que el dato SÍ existe, por el canal protegido, no por
HTTP público. Reabierta en la migración 090.

Decisión de diseño (la misma que `ana`/`fwi`/`pna`): el estado de una presa
NO es un hecho vial reportado, es una serie temporal. `extraer()` siempre
devuelve `[]`; las filas van a `niveles_presa` vía `persistir_extra`, contra
el catálogo `presas` que carga `sources/orsep/carga.py::cargar_presas` (no
esta fuente: si `presas` está vacía, una fila sin presa conocida se saltea y
queda contada en la nota).

ADVERTENCIA DE FRESCURA: las 21 filas de la capa comparten la MISMA `fecha`
(un solo lote). Mientras ORSEP no publique un lote nuevo, cada corrida hace
upsert sin insertar ninguna fila nueva (mismo `medido_en`, mismo `presa_id`).
No es una falla de esta fuente: es lo que hay.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Iterable

from core.geoservicios import serializar_estable
from core.modelos import Observacion
from core.runner import SQL_CAPTURADO_EN, DocumentoCrudo, FuenteBase
from sources.orsep.carga import URL_CAPA, descargar_capa
from sources.orsep.numeros import numero, texto

log = logging.getLogger(__name__)


def _epoch_ms_a_utc(valor) -> datetime | None:
    if not isinstance(valor, (int, float)):
        return None
    try:
        return datetime.fromtimestamp(valor / 1000, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        log.warning("orsep: fecha ilegible %r", valor)
        return None


SQL_MAPA_PRESAS = "SELECT nombre, id FROM presas"

SQL_UPSERT = f"""
INSERT INTO niveles_presa (
    presa_id, estado, caudal_erogado_m3s, caudal_aporte_m3s, nivel_embalse_m,
    tendencia, medido_en, capturado_en
) VALUES (
    %s, %s, %s, %s, %s, %s, %s, {SQL_CAPTURADO_EN}
)
ON CONFLICT (presa_id, medido_en) DO UPDATE SET
    estado              = EXCLUDED.estado,
    caudal_erogado_m3s  = EXCLUDED.caudal_erogado_m3s,
    caudal_aporte_m3s   = EXCLUDED.caudal_aporte_m3s,
    nivel_embalse_m     = EXCLUDED.nivel_embalse_m,
    tendencia           = EXCLUDED.tendencia,
    capturado_en        = EXCLUDED.capturado_en
    -- Sin este WHERE el upsert reescribe `capturado_en` en CADA corrida, y con
    -- el lote de ORSEP congelado desde 2025-06 eso es todos los días: "cuándo
    -- vimos esto por primera vez" deja de ser reconstruible, que es la misma
    -- propiedad que el reproceso protege para `observations`. El upsert sigue
    -- siendo idempotente; lo que cambia es que ahora también es INERTE cuando
    -- el dato no cambió. Mismo patrón que `sources/inpres/fuente.py`.
    WHERE niveles_presa.estado             IS DISTINCT FROM EXCLUDED.estado
       OR niveles_presa.caudal_erogado_m3s IS DISTINCT FROM EXCLUDED.caudal_erogado_m3s
       OR niveles_presa.caudal_aporte_m3s  IS DISTINCT FROM EXCLUDED.caudal_aporte_m3s
       OR niveles_presa.nivel_embalse_m    IS DISTINCT FROM EXCLUDED.nivel_embalse_m
       OR niveles_presa.tendencia          IS DISTINCT FROM EXCLUDED.tendencia
RETURNING (xmax = 0) AS insertada
"""


class FuenteOrsep(FuenteBase):
    """Un `DocumentoCrudo` por corrida; sin observaciones, sólo `niveles_presa`."""

    clave = "orsep"
    itera_corredores = False

    def __init__(self) -> None:
        self._filas = 0
        self._sin_presa = 0

    # ---------------------------------------------------------------- descarga

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        if corredor:
            log.info("orsep: la capa es nacional, se ignora --corredor %s", corredor)

        datos = descargar_capa()
        features = datos.get("features") or []
        self._filas = len(features)
        log.info("orsep: %d presas", len(features))

        # Orden estable por `(nombre, fecha)`, la misma clave natural que usa
        # `filas()`: ver `serializar_estable`. `solo_features=True` porque
        # `filas()` espera una lista de features, no la FeatureCollection.
        texto = serializar_estable(
            datos,
            clave=lambda f: (
                (f.get("properties") or {}).get("nombre"),
                (f.get("properties") or {}).get("fecha"),
            ),
            solo_features=True,
        )
        yield DocumentoCrudo(
            url=f"{URL_CAPA}/query",
            contenido_texto=texto,
            content_type="application/json",
            metadatos={"filas": len(features)},
        )

    # -------------------------------------------------------------- extraccion

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        """Nunca devuelve observaciones: ver el docstring del módulo."""
        return []

    # ----------------------------------------------------------- persistencia

    @staticmethod
    def filas(doc: DocumentoCrudo) -> list[tuple]:
        crudas = json.loads(doc.contenido_texto or "[]")
        salida: list[tuple] = []
        vistas: set[tuple] = set()
        for feature in crudas:
            props = feature.get("properties") or {}
            nombre = texto(props.get("nombre"))
            medido_en = _epoch_ms_a_utc(props.get("fecha"))
            if not nombre or medido_en is None:
                log.warning("orsep: fila incompleta, se saltea: %r", props)
                continue

            clave = (nombre, medido_en)
            if clave in vistas:
                continue
            vistas.add(clave)

            salida.append((
                nombre,
                texto(props.get("estado")),
                numero(props.get("caudal_erogado_total__qe_")),
                numero(props.get("caudal_de_aporte__qa_")),
                numero(props.get("nivel_de_embalse")),
                texto(props.get("tendencia")),
                medido_en,
            ))
        return salida

    def persistir_extra(self, cur, doc: DocumentoCrudo) -> dict | None:
        filas = self.filas(doc)
        if not filas:
            return {"encontrados": 0, "nuevos": 0}

        if cur is None:  # dry-run: no se escribe nada
            self._imprimir_dry_run(filas)
            return {"encontrados": len(filas), "nuevos": 0}

        # `presa_id` es NOT NULL en `niveles_presa`: se resuelve el nombre
        # ANTES de armar el INSERT (no con un subselect que devolvería NULL
        # y rompería la restricción a mitad de la corrida) y las filas sin
        # presa conocida se cuentan y se saltean, no se intentan escribir.
        cur.execute(SQL_MAPA_PRESAS)
        mapa = {fila["nombre"]: fila["id"] for fila in cur.fetchall()}

        insertadas = 0
        actualizadas = 0
        sin_presa = 0
        for nombre, *resto in filas:
            presa_id = mapa.get(nombre)
            if presa_id is None:
                sin_presa += 1
                continue
            cur.execute(SQL_UPSERT, (presa_id, *resto))
            # `None` = el WHERE del DO UPDATE suprimió la escritura porque la
            # medición no cambió. No es un error ni una fila perdida.
            fila = cur.fetchone()
            if fila is None:
                continue
            if fila["insertada"]:
                insertadas += 1
            else:
                actualizadas += 1
        self._sin_presa = sin_presa
        if sin_presa:
            log.warning(
                "orsep: %d fila(s) sin presa conocida en el catálogo "
                "(correr `uv run python -m sources.orsep.carga`)",
                sin_presa,
            )
        sin_cambios = len(filas) - sin_presa - insertadas - actualizadas
        log.info(
            "orsep: %d filas, %d nuevas, %d actualizadas, %d sin cambios, %d sin presa",
            len(filas), insertadas, actualizadas, sin_cambios, sin_presa,
        )
        return {
            "encontrados": len(filas),
            "nuevos": insertadas,
            "actualizados": actualizadas,
            "sin_cambios": sin_cambios,
        }

    def nota(self) -> str | None:
        if not self._filas:
            return None
        aviso = f", {self._sin_presa} sin presa en el catálogo" if self._sin_presa else ""
        return f"{self._filas} presas{aviso}"

    # ------------------------------------------------------------------ dry-run

    @staticmethod
    def _imprimir_dry_run(filas: list[tuple]) -> None:
        print(f"\n[dry-run] niveles_presa filas={len(filas)}")
        cabecera = ("presa", "estado", "caudal_erog", "caudal_aporte",
                    "nivel_embalse", "tendencia", "medido_en")
        print("  " + " ".join(str(c).ljust(14) for c in cabecera))
        for f in filas[:10]:
            print("  " + " ".join(str(c)[:14].ljust(14) for c in f))
        if len(filas) > 10:
            print(f"  ... {len(filas) - 10} filas más (no se escriben en dry-run)")


__all__ = ["FuenteOrsep"]
