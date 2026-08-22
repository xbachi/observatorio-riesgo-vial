"""¿Acierta la señal del motor? Verificación contra pluviómetros reales.

QUÉ CONTESTA, Y QUÉ NO
======================
Contesta si las **señales del motor** aciertan: cuando emitió `clima_lluvia` sobre
un tramo, ¿el pluviómetro más cercano midió después lo que la señal implicaba?

Esto es el **segundo eslabón de la cadena causal**, después de verificar si el
pronóstico (el insumo) acierta. Si las señales no aportan información sobre lo que
pasa en el terreno, el backtest del motor es inútil igual.

CONTRA QUÉ SE COMPARA
=====================
Contra `weather_samples` de estación real (`estacion IS NOT NULL`) en la misma
ventana temporal en que se emitió la amenaza: si el motor dijo WATCH en una ventana
de 12 h, se mide si el pluviómetro más cercano midió en ese período lo que
`clima_lluvia` implicaba.

LA MÉTRICA: POD/FAR/CSI POR REGIÓN
===================================
- **POD** — de las veces que el pluviómetro midió por encima del umbral,
  cuántas el motor había emitido `clima_lluvia` por encima. Es el recall del motor.
- **FAR** — de las veces que el motor emitió la señal, cuántas no tuvieron
  respaldo de medición. Falsa alarma del motor.
- **CSI** — aciertos / (aciertos + fallos + falsas alarmas).

Los resultados se publican **por región SMN**, porque los umbrales de lluvia del
SMN fuera de Patagonia son percentil climatológico, no calibrados contra impacto:
promediar regiones distintas oculta exactamente lo que se quiere medir.

MÍNIMOS
=======
Se publica con `suficiente=False` por debajo de 30 pares observados donde el
pluviómetro superó el umbral. Bajo ese n, las tasas son episodios sueltos, no
estadística.

LIMITACIONES CONOCIDAS
======================
- Cada tramo tiene geometría; cada `weather_sample` es un punto. El "pluviómetro
  más cercano" puede estar 10+ km lejos. Esto es ruido pero mejora con más
  estaciones.
- Los umbrales de `clima_lluvia` se apilan en `reglas_probabilidad.yaml` y no
  son los oficiales del SMN: son lo que el motor eligió emitir. Sin calibración
  previa, un umbral puede no ser comparable a nada conocido.
- La ventana de `amenazas` es 6/12/24/72/168 h según la llamada; la ventana de
  medición es la de `weather_samples` (típicamente 1 h). El acumulado sobre la
  ventana de la amenaza puede incluir horas con datos de distintas estaciones si
  falta cobertura.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import yaml

from sources.pronostico_pasado.verificacion import (
    CASOS_MINIMOS,
    Tabla,
)
from core.db import obtener_conexion

log = logging.getLogger(__name__)

DIR_CONFIG = Path(__file__).resolve().parents[1] / "config"
RUTA_ZONAS_SMN = DIR_CONFIG / "zonas_smn.yaml"

# Umbral por defecto para `clima_lluvia`, en mm/ventana. El valor real depende
# de la región y la ventana en `reglas_probabilidad.yaml`, pero un default
# conservador es 10 mm como piso general.
UMBRAL_MM = 10.0

#: Radio para buscar la estación que verifica, en metros. NO es `radio_geom_m`
#: (2.000 m): ese es para geometrías de EVENTO, donde arriba de 2 km
#: `ST_DWithin` empieza a agarrar la ruta paralela. Una estación meteorológica
#: es otra cosa y la red es rala: a 2 km sólo 1.069 de 20.345 tramos tienen
#: pluviómetro, contra 7.071 a 25 km (medido 2026-08-22). El motor ya usa 25 km
#: para estaciones (`matching.radio_visibilidad_m`) y acá se usa el mismo
#: criterio, para no medir "dónde hay instrumento" en vez de "si la señal
#: acierta".
RADIO_ESTACION_M = 25_000


class SinZonasSMN(ValueError):
    """Falta el catálogo de zonas SMN para regionalizar."""


def cargar_regiones_smn() -> dict[str, str]:
    """Lee `zonas_smn.yaml` y devuelve {nombre_zona: codigo_region}."""
    try:
        with open(RUTA_ZONAS_SMN) as f:
            zonas = yaml.safe_load(f) or {}
        return {
            zona.get("nombre"): zona.get("region_smn")
            for zona in (zonas.get("zonas") or [])
            if zona.get("nombre") and zona.get("region_smn")
        }
    except FileNotFoundError:
        raise SinZonasSMN(f"No existe {RUTA_ZONAS_SMN}") from None


def region_del_tramo(tramo_id: int, con) -> str | None:
    """Lee la zona_smn del tramo y mapea a región SMN."""
    with con.cursor() as cur:
        cur.execute("""
            SELECT zona_smn FROM red_vial WHERE id = %s
        """, (tramo_id,))
        fila = cur.fetchone()
        if not fila or not fila[0]:
            return None
    zonas = cargar_regiones_smn()
    return zonas.get(fila[0])


@dataclass
class Resultado:
    """Resultado de la verificación de una señal sobre un rango."""
    desde: datetime | None = None
    hasta: datetime | None = None
    umbral_mm: float = UMBRAL_MM
    senal: str = ""
    ventana_horas: int = 12
    pares: int = 0
    # {region: Tabla}; Tabla es el mismo tipo que en verificacion_pronostico
    por_region: dict[str, Tabla] = field(default_factory=dict)

    @property
    def suficiente(self) -> bool:
        return any(t.suficiente for t in self.por_region.values())

    @property
    def motivos(self) -> list[str]:
        """Vocabulario cerrado de por qué no se puede publicar un número."""
        if self.pares == 0:
            return ["sin_pares"]
        if not self.por_region:
            return ["sin_regiones"]
        # Si llegamos acá, al menos hay una tabla. Chequear si alguna región tiene
        # suficientes observaciones. Si ninguna tiene, la métrica no es calculable.
        if not self.suficiente:
            return ["todos_n_insuficiente"]
        return []


SQL_CLIMA_LLUVIA = """
-- Amenazas que llevaron `clima_lluvia` en la ventana pedida, con geometría del tramo.
WITH amenaza_lluvia AS (
    SELECT
        a.id,
        a.tramo_id,
        a.desde,
        a.hasta,
        a.ventana_horas,
        rv.geom::geography AS geom_tramo,
        -- Extraer detalles de `clima_lluvia` del array JSONB.
        (d->>'precipitacion_mm')::float AS mm_pronosticado,
        (d->>'umbral_aplicado_mm')::float AS umbral_mm,
        (d->>'zona_smn') AS zona_smn_dato
    FROM amenazas a
    JOIN red_vial rv ON rv.id = a.tramo_id
    CROSS JOIN jsonb_array_elements((a.senales->'lluvia'->'detalles')::jsonb) d
    WHERE a.ventana_horas = %(ventana_horas)s
      AND a.calculado_en >= %(desde)s
      AND a.calculado_en < %(hasta)s
      AND d->>'senal' = 'clima_lluvia'
),
-- Mapeo a región SMN vía zona_smn.
amenaza_region AS (
    SELECT
        al.id,
        al.tramo_id,
        al.desde,
        al.hasta,
        al.geom_tramo,
        al.mm_pronosticado,
        al.umbral_mm,
        COALESCE(zs.region, 'desconocida') AS region_smn
    FROM amenaza_lluvia al
    LEFT JOIN zonas_smn zs ON zs.nombre = al.zona_smn_dato
),
-- Estación más cercana por amenaza.
estaciones_cercanas AS (
    SELECT DISTINCT ON (ar.id)
        ar.id AS amenaza_id,
        w.estacion
    FROM amenaza_region ar
    JOIN weather_samples w
      ON w.estacion IS NOT NULL
       AND NOT w.es_pronostico
       AND w.precipitacion_mm IS NOT NULL
       AND w.fuente IN ('ina-pluviometro', 'ina-pluviometro-diario', 'ohmc')
       AND w.medido_en >= ar.desde
       AND w.medido_en <= ar.hasta
       AND ST_DWithin(
         ar.geom_tramo,
         ST_SetSRID(ST_MakePoint(w.lon_r, w.lat_r), 4326)::geography,
         -- Radio de ESTACION, no de evento. Los 2.000 m de `radio_geom_m` son
         -- para geometrias de evento (arriba de eso `ST_DWithin` agarra la ruta
         -- paralela); una estacion meteorologica es otra cosa y la red es rala.
         -- El motor usa 25 km para estaciones (`radio_visibilidad_m`), y a 2 km
         -- solo 1.069 de 20.345 tramos tienen pluviometro contra 7.071 a 25 km
         -- (medido 2026-08-22). Con 2.000 m esto no mide la senal: mide donde
         -- hay instrumento.
         %(radio_estacion_m)s
       )
    ORDER BY ar.id, ST_Distance(ar.geom_tramo, ST_SetSRID(ST_MakePoint(w.lon_r, w.lat_r), 4326)::geography)
),
-- Acumular lluvia observada por ventana de amenaza.
lluvia_observada AS (
    -- ⛔ INNER JOIN, NO `LEFT JOIN` + `COALESCE(..., 0)`.
    --
    -- Esa version se escribio primero y dio un resultado que parecia un
    -- hallazgo devastador: 158 pares, lluvia observada 0 en las TRES regiones,
    -- o sea falsas alarmas en TODOS los casos. Era un artefacto. Con un
    -- `LEFT JOIN` una amenaza SIN estacion cerca cae en el `COALESCE` y queda
    -- como "se midieron 0 mm", que se lee EXACTAMENTE igual que "la senal no
    -- acerto". Medido el 2026-08-22: de 1.231 amenazas con `clima_lluvia` en
    -- la ventana, solo 86 de cada 1.231 tenian pluviometro a 2 km. Las otras
    -- 1.145 entraban como falsa alarma sin que nadie hubiera medido nada.
    --
    -- Es la regla cardinal del proyecto aplicada a esta tabla: LA AUSENCIA DE
    -- MEDICION NO ES UN CERO. Un par sin instrumento no existe; no es un fallo
    -- de la senal. Si eso deja pocos pares, el resultado correcto es negarse a
    -- publicar (`todos_n_insuficiente`), no llenar el hueco con ceros.
    SELECT
        ar.id AS amenaza_id,
        sum(w.precipitacion_mm) AS mm_observado
    FROM amenaza_region ar
    JOIN estaciones_cercanas ec ON ec.amenaza_id = ar.id
    JOIN weather_samples w
      ON w.estacion = ec.estacion
       AND w.medido_en >= ar.desde
       AND w.medido_en <= ar.hasta
    GROUP BY ar.id
    HAVING sum(w.precipitacion_mm) IS NOT NULL
)
SELECT
    ar.id AS amenaza_id,
    ar.region_smn,
    ar.mm_pronosticado,
    ar.umbral_mm,
    lo.mm_observado
