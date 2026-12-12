"""Fuente `tiepre`: observación horaria de superficie del SMN.

Ver FUENTE.md para el contrato del endpoint, la trampa del HTTP 200 y qué se
pierde si el scheduler se cae.

Decisión de diseño (la misma que `sources/clima` y `sources/ana`): una medición
meteorológica NO es un evento ni una observación, es una serie temporal. Por eso
`extraer` devuelve siempre `[]` y las filas se escriben en `weather_samples`
desde el hook `persistir_extra(cur, doc)`. En dry-run el runner pasa `cur=None`
y acá sólo se imprime lo que se escribiría.

Un solo `DocumentoCrudo` por corrida: el archivo es uno solo y viene entero. Eso
además hace que dos corridas seguidas dentro de la misma hora, con el archivo
sin cambios, ni siquiera lleguen al parser: el runner ve el `contenido_hash`
repetido y las cuenta como `repetidos`.

`emitido_en = medido_en + 1 h`
-----------------------------
`weather_samples.es_pronostico` es una columna GENERADA, `medido_en >=
emitido_en`. Si acá se usara la hora de la corrida (como hace `clima`), una
observación de las 21:00 bajada a las 21:20 quedaría con `emitido_en = 21:00`
y por lo tanto marcada como PRONÓSTICO — que es exactamente lo contrario de lo
que es: un dato medido con un instrumento.

Se usa la convención "la observación de la hora H se considera emitida a H+1".
Hace dos cosas a la vez:

  * `medido_en < emitido_en` siempre ⇒ `es_pronostico = false` siempre, que es
    la verdad para una estación en tierra.
  * la clave queda determinada por el DATO y no por el momento en que se bajó,
    así que las 24 corridas del día que ven la misma fila escriben la misma
    fila. Sin esto, una estación que se queda pegada en una hora vieja (pasa:
    el archivo del 16-08 traía una estación con el dato del 14-08 a las 21:00)
    generaría una fila nueva por hora, 24 copias de la misma medición.

`capturado_en` (que es `now()`) conserva cuándo se bajó realmente, así que no se
pierde la auditoría.
"""

from __future__ import annotations

import logging
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable

import yaml

from core.db import DIR_INGEST
from core.modelos import Observacion
from core.runner import SQL_CAPTURADO_EN, DocumentoCrudo, FuenteBase
from sources.tiepre.cliente import descargar_tiepre, nombre_archivo
from sources.tiepre.parser import Medicion, parsear_archivo

log = logging.getLogger(__name__)

ARCHIVO_ESTACIONES = DIR_INGEST / "config" / "estaciones_tiepre.yaml"

# Valor de `weather_samples.fuente`. Distinto de la clave de `sources`
# (`tiepre`) a propósito: en la tabla lo que importa es de qué SERIE viene la
# fila, y `smn-tiepre` la separa a simple vista de `open-meteo` y de las alertas
# de `smn_alertas`, que son otra cosa.
FUENTE_SERIE = "smn-tiepre"

# Ver el docstring del módulo.
DESFASE_EMISION = timedelta(hours=1)

SQL_UPSERT = f"""
INSERT INTO weather_samples (
    lat, lon, medido_en, emitido_en,
    visibilidad_m, temperatura_c, viento_kmh,
    estacion, estado_tiempo, fuente, capturado_en
) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, {SQL_CAPTURADO_EN})
ON CONFLICT (fuente, lat_r, lon_r, medido_en, emitido_en) DO UPDATE SET
    visibilidad_m = EXCLUDED.visibilidad_m,
    temperatura_c = EXCLUDED.temperatura_c,
    viento_kmh    = EXCLUDED.viento_kmh,
    estado_tiempo = EXCLUDED.estado_tiempo,
    capturado_en  = EXCLUDED.capturado_en
RETURNING (xmax = 0) AS insertada
"""

# Posiciones dentro de la tupla que arma `filas()`, con nombre para que agregar
# una columna no obligue a cazar índices mágicos.
I_LAT, I_LON, I_MEDIDO, I_EMITIDO = 0, 1, 2, 3
I_VISIBILIDAD, I_TEMPERATURA, I_VIENTO, I_ESTACION, I_ESTADO = 4, 5, 6, 7, 8


def cargar_estaciones(archivo: Path | None = None) -> dict[str, dict]:
    """`{nombre del archivo horario: fila del YAML}`.

    El YAML lo genera `construir_estaciones.py` UNA sola vez (grados y minutos
    → decimal, y el emparejamiento contra el catálogo del SMN). Acá sólo se lee.
    """
    ruta = archivo or ARCHIVO_ESTACIONES
    datos = yaml.safe_load(ruta.read_text(encoding="utf-8")) or {}
    return {e["nombre"]: e for e in datos.get("estaciones") or []}


