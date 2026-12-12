"""Tests de los scripts de backup/verify/restore de `ops/`.

No simulan los scripts: corren `bash` sobre el script real con `subprocess`,
contra backups sinteticos en un directorio temporal. Ninguno necesita servidor:
`pg_restore --list` lee el archivo, y el restore en modo `--dry-run` valida y
muestra el plan sin contactar a Postgres.

`_DUMP_GOLDEN_B64` es un archivo custom de `pg_dump` real y minusculo (una tabla
con una fila). Hace falta que sea real porque el verificador abre el TOC: un
dump falso con el hash correcto tiene que ser rechazado, y eso es justamente uno
de los casos que se testean.
"""

from __future__ import annotations

import base64
import hashlib
import os
import subprocess
from pathlib import Path

import pytest

# ingest/tests/test_backup.py -> ingest/tests -> ingest -> raiz del repo
RAIZ_REPO = Path(__file__).resolve().parents[2]
SCRIPT_BACKUP = RAIZ_REPO / "ops" / "backup-observatorio.sh"
SCRIPT_VERIFY = RAIZ_REPO / "ops" / "verify-backup.sh"
SCRIPT_RESTORE = RAIZ_REPO / "ops" / "restore-backup.sh"
SCRIPT_DUMP = RAIZ_REPO / "ops" / "validar-dump.sh"

_DUMP_GOLDEN_B64 = (
    "UEdETVABEAAECAEBADkAAAAABQAAAAANAAAAABAAAAAABwAAAAB+AAAAAAAAAAAAEwAAAHJl"
    "c3RvcmVfZml4dHVyZV90bXAAEAAAADE3LjExIChIb21lYnJldykAEAAAADE3LjExIChIb21l"
    "YnJldykABwAAAAD1DgAAAAAAAAAAAQAAADAAAQAAADAACAAAAEVOQ09ESU5HAAgAAABFTkNP"
    "RElORwACAAAAAB4AAABTRVQgY2xpZW50X2VuY29kaW5nID0gJ1VURjgnOwoBAQAAAAEBAAAA"
    "AQEAAAABAQAAAAEBAAAAAAAAAAABAQAAAAAFAAAAZmFsc2UBAQAAAAMAAAAAAAAAAAD2DgAA"
    "AAAAAAAAAQAAADAAAQAAADAACgAAAFNURFNUUklOR1MACgAAAFNURFNUUklOR1MAAgAAAAAo"
    "AAAAU0VUIHN0YW5kYXJkX2NvbmZvcm1pbmdfc3RyaW5ncyA9ICdvbic7CgEBAAAAAQEAAAAB"
    "AQAAAAEBAAAAAQEAAAAAAAAAAAEBAAAAAAUAAABmYWxzZQEBAAAAAwAAAAAAAAAAAPcOAAAA"
    "AAAAAAABAAAAMAABAAAAMAAKAAAAU0VBUkNIUEFUSAAKAAAAU0VBUkNIUEFUSAACAAAAADgA"
    "AABTRUxFQ1QgcGdfY2F0YWxvZy5zZXRfY29uZmlnKCdzZWFyY2hfcGF0aCcsICcnLCBmYWxz"
    "ZSk7CgEBAAAAAQEAAAABAQAAAAEBAAAAAQEAAAAAAAAAAAEBAAAAAAUAAABmYWxzZQEBAAAA"
    "AwAAAAAAAAAAAPgOAAAAAAAAAAAEAAAAMTI2MgAFAAAAMjgzNTUAEwAAAHJlc3RvcmVfZml4"
    "dHVyZV90bXAACAAAAERBVEFCQVNFAAIAAAAAfwAAAENSRUFURSBEQVRBQkFTRSByZXN0b3Jl"
    "X2ZpeHR1cmVfdG1wIFdJVEggVEVNUExBVEUgPSB0ZW1wbGF0ZTAgRU5DT0RJTkcgPSAnVVRG"
    "OCcgTE9DQUxFX1BST1ZJREVSID0gbGliYyBMT0NBTEUgPSAnZW5fVVMuVVRGLTgnOwoAIwAA"
    "AERST1AgREFUQUJBU0UgcmVzdG9yZV9maXh0dXJlX3RtcDsKAQEAAAABAQAAAAEBAAAAAQEA"
    "AAAAAAAAAAAKAAAAc2VicGVsZWxsYQAFAAAAZmFsc2UBAQAAAAMAAAAAAAAAAADZAAAAAAAA"
    "AAAABAAAADEyNTkABQAAADI4MzU2AAEAAAB0AAUAAABUQUJMRQACAAAAAD8AAABDUkVBVEUg"
    "VEFCTEUgcHVibGljLnQgKAogICAgaWQgaW50ZWdlciBOT1QgTlVMTCwKICAgIHMgdGV4dAop"
    "OwoAFQAAAERST1AgVEFCTEUgcHVibGljLnQ7CgEBAAAAAAYAAABwdWJsaWMAAAAAAAAEAAAA"
    "aGVhcAByAAAAAAoAAABzZWJwZWxlbGxhAAUAAABmYWxzZQEBAAAAAwAAAAAAAAAAAPIOAAAA"
    "AQAAAAABAAAAMAAFAAAAMjgzNTYAAQAAAHQACgAAAFRBQkxFIERBVEEAAwAAAAEBAAAAAQEA"
    "AAAAIgAAAENPUFkgcHVibGljLnQgKGlkLCBzKSBGUk9NIHN0ZGluOwoABgAAAHB1YmxpYwEB"
    "AAAAAQEAAAAAAAAAAAAKAAAAc2VicGVsZWxsYQAFAAAAZmFsc2UAAwAAADIxNwEBAAAAAiQG"
    "AAAAAAAAAGAOAAAAAAAAAAAEAAAAMjYwNgAFAAAAMjgzNjIACAAAAHQgdF9wa2V5AAoAAABD"
    "T05TVFJBSU5UAAQAAAAARgAAAEFMVEVSIFRBQkxFIE9OTFkgcHVibGljLnQKICAgIEFERCBD"
    "T05TVFJBSU5UIHRfcGtleSBQUklNQVJZIEtFWSAoaWQpOwoAMgAAAEFMVEVSIFRBQkxFIE9O"
    "TFkgcHVibGljLnQgRFJPUCBDT05TVFJBSU5UIHRfcGtleTsKAQEAAAAABgAAAHB1YmxpYwAA"
    "AAAAAQEAAAAAAAAAAAAKAAAAc2VicGVsZWxsYQAFAAAAZmFsc2UAAwAAADIxNwEBAAAAAwAA"
    "AAAAAAAAAQDyDgAAABEAAAB4nDPkTOSK0ePi4gIAB60BTgAAAAAA"
)

