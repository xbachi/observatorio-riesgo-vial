"""Fuente `ohmc`: estaciones meteorológicas del Observatorio Hidro-Meteorológico
de Córdoba.

Ver FUENTE.md para el relevamiento del endpoint, las 40 variables que publica y
por qué es la primera fuente que se abre después de la Mesa del 19/08/2026.

Es MEDICIÓN, no hecho reportado — la misma decisión de diseño que `tiepre`,
`clima` y `ana`: `extraer()` devuelve siempre `[]` y las filas se escriben en
`weather_samples` desde `persistir_extra(cur, doc)`. En dry-run el runner pasa
`cur=None` y acá sólo se imprime lo que se escribiría.

Alcance: sólo meteorología
--------------------------
De las 40 variables sólo entran las que `weather_samples` ya modela. Las 94
estaciones de nivel del agua, 42 de embalses, 34 de caudal y 59 de napa NO se
ingieren: su tabla sería `niveles_rio`, y el OHMC no publica niveles de
alerta/evacuación, así que una estación sin umbral es una estación muda.
Tampoco entra el FWI ni sus subíndices: ya existe `sources/fwi` sobre
`indices_peligro_fuego`, y cruzarlos es una fase aparte.

Dedup contra el SMN
-------------------
40 estaciones tienen `owner_nombre == "SMN"` y 32 de las 471 están a menos de
5 km de una posición que ya guardamos como `smn-tiepre`. Se excluyen por dueño,
y gana `smn-tiepre`. Ingerirlas sería contar dos veces el mismo sensor y darle a
un tramo una "corroboración entre fuentes independientes" que no existe —
exactamente lo que `core/confianza.py` premia con +0,15. Las estaciones
cercanas de OTRO dueño sí entran: un sensor distinto no es un duplicado.

`emitido_en = medido_en + 10 min`
---------------------------------
`weather_samples.es_pronostico` es una columna GENERADA, `medido_en >=
emitido_en`. El OHMC devuelve `referencia_en` SIEMPRE igual a `valida_en` (6.348
de 6.348 mediciones, `plazo_horas: 0`), así que usar `referencia_en` como
`emitido_en` marcaría como PRONÓSTICO el 100 % de las filas — que es lo
contrario de lo que son: dato medido con un instrumento en tierra. Es la misma
trampa que documenta `sources/tiepre/fuente.py`, y se resuelve igual: la
medición válida a la hora H se considera emitida a H + la cadencia de la red.

Hace dos cosas a la vez:

  * `medido_en < emitido_en` siempre ⇒ `es_pronostico = false` siempre.
  * la clave queda determinada por el DATO y no por el momento en que se bajó,
    así que las corridas del día que ven la misma medición escriben la misma
    fila. Sin esto, una estación pegada en una hora vieja (pasa: hay estaciones
    cuya última medición es de 2024) generaría una fila nueva por corrida.

`capturado_en` conserva cuándo se bajó realmente, así que no se pierde la
auditoría.

Huecos
------
334 de las 471 estaciones vienen con `presenta_huecos_actualizacion: true`. Se
ingieren igual y no se interpola nada: una estación que no reportó no es una
estación que midió cero.
"""

from __future__ import annotations

import json
import logging
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Iterable

from core.geoservicios import serializar_estable
from core.http import cliente
from core.modelos import Observacion
from core.runner import SQL_CAPTURADO_EN, DocumentoCrudo, FuenteBase

log = logging.getLogger(__name__)

URL_BASE = "https://estaciones-fe.ohmc.ar/api/v1/public"
URL_MAPA = f"{URL_BASE}/mapa"
# El catálogo son 471 estaciones: un solo pedido las trae todas. Si alguna vez
# creciera por encima de esto, `_verificar_pagina` lo grita en la nota de la
# corrida en vez de ingerir la mitad en silencio.
PAGE_SIZE = 2000

# Ver el docstring del módulo. Es la cadencia REAL de la red (confirmada por los
# timestamps: :30, :40), no un número heredado de otra fuente.
CADENCIA = timedelta(minutes=10)

# Valor de `weather_samples.fuente`: de qué SERIE viene la fila.
FUENTE_SERIE = "ohmc"

# Dueño cuyas estaciones NO se ingieren, para no duplicar `smn-tiepre`.
OWNER_EXCLUIDO = "SMN"