class FuenteTiepre(FuenteBase):
    """Un `DocumentoCrudo` por corrida; sin observaciones, sólo `weather_samples`."""

    requiere_mediciones = True
    clave = "tiepre"
    # 121 estaciones en todo el país: no depende del corredor.
    itera_corredores = False

    def __init__(self) -> None:
        self.estaciones = cargar_estaciones()
        # Estaciones que reportaron y no están en el YAML. Se juntan para la
        # `nota()` de la corrida: es cómo nos enteramos de que el SMN sumó una
        # estación sin avisar, en vez de descartarla en silencio para siempre.
        self.desconocidas: Counter[str] = Counter()

    # ---------------------------------------------------------------- descarga

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        if corredor:
            log.info("tiepre: el archivo es nacional, se ignora --corredor %s", corredor)
        texto, url = descargar_tiepre()
        yield DocumentoCrudo(
            url=url,
            contenido_texto=texto,
            content_type="text/plain",
            metadatos={
                "archivo": nombre_archivo(),
                "lineas": len(texto.splitlines()),
            },
        )

    # -------------------------------------------------------------- extracción

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        """No genera observaciones ni eventos: va a `weather_samples`.

        Una visibilidad de 300 m con niebla NO es "un corte de ruta": es una
        condición. Convertirla en evento acá inventaría un hecho que nadie
        reportó y ensuciaría la tasa de anticipación. Que 300 m de visibilidad
        sobre un tramo con un foco de calor cerca valga como confirmación es una
        decisión del motor de probabilidad, y ahí es donde tiene que estar.
        """
        return []

    # ----------------------------------------------------------- persistencia

    def filas(self, doc: DocumentoCrudo) -> list[tuple]:
        """Aplana el CSV a filas listas para el upsert.

        Las mediciones de estaciones que no están en el YAML se descartan: sin
        coordenada la fila no tiene dónde ir (la clave de `weather_samples` es
        la posición). Quedan contadas en `self.desconocidas` y salen en la
        `nota()` de la corrida.
        """
        mediciones = parsear_archivo(doc.contenido_texto or "")
        filas: list[tuple] = []
        vistas: set[tuple] = set()
        for m in mediciones:
            estacion = self.estaciones.get(m.estacion)
            if estacion is None:
                self.desconocidas[m.estacion] += 1
                continue
            emitido_en = m.medido_en + DESFASE_EMISION
            # El archivo trae una fila por estación, pero si alguna vez trajera
            # dos con la misma hora, dos INSERT con la misma clave dentro de la
            # MISMA transacción rompen el ON CONFLICT ("cannot affect row a
            # second time"). Se queda la primera.
            clave = (round(float(estacion["lat"]), 4), round(float(estacion["lon"]), 4),
                     m.medido_en, emitido_en)
            if clave in vistas:
                log.warning("tiepre: %s repetida para %s, se saltea", m.estacion, m.medido_en)
                continue
            vistas.add(clave)
            filas.append((
                float(estacion["lat"]), float(estacion["lon"]),
                m.medido_en, emitido_en,
                m.visibilidad_m, m.temperatura_c, m.viento_kmh,
                m.estacion, m.estado_tiempo, FUENTE_SERIE,
            ))
        return filas

    def persistir_extra(self, cur, doc: DocumentoCrudo) -> dict | None:
        filas = self.filas(doc)
        if not filas:
            return {"encontrados": 0, "nuevos": 0}

        if cur is None:  # dry-run: no se escribe nada
            self._imprimir_dry_run(doc, filas)
            return {"encontrados": len(filas), "nuevos": 0}

        insertadas = 0
        for fila in filas:
            cur.execute(SQL_UPSERT, fila)
            if cur.fetchone()["insertada"]:
                insertadas += 1
        log.info(
            "tiepre %s -> %d estaciones (%d filas nuevas)",
            (doc.metadatos or {}).get("archivo", "?"), len(filas), insertadas,
        )
        return {"encontrados": len(filas), "nuevos": insertadas}

    def nota(self) -> str | None:
        if not self.desconocidas:
            return None
        detalle = ", ".join(f"{n} ({c})" for n, c in self.desconocidas.most_common(10))
        return (
            f"{len(self.desconocidas)} estación(es) del archivo sin coordenada en "
            f"estaciones_tiepre.yaml, descartadas: {detalle}. "
            "Regenerar con `uv run python -m sources.tiepre.construir_estaciones`."
        )

    # ------------------------------------------------------------------ dry-run

    @staticmethod
    def _imprimir_dry_run(doc: DocumentoCrudo, filas: list[tuple]) -> None:
        meta = doc.metadatos or {}
        momentos = sorted(f[I_MEDIDO] for f in filas)
        con_visibilidad = [f for f in filas if f[I_VISIBILIDAD] is not None]
        print(
            f"\n[dry-run] weather_samples archivo={meta.get('archivo')} "
            f"estaciones={len(filas)} con_visibilidad={len(con_visibilidad)}"
        )
        if momentos:
            print(f"  rango medido_en: {momentos[0].isoformat()} .. {momentos[-1].isoformat()}")
        cabecera = ("estacion", "medido_en", "visib_m", "temp_c", "viento_kmh", "estado_tiempo")
        print("  " + " ".join(str(c)[:22].ljust(22) for c in cabecera))
        # Se muestran primero las de peor visibilidad: son las que importan.
        peores = sorted(con_visibilidad, key=lambda f: f[I_VISIBILIDAD])[:8]
        for fila in peores or filas[:8]:
            columnas = (
                fila[I_ESTACION], fila[I_MEDIDO].isoformat(), fila[I_VISIBILIDAD],
                fila[I_TEMPERATURA], fila[I_VIENTO], fila[I_ESTADO],
            )
            print("  " + " ".join(str(c)[:22].ljust(22) for c in columnas))
        if len(filas) > 8:
            print(f"  ... {len(filas) - 8} filas más (no se escriben en dry-run)")


__all__ = ["FuenteTiepre", "Medicion", "cargar_estaciones", "FUENTE_SERIE"]