ARTEFACTOS = ("observatorio.dump", "README.txt")


def _escribir_manifiesto(dir_backup: Path, nombres: tuple[str, ...] = ARTEFACTOS) -> None:
    """Rehace SHA256SUMS con los hashes reales y los nombres que se le pidan."""
    lineas = []
    for nombre_real, nombre_manifiesto in zip(ARTEFACTOS, nombres):
        digest = hashlib.sha256((dir_backup / nombre_real).read_bytes()).hexdigest()
        lineas.append(f"{digest}  {nombre_manifiesto}")
    (dir_backup / "SHA256SUMS").write_text("\n".join(lineas) + "\n")


def armar_backup(tmp_path: Path, nombres: tuple[str, ...] = ARTEFACTOS) -> Path:
    dir_backup = tmp_path / "backup"
    dir_backup.mkdir()
    (dir_backup / "observatorio.dump").write_bytes(base64.b64decode(_DUMP_GOLDEN_B64))
    (dir_backup / "README.txt").write_text("Backup sintetico de prueba\n")
    _escribir_manifiesto(dir_backup, nombres)
    return dir_backup


def _entorno() -> dict[str, str]:
    entorno = dict(os.environ)
    # Nada de credenciales ni de puertos heredados: estos casos no deben tocar
    # el servidor, y si alguno lo intentara tiene que fallar de forma visible.
    for clave in ("PGPASSWORD", "DATABASE_URL"):
        entorno.pop(clave, None)
    return entorno


