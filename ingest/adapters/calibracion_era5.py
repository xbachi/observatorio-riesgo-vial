"""
Calibración de umbrales meteorológicos contra eventos históricos.

Descarga ERA5 de Open-Meteo para puntos con eventos registrados,
extrae ventanas antecedentes (T-10 a T+2) y grupo de control
(mismo mes-año sin evento), y calcula umbrales candidatos por ROC/PR.

Restricción de cuota: máximo 300 llamadas por piloto.
"""

import json
import csv
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

import httpx
import numpy as np
from pydantic import BaseModel

from core.db import conexion
from core.http import cliente
from core.cuotas import sumar_llamadas


class EventoVentana(BaseModel):
    """Evento con su ventana antecedente."""
    evento_id: int
    departamento: str
    fecha_evento: str  # YYYY-MM-DD
    lat: float
    lon: float
    nivel1: str
    tipo: str
    precip_24h_antes: Optional[float] = None  # mm
    precip_72h_antes: Optional[float] = None
    precip_7d_antes: Optional[float] = None
    viento_max_48h: Optional[float] = None  # km/h
    temp_min_48h: Optional[float] = None  # °C
    nieve_24h: Optional[float] = None  # cm


class ControlDia(BaseModel):
    """Día de control (mismo mes-año, sin evento)."""
    departamento: str
    fecha: str  # YYYY-MM-DD
    lat: float
    lon: float
    precip_24h_antes: Optional[float] = None
    precip_72h_antes: Optional[float] = None
    precip_7d_antes: Optional[float] = None
    viento_max_48h: Optional[float] = None
    temp_min_48h: Optional[float] = None
    nieve_24h: Optional[float] = None


def descargar_era5_multipunto(
    puntos: list[dict],
    fecha_desde: str,  # YYYY-MM-DD
    fecha_hasta: str,
    dry_run: bool = False,
) -> dict:
    """
    Descarga datos diarios de ERA5 para múltiples puntos.

    Retorna dict {(lat, lon): {fecha: {variable: valor}}}
    """
    print(f"[ERA5] Descargando {len(puntos)} puntos para {fecha_desde}..{fecha_hasta}")

    # Construir URL multipunto
    lats = ",".join(str(p["lat"]) for p in puntos)
    lons = ",".join(str(p["lon"]) for p in puntos)

    url = "https://archive-api.open-meteo.com/v1/archive"
    params = {
        "latitude": lats,
        "longitude": lons,
        "start_date": fecha_desde,
        "end_date": fecha_hasta,
        "daily": "precipitation_sum,windspeed_10m_max,temperature_2m_min,snowfall_sum",
        "timezone": "America/Argentina/Buenos_Aires",
        "models": "era5",
        "temperature_unit": "celsius",
        "windspeed_unit": "kmh",
        "precipitation_unit": "mm",
    }

    if dry_run:
        print(f"  [DRY-RUN] GET {url}")
        print(f"  Params: {params}")
        return {}

    # Llamada con reintento
    c = cliente("era5")
    resp = c.get(url, params=params, timeout=30.0)
    # La cuota es del PROVEEDOR, no de esta corrida: la clave es `open_meteo`,
    # la misma que gasta el scheduler. Se cuenta SIEMPRE, haya salido bien o
    # mal, porque la llamada ya se hizo y el proveedor ya la cobro.
    with conexion() as _cn, _cn.cursor() as _cur:
        sumar_llamadas(_cur, "open_meteo", 1)

    if resp.status_code != 200:
        raise RuntimeError(f"ERA5 error {resp.status_code}: {resp.text[:200]}")

    data = resp.json()

    # Multipunto devuelve una lista de resultados
    # Verificar si es lista o dict
    if isinstance(data, list):
        resultados = data
    elif "results" in data:
        resultados = data["results"]
    else:
        resultados = [data]

    # Parsear respuesta multipunto
    series_por_punto = {}

    for i, punto in enumerate(puntos):
        lat, lon = punto["lat"], punto["lon"]

        if i >= len(resultados):
            print(f"  ADVERTENCIA: Sin resultado #{i} para {lat}, {lon}")
            continue

        result = resultados[i]

        if "daily" not in result:
            print(f"  ADVERTENCIA: Sin datos para {lat}, {lon}")
            continue

        daily = result["daily"]
        dates = daily.get("time", [])
        precip = daily.get("precipitation_sum", [])
        viento = daily.get("windspeed_10m_max", [])
        temp_min = daily.get("temperature_2m_min", [])
        nieve = daily.get("snowfall_sum", [])

        # Construir serie por fecha
        serie = {}
        for j, fecha in enumerate(dates):
            serie[fecha] = {
                "precip": precip[j] if j < len(precip) else None,
                "viento": viento[j] if j < len(viento) else None,
                "temp_min": temp_min[j] if j < len(temp_min) else None,
                "nieve": nieve[j] if j < len(nieve) else None,
            }

        # Las DOS coordenadas: la pedida (clave, para aparear) y la devuelta por
        # el modelo. Regla del proyecto, no una preferencia -- ver CLAUDE.md.
        series_por_punto[(lat, lon)] = {
            "lat_pedida": lat,
            "lon_pedida": lon,
            "lat_devuelta": result.get("latitude"),
            "lon_devuelta": result.get("longitude"),
            "serie": serie,
        }

    return series_por_punto


