"""Cobertura de cada corrida y cambios de evidencia material."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta


def _rangos(ids) -> str:
    """Representación nativa de int8multirange, compacta para tramos contiguos."""
    rangos: list[str] = []
    inicio = ultimo = None
    for valor in sorted(set(ids)):
        if ultimo is not None and valor != ultimo + 1:
            rangos.append(f"[{inicio},{ultimo+1})")
            inicio = None
        if inicio is None:
            inicio = valor
        ultimo = valor
    if ultimo is not None:
        rangos.append(f"[{inicio},{ultimo+1})")
    return "{" + ",".join(rangos) + "}"


def registrar_ventana(cur, ventana: int, ahora: datetime, candidatos, resultados, clima,
                      datos: dict, resumen: dict, cfg: dict) -> None:
    """En la misma transacción del cálculo, incluso con cero escrituras."""
    rangos = [
        _rangos(candidatos),
        _rangos(resultados),
        _rangos(clima),
        _rangos(t for t, f in clima.items()
                if (f.get("cobertura_clima") or {}).get("incompleta") is False),
    ]
    huella = hashlib.sha256("|".join(rangos).encode()).hexdigest()
    cur.execute(
        """INSERT INTO motor_alcances(huella,evaluados,con_resultado,con_clima,clima_completo)
           VALUES (%s,%s::int8multirange,%s::int8multirange,%s::int8multirange,%s::int8multirange)
           ON CONFLICT (huella) DO NOTHING""",
        (huella, *rangos),
    )
    minutos = max(1, int((cfg.get("retencion") or {}).get("vigencia_motor_minutos", 90)))
    limite = ahora + min(timedelta(hours=ventana), timedelta(minutes=minutos))
    cur.execute(
        """INSERT INTO motor_ventanas(ventana_horas,evaluado_en,vigente_hasta,
               version_reglas,hash_reglas,alcance,tramos_evaluados,con_resultado,
               escrituras,retiradas)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (ventana_horas,evaluado_en) DO NOTHING""",
        (ventana, ahora, limite, resumen["version_reglas"], resumen["hash_reglas"],
         huella, len(candidatos), len(resultados), datos["escritas"], datos["cerradas_por_ausencia"]),
    )


# No incluir antigüedad, distancia temporal ni puntajes que varían al correr
# el reloj. El umbral del motor ya determina cuándo el puntaje cambió bastante.
_CAMPOS = (
    "tipo", "estado", "fuentes", "raw_document_id", "revisado_en", "ocurrido_desde",
    "ocurrido_hasta", "metodo_match", "nivel", "medido_en", "emitido_en", "pico_en",
    "valido_en", "estacion", "id_externo", "serie_id", "punto", "fecha", "codigo",
    "visibilidad_m", "precipitacion_mm", "nieve_cm", "rafaga_kmh", "registro_m",
    "nivel_cm", "caudal_max_m3s", "viento_kmh", "umbral_aplicado_mm", "nivel_smn",
)


def huella_evidencia(amenaza) -> str | None:
    """Si cambia el parte o el sensor, el experto debe poder abrir el nuevo."""
    aportes = [
        (a.senal, a.fenomeno, a.rol, a.event_id, a.observation_id,
         {k: a.detalle[k] for k in _CAMPOS if k in a.detalle})
        for a in (*amenaza.aportes, *amenaza.lecturas)
        if a.event_id is not None or (
            a.senal != "tasa_base" and (amenaza.estado != "INFO" or a.senal.startswith("clima_"))
        )
    ]
    # La observación que justifica quitar el límite de un puente puede ser
    # distinta de la última observación que se usó para puntuar el evento.
    for nombre, grupo in (amenaza.senales or {}).items():
        for m in grupo.get("moduladores", []) if isinstance(grupo, dict) else []:
            if m.get("modulador") == "puente":
                aportes.append(("puente", nombre, m.get("aplicado"), m.get("confirmacion")))
    if not aportes:
        return None
    cobertura = (amenaza.procedencia or {}).get("cobertura") or {}
    evidencia = (
        amenaza.forzada_por_cierre, amenaza.exposicion, amenaza.vulnerabilidad,
        sorted(json.dumps(ap, sort_keys=True, default=str) for ap in aportes),
        cobertura.get("fuentes_evaluadas"), cobertura.get("clima"),
        sorted((f["clave"], f["motivo"]) for f in cobertura.get("fuentes") or []),
    )
    return hashlib.blake2b(json.dumps(evidencia, default=str, sort_keys=True).encode(), digest_size=16).hexdigest()