def correr_verify(dir_backup: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(SCRIPT_VERIFY), str(dir_backup)],
        cwd=RAIZ_REPO,
        text=True,
        capture_output=True,
        check=False,
        env=_entorno(),
    )


def correr_restore(
    dir_backup: Path,
    db_destino: str = "restore_test",
    *flags: str,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            "bash",
            str(SCRIPT_RESTORE),
            "--backup-dir",
            str(dir_backup),
            "--target-db",
            db_destino,
            *flags,
        ],
        cwd=RAIZ_REPO,
        text=True,
        capture_output=True,
        check=False,
        env=_entorno(),
    )


# --- verificador ------------------------------------------------------------


def test_verify_acepta_manifiesto_relativo_valido(tmp_path):
    resultado = correr_verify(armar_backup(tmp_path))

    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert "backup integro y legible" in resultado.stdout


def test_verify_rechaza_ruta_absoluta(tmp_path):
    dir_backup = armar_backup(tmp_path, ("/tmp/observatorio.dump", "README.txt"))

    resultado = correr_verify(dir_backup)

    assert resultado.returncode != 0
    assert "ruta no relativa" in resultado.stderr


def test_verify_rechaza_traversal(tmp_path):
    dir_backup = armar_backup(tmp_path, ("../observatorio.dump", "README.txt"))

    resultado = correr_verify(dir_backup)

    assert resultado.returncode != 0
    assert "ruta no relativa" in resultado.stderr


def test_verify_rechaza_symlink_en_el_manifiesto(tmp_path):
    """Un symlink hace que el manifiesto hable de un archivo de afuera."""
    dir_backup = armar_backup(tmp_path)
    afuera = tmp_path / "afuera.txt"
    afuera.write_text("contenido que vive fuera del backup\n")
    (dir_backup / "README.txt").unlink()
    (dir_backup / "README.txt").symlink_to(afuera)

    # El hash se calcula sobre el destino, asi que el manifiesto es coherente:
    # lo unico que delata el ataque es que la entrada sea un link.
    lineas = [
        f"{hashlib.sha256((dir_backup / 'observatorio.dump').read_bytes()).hexdigest()}  observatorio.dump",
        f"{hashlib.sha256(afuera.read_bytes()).hexdigest()}  README.txt",
    ]
    (dir_backup / "SHA256SUMS").write_text("\n".join(lineas) + "\n")

    resultado = correr_verify(dir_backup)

    assert resultado.returncode != 0
    assert "symlink" in resultado.stderr


def test_verify_rechaza_archivo_inesperado(tmp_path):
    dir_backup = armar_backup(tmp_path)
    extra = dir_backup / "extra.bin"
    extra.write_bytes(b"algo que nadie pidio")
    with (dir_backup / "SHA256SUMS").open("a") as fh:
        fh.write(f"{hashlib.sha256(extra.read_bytes()).hexdigest()}  extra.bin\n")

    resultado = correr_verify(dir_backup)

    assert resultado.returncode != 0
    assert "archivo inesperado" in resultado.stderr


def test_verify_rechaza_dump_alterado(tmp_path):
    dir_backup = armar_backup(tmp_path)
    (dir_backup / "observatorio.dump").write_bytes(b"otra cosa")

    resultado = correr_verify(dir_backup)

    assert resultado.returncode != 0


def test_verify_rechaza_dump_ilegible_con_hash_coherente(tmp_path):
    """Hash correcto no es lo mismo que dump restaurable."""
    dir_backup = armar_backup(tmp_path)
    (dir_backup / "observatorio.dump").write_bytes(b"no soy un archivo de pg_dump")
    _escribir_manifiesto(dir_backup)

    resultado = correr_verify(dir_backup)

    assert resultado.returncode != 0
    assert "no es un archivo de pg_dump legible" in resultado.stderr


def test_un_indice_valido_no_oculta_datos_truncados(tmp_path):
    carpeta = armar_backup(tmp_path)
    dump = carpeta / "observatorio.dump"
    dump.write_bytes(dump.read_bytes()[:-14])
    _escribir_manifiesto(carpeta)
    resultado = correr_verify(carpeta)
    assert resultado.returncode != 0
    assert "extraer todos los datos" in resultado.stderr
    assert "backup integro" not in resultado.stdout
    assert correr_restore(carpeta).returncode != 0