FROM amenaza_region ar
JOIN lluvia_observada lo ON lo.amenaza_id = ar.id
WHERE ar.umbral_mm IS NOT NULL
"""


def verificar(
    desde: datetime,
    hasta: datetime,
    *,
    umbral_mm: float = UMBRAL_MM,
    ventana_horas: int = 12,
    senal: str = "clima_lluvia",
    radio_estacion_m: int = RADIO_ESTACION_M,
) -> Resultado:
    """Compara la emisión de `senal` del motor contra pluviómetros reales.

    Args:
        desde: Inicio del rango de amenazas a verificar.
        hasta: Fin del rango (exclusivo).
        umbral_mm: Umbral en mm de lluvia acumulada para considerar "lluvia".
        ventana_horas: Duración de la ventana de amenazas (6, 12, 24, 72, 168).
        senal: Nombre de la señal dentro del fenómeno `lluvia`.

    Devuelve:
        Resultado con POD/FAR/CSI por región SMN, o motivo de no calculabilidad.
    """
    if senal != "clima_lluvia":
        raise ValueError(
            "Por ahora solo se verifica `clima_lluvia`. "
            f"Pediste: {senal}"
        )

    res = Resultado(
        desde=desde,
        hasta=hasta,
        umbral_mm=umbral_mm,
        senal=senal,
        ventana_horas=ventana_horas,
    )
    por_region: dict[str, Tabla] = {}

    with obtener_conexion() as con:
        with con.cursor() as cur:
            # NO se sube `statement_timeout`. La version anterior lo llevaba a
            # 300 s, y el proyecto tiene UNA sola excepcion legitima a los 30 s
            # (`probabilidad.reconstruir_match`). Subirlo tapa una consulta
            # lenta en vez de arreglarla, y una verificacion que tarda cinco
            # minutos no se corre nunca. Si no entra, se acota el rango y se
            # dice; el bloqueo es un resultado valido.
            cur.execute(SQL_CLIMA_LLUVIA, {
                "desde": desde,
                "hasta": hasta,
                "ventana_horas": ventana_horas,
                "radio_estacion_m": radio_estacion_m,
            })

            for fila in cur.fetchall():
                res.pares += 1
                region = fila["region_smn"]
                mm_pron = float(fila["mm_pronosticado"] or 0)
                umbral_real = float(fila["umbral_mm"] or umbral_mm)
                mm_obs = float(fila["mm_observado"] or 0)

                t = por_region.setdefault(region, Tabla(dias_de_anticipo=0))
                t.n += 1

                # Clasificar como acierto/fallo/falsa alarma.
                pron_supera = mm_pron >= umbral_real
                obs_supera = mm_obs >= umbral_real

                if pron_supera and obs_supera:
                    t.aciertos += 1
                elif pron_supera:
                    t.falsas_alarmas += 1
                elif obs_supera:
                    t.fallos += 1
                else:
                    t.correctos += 1

    res.por_region = por_region
    return res


def motivo_legible(motivo: str) -> str:
    """Glosa legible de un motivo de no calculabilidad."""
    glosa = {
        "sin_pares":
            "no hay pares comparables en el rango (falta backfill de amenazas "
            "o weather_samples)",
        "sin_regiones":
            "ningún par coincide con una región SMN declarada",
        "todos_n_insuficiente":
            f"en todas las regiones hay menos de {CASOS_MINIMOS} pares donde "
            "llovió: los números describen episodios, no tasas",
    }
    return glosa.get(motivo, f"razón desconocida: {motivo}")


__all__ = [
    "CASOS_MINIMOS",
    "UMBRAL_MM",
    "Resultado",
    "Tabla",
    "motivo_legible",
    "verificar",
]