def extraer_ventana_antecedente(
    serie: dict,  # {fecha: {var: valor}}
    fecha_evento: str,  # YYYY-MM-DD
    dias_antes: int = 10,
) -> EventoVentana:
    """
    Extrae variables de la ventana T-dias_antes a T del evento.
    Acumula precipitación, toma máximo de viento, mínimo de temp.
    """
    evento_dt = datetime.strptime(fecha_evento, "%Y-%m-%d")

    # Ventana: eventos T-10 a T
    inicio_ventana = evento_dt - timedelta(days=dias_antes)
    fin_ventana = evento_dt

    # Acumular precipitación
    precip_24h = sum(
        serie.get(d, {}).get("precip", 0) or 0
        for d in _dates_range(inicio_ventana, fin_ventana, 1)
        if d in serie
    )

    precip_72h = sum(
        serie.get(d, {}).get("precip", 0) or 0
        for d in _dates_range(
            evento_dt - timedelta(days=3), evento_dt, 1
        )
        if d in serie
    )

    precip_7d = sum(
        serie.get(d, {}).get("precip", 0) or 0
        for d in _dates_range(
            evento_dt - timedelta(days=7), evento_dt, 1
        )
        if d in serie
    )

    # Máximo viento en últimas 48h
    viento_max_48h = max(
        (serie.get(d, {}).get("viento", 0) or 0
         for d in _dates_range(
            evento_dt - timedelta(days=2), evento_dt, 1
        )
        if d in serie),
        default=None
    )

    # Mínimo de temperatura en últimas 48h
    temp_min = min(
        (serie.get(d, {}).get("temp_min", 0) or 0
         for d in _dates_range(
            evento_dt - timedelta(days=2), evento_dt, 1
        )
        if d in serie),
        default=None
    )

    nieve = sum(
        serie.get(d, {}).get("nieve", 0) or 0
        for d in _dates_range(
            evento_dt - timedelta(days=1), evento_dt, 1
        )
        if d in serie
    )

    return {
        "precip_24h_antes": precip_24h or None,
        "precip_72h_antes": precip_72h or None,
        "precip_7d_antes": precip_7d or None,
        "viento_max_48h": viento_max_48h or None,
        "temp_min_48h": temp_min or None,
        "nieve_24h": nieve or None,
    }


def _dates_range(inicio: datetime, fin: datetime, step_days: int):
    """Genera fechas en formato YYYY-MM-DD."""
    d = inicio
    while d <= fin:
        yield d.strftime("%Y-%m-%d")
        d += timedelta(days=step_days)