@pytest.mark.parametrize("salida,estado,motivo", [
    ("1; lista incompleta", 1, "PG_BIN"),
    ("; sin entradas", 0, "no tiene entradas"),
    ("", 1, "PG_BIN"),
])
def test_un_fallo_al_leer_el_indice_se_propaga(tmp_path, monkeypatch, salida, estado, motivo):
    restaurador = tmp_path / "pg_restore"
    restaurador.write_text(
        f"#!/bin/sh\necho '{salida}'\necho 'dato privado del archivo' >&2\nexit {estado}\n"
    )
    restaurador.chmod(0o700)
    monkeypatch.setenv("PG_BIN", str(tmp_path))
    resultado = correr_verify(armar_backup(tmp_path))
    assert resultado.returncode != 0
    assert motivo in resultado.stderr
    assert "dato privado" not in resultado.stdout + resultado.stderr


def test_rechaza_manifiesto_enlazado(tmp_path):
    carpeta = armar_backup(tmp_path)
    original = carpeta / "SHA256SUMS"
    externo = original.rename(tmp_path / "suma")
    original.symlink_to(externo)
    resultado = correr_verify(carpeta)
    assert resultado.returncode != 0
    assert "symlink" in resultado.stderr


# --- restore ----------------------------------------------------------------


def test_restore_por_defecto_es_dry_run_y_no_destruye_nada(tmp_path):
    dir_backup = armar_backup(tmp_path)

    resultado = correr_restore(dir_backup)

    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert "DRY-RUN" in resultado.stdout
    assert "no se creo ninguna base" in resultado.stdout
    assert sorted(p.name for p in dir_backup.iterdir()) == [
        "README.txt",
        "SHA256SUMS",
        "observatorio.dump",
    ]


def test_restore_rechaza_la_base_de_produccion_incluso_con_confirm(tmp_path):
    dir_backup = armar_backup(tmp_path)

    resultado = correr_restore(dir_backup, "observatorio", "--confirm")

    assert resultado.returncode != 0
    assert "nunca se restaura sobre la base de produccion observatorio" in resultado.stderr
    assert "Creando" not in resultado.stdout


def test_restore_rechaza_destino_sin_prefijo_reservado(tmp_path):
    dir_backup = armar_backup(tmp_path)

    resultado = correr_restore(dir_backup, "observatorio_prod", "--confirm")

    assert resultado.returncode != 0
    assert "prefijo reservado restore_" in resultado.stderr


def test_restore_valida_el_manifiesto_antes_de_mostrar_el_plan(tmp_path):
    dir_backup = armar_backup(tmp_path, ("../observatorio.dump", "README.txt"))

    resultado = correr_restore(dir_backup)

    assert resultado.returncode != 0
    assert "ruta no relativa" in resultado.stderr
    assert "DRY-RUN" not in resultado.stdout


def test_restore_no_contiene_operaciones_destructivas():
    """Un restore que puede destruir la base viva es una bomba: que no exista."""
    texto = SCRIPT_RESTORE.read_text()

    for prohibido in ("DROP DATABASE", "drop database", "dropdb", "--clean", "--create", "--if-exists"):
        assert prohibido not in texto, f"el script de restore menciona {prohibido}"


@pytest.mark.parametrize(
    "script", [SCRIPT_BACKUP, SCRIPT_VERIFY, SCRIPT_RESTORE, SCRIPT_DUMP], ids=lambda p: p.name
)
def test_los_scripts_no_ecoan_credenciales(script):
    """La cadena de conexion y la password nunca van al log."""
    texto = script.read_text()
    codigo = "\n".join(
        linea for linea in texto.splitlines() if not linea.strip().startswith("#")
    )

    # Los scripts solo pueden nombrarlas en comentarios: ningun comando las lee
    # ni las imprime, y `set -x` volcaria todo al log.
    assert "PGPASSWORD" not in codigo
    assert "DATABASE_URL" not in codigo
    assert "set -x" not in texto
