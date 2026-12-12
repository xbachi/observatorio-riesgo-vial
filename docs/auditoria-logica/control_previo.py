"""Prueba los códigos de salida del control previo sin red, base ni credenciales.

Usa el script real con dobles de los procesos externos. El control completo
con servidor, pruebas y compilación se ejecuta por separado.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile


def probar(raiz):
    for carpeta in ["ops", "web", "ingest", "backups/uno", "bin"]:
        (raiz / carpeta).mkdir(parents=True)
    release = raiz / "ops/release-check.sh"
    shutil.copy(Path(__file__).resolve().parents[2] / "ops/release-check.sh", release)
    for nombre in ["ops/verify-backup.sh", "bin/pnpm", "bin/node", "bin/uv"]:
        (raiz / nombre).write_text("#!/bin/sh\nexit 0\n")
        (raiz / nombre).chmod(0o700)
    curl = raiz / "bin/curl"
    curl.write_text("""#!/bin/bash
case "$*" in
  *time_total*)
    tipo=text/html
    if [[ "$*" == *"/api/"* && "$MODO" != html ]]; then tipo=application/json; fi
    echo "200 0.02 $tipo; charset=utf-8"
    ;;
  *)
    case "$MODO" in
      sinconexion) echo 000; exit 7 ;;
      redireccion) echo 307 ;;
      error) echo 500 ;;
      *) echo 200 ;;
    esac
    ;;
esac
""")
    curl.chmod(0o700)
    for modo, codigo in [
        ("normal", 0), ("sinconexion", 3), ("redireccion", 1),
        ("error", 1), ("html", 1), ("rapido", 3),
    ]:
        env = {
            "PATH": f"{raiz}/bin:/usr/bin:/bin", "MODO": modo, "BACKUP_ROOT": str(raiz / "backups"),
            "HOME": str(raiz), "URL_WEB": "http://127.0.0.1:1",
        }
        cmd = ["bash", str(release)]
        if modo == "rapido":
            cmd.append("--rapido")
        res = subprocess.run(cmd, cwd=raiz, env=env, capture_output=True, text=True, timeout=15)
        assert res.returncode == codigo, (modo, res.stderr, res.stdout[-240:])
        assert ("todo en verde" in res.stdout) == (modo == "normal"), modo
        if modo == "normal":
            assert res.stdout.count("ok: web: GET") == 19
        print(modo, codigo)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Ejecutar Python con aserciones habilitadas")
    with tempfile.TemporaryDirectory() as carpeta:
        probar(Path(carpeta))