def extraer_grupo_control(
    serie: dict,
    fecha_evento: str,
    mes_evento: str,  # MM-DD
    año_evento: int,
    muestreo_dias: int = 5,  # días del mes SIN evento
) -> list[ControlDia]:
    """
    Extrae días de control: mismo mes-año pero sin evento registrado.
    """
    evento_dt = datetime.strptime(fecha_evento, "%Y-%m-%d")
    evento_day = evento_dt.day

    # Generar lista de todos los días del mes
    try:
        fin_mes = datetime(año_evento, evento_dt.month + 1, 1) - timedelta(days=1)
    except ValueError:
        fin_mes = datetime(año_evento + 1, 1, 1) - timedelta(days=1)

    # Tomar días aleatorios excepto el del evento
    control_dates = []
    for d in range(1, fin_mes.day + 1):
        if d == evento_day:
            continue
        try:
            dt = datetime(año_evento, evento_dt.month, d)
            fecha_str = dt.strftime("%Y-%m-%d")
            if fecha_str in serie:
                control_dates.append(fecha_str)
        except ValueError:
            pass

    # Limitar muestra
    control_dates = control_dates[:muestreo_dias]

    return control_dates


def calcular_auc_roc(
    scores: list[float],  # probabilidades/scores
    labels: list[int],    # 1 = evento, 0 = control
) -> float:
    """Calcula AUC-ROC ordenando por score."""
    if len(scores) < 2:
        return 0.5

    data = sorted(zip(scores, labels), reverse=True)
    labels_sorted = [l for _, l in data]

    n_pos = sum(labels_sorted)
    n_neg = len(labels_sorted) - n_pos

    if n_pos == 0 or n_neg == 0:
        return 0.5

    tp, fp = 0, 0
    area = 0.0
    prev_label = -1

    for label in labels_sorted:
        if label != prev_label:
            area += tp * fp
            prev_label = label
        if label == 1:
            tp += 1
        else:
            fp += 1

    area += tp * fp
    return area / (n_pos * n_neg) if n_pos * n_neg > 0 else 0.5


def evaluar_umbral_candidato(
    eventos: list[dict],
    controles: list[dict],
    variable: str,
    umbral: float,
) -> dict:
    """
    Evalúa un umbral candidato.
    Retorna TP, FP, FN, TN, sensibilidad, especificidad, AUC.
    """
    # UNA FILA SIN MEDICION NO ES UN 0. Se excluye del denominador y se cuenta
    # aparte: contarla como fallo del umbral convierte "no lo medimos" en "no lo
    # detecto", que es exactamente lo que invalido el piloto del 2026-08-24.
    def _medidos(filas: list[dict]) -> list[dict]:
        return [f for f in filas if f.get(variable) is not None]

    ev = _medidos(eventos)
    ct = _medidos(controles)
    excluidos_ev = len(eventos) - len(ev)
    excluidos_ct = len(controles) - len(ct)

    tp = sum(1 for e in ev if e[variable] >= umbral)
    fn = len(ev) - tp
    tn = sum(1 for c in ct if c[variable] < umbral)
    fp = len(ct) - tn

    sens = tp / (tp + fn) if (tp + fn) > 0 else 0
    spec = tn / (tn + fp) if (tn + fp) > 0 else 0
    ppv = tp / (tp + fp) if (tp + fp) > 0 else 0

    return {
        "umbral": umbral,
        "tp": tp,
        "fn": fn,
        "tn": tn,
        "fp": fp,
        "sensibilidad": sens,
        "especificidad": spec,
        "ppv": ppv,
        # `n_*` son los denominadores REALES (filas con medicion), no el total
        # de filas. `excluidos_*` dice cuantas quedaron afuera y por que.
        "n_eventos": len(ev),
        "n_controles": len(ct),
        "excluidos_eventos_sin_medicion": excluidos_ev,
        "excluidos_controles_sin_medicion": excluidos_ct,
    }


