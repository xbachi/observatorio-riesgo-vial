"""Conversión de hora local argentina a UTC. Argentina es UTC-3 fijo, sin horario de verano desde 2009."""
import re
from datetime import datetime, timedelta, timezone

ART = timezone(timedelta(hours=-3), "America/Argentina/Buenos_Aires")
RX_LOCAL = re.compile(r"(\d{2})/(\d{2})/(\d{4})\s*(?:-\s*(\d{1,2}):(\d{2}))?")


def local_a_utc(texto: str) -> datetime | None:
    """'09/02/2026 - 12:30' (hora local publicada) → datetime UTC. Sin hora ⇒ None: no se inventa."""
    m = RX_LOCAL.fullmatch(texto.strip())
    if not m or m.group(4) is None:
        return None
    d, mo, y, h, mi = (int(x) for x in m.groups())
    return datetime(y, mo, d, h, mi, tzinfo=ART).astimezone(timezone.utc)
