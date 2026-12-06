"""Tests de `core/config_guard.py`: la validación que bloquea el arranque.

Todos puros (sin Postgres): `validar_arranque` recibe `database_url` como
parámetro, así que no hace falta una conexión real para probar cada rama.
El único test que sí levanta un proceso aparte es
`test_import_de_core_db_falla_con_variables_invalidas`, que es la prueba que
define la tarea del lado Python: `import core.db` con un entorno inseguro
tiene que morir ANTES de que el proceso llegue a abrir una conexión.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from core.config_guard import (
    ErrorConfiguracion,
    _errores_database_url,
    _errores_tomtom,
    _errores_webhook,
    _es_placeholder,
    validar_arranque,
)

URL_LOCAL_SIN_CREDENCIALES = "postgresql://localhost:5433/observatorio"
URL_REMOTA_VALIDA = "postgresql://obs_app:una-clave-bien-larga-y-real@db.interno.example.com:5432/observatorio?sslmode=require"


# ---------------------------------------------------------------------------
# Decisión 2: el corte por entorno, y que `development` no tape lo universal
# ---------------------------------------------------------------------------


def test_development_sin_nada_configurado_no_rompe(monkeypatch):
    """El estado de HOY del `.env` de este equipo: nada de TomTom ni de
    webhook seteado a mano, `DATABASE_URL` local sin credenciales.  Si esto
    rompe, el scheduler no arranca — es la salvaguarda explícita del handoff."""
    monkeypatch.delenv("ENTORNO", raising=False)
    monkeypatch.delenv("TOMTOM_API_KEY", raising=False)
    monkeypatch.delenv("ALERTAS_WEBHOOK_URL", raising=False)
    validar_arranque(database_url=URL_LOCAL_SIN_CREDENCIALES)


def test_development_no_exige_credenciales_de_database_url(monkeypatch):
    monkeypatch.setenv("ENTORNO", "development")
    monkeypatch.delenv("TOMTOM_API_KEY", raising=False)
    monkeypatch.delenv("ALERTAS_WEBHOOK_URL", raising=False)
    validar_arranque(database_url="postgresql://localhost:5433/lo-que-sea")


def test_development_no_salva_si_ya_rompio_algo_universal(monkeypatch):
    """`if development and not errores` — un error universal (TomTom acá)
    hace que development NO alcance, y de paso se exige también la
    infraestructura compartida (decisión 1: todo junto, no fail-on-first)."""
    monkeypatch.setenv("ENTORNO", "development")
    monkeypatch.setenv("TOMTOM_API_KEY", "changeme")
    monkeypatch.delenv("ALERTAS_WEBHOOK_URL", raising=False)
    with pytest.raises(ErrorConfiguracion) as exc:
        validar_arranque(database_url=URL_LOCAL_SIN_CREDENCIALES)
    mensaje = str(exc.value)
    assert "TOMTOM_API_KEY" in mensaje
    # La infraestructura compartida también se evaluó: no es fail-on-first.
    assert "DATABASE_URL" in mensaje


def test_fuera_de_development_exige_database_url_con_tls_y_credenciales(monkeypatch):
    monkeypatch.setenv("ENTORNO", "produccion")
    monkeypatch.delenv("TOMTOM_API_KEY", raising=False)
    monkeypatch.delenv("ALERTAS_WEBHOOK_URL", raising=False)
    with pytest.raises(ErrorConfiguracion) as exc:
        validar_arranque(database_url=URL_LOCAL_SIN_CREDENCIALES)
    mensaje = str(exc.value)
    assert "usuario y contraseña" in mensaje
    assert "sslmode" in mensaje


def test_fuera_de_development_con_database_url_correcta_no_rompe(monkeypatch):
    monkeypatch.setenv("ENTORNO", "produccion")
    monkeypatch.delenv("TOMTOM_API_KEY", raising=False)
    monkeypatch.delenv("ALERTAS_WEBHOOK_URL", raising=False)
    validar_arranque(database_url=URL_REMOTA_VALIDA)


# ---------------------------------------------------------------------------
# TomTom
# ---------------------------------------------------------------------------


def test_tomtom_api_key_ausente_no_es_error(monkeypatch):
    """No hay `TOMTOM_ENABLED`: la key se pide recién al correr esa fuente."""
    monkeypatch.delenv("TOMTOM_API_KEY", raising=False)
    assert _errores_tomtom() == []


def test_tomtom_api_key_real_no_es_error(monkeypatch):
    monkeypatch.setenv("TOMTOM_API_KEY", "a1b2c3d4e5f6-clave-real-de-tomtom")
    assert _errores_tomtom() == []


@pytest.mark.parametrize("valor", ["", "  ", "changeme", "PASSWORD", "risk"])
def test_tomtom_api_key_placeholder_es_error(monkeypatch, valor):
    monkeypatch.setenv("TOMTOM_API_KEY", valor)
    errores = _errores_tomtom()
    if valor.strip():
        assert any("TOMTOM_API_KEY" in e for e in errores)
    else:
        # Vacía o sólo espacios: no se distingue de ausente (`.strip()` en
        # el propio chequeo la trata como "no declarada").
        assert errores == []


# El endpoint de TomTom NO se valida en el guard de arranque: es una constante
# del código, no configuración, y meterla acá obligaba a que `core/db.py` —vía
# `config_guard`— arrastrara módulos de `sources/` en cada arranque. La
# comprobación vive en `tests/test_tomtom.py`, que es donde corresponde.


# ---------------------------------------------------------------------------
# Webhook de alertas — reusa `core.alertas.validar_destino`
# ---------------------------------------------------------------------------


def test_webhook_ausente_no_es_error(monkeypatch):
    monkeypatch.delenv("ALERTAS_WEBHOOK_URL", raising=False)
    assert _errores_webhook() == []


def test_webhook_fuera_de_la_allowlist_bloquea_el_arranque(monkeypatch):
    """`alertas.yaml` trae `hosts_permitidos: []` por defecto en este repo:
    cualquier URL declarada sin ampliar esa lista tiene que fallar, y sin
    tocar la red (la allowlist se evalúa antes de resolver DNS)."""
    monkeypatch.setenv("ALERTAS_WEBHOOK_URL", "https://avisos.no-autorizado.example.com/hook")
    errores = _errores_webhook()
    assert len(errores) == 1
    assert "ALERTAS_WEBHOOK_URL" in errores[0]
    # El detalle (que sí lleva el hostname) queda en el log, no acá.
    assert "no-autorizado.example.com" not in errores[0]


def test_webhook_http_bloquea_el_arranque(monkeypatch):
    monkeypatch.setenv("ALERTAS_WEBHOOK_URL", "http://avisos.example.com/hook")
    errores = _errores_webhook()
    assert len(errores) == 1


# ---------------------------------------------------------------------------
# DATABASE_URL
# ---------------------------------------------------------------------------


def test_database_url_esquema_invalido():
    errores = _errores_database_url("mysql://user:pass@db.example.com/observatorio?sslmode=require")
    assert any("esquema" in e for e in errores)


def test_database_url_sin_password():
    errores = _errores_database_url("postgresql://obs_app@db.example.com/observatorio?sslmode=require")
    assert any("usuario y contraseña" in e for e in errores)


def test_database_url_password_de_ejemplo():
    errores = _errores_database_url(
        "postgresql://obs_app:changeme@db.example.com/observatorio?sslmode=require"
    )
    assert any("contraseña de ejemplo" in e for e in errores)


def test_database_url_password_de_ejemplo_url_encodeada():
    """`unquote()` primero: un placeholder URL-encodeado sigue siendo el
    mismo placeholder — sin decodificar, `s%65cret` no matchea `secret`."""
    password_encodeada = "s%65cret"  # %65 == "e": decodeada da "secret"
    assert password_encodeada != "secret"  # de verdad está encodeada
    assert _es_placeholder("secret")  # confirma que "secret" es la palabra de la lista
    errores = _errores_database_url(
        f"postgresql://obs_app:{password_encodeada}@db.example.com/observatorio?sslmode=require"
    )
    assert any("contraseña de ejemplo" in e for e in errores)


def test_database_url_sin_sslmode():
    errores = _errores_database_url("postgresql://obs_app:una-clave-real@db.example.com/observatorio")
    assert any("sslmode" in e for e in errores)


@pytest.mark.parametrize("sslmode", ["require", "verify-ca", "verify-full"])
def test_database_url_sslmode_valido_no_rompe_ese_chequeo(sslmode):
    errores = _errores_database_url(
        f"postgresql://obs_app:una-clave-real@db.example.com/observatorio?sslmode={sslmode}"
    )
    assert not any("sslmode" in e for e in errores)


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "[::1]"])
def test_database_url_localhost_es_valida_con_tls_y_credenciales(host):
    errores = _errores_database_url(
        f"postgresql://obs_app:una-clave-real@{host}:5433/observatorio?sslmode=require"
    )
    assert errores == []


def test_database_url_sin_host():
    errores = _errores_database_url("postgresql://obs_app:una-clave-real@/observatorio?sslmode=require")
    assert any("host" in e for e in errores)


def test_database_url_correcta_no_tiene_errores():
    assert _errores_database_url(URL_REMOTA_VALIDA) == []


# ---------------------------------------------------------------------------
# Decisión 1: todos los errores juntos, deduplicados preservando orden
# ---------------------------------------------------------------------------


def test_acumula_todos_los_errores_de_una_sola_vez(monkeypatch):
    monkeypatch.setenv("ENTORNO", "produccion")
    monkeypatch.setenv("TOMTOM_API_KEY", "changeme")
    monkeypatch.setenv("ALERTAS_WEBHOOK_URL", "https://no-autorizado.example.com/hook")
    with pytest.raises(ErrorConfiguracion) as exc:
        validar_arranque(database_url="postgresql://localhost/observatorio")
    mensaje = str(exc.value)
    assert "TOMTOM_API_KEY" in mensaje
    assert "ALERTAS_WEBHOOK_URL" in mensaje
    assert "usuario y contraseña" in mensaje
    assert "sslmode" in mensaje


# ---------------------------------------------------------------------------
# Regla de forma: los mensajes nunca contienen el VALOR de la variable
# ---------------------------------------------------------------------------


def test_el_mensaje_de_error_no_contiene_valores_ni_urls(monkeypatch):
    contrasena_secreta = "hunter2-super-secreta"
    token_secreto = "tok_extremadamente_confidencial"
    monkeypatch.setenv("ENTORNO", "produccion")
    monkeypatch.setenv("TOMTOM_API_KEY", "changeme")
    monkeypatch.setenv(
        "ALERTAS_WEBHOOK_URL",
        f"https://interno.example.com/hook?token={token_secreto}",
    )
    with pytest.raises(ErrorConfiguracion) as exc:
        validar_arranque(
            database_url=f"postgresql://obs_app:{contrasena_secreta}@localhost:5433/observatorio"
        )
    mensaje = str(exc.value)
    # Ni la contraseña de la base, ni el token del webhook, ni el hostname
    # configurado (que sí puede aparecer en el log, pero no en la excepción).
    assert contrasena_secreta not in mensaje
    assert token_secreto not in mensaje
    assert "interno.example.com" not in mensaje
    assert "https://" not in mensaje


# ---------------------------------------------------------------------------
# Decisión 3: falla al IMPORTAR, no en un hook de arranque
# ---------------------------------------------------------------------------


def test_import_de_core_db_falla_con_variables_invalidas():
    """La prueba que define la tarea, del lado Python: `import core.db` con un
    entorno inseguro tiene que morir ahí mismo, antes de que el proceso
    llegue a abrir una conexión — no en el primer `obtener_conexion()`.

    No se toca el `TOMTOM_API_KEY` ni el `ALERTAS_WEBHOOK_URL` reales del
    `.env` de este equipo (se heredan tal cual del entorno del proceso
    padre): el punto de este test es sólo el corte de `DATABASE_URL` fuera de
    `development`.
    """
    raiz_ingest = Path(__file__).resolve().parents[1]
    entorno = os.environ.copy()
    entorno["PYTHONPATH"] = str(raiz_ingest)
    entorno["ENTORNO"] = "produccion"
    entorno["DATABASE_URL"] = "postgresql://localhost:5433/observatorio"
    resultado = subprocess.run(
        [sys.executable, "-c", "import core.db"],
        cwd=raiz_ingest,
        env=entorno,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert resultado.returncode != 0, resultado.stdout + resultado.stderr
    assert "ErrorConfiguracion" in resultado.stderr
    assert "Configuración insegura para el arranque" in resultado.stderr
