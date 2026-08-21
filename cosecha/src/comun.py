import csv, json, threading, time, urllib.robotparser
from pathlib import Path
import httpx

UA = "observatorio-riesgo-vial/cosecha (contacto: spelella@gmail.com)"
RAIZ = Path(__file__).resolve().parent.parent
DATA = RAIZ / "data"
CRUDO = DATA / "crudo"
_cli = httpx.Client(headers={"User-Agent": UA}, timeout=60, follow_redirects=True)
_robots: dict[str, urllib.robotparser.RobotFileParser] = {}
_ultimo = 0.0
_candado = threading.Lock()


def permitido(url: str) -> bool:
    host = httpx.URL(url).host
    if host not in _robots:
        rp = urllib.robotparser.RobotFileParser()
        try:
            r = _cli.get(f"https://{host}/robots.txt")
            rp.parse(r.text.splitlines() if r.status_code == 200 else [])
        except Exception:
            rp.parse([])
        _robots[host] = rp
    return _robots[host].can_fetch(UA, url)


def get(url: str, intervalo_s: float = 1.0, reintentos: int = 3) -> httpx.Response:
    global _ultimo
    if not permitido(url):
        raise PermissionError(f"robots.txt prohibe {url}")
    for i in range(reintentos):
        with _candado:
            espera = intervalo_s - (time.monotonic() - _ultimo)
            if espera > 0:
                time.sleep(espera)
            _ultimo = time.monotonic()
        try:
            r = _cli.get(url)
        except httpx.TransportError:
            if i == reintentos - 1:
                raise
            time.sleep(5 * 2 ** i)
            continue
        if r.status_code in (429, 503) and i < reintentos - 1:
            print(f"  HTTP {r.status_code} en {url[:80]} — espero {15 * 2 ** i}s", flush=True)
            time.sleep(15 * 2 ** i)
            continue
        return r
    return r


def escribir_csv(ruta: Path, filas: list[dict], campos: list[str]) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with ruta.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=campos)
        w.writeheader()
        w.writerows(filas)


def leer_csv(ruta: Path) -> list[dict]:
    with ruta.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def cdx(patron: str, **filtros) -> list[dict]:
    """Todas las capturas (sin collapse) de un patrón de URL."""
    url = ("http://web.archive.org/cdx/search/cdx?url=" + patron +
           "&output=json&fl=timestamp,original,statuscode,digest,length")
    for k, v in filtros.items():
        url += f"&{k}={v}"
    r = get(url)
    r.raise_for_status()
    if not r.text.strip():
        return []
    filas = r.json()
    return [dict(zip(filas[0], f)) for f in filas[1:]]