# `variable_nombre` → columna de `weather_samples`. El mapeo es por NOMBRE y no
# por `variable_id`: ese id es por estación (la temperatura de la estación 2 es
# la variable 1 y la de la estación 3 es la 2), no un id de tipo de variable.
# Lo que no está acá no se ingiere: presión, radiación, batería, punto de rocío,
# FWI y sus subíndices, nivel/caudal/embalse/napa. Ninguna de esas tiene columna
# en `weather_samples`, y meterlas obligaría a decidir cosas que este alcance no
# decide.
VARIABLES = {
    "Precipitacion": "precipitacion_mm",
    "Temperatura @2m": "temperatura_c",
    "Velocidad del Viento Media @2m": "viento_kmh",
    "Velocidad del Viento Máxima (ráfagas) @2m": "rafaga_kmh",
}

# `Precipitacion` es el INCREMENTO del intervalo, no un acumulador corrido:
# verificado contra `/mediciones` (estación 2, 01→06/08/2026), donde los únicos
# valores no nulos son tres tildes de 0,2 mm sueltos. Importa porque
# `core/probabilidad.py` hace `sum(precipitacion_mm)` sobre la ventana: un
# acumulador diario se sumaría 144 veces por día. La variable "Precipitación
# 0-23:59 ARG" (19 estaciones) SÍ es un acumulado y por eso queda afuera.

COLUMNAS = ("precipitacion_mm", "temperatura_c", "viento_kmh", "rafaga_kmh")

SQL_UPSERT = f"""
INSERT INTO weather_samples (
    lat, lon, medido_en, emitido_en,
    precipitacion_mm, temperatura_c, viento_kmh, rafaga_kmh,
    estacion, fuente, capturado_en
) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, {SQL_CAPTURADO_EN})
ON CONFLICT (fuente, lat_r, lon_r, medido_en, emitido_en) DO UPDATE SET
    precipitacion_mm = EXCLUDED.precipitacion_mm,
    temperatura_c    = EXCLUDED.temperatura_c,
    viento_kmh       = EXCLUDED.viento_kmh,
    rafaga_kmh       = EXCLUDED.rafaga_kmh,
    capturado_en     = EXCLUDED.capturado_en
RETURNING (xmax = 0) AS insertada
"""

# Posiciones dentro de la tupla que arma `filas()`, con nombre para que agregar
# una columna no obligue a cazar índices mágicos.
I_LAT, I_LON, I_MEDIDO, I_EMITIDO = 0, 1, 2, 3
I_PRECIPITACION, I_TEMPERATURA, I_VIENTO, I_RAFAGA, I_ESTACION = 4, 5, 6, 7, 8


def _instante(texto: str | None) -> datetime | None:
    """ISO-8601 con `Z` → `datetime` con tzinfo. `None` si no se puede leer.

    Nunca cae a `now()`: una medición sin hora propia no tiene dónde ir en una
    tabla cuya clave es la hora del dato.
    """
    if not texto:
        return None
    try:
        momento = datetime.fromisoformat(str(texto).replace("Z", "+00:00"))
    except ValueError:
        return None
    return momento if momento.tzinfo else momento.replace(tzinfo=timezone.utc)


