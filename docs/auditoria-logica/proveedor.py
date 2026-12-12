"""Reproduce un índice duplicado y un límite de descarga en el ensayo local."""
from pathlib import Path

import httpx

from core.db import obtener_conexion
from core.runner import ejecutar_fuente
from sources.smn_cap import fuente as cap


def entregar():
    with obtener_conexion() as con, con.cursor() as cur:
        if (not __debug__ or con.info.dbname != "observatorio_e2e"
                or con.info.host not in ("127.0.0.1", "localhost", "::1")):
            raise SystemExit("Sólo se admite la base local observatorio_e2e del ensayo")
        cur.execute("""SELECT count(*) AS n FROM ingestion_runs r
                       JOIN sources s ON s.id=r.source_id WHERE s.clave='smn_cap'""")
        if cur.fetchone()["n"]:
            raise SystemExit("El ensayo requiere la fuente smn_cap sin corridas anteriores")

    rutas = [f"https://prueba.invalid/feeds/CAP/{i}.xml" for i in range(3)]
    rss = "<rss><channel>" + "".join(
        f"<item><link>{url}</link></item>" for url in [rutas[0], *rutas]
    ) + "</channel></rss>"
    muestras = Path(cap.__file__).parent / "muestras"
    llamadas = []

    def proveedor(request):
        url = str(request.url)
        llamadas.append(url)
        if url == cap.FEED_ALERTAS:
            return httpx.Response(200, text=rss)
        if url == cap.FEED_ACP_CAP:
            return httpx.Response(200, text=(muestras / "rss_acp_sin_avisos_2026-08-17.xml").read_text())
        if url == rutas[0]:
            return httpx.Response(200, text=(muestras / "cap_tormentas_2026-08-17.xml").read_text())
        return httpx.Response(429, headers={"Retry-After": "7200"})

    with httpx.Client(transport=httpx.MockTransport(proveedor)) as http:
        resultado = ejecutar_fuente(cap.FuenteSmnCap(http))
    assert llamadas == [*cap.FEEDS, *rutas[:2]]
    assert resultado["estado"] == "parcial" and resultado["clase_fallo"] == "RATE_LIMIT"
    assert resultado["nuevos"] == 1
    print("Proveedor simulado. Un archivo recibido, uno fallido y uno pendiente.")


if __name__ == "__main__":
    entregar()
