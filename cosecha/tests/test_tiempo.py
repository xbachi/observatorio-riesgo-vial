import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from tiempo import local_a_utc


def test_local_art_a_utc_suma_tres_horas():
    assert local_a_utc("09/02/2026 - 12:30") == datetime(2026, 2, 9, 15, 30, tzinfo=timezone.utc)


def test_cruce_de_dia():
    assert local_a_utc("31/12/2025 - 22:15") == datetime(2026, 1, 1, 1, 15, tzinfo=timezone.utc)


def test_sin_hora_no_inventa():
    assert local_a_utc("09/02/2026") is None


def test_basura_no_inventa():
    assert local_a_utc("ayer") is None
