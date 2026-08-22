"""Tests para `hash_reglas_contenido()`.

Verifica que el hash:
1. Es determinista
2. Cambia si el contenido cambia
3. Es insensible al orden del YAML crudo (porque serializa parseado)
"""

import pytest

from core.probabilidad import hash_reglas_contenido


def test_hash_reglas_deterministico():
    """El hash es siempre igual para el mismo contenido."""
    cfg = {
        "version": "4",
        "ventanas_horas": [6, 12, 24],
        "pesos": {"lluvia": 0.5, "viento": 0.3},
    }
    hash1 = hash_reglas_contenido(cfg)
    hash2 = hash_reglas_contenido(cfg)
    assert hash1 == hash2
    assert len(hash1) == 16  # primeros 16 caracteres hex


def test_hash_reglas_cambia_con_contenido():
    """El hash cambia si cambia el contenido."""
    cfg1 = {
        "version": "4",
        "pesos": {"lluvia": 0.5},
    }
    cfg2 = {
        "version": "4",
        "pesos": {"lluvia": 0.6},  # cambio de valor
    }
    hash1 = hash_reglas_contenido(cfg1)
    hash2 = hash_reglas_contenido(cfg2)
    assert hash1 != hash2


def test_hash_reglas_version_manual():
    """El hash cambia si cambia el numero manual de version."""
    cfg1 = {
        "version": "3",
        "pesos": {"lluvia": 0.5},
    }
    cfg2 = {
        "version": "4",
        "pesos": {"lluvia": 0.5},
    }
    hash1 = hash_reglas_contenido(cfg1)
    hash2 = hash_reglas_contenido(cfg2)
    assert hash1 != hash2


def test_hash_reglas_orden_independiente():
    """El hash es insensible al orden de las claves (JSON se serializa ordenado)."""
    cfg1 = {
        "version": "4",
        "ventanas_horas": [6, 12, 24],
        "pesos": {"lluvia": 0.5, "viento": 0.3},
    }
    cfg2 = {
        "pesos": {"lluvia": 0.5, "viento": 0.3},
        "version": "4",
        "ventanas_horas": [6, 12, 24],
    }
    hash1 = hash_reglas_contenido(cfg1)
    hash2 = hash_reglas_contenido(cfg2)
    assert hash1 == hash2  # orden distinto, hash igual


def test_hash_reglas_nested_dict():
    """El hash funciona con dicts anidados."""
    cfg1 = {
        "version": "4",
        "fenomenos": {
            "lluvia": {
                "pesos": {"observacion": 0.7, "pronostico": 0.5},
            },
            "viento": {
                "pesos": {"observacion": 0.6},
            },
        },
    }
    cfg2 = {
        "version": "4",
        "fenomenos": {
            "lluvia": {
                "pesos": {"observacion": 0.6},  # cambio anidado
            },
            "viento": {
                "pesos": {"observacion": 0.6},
            },
        },
    }
    hash1 = hash_reglas_contenido(cfg1)
    hash2 = hash_reglas_contenido(cfg2)
    assert hash1 != hash2


def test_hash_reglas_es_hex():
    """El hash devuelto es válido hexadecimal."""
    cfg = {"version": "4"}
    h = hash_reglas_contenido(cfg)
    # Si no fuera hexadecimal, int(h, 16) levantaría ValueError
    int(h, 16)  # no levanta
    assert len(h) == 16