def correr_piloto(
    puntos_json: Path,
    fecha_desde: str = "2005-01-01",
    fecha_hasta: str = "2015-12-31",
    dry_run: bool = False,
) -> Path:
    """
    Ejecuta el piloto: descarga ERA5, procesa eventos y controles,
    calibra umbrales, genera CSV y documento.
    """

    # Cargar puntos
    with open(puntos_json) as f:
        config = json.load(f)
    puntos = config["puntos"]

    print(f"\n{'='*70}")
    print(f"CALIBRACIÓN ERA5 — PILOTO")
    print(f"{'='*70}")
    print(f"Puntos: {len(puntos)}")
    print(f"Período: {fecha_desde} .. {fecha_hasta}")
    print(f"Eventos esperados: {config['total_eventos']}")
    print()

    # 1. Descargar ERA5
    print("[1/4] Descargando ERA5...")
    series_por_punto = descargar_era5_multipunto(
        puntos, fecha_desde, fecha_hasta, dry_run=dry_run
    )
    print(f"  ✓ {len(series_por_punto)} puntos descargados")

    if dry_run:
        print("  [DRY-RUN] Saltando lectura de DB")
        return Path()

    # 2. Leer eventos de la DB
    print("[2/4] Leyendo eventos de BD...")
    eventos_con_ventanas = []

    with conexion() as cn:
        eventos = cn.execute("""
        SELECT id, departamento, ocurrido_desde::date as fecha,
               nivel1, tipo_historico
        FROM eventos_historicos
        WHERE condicion_origen IS NULL
          AND nivel2_origen IS NULL
          AND nivel1 IN ('Inundación', 'Fenómeno Hidrometeorológico')
          AND ocurrido_desde::date BETWEEN %(desde)s AND %(hasta)s
          AND departamento IS NOT NULL
        ORDER BY ocurrido_desde
        """, {"desde": fecha_desde, "hasta": fecha_hasta}).fetchall()

        for evento in eventos:
            # Encontrar punto más cercano
            dept = evento["departamento"]
            matching_point = next(
                (p for p in puntos if p["dept"] == dept),
                None
            )
            if not matching_point:
                continue

            lat, lon = matching_point["lat"], matching_point["lon"]
            punto_key = (lat, lon)

            if punto_key not in series_por_punto:
                continue

            serie = series_por_punto[punto_key]["serie"]
            fecha_str = evento["fecha"].strftime("%Y-%m-%d")

            # Extraer ventana
            ventana = extraer_ventana_antecedente(serie, fecha_str)

            eventos_con_ventanas.append({
                "id": evento["id"],
                "depto": dept,
                "fecha": fecha_str,
                "nivel1": evento["nivel1"],
                "tipo": evento["tipo_historico"],
                "lat": lat,
                "lon": lon,
                **ventana,
            })

    print(f"  ✓ {len(eventos_con_ventanas)} eventos procesados")

    # 3. Extraer grupo de control
    print("[3/4] Extrayendo grupo de control...")
    controles = []

    with conexion() as cn:
        # Para cada evento, encontrar 5 días del mismo mes sin evento
        for evento in eventos_con_ventanas:
            fecha_dt = datetime.strptime(evento["fecha"], "%Y-%m-%d")
            punto_key = (evento["lat"], evento["lon"])

            if punto_key not in series_por_punto:
                continue

            serie = series_por_punto[punto_key]["serie"]

            # Días sin evento del mismo mes
            control_dates = extraer_grupo_control(
                serie,
                evento["fecha"],
                fecha_dt.strftime("%m-%d"),
                fecha_dt.year,
                muestreo_dias=3,
            )

            for control_date in control_dates:
                ventana = extraer_ventana_antecedente(serie, control_date)
                controles.append({
                    "depto": evento["depto"],
                    "fecha": control_date,
                    "lat": evento["lat"],
                    "lon": evento["lon"],
                    **ventana,
                })

    print(f"  ✓ {len(controles)} días de control muestreados")

    # 4. Calibrar umbrales
    print("[4/4] Calibrando umbrales candidatos...")

    out_dir = Path(
        "/Users/sebpelella/logisticaapp/ingest/data/calibracion"
    )
    out_dir.mkdir(parents=True, exist_ok=True)

    # Guardar CSV de eventos y controles
    with open(out_dir / "eventos_ventanas.csv", "w") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "id", "depto", "fecha", "nivel1", "tipo",
                "precip_24h_antes", "precip_72h_antes", "precip_7d_antes",
                "viento_max_48h", "temp_min_48h", "nieve_24h"
            ],
            extrasaction="ignore"
        )
        w.writeheader()
        for evt in eventos_con_ventanas:
            w.writerow(evt)

    with open(out_dir / "controles_dias.csv", "w") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "departamento", "fecha",
                "precip_24h_antes", "precip_72h_antes", "precip_7d_antes",
                "viento_max_48h", "temp_min_48h", "nieve_24h"
            ],
            extrasaction="ignore"
        )
        w.writeheader()
        for ctrl in controles:
            w.writerow(ctrl)

    # Evaluar umbrales candidatos
    umbrales_candidatos = [
        ("precip_24h_antes", [10, 15, 20, 25, 30, 40, 50]),
        ("precip_72h_antes", [20, 30, 40, 50, 75, 100]),
        ("viento_max_48h", [40, 50, 60, 75, 90]),
    ]

    resultados_umbral = []

    for var, umbrales in umbrales_candidatos:
        print(f"\n  Variable: {var}")
        for umbral in umbrales:
            r = evaluar_umbral_candidato(
                eventos_con_ventanas, controles, var, umbral
            )
            # Sin esto el CSV mezclaba las tres variables en una sola tabla sin
            # decir a cual pertenecia cada fila.
            r["variable"] = var
            resultados_umbral.append(r)
            print(
                f"    {umbral:6.1f}: sens={r['sensibilidad']:.2f}, "
                f"spec={r['especificidad']:.2f}, ppv={r['ppv']:.2f}"
            )

    # Guardar resultados
    with open(out_dir / "umbrales_candidatos.csv", "w") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "variable",
                "umbral", "tp", "fn", "tn", "fp",
                "sensibilidad", "especificidad", "ppv",
                # Denominadores REALES (filas con medicion) y cuantas quedaron
                # afuera por no tenerla: sin esto no se puede distinguir
                # "el umbral no lo detecto" de "no lo medimos".
                "n_eventos", "n_controles",
                "excluidos_eventos_sin_medicion",
                "excluidos_controles_sin_medicion",
            ],
            extrasaction="ignore",
        )
        w.writeheader()
        for r in resultados_umbral:
            w.writerow(r)

    print(f"\n✓ Archivos generados en {out_dir}")
    return out_dir


if __name__ == "__main__":
    import sys

    puntos_file = (
        Path(__file__).parent.parent / "data" / "calibracion" /
        "puntos_piloto.json"
    )

    dry_run = "--dry-run" in sys.argv

    def _arg(nombre: str, por_defecto: str) -> str:
        for a in sys.argv:
            if a.startswith(nombre + "="):
                return a.split("=", 1)[1]
        return por_defecto

    # La ventana de EVENTOS y la de DESCARGA tienen que ser LA MISMA. En la
    # corrida del 2026-08-24 no lo eran (eventos 2005-2015, descarga 2010-2015)
    # y las 106 filas fuera de la ventana entraron al denominador como falsos
    # negativos. Ver docs/calibracion_era5_eventos.md §2.
    desde = _arg("--desde", "2010-01-01")
    hasta = _arg("--hasta", "2015-12-31")
    print(f"ventana unica (eventos = descarga): {desde} .. {hasta}")
    correr_piloto(puntos_file, fecha_desde=desde, fecha_hasta=hasta, dry_run=dry_run)
