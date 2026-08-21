"""Paso 2: baja cada captura, extrae el estado publicado y escribe data/observaciones_pasos.csv.

Una observación = lo que UNA captura de Wayback dice de UN paso. No se infiere nada:
si la captura no trae las variables de estado, la fila queda con estado vacío y motivo.
"""
import gzip, hashlib, html, json, re, sys
from datetime import datetime, timezone
from comun import get, escribir_csv, DATA, CRUDO

CAMPOS = ["captura_ts_utc", "paso_id", "paso_tipo", "paso_slug", "paso_nombre", "provincia", "pais_limitrofe",
          "diseno", "estado_prioridad", "estado_vialidad", "origen", "horario",
          "gna_actualizado_local", "dnv_actualizado_local", "actualizado_hace_texto", "actualizado_hace_s",
          "cita_textual", "fuente_url", "captura_digest", "motivo_sin_estado"]

RX_ID = re.compile(r"/detalle/(ruta|rio|lago)/(\d+)(?:/([^/?#]+))?")
RX_VIEJO = re.compile(r'<span class="label label-[a-z]+[^"]*">([^<]+)</span>\s*(Actualizado hace[^<]*)', re.S)
RX_HACE = re.compile(r"(\d+)\s*(d[ií]as?|horas?|minutos?|segundos?)")
RX_PROV_V = re.compile(r"Provincia:\s*(?:<[^>]+>\s*)*([^<]+)<")
RX_VAR = re.compile(r"var\s+(estadoPrioridad|estadoVialidad|origen|fechaSchema)\s*=\s*['\"]([^'\"]*)['\"]")
RX_ACT = re.compile(r"(Gendarmer[ií]a Nacional|Vialidad Nacional)\s*\(última actualización\s*([^)]*)\)")
RX_PROV = re.compile(r"Lado argentino:\s*(?:<[^>]+>\s*)*([^<]+)<")
RX_PAIS = re.compile(r"País limítrofe:\s*(?:<[^>]+>\s*)*([^<]+)<")
RX_TITULO = re.compile(r"<title>\s*([^|<]+?)\s*\|")


def parsear(texto: str, captura: dict) -> dict:
    ts = datetime.strptime(captura["timestamp"], "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
    m = RX_ID.search(captura["original"])
    fila = {k: "" for k in CAMPOS}
    fila.update(captura_ts_utc=ts.isoformat(), captura_digest=captura["digest"],
                fuente_url=f"https://web.archive.org/web/{captura['timestamp']}/{captura['original']}",
                paso_tipo=m.group(1) if m else "", paso_id=m.group(2) if m else "",
                paso_slug=html.unescape(m.group(3) or "") if m else "")
    t = RX_TITULO.search(texto)
    fila["paso_nombre"] = html.unescape(t.group(1)).strip() if t else ""
    p = RX_PROV.search(texto)
    fila["provincia"] = html.unescape(p.group(1)).strip() if p else ""
    p = RX_PAIS.search(texto)
    fila["pais_limitrofe"] = html.unescape(p.group(1)).strip() if p else ""
    vars_ = dict(RX_VAR.findall(texto))
    if "estadoPrioridad" not in vars_:
        v = RX_VIEJO.search(texto)
        if not v:
            fila["motivo_sin_estado"] = "sin bloque de estado en el HTML"
            return fila
        fila["diseno"] = "viejo"
        fila["estado_prioridad"] = html.unescape(v.group(1)).strip()
        hace = re.sub(r"\s+", " ", v.group(2)).strip()
        fila["actualizado_hace_texto"] = hace
        seg = {"d": 86400, "h": 3600, "m": 60, "s": 1}
        fila["actualizado_hace_s"] = sum(int(n) * seg[u[0]] for n, u in RX_HACE.findall(hace))
        if not fila["provincia"]:
            q = RX_PROV_V.search(texto)
            fila["provincia"] = html.unescape(q.group(1)).strip() if q else ""
        fila["cita_textual"] = f"{fila['estado_prioridad']} | {hace}"
        return fila
    fila["diseno"] = "nuevo"
    fila["estado_prioridad"] = vars_.get("estadoPrioridad", "")
    fila["estado_vialidad"] = vars_.get("estadoVialidad", "")
    fila["origen"] = vars_.get("origen", "")
    fila["horario"] = vars_.get("fechaSchema", "")
    for quien, cuando in RX_ACT.findall(texto):
        k = "gna_actualizado_local" if quien.startswith("Gendarmer") else "dnv_actualizado_local"
        fila[k] = cuando.strip()
    lineas = [l.strip() for l in texto.splitlines() if re.search(r"var\s+(estadoPrioridad|estadoVialidad)\s*=", l)]
    lineas += [html.unescape(m.group(0)) for m in RX_ACT.finditer(texto)]
    fila["cita_textual"] = " | ".join(lineas)
    return fila


def bajar(captura: dict) -> str:
    CRUDO.mkdir(parents=True, exist_ok=True)
    nombre = hashlib.sha1((captura["timestamp"] + captura["original"]).encode()).hexdigest()
    ruta = CRUDO / f"{nombre}.html.gz"
    if ruta.exists():
        return gzip.decompress(ruta.read_bytes()).decode("utf-8", "replace")
    r = get(f"http://web.archive.org/web/{captura['timestamp']}id_/{captura['original']}")
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code}")
    ruta.write_bytes(gzip.compress(r.content))
    return r.text


if __name__ == "__main__":
    capturas = json.loads((DATA / "capturas_pasos.json").read_text())
    if sys.argv[1:]:
        capturas = capturas[: int(sys.argv[1])]
    filas, errores = [], []
    from concurrent.futures import ThreadPoolExecutor

    def tarea(c):
        try:
            return parsear(bajar(c), c), None
        except Exception as e:
            return None, {**c, "error": repr(e)[:200]}

    with ThreadPoolExecutor(max_workers=4) as pool:
      for i, (fila, err) in enumerate(pool.map(tarea, capturas), 1):
        (filas.append(fila) if fila else errores.append(err))
        if i % 50 == 0:
            print(f"{i}/{len(capturas)} ok={len(filas)} err={len(errores)}", flush=True)
            escribir_csv(DATA / "observaciones_pasos.csv", filas, CAMPOS)
    escribir_csv(DATA / "observaciones_pasos.csv", filas, CAMPOS)
    (DATA / "errores_descarga_pasos.json").write_text(json.dumps(errores, indent=1))
    print("listo:", len(filas), "observaciones;", len(errores), "errores;",
          sum(1 for f in filas if f["estado_prioridad"]), "con estado")
