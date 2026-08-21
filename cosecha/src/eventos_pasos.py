"""Paso 3: de observaciones (una por captura) a eventos (una por período de cierre/restricción).

Reglas:
- inicio_utc = timestamp de la PRIMERA captura donde el paso aparece no habilitado.
  incertidumbre_inicio_h = horas desde la captura anterior del mismo paso (vacío si no hay: el cierre
  puede haber empezado en cualquier momento antes, y la fila lo dice en nota_extraccion).
- fin_utc = timestamp de la primera captura posterior donde vuelve a estar habilitado.
  incertidumbre_fin_h = horas desde la última captura no habilitada. Sin captura posterior ⇒ fin NULL.
- causa: la página no la publica ⇒ 'desconocido' siempre.
- ruta, km, lat/lon: la página no los publica ⇒ NULL siempre.
"""
import json, uuid
from datetime import datetime, timezone
from comun import leer_csv, escribir_csv, DATA
from tiempo import local_a_utc

CAMPOS = ["evento_id", "ruta", "km_desde", "km_hasta", "localidad_desde", "localidad_hasta", "provincia",
          "lat", "lon", "geocod_metodo", "estado", "causa", "inicio_utc", "fin_utc", "duracion_h",
          "incertidumbre_inicio_h", "incertidumbre_fin_h", "fuente_nombre", "fuente_url", "fuente_urls",
          "cita_textual", "cita_textual_fin", "confianza", "nota_extraccion", "extraido_en",
          "paso_id", "paso_nombre", "pais_limitrofe", "estado_publicado", "n_capturas_en_estado",
          "fuente_actualizado_utc"]

NS = uuid.UUID("5d2a3d0e-7a3c-4f0b-9c1e-2b1e6c8f7a11")


def clasificar(o: dict) -> str:
    """Texto publicado → corte_total | restringido | habilitada. Sin inventar: lo que no se reconoce queda ''."""
    p = (o["estado_prioridad"] or "").strip().upper()
    v = (o["estado_vialidad"] or "").strip().upper()
    if o["diseno"] == "nuevo":
        if p == "CERRADO" or v == "CORTE TOTAL":
            return "corte_total"
        if v == "RESTRINGIDA":
            return "restringido"
        if p == "ABIERTO":
            return "habilitada"
        return ""
    cerr, ab = "CERRADO" in p, "ABIERTO" in p
    if cerr and ab:
        return "restringido"
    if cerr:
        return "corte_total"
    if ab:
        return "habilitada"
    return ""


def actualizado_utc(o: dict) -> str:
    """Cuándo dice la propia fuente que actualizó el estado. Viejo: captura − 'hace X'. Nuevo: fecha GNA local."""
    if o["actualizado_hace_s"]:
        ts = datetime.fromisoformat(o["captura_ts_utc"])
        return (ts.timestamp() - int(o["actualizado_hace_s"])) and datetime.fromtimestamp(
            ts.timestamp() - int(o["actualizado_hace_s"]), tz=timezone.utc).isoformat()
    if o["gna_actualizado_local"]:
        d = local_a_utc(o["gna_actualizado_local"])
        return d.isoformat() if d else ""
    return ""


def horas(a: str, b: str) -> float:
    return round((datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds() / 3600, 1)


def construir(obs: list[dict]) -> list[dict]:
    ahora = datetime.now(timezone.utc).isoformat()
    por_paso: dict[str, list[dict]] = {}
    for o in obs:
        if not o["paso_id"]:
            continue
        o["_clase"] = clasificar(o)
        if not o["_clase"]:
            continue
        por_paso.setdefault(f"{o['paso_tipo']}/{o['paso_id']}", []).append(o)
    eventos = []
    for clave, serie in por_paso.items():
        serie.sort(key=lambda o: o["captura_ts_utc"])
        i = 0
        while i < len(serie):
            if serie[i]["_clase"] == "habilitada":
                i += 1
                continue
            j = i
            while j + 1 < len(serie) and serie[j + 1]["_clase"] != "habilitada":
                j += 1
            primera, ultima = serie[i], serie[j]
            cierre = serie[j + 1] if j + 1 < len(serie) else None
            anterior = serie[i - 1] if i > 0 else None
            clases = {o["_clase"] for o in serie[i:j + 1]}
            estado = "corte_total" if "corte_total" in clases else "restringido"
            inicio, fin = primera["captura_ts_utc"], cierre["captura_ts_utc"] if cierre else ""
            notas = []
            if not anterior:
                notas.append("sin captura anterior del paso: el cierre puede haber empezado antes de inicio_utc")
            if not cierre:
                notas.append("sin captura posterior habilitada: fin desconocido")
            if len(clases) > 1:
                notas.append("el período mezcla corte_total y restringido: " + " > ".join(o["_clase"] for o in serie[i:j + 1]))
            if primera["diseno"] == "viejo":
                notas.append("estado tomado de la etiqueta de texto del diseño anterior del sitio")
            ev = {k: "" for k in CAMPOS}
            ev.update(
                evento_id=str(uuid.uuid5(NS, f"{clave}|{inicio}")),
                provincia=primera["provincia"], estado=estado, causa="desconocido",
                inicio_utc=inicio, fin_utc=fin,
                duracion_h=horas(inicio, fin) if fin else "",
                incertidumbre_inicio_h=horas(anterior["captura_ts_utc"], inicio) if anterior else "",
                incertidumbre_fin_h=horas(ultima["captura_ts_utc"], fin) if fin else "",
                fuente_nombre="argentina.gob.ar/seguridad/pasosinternacionales vía Wayback Machine",
                fuente_url=primera["fuente_url"],
                fuente_urls=json.dumps([o["fuente_url"] for o in serie[i:j + 1]] + ([cierre["fuente_url"]] if cierre else [])),
                cita_textual=primera["cita_textual"], cita_textual_fin=cierre["cita_textual"] if cierre else "",
                confianza="media" if (anterior and cierre) else "baja",
                nota_extraccion="; ".join(notas), extraido_en=ahora,
                paso_id=clave, paso_nombre=primera["paso_nombre"], pais_limitrofe=primera["pais_limitrofe"],
                estado_publicado=" / ".join(x for x in (primera["estado_prioridad"], primera["estado_vialidad"]) if x),
                n_capturas_en_estado=j - i + 1, fuente_actualizado_utc=actualizado_utc(primera),
            )
            eventos.append(ev)
            i = j + 1
    return eventos


if __name__ == "__main__":
    obs = leer_csv(DATA / "observaciones_pasos.csv")
    ev = construir(obs)
    ev.sort(key=lambda e: e["inicio_utc"])
    escribir_csv(DATA / "eventos.csv", ev, CAMPOS)
    print(len(ev), "eventos;", sum(1 for e in ev if e["fin_utc"]), "con fin;",
          sum(1 for e in ev if e["confianza"] == "media"), "confianza media")