class FuenteOhmc(FuenteBase):
    """Un `DocumentoCrudo` por corrida; sin observaciones, sólo `weather_samples`."""

    clave = "ohmc"
    # El catálogo es uno solo y nacional (403 de 471 en Córdoba, el resto
    # sueltas): no depende del corredor.
    itera_corredores = False
    # Serie con upsert idempotente por clave natural: un reproceso tiene que
    # reescribirla. No cierra ni muta ningún evento.
    persistir_extra_en_reproceso = True
    # Una capa de estado que vuelve idéntica sigue diciendo lo mismo.
    repetido_reafirma = True
    version_parser = "1"

    def __init__(self) -> None:
        # Variables que la fuente publica y este alcance no mapea. Se juntan
        # para la `nota()`: es cómo nos enteramos de que el OHMC sumó una
        # variable, en vez de descartarla en silencio para siempre.
        self.no_mapeadas: Counter[str] = Counter()
        self.excluidas_smn = 0
        self.no_publicadas = 0
        self.truncado = False

    # ---------------------------------------------------------------- descarga

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        if corredor:
            log.info("ohmc: el catálogo es único, se ignora --corredor %s", corredor)
        with cliente(self.clave) as http:
            respuesta = http.get(URL_MAPA, params={"page_size": PAGE_SIZE})
            respuesta.raise_for_status()
            payload = respuesta.json()

        estaciones = payload.get("data") or []
        declaradas = payload.get("count")
        if isinstance(declaradas, int) and declaradas > len(estaciones):
            self.truncado = True
            log.warning(
                "ohmc: la API declara %d estaciones y devolvió %d (page_size=%d)",
                declaradas, len(estaciones), PAGE_SIZE,
            )

        # `serializar_estable` es lo que hace que dos descargas idénticas den el
        # MISMO hash: la API no garantiza el orden de las filas ni el de las
        # claves, y sin orden estable `repetido_reafirma` no sirve de nada (caso
        # `rutas_ra`, 68 h "sin novedad" con 25 cortes reales activos).
        # Se serializa SÓLO la lista de estaciones, sin el `updated_at` del
        # sobre: ese campo cambia cada 10 minutos aunque no haya cambiado un
        # solo valor, y arrastrarlo al hash convertiría todo snapshot repetido
        # en un crudo nuevo. Va a `metadatos`, donde no afecta la identidad.
        texto = serializar_estable(
            {"features": estaciones},
            clave=lambda e: e.get("uid"),
            solo_features=True,
        )
        yield DocumentoCrudo(
            url=f"{URL_MAPA}?page_size={PAGE_SIZE}",
            contenido_texto=texto,
            content_type="application/json",
            metadatos={
                "updated_at": payload.get("updated_at"),
                "count": declaradas,
                "estaciones": len(estaciones),
            },
        )

    # -------------------------------------------------------------- extracción

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        """No genera observaciones ni eventos: va a `weather_samples`.

        Una ráfaga de 90 km/h medida en una estación NO es "un corte de ruta":
        es una condición. Convertirla en evento acá inventaría un hecho que
        nadie reportó y ensuciaría la tasa de anticipación. Que esa ráfaga sobre
        un tramo valga como confirmación es una decisión del motor de
        probabilidad, y ahí es donde tiene que estar.
        """
        return []

    # ----------------------------------------------------------- persistencia

    def filas(self, doc: DocumentoCrudo) -> list[tuple]:
        """Aplana el catálogo a filas listas para el upsert.

        Una estación puede publicar sus variables con `valida_en` distintos
        (cada sensor tiene su propio último dato), así que se agrupa por
        instante: cada `medido_en` distinto es una fila propia, no un promedio.
        """
        estaciones = json.loads(doc.contenido_texto or "[]")
        filas: list[tuple] = []
        vistas: set[tuple] = set()

        for estacion in estaciones:
            if (estacion.get("owner_nombre") or "").strip() == OWNER_EXCLUIDO:
                self.excluidas_smn += 1
                continue
            # `operativa` no se exige: una estación marcada fuera de servicio
            # que igual publicó una medición con hora propia sigue siendo una
            # medición. Lo que sí se respeta es la voluntad de la fuente sobre
            # qué es público (`publica`/`visible`), que es lo que declara el
            # bloque `filters` de la propia API.
            if not (estacion.get("publica") and estacion.get("visible")):
                self.no_publicadas += 1
                continue

            coordenadas = (estacion.get("geom") or {}).get("coordinates") or []
            if len(coordenadas) < 2:
                continue
            lon, lat = float(coordenadas[0]), float(coordenadas[1])
            # `uid` y no `station_id`: es el identificador estable de la fuente.
            nombre_estacion = estacion.get("uid") or str(estacion.get("station_id") or "")

            # {medido_en: {columna: valor}}
            por_instante: dict[datetime, dict[str, float]] = {}
            for medicion in estacion.get("latest_measurements") or []:
                variable = medicion.get("variable_nombre")
                columna = VARIABLES.get(variable)
                if columna is None:
                    self.no_mapeadas[variable] += 1
                    continue
                valor = medicion.get("valor")
                # `None` no se escribe: la ausencia de una medición no es un
                # cero. `tipo_valor` distinto de escalar tampoco entra.
                if valor is None or medicion.get("tipo_valor") != "escalar":
                    continue
                medido_en = _instante(medicion.get("valida_en"))
                if medido_en is None:
                    continue
                por_instante.setdefault(medido_en, {})[columna] = float(valor)

            for medido_en, valores in sorted(por_instante.items()):
                emitido_en = medido_en + CADENCIA
                # Dos estaciones distintas pueden compartir posición redondeada
                # a 4 decimales (hay un par así en el catálogo). Dos INSERT con
                # la misma clave dentro de la MISMA transacción rompen el ON
                # CONFLICT ("cannot affect row a second time"). Se queda la
                # primera, como en `tiepre`.
                clave = (round(lat, 4), round(lon, 4), medido_en, emitido_en)
                if clave in vistas:
                    log.warning(
                        "ohmc: %s comparte posición y hora con otra estación, se saltea",
                        nombre_estacion,
                    )
                    continue
                vistas.add(clave)
                filas.append((
                    lat, lon, medido_en, emitido_en,
                    valores.get("precipitacion_mm"), valores.get("temperatura_c"),
                    valores.get("viento_kmh"), valores.get("rafaga_kmh"),
                    nombre_estacion, FUENTE_SERIE,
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
            "ohmc -> %d filas de %d estaciones (%d nuevas), %d excluidas por SMN",
            len(filas), len({f[I_ESTACION] for f in filas}), insertadas,
            self.excluidas_smn,
        )
        return {"encontrados": len(filas), "nuevos": insertadas}

    def nota(self) -> str | None:
        partes: list[str] = []
        if self.truncado:
            partes.append(
                f"la API declaró más estaciones de las que devolvió con "
                f"page_size={PAGE_SIZE}: subirlo antes de confiar en la cobertura"
            )
        if self.no_mapeadas:
            detalle = ", ".join(f"{n} ({c})" for n, c in self.no_mapeadas.most_common(8))
            partes.append(
                f"{len(self.no_mapeadas)} variable(s) publicadas que este alcance no "
                f"mapea (nivel/caudal/napa y FWI son decisiones tomadas, ver "
                f"FUENTE.md; una variable nueva no lo es): {detalle}"
            )
        return ". ".join(partes) or None

    # ------------------------------------------------------------------ dry-run

    def _imprimir_dry_run(self, doc: DocumentoCrudo, filas: list[tuple]) -> None:
        meta = doc.metadatos or {}
        momentos = sorted(f[I_MEDIDO] for f in filas)
        print(
            f"\n[dry-run] weather_samples fuente={FUENTE_SERIE} "
            f"updated_at={meta.get('updated_at')} "
            f"estaciones_bajadas={meta.get('estaciones')} "
            f"excluidas_smn={self.excluidas_smn} no_publicadas={self.no_publicadas} "
            f"filas={len(filas)} estaciones_con_dato={len({f[I_ESTACION] for f in filas})}"
        )
        if momentos:
            print(f"  rango medido_en: {momentos[0].isoformat()} .. {momentos[-1].isoformat()}")
        for columna, indice in zip(COLUMNAS, (I_PRECIPITACION, I_TEMPERATURA, I_VIENTO, I_RAFAGA)):
            print(f"  {columna}: {sum(1 for f in filas if f[indice] is not None)} filas con dato")
        cabecera = ("estacion", "medido_en", "emitido_en", "pp_mm", "temp_c", "viento", "rafaga")
        print("  " + " ".join(str(c)[:20].ljust(20) for c in cabecera))
        # Se muestran primero las mediciones más frescas: son las que importan.
        for fila in sorted(filas, key=lambda f: f[I_MEDIDO], reverse=True)[:8]:
            columnas = (
                fila[I_ESTACION], fila[I_MEDIDO].isoformat(), fila[I_EMITIDO].isoformat(),
                fila[I_PRECIPITACION], fila[I_TEMPERATURA], fila[I_VIENTO], fila[I_RAFAGA],
            )
            print("  " + " ".join(str(c)[:20].ljust(20) for c in columnas))
        if len(filas) > 8:
            print(f"  ... {len(filas) - 8} filas más (no se escriben en dry-run)")


__all__ = ["FuenteOhmc", "FUENTE_SERIE", "VARIABLES", "CADENCIA"]
