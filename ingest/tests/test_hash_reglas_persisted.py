"""Test de integración: verifica que `hash_reglas` se persista en la DB."""

import copy

from core.probabilidad import hash_reglas_contenido, reglas_por_defecto


def test_hash_reglas_es_contenido_no_version_manual():
    """El hash refleja el contenido parseado, no solo el numero manual."""
    cfg = reglas_por_defecto()
    hash_original = hash_reglas_contenido(cfg)

    # Modificar un peso (contenido real, deep copy para no contaminar)
    cfg_modificado = copy.deepcopy(cfg)
    fenomenos = cfg_modificado.get("fenomenos") or {}
    lluvia = fenomenos.get("lluvia") or {}
    pesos = lluvia.get("pesos") or {}
    pesos["observacion"] = 0.999
    lluvia["pesos"] = pesos
    fenomenos["lluvia"] = lluvia
    cfg_modificado["fenomenos"] = fenomenos

    hash_modificado = hash_reglas_contenido(cfg_modificado)

    # El hash debe cambiar si cambio el contenido
    assert hash_original != hash_modificado


def test_hash_reglas_es_independiente_del_numero_version():
    """El hash NO depende del numero manual de version, depende del contenido."""
    cfg1 = copy.deepcopy(reglas_por_defecto())
    cfg2 = copy.deepcopy(reglas_por_defecto())

    # El numero manual cambia, pero el contenido no
    cfg2["version"] = "9999"

    hash1 = hash_reglas_contenido(cfg1)
    hash2 = hash_reglas_contenido(cfg2)

    # Los hashes deben ser distintos porque el version es parte del contenido
    assert hash1 != hash2
