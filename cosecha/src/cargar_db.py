"""Paso 4: carga data/*.csv en el esquema `cosecha` de Postgres (psql + COPY; no usa el código de ingest/)."""
import os, subprocess
from comun import DATA, RAIZ

URL = os.getenv("DATABASE_URL", "postgresql://localhost:5433/observatorio")


def psql(sql: str) -> None:
    subprocess.run(["psql", URL, "-v", "ON_ERROR_STOP=1", "-q", "-c", sql], check=True)


if __name__ == "__main__":
    subprocess.run(["psql", URL, "-v", "ON_ERROR_STOP=1", "-q", "-f", str(RAIZ / "db" / "cosecha.sql")], check=True)
    for tabla, archivo in (("observaciones_pasos", "observaciones_pasos.csv"), ("eventos", "eventos.csv")):
        psql(f"TRUNCATE cosecha.{tabla}")
        psql(f"\\copy cosecha.{tabla} FROM '{DATA / archivo}' WITH (FORMAT csv, HEADER, NULL '')")
        n = subprocess.run(["psql", URL, "-Atc", f"SELECT count(*) FROM cosecha.{tabla}"], capture_output=True, text=True).stdout.strip()
        print(tabla, n)
