"""Paso 5: SESGO.md a partir de data/eventos.csv y data/observaciones_pasos.csv. Números, no adjetivos."""
import statistics
from collections import Counter, defaultdict
from datetime import datetime
from comun import leer_csv, DATA, RAIZ

# km de red vial nacional+provincial por provincia: NO disponible de una fuente abierta verificada dentro de
# este repo de cosecha; se usa red_vial del observatorio (20.345 tramos de 10 km) sólo si está en Postgres.
import os, subprocess


def km_red_por_provincia() -> dict[str, float]:
    url = os.getenv("DATABASE_URL", "postgresql://localhost:5433/observatorio")
    try:
        out = subprocess.run(["psql", url, "-Atc",
                              "SELECT provincia, round(sum(ST_Length(geom::geography))/1000) FROM red_vial WHERE provincia IS NOT NULL GROUP BY 1"],
                             capture_output=True, text=True, timeout=60)
        if out.returncode:
            return {}
        return {l.split("|")[0]: float(l.split("|")[1]) for l in out.stdout.strip().splitlines() if "|" in l}
    except Exception:
        return {}


def trimestre(iso: str) -> str:
    d = datetime.fromisoformat(iso)
    return f"{d.year}T{(d.month - 1) // 3 + 1}"


if __name__ == "__main__":
    ev = leer_csv(DATA / "eventos.csv")
    obs = leer_csv(DATA / "observaciones_pasos.csv")
    L = []
    L.append("# SESGO.md — lo que este dataset NO puede decir\n")
    L.append(f"Eventos: **{len(ev)}**. Observaciones (capturas Wayback parseadas): **{len(obs)}**, de las cuales "
             f"{sum(1 for o in obs if o['estado_prioridad'])} con estado legible. Fuente única: páginas de detalle de "
             f"`argentina.gob.ar/seguridad/pasosinternacionales` archivadas por Wayback Machine. **Sólo pasos fronterizos**: "
             f"no hay ni una fila de ruta interior. Cualquier conclusión sobre 'cortes de ruta en Argentina' a partir de esto es falsa.\n")

    L.append("## 1. Eventos por año — esto es densidad de archivo, no tendencia\n")
    por_anio = Counter(e["inicio_utc"][:4] for e in ev)
    obs_anio = Counter(o["captura_ts_utc"][:4] for o in obs)
    L.append("| año | eventos | capturas Wayback | eventos / 100 capturas |\n|---|---|---|---|")
    for a in sorted(set(por_anio) | set(obs_anio)):
        L.append(f"| {a} | {por_anio.get(a, 0)} | {obs_anio.get(a, 0)} | {100 * por_anio.get(a, 0) / obs_anio[a]:.1f} |" if obs_anio.get(a) else f"| {a} | {por_anio.get(a, 0)} | 0 | — |")
    mx = max(obs_anio.values()) if obs_anio else 0
    mn = min(v for v in obs_anio.values() if v) if obs_anio else 0
    L.append(f"\nLa cantidad de capturas por año varía **{mx / mn:.0f}×** entre el año más y el menos archivado. "
             "El conteo de eventos sigue a las capturas, no al mundo: **el dataset no sirve para inferir tendencia temporal**. "
             "Además, el archivo no existe antes de 2021 para estas páginas.\n")

    L.append("## 2. Eventos por provincia vs. km de red vial\n")
    por_prov = Counter(e["provincia"] or "(sin provincia publicada)" for e in ev)
    km = km_red_por_provincia()
    L.append("| provincia | eventos | km red_vial (observatorio) | eventos / 1000 km |\n|---|---|---|---|")
    for p, n in por_prov.most_common():
        k = km.get(p)
        L.append(f"| {p} | {n} | {k:.0f} | {1000 * n / k:.2f} |" if k else f"| {p} | {n} | no disponible | — |")
    L.append("\nEl ratio no mide riesgo vial: mide dónde hay pasos fronterizos con página propia y cuántas veces Wayback la visitó. "
             "Provincias sin frontera tienen 0 por construcción, no por seguridad.\n" if km else
             "\nNo se pudo leer `red_vial` de Postgres; el ratio queda sin calcular en vez de estimarse. "
             "Aun con km, el ratio mediría dónde hay pasos fronterizos archivados, no riesgo vial.\n")

    L.append("## 3. Distribución de duración (donde hay fin)\n")
    con_fin = [e for e in ev if e["fin_utc"]]
    dur = sorted(float(e["duracion_h"]) for e in con_fin)
    inc = [float(e["incertidumbre_inicio_h"]) + float(e["incertidumbre_fin_h"]) for e in con_fin if e["incertidumbre_inicio_h"]]
    if dur:
        q = lambda p: dur[min(len(dur) - 1, int(p * len(dur)))]
        L.append(f"n = {len(dur)}. Mínimo {dur[0]:.0f} h · p25 {q(.25):.0f} h · mediana {statistics.median(dur):.0f} h · p75 {q(.75):.0f} h · máximo {dur[-1]:.0f} h.\n")
        if inc:
            L.append(f"Incertidumbre combinada (inicio + fin) mediana: **{statistics.median(inc):.0f} h**; p90: {sorted(inc)[int(.9 * len(inc))]:.0f} h. "
                     f"{sum(1 for e, i in zip(con_fin, inc) if float(e['duracion_h']) < i)} de {len(inc)} duraciones son **menores que su propia incertidumbre**.\n")
        L.append("Sesgada hacia arriba dos veces: (a) un cierre más corto que el intervalo entre capturas (mediana de semanas) es invisible; "
                 "(b) la duración medida es distancia entre capturas, que sólo puede ser ≥ la real por el lado del inicio y ≥ por el del fin. "
                 "**Cualquier mediana calculada acá es una sobreestimación de magnitud desconocida.**\n")
    else:
        L.append("No hay ningún evento con fin. No hay distribución que reportar.\n")

    L.append("## 4. % de filas con fin_utc, por fuente\n")
    por_fuente = defaultdict(lambda: [0, 0])
    for e in ev:
        por_fuente[e["fuente_nombre"]][0] += 1
        por_fuente[e["fuente_nombre"]][1] += bool(e["fin_utc"])
    L.append("| fuente | filas | con fin | % |\n|---|---|---|---|")
    for f, (n, c) in por_fuente.items():
        L.append(f"| {f} | {n} | {c} | {100 * c / n:.0f} % |")
    L.append("\nLas fuentes evaluadas y descartadas en `RECONOCIMIENTO.md` (DNV vía Wayback, DesInventar, prensa, Chile) aportan **0 filas**, así que su % es indefinido, no 0.\n")

    L.append("## 5. n por celda (causa × provincia × trimestre)\n")
    celdas = Counter((e["causa"], e["provincia"], trimestre(e["inicio_utc"])) for e in ev)
    aptas = [c for c, n in celdas.items() if n >= 20]
    L.append(f"Celdas con n ≥ 1: **{len(celdas)}**. Celdas con n ≥ 20 (aptas para percentiles): **{len(aptas)}**. "
             f"Causa es `desconocido` en el {100 * sum(1 for e in ev if e['causa'] == 'desconocido') / max(1, len(ev)):.0f} % de las filas porque la página no la publica, "
             "así que el eje 'causa' no separa nada.\n")
    L.append("| causa | provincia | trimestre | n | apta |\n|---|---|---|---|---|")
    for (c, p, t), n in sorted(celdas.items(), key=lambda x: -x[1])[:25]:
        L.append(f"| {c} | {p} | {t} | {n} | {'sí' if n >= 20 else 'no'} |")
    if len(celdas) > 25:
        L.append(f"\n(… {len(celdas) - 25} celdas más, todas con n < 20.)")

    L.append("\n## 6. Lo que NO se encontró y dónde creo que está\n")
    L.append("- **Histórico de estado de rutas de Vialidad Nacional**: la página pública carga la tabla desde una Google Sheet por JavaScript; "
             "Wayback tiene 59 capturas de la página (todas con la tabla vacía) y 2 de la API de la Sheet. Está en el historial de revisiones de esa Sheet "
             "(privado, DNV) y en los partes internos del CAU 0800-222-6272.")
    L.append("- **Reaperturas con hora**: Gendarmería las publica en el momento (el campo `última actualización` de la página lo prueba), pero nadie las archiva. "
             "Están en los partes diarios de los escuadrones de GNA y en el sistema de la Dirección Nacional de Pasos (Ministerio de Seguridad).")
    L.append("- **Cortes de ruta interior con fin**: no hay fuente abierta. Los tienen las concesionarias (Corredores Viales S.A.), los centros de monitoreo provinciales y alertastransito.com (excluido por regla).")
    L.append("- **Causa del cierre de un paso**: la página de detalle no la publica; está en los comunicados de prensa de GNA y en las noticias de la home del portal (texto libre, sin archivo por paso).")
    L.append("- **Pasos 2011–2017**: el sitio viejo de Gendarmería está archivado (1.065 capturas) pero las páginas no contienen el estado en el HTML.")
    L.append("- **DesInventar** (1970–2015) tiene 365 fichas viales con duración en días pero sin URL ni cita: está, pero no cumple las reglas de este dataset.")
    (RAIZ / "SESGO.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[:6]))
