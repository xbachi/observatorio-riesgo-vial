"""El detector de config vieja: que avise cuando tiene que avisar, y sólo ahí.

Contexto en `core/config_frescura`: un `lru_cache` sobre un cargador de YAML hizo
que el scheduler DESHICIERA en silencio un cambio de configuración. Estos tests
fijan el comportamiento del detector, no del cache.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

from core.config_frescura import (
    TOLERANCIA_SEGUNDOS,
    aviso_de_config_vieja,
    configs_desactualizadas,
)


def _yaml(carpeta, nombre: str, hace_segundos: float) -> None:
    """Escribe un YAML con `mtime` desplazado hacia atrás/adelante del ahora."""
    ruta = carpeta / nombre
    ruta.write_text("clave: valor\n", encoding="utf-8")
    cuando = datetime.now(timezone.utc).timestamp() - hace_segundos
    os.utime(ruta, (cuando, cuando))


def test_config_tocada_despues_del_arranque_se_detecta(tmp_path):
    arrancado = datetime.now(timezone.utc) - timedelta(minutes=30)
    _yaml(tmp_path, "reglas.yaml", hace_segundos=60)  # tocada hace 1 min

    viejas = configs_desactualizadas(arrancado, tmp_path)

    assert [r.name for r, _ in viejas] == ["reglas.yaml"]


def test_config_anterior_al_arranque_no_molesta(tmp_path):
    """El caso normal: se arrancó DESPUÉS de editar. No hay nada que avisar."""
    arrancado = datetime.now(timezone.utc)
    _yaml(tmp_path, "reglas.yaml", hace_segundos=3600)

    assert configs_desactualizadas(arrancado, tmp_path) == []
    assert aviso_de_config_vieja(arrancado, tmp_path) is None


def test_no_grita_por_el_empate_de_mtime_con_el_arranque(tmp_path):
    """Un archivo escrito en el mismo instante del arranque NO es staleness.

    Sin la tolerancia, el redondeo del sistema de archivos produce un WARNING
    en cada arranque, y un aviso que aparece siempre se vuelve invisible.
    """
    arrancado = datetime.now(timezone.utc)
    _yaml(tmp_path, "reglas.yaml", hace_segundos=-(TOLERANCIA_SEGUNDOS / 2))

    assert configs_desactualizadas(arrancado, tmp_path) == []


def test_ordena_por_el_mas_recien_tocado_y_los_lista_a_todos(tmp_path):
    arrancado = datetime.now(timezone.utc) - timedelta(hours=2)
    _yaml(tmp_path, "vieja.yaml", hace_segundos=1800)
    _yaml(tmp_path, "nueva.yaml", hace_segundos=10)

    viejas = configs_desactualizadas(arrancado, tmp_path)

    assert [r.name for r, _ in viejas] == ["nueva.yaml", "vieja.yaml"]


def test_el_aviso_dice_que_hacer(tmp_path):
    """Un aviso que no trae el comando se ignora a la segunda vez."""
    arrancado = datetime.now(timezone.utc) - timedelta(minutes=30)
    _yaml(tmp_path, "no_impactos.yaml", hace_segundos=60)

    aviso = aviso_de_config_vieja(arrancado, tmp_path)

    assert aviso is not None
    assert "no_impactos.yaml" in aviso
    assert "launchctl kickstart" in aviso
    assert "DESHACER" in aviso


def test_carpeta_inexistente_no_revienta(tmp_path):
    """El detector no puede ser un modo de falla nuevo."""
    assert configs_desactualizadas(datetime.now(timezone.utc), tmp_path / "nada") == []


def test_solo_mira_yaml(tmp_path):
    arrancado = datetime.now(timezone.utc) - timedelta(minutes=30)
    (tmp_path / "notas.md").write_text("editado recién", encoding="utf-8")

    assert configs_desactualizadas(arrancado, tmp_path) == []
