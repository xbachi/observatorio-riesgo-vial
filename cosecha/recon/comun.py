import json, time, urllib.robotparser
from pathlib import Path
import httpx

UA = "observatorio-riesgo-vial/cosecha-recon (contacto: spelella@gmail.com)"
SALIDAS = Path(__file__).parent / "salidas"
_cli = httpx.Client(headers={"User-Agent": UA}, timeout=25, follow_redirects=True)
_robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
_ultimo = 0.0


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


def get(url: str, **kw) -> httpx.Response:
    global _ultimo
    if not permitido(url):
        raise PermissionError(f"robots.txt prohibe {url}")
    espera = 1.0 - (time.monotonic() - _ultimo)
    if espera > 0:
        time.sleep(espera)
    _ultimo = time.monotonic()
    return _cli.get(url, **kw)


def guardar(nombre: str, datos) -> None:
    (SALIDAS / f"{nombre}.json").write_text(json.dumps(datos, indent=1, ensure_ascii=False, default=str))
