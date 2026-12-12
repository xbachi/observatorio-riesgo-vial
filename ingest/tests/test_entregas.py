"""Continuidad de lotes y pausas del proveedor. HTTP local, sin credenciales."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from core import probabilidad as motor, runner
from core.calidad import BalanceDescarga, CoberturaCorrida
from core.http import ClaseFallo, cargar_politicas, clasificar_fallo, cliente, pausa_indicada, segundos_reintento
from core.runner import DocumentoCrudo, FuenteBase, ejecutar_fuente
from core.salud_fuentes import registrar_resultado
from sources.siname.cliente import ClienteSiname, ErrorSiname, generar_token
from sources.smn_cap import fuente as cap

MUESTRAS = Path(cap.__file__).parent / "muestras"
SIN_AVISOS = (MUESTRAS / "rss_acp_sin_avisos_2026-08-17.xml").read_text()
TORMENTA = (MUESTRAS / "cap_tormentas_2026-08-17.xml").read_text()
CLAVE = "prueba_entrega_interrumpida"


def _rss(*urls):
    return "<rss><channel>" + "".join(
        f"<item><link>{url}</link></item>" for url in urls
    ) + "</channel></rss>"


def _url(i):
    return f"https://ejemplo.invalid/feeds/CAP/{uuid4()}-{i}.xml"


@pytest.fixture
def corrida(cursor, monkeypatch):
    """Los commits reales del runner aquí son savepoints. El fixture exterior
    siempre revierte hasta la creación de la fuente, incluso si falla el test.
    """
    cursor.execute("""
        INSERT INTO sources(clave, nombre, tipo, categoria_confianza)
        VALUES (%s, 'Prueba de recepción', 'api', 'oficial') RETURNING id
    """, (CLAVE,))
    source_id = cursor.fetchone()["id"]

    class Conexion:
        def cursor(self):
            return cursor.connection.cursor()

        def commit(self):
            cursor.execute("RELEASE SAVEPOINT documento")
            cursor.execute("SAVEPOINT documento")

        def rollback(self):
            cursor.execute("ROLLBACK TO SAVEPOINT documento")

        def close(self):
            cursor.execute("RELEASE SAVEPOINT documento")

    def obtener():
        cursor.execute("SAVEPOINT documento")
        return Conexion()

    monkeypatch.setattr(runner, "obtener_conexion", obtener)
    monkeypatch.setattr(cap, "obtener_conexion", obtener)
    monkeypatch.setattr(cap, "CLAVE", CLAVE)
    monkeypatch.setattr(cap.FuenteSmnCap, "clave", CLAVE)
    return source_id


def _ultima(cursor, source_id):
    cursor.execute("""
        SELECT r.*, f.estado_datos FROM ingestion_runs r
          JOIN fuentes_nucleo f ON f.id = r.source_id
         WHERE r.source_id=%s ORDER BY r.id DESC LIMIT 1
    """, (source_id,))
    return cursor.fetchone()


def test_detener_el_lote_en_el_primer_429_y_conservar_lo_recibido(cursor, corrida, monkeypatch):
    urls = [_url(i) for i in range(3)]
    llamadas = []

    def proveedor(request):
        url = str(request.url)
        llamadas.append(url)
        if url == cap.FEED_ALERTAS:
            return httpx.Response(200, text=_rss(urls[0], *urls))
        if url == cap.FEED_ACP_CAP:
            return httpx.Response(200, text=SIN_AVISOS)
        if url == urls[0]:
            return httpx.Response(200, text=TORMENTA)
        return httpx.Response(429, headers={"Retry-After": "7200"})

    esperas = []
    monkeypatch.setattr("core.http._ULTIMO_REQUEST_POR_CLAVE", {})
    with cliente("smn_cap", transport=httpx.MockTransport(proveedor),
                 dormir=esperas.append, ahora=lambda: sum(esperas)) as http:
        resultado = ejecutar_fuente(cap.FuenteSmnCap(http))
        assert resultado["estado"] == "parcial"
        assert resultado["clase_fallo"] == "RATE_LIMIT"
        # Sólo el intervalo entre peticiones, nunca los 7200 s del proveedor.
        intervalo = cargar_politicas()["smn_cap"].intervalo_min_s
        assert esperas == pytest.approx([intervalo] * (len(llamadas) - 1))
        assert llamadas == [*cap.FEEDS, *urls[:2]]
        fila = _ultima(cursor, corrida)
        assert fila["estado_datos"] == "incompleta"
        cursor.execute("UPDATE sources SET frecuencia_minutos=30 WHERE id=%s", (corrida,))
        # Una corrida anterior reciente y completa no tapa lo que falta ahora.
        cursor.execute("""
            INSERT INTO ingestion_runs(source_id,iniciada_en,terminada_en,estado)
            VALUES (%s,now()-interval '2 minutes',now()-interval '1 minute','ok')
        """, (corrida,))
        atrasos = motor._leer_atraso_fuentes(cursor)
        assert atrasos[CLAVE]["atraso_ciclos_ok"] < 1
        assert motor.fuentes_degradadas(atrasos, {CLAVE}, {})[CLAVE]["motivo"] == "entrega_parcial"
        assert fila["documentos_recibidos"] == fila["registros_utiles"] == fila["items_nuevos"] == 1
        assert fila["terminada_en"]
        balance = fila["detalle_cobertura"]["descarga"]
        assert (balance["previstos"], balance["fallidos"], balance["pendientes"]) == (3, 1, 1)
        assert balance["duplicados"] == 1 and balance["indices_leidos"] == 2
        assert "descargados: 1" in fila["nota"] and "pendientes: 1" in fila["nota"]
        assert "nuevos bajados: 3" not in fila["nota"]
        # Una corrida simultánea que termina bien no borra el Retry-After.
        registrar_resultado(cursor, CLAVE, "ok", None)
        cursor.execute("SELECT pausada_hasta FROM sources WHERE id=%s", (corrida,))
        assert cursor.fetchone()["pausada_hasta"] > datetime.now(timezone.utc) + timedelta(minutes=119)
        pausa = ejecutar_fuente(cap.FuenteSmnCap(http))
        assert pausa["clase_fallo"] == "CIRCUIT_OPEN" and pausa["run_id"] is None
        assert llamadas == [*cap.FEEDS, *urls[:2]]


def test_reanuda_solo_faltantes_y_reintenta_un_xml_ilegible(cursor, corrida):
    a, b = _url(1), _url(2)
    llamadas = []
    entregas = iter(["<html>mantenimiento</html>", TORMENTA])
    def proveedor(request):
        url = str(request.url)
        llamadas.append(url)
        if url in cap.FEEDS:
            return httpx.Response(200, text=_rss(a,b) if url == cap.FEED_ALERTAS else _rss())
        return httpx.Response(200, text=TORMENTA if url == a else next(entregas))

    with httpx.Client(transport=httpx.MockTransport(proveedor)) as http:
        fuente = cap.FuenteSmnCap(http)
        assert ejecutar_fuente(fuente)["estado"] == "parcial"
        assert _ultima(cursor, corrida)["detalle_cobertura"]["descarga"]["ilegibles"] == 1
        assert ejecutar_fuente(fuente)["estado"] == "ok"
        segunda = _ultima(cursor, corrida)
        assert segunda["detalle_cobertura"]["descarga"]["ya_vistos"] == 1
        assert segunda["registros_utiles"] == 1
        assert ejecutar_fuente(fuente)["estado"] == "ok"
        ultima = _ultima(cursor, corrida)
        assert ultima["estado_datos"] == "sin_novedades"
        assert ultima["documentos_recibidos"] == 0
        assert ultima["detalle_cobertura"]["descarga"]["ya_vistos"] == 2
        assert llamadas == [*cap.FEEDS, a, b, *cap.FEEDS, b, *cap.FEEDS]


@pytest.mark.parametrize("codigo,xml,estado", [
    (200, SIN_AVISOS, "ok"),
    (200, "<html/>", "error"),
    (200, "<rss>", "error"),
    (200, "<rss><channel><item/></channel></rss>", "parcial"),
    (429, "", "error"),
])
def test_un_indice_sin_avisos_no_equivale_a_un_indice_ilegible(cursor, corrida, codigo, xml, estado):
    peticiones = []
    def responder(request):
        peticiones.append(request.url)
        return httpx.Response(codigo, text=xml, headers={"Retry-After": "120"})
    with httpx.Client(transport=httpx.MockTransport(responder)) as http:
        resultado = ejecutar_fuente(cap.FuenteSmnCap(http), dry_run=True)
    assert resultado["estado"] == estado
    assert len(peticiones) == (1 if codigo == 429 else 2)
    assert _ultima(cursor, corrida) is None
    cursor.execute("SELECT pausada_hasta FROM sources WHERE id=%s", (corrida,))
    assert cursor.fetchone()["pausada_hasta"] is None


@pytest.mark.parametrize("punto", ["inicio", "antes_de_commit", "siguiente", "finalizar"])
def test_interrupcion_no_deja_un_ok_ni_confirma_el_crudo_a_medias(cursor, corrida, punto):
    class Fuente(FuenteBase):
        clave = CLAVE

        def descargar(self, corredor):
            if punto == "inicio":
                raise SystemExit(2)
            yield DocumentoCrudo(url=_url(1), contenido_texto="uno")
            if punto == "siguiente":
                raise KeyboardInterrupt

        def extraer(self, doc):
            if punto == "antes_de_commit":
                raise KeyboardInterrupt
            return []

        def finalizar(self):
            if punto == "finalizar":
                raise KeyboardInterrupt

    with pytest.raises(SystemExit if punto == "inicio" else KeyboardInterrupt):
        ejecutar_fuente(Fuente())
    fila = _ultima(cursor, corrida)
    guardados = int(punto in ("siguiente", "finalizar"))
    assert fila["terminada_en"] and fila["detalle_cobertura"]["interrumpida"]
    assert fila["estado"] == ("parcial" if guardados else "error")
    assert fila["documentos_recibidos"] == int(punto != "inicio")
    assert fila["items_nuevos"] == guardados
    assert "interrumpida" in fila["error_mensaje"]
    cursor.execute("SELECT count(*) AS n FROM raw_documents WHERE source_id=%s", (corrida,))
    assert cursor.fetchone()["n"] == guardados


@pytest.mark.parametrize("estado", [429, 503])
def test_retry_after_largo_no_se_acorta_y_admite_fecha_http(estado):
    ahora = datetime(2026, 12, 12, tzinfo=timezone.utc)
    assert segundos_reintento(format_datetime(ahora + timedelta(hours=2), usegmt=True), ahora) == 7200
    assert segundos_reintento(format_datetime(ahora - timedelta(minutes=5), usegmt=True), ahora) == 0
    assert segundos_reintento("no es una fecha", ahora) is None
    espera, llamadas = [], []

    def proveedor(request):
        llamadas.append(request.url)
        return httpx.Response(estado, headers={"Retry-After": "7200"})
    with cliente("default", transport=httpx.MockTransport(proveedor), dormir=espera.append) as http:
        respuesta = http.get("https://ejemplo.invalid")
    assert respuesta.status_code == estado
    assert not espera and len(llamadas) == 1


@pytest.mark.parametrize("clave", ["clima", "calidad_aire", "clima_ensemble"])
def test_open_meteo_conserva_la_pausa_por_minuto_sin_esperar_al_terminar(clave):
    esperas = []
    with cliente(clave, transport=httpx.MockTransport(lambda r: httpx.Response(429)),
                 dormir=esperas.append) as http:
        assert http.get("https://ejemplo.invalid").status_code == 429
    assert esperas == [62]


@pytest.mark.parametrize("status,esperada", [
    (401, "AUTH"), (403, "AUTH"), (429, "RATE_LIMIT"), (502, "PROVIDER"),
    (200, "SCHEMA"), ("timeout", "TIMEOUT"), ("red", "NETWORK"),
])
@pytest.mark.parametrize("token", [True, False])
def test_siname_distingue_credenciales_de_red_y_limite(token, status, esperada):
    llamadas = []
    secreto = "dato-que-no-debe-acabar-en-la-nota"

    def servidor(request):
        llamadas.append(request.method)
        if status == "red":
            raise httpx.ConnectError(secreto)
        if status == "timeout":
            raise httpx.ReadTimeout(secreto)
        return httpx.Response(status, text=secreto, headers={"Retry-After": "120"})

    with ClienteSiname("prueba", "prueba") as portal:
        portal._http.close()
        portal._http = httpx.Client(transport=httpx.MockTransport(servidor))
        with pytest.raises(ErrorSiname) as error:
            if token:
                generar_token("prueba", secreto, cliente_http=portal._http)
            else:
                portal._get_crudo("https://ejemplo.invalid", {"token": secreto}, "capa")
    assert clasificar_fallo(error.value) == esperada
    assert not error.value.__cause__ and secreto not in str(error.value)
    assert len(llamadas) == (2 if not token and status in [502, "red", "timeout"] else 1)
    if status == 429:
        assert pausa_indicada(error.value) > datetime.now(timezone.utc) + timedelta(seconds=115)


def test_lote_vacio_previsto_distinto_de_quedarse_sin_cuota():
    fuente = FuenteBase()
    fuente.requiere_mediciones = True
    c = CoberturaCorrida(datetime.now(timezone.utc))
    fuente.balance_descarga = BalanceDescarga(previstos=0)
    assert c.defecto(fuente) is None
    fuente.balance_descarga = BalanceDescarga(previstos=4, cuota_agotada=True)
    assert "Cuota agotada" in c.defecto(fuente)
    assert c.detalle(fuente)["descarga"]["pendientes"] == 4


def test_primer_429_suspende_los_otros_corredores_del_mismo_ciclo(monkeypatch):
    import scheduler
    llamadas = []
    class PorCorredor(FuenteBase):
        itera_corredores = True
    def correr(fuente, corredor):
        llamadas.append(corredor)
        return {"estado": "parcial", "clase_fallo": ClaseFallo.RATE_LIMIT}
    monkeypatch.setattr(scheduler, "_esta_pausada", lambda _: None)
    monkeypatch.setattr(scheduler, "le_toca_correr", lambda _: True)
    monkeypatch.setattr(scheduler, "obtener_fuente", lambda _: PorCorredor)
    monkeypatch.setattr(scheduler, "ejecutar_fuente", correr)
    monkeypatch.setattr(scheduler, "_registrar_resultado_breaker", lambda *_: None)
    scheduler.job_fuente(CLAVE, ["c1", "c2", "c3"])
    assert llamadas == ["c1"]


def test_una_capa_faltante_sigue_visible_como_parcial(monkeypatch):
    from sources.aparcaderos import fuente as a
    fuente = a.FuenteAparcaderos(cliente=object())
    def consultar(_, url):
        if url == a.CAPAS[0]["url"]:
            raise ErrorSiname("Servicio sin responder", codigo=503)
        return {"features": []}
    monkeypatch.setattr(a, "consultar_geojson", consultar)
    docs = list(fuente.descargar())
    assert len(docs) == len(a.CAPAS) - 1
    balance = fuente.balance_descarga
    assert balance.fallidos == 1 and balance.clase_fallo == "PROVIDER"
    assert balance.defecto(len(docs)) and balance.detalle(len(docs))["pendientes"] == 0


def test_fwi_no_busca_credenciales_para_una_caida_o_un_limite(monkeypatch):
    from sources.fwi import fuente as fwi
    class Anonimo:
        def get_sin_token(self, url, params):
            return {"error": {"code": 429}}
    monkeypatch.setattr(fwi, "ClienteSiname", lambda: pytest.fail("No debe iniciar sesión"))
    with pytest.raises(ErrorSiname) as error:
        fwi.descargar_indices(Anonimo())
    assert clasificar_fallo(error.value) == ClaseFallo.RATE_LIMIT


def test_rechazo_explicito_del_portal_es_de_acceso_aunque_http_sea_200():
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={
        "error": {"code": 400, "details": ["Invalid username or password."]},
    }))) as http, pytest.raises(ErrorSiname) as error:
        generar_token("prueba", "prueba", cliente_http=http)
    assert clasificar_fallo(error.value) == ClaseFallo.AUTH


def test_gasto_de_dry_run_interrumpido_no_se_registra_como_exito(cursor, corrida):
    from types import SimpleNamespace
    class Ensayo(FuenteBase):
        clave = CLAVE
        llm = SimpleNamespace(costo_acumulado_usd=0.01)

        def descargar(self, corredor):
            raise KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        ejecutar_fuente(Ensayo(), dry_run=True)
    fila = _ultima(cursor, corrida)
    assert fila["dry_run"] and fila["estado"] == "error"
    assert "interrumpida" in fila["error_mensaje"]
    assert fila["costo_llm_usd"] > 0 and fila["estado_datos"] == "sin_corridas"


def test_un_corto_plazo_se_descarga_antes_del_lote_extenso(monkeypatch):
    corto, general = _url(1), _url(2)
    llamadas = []
    def responder(request):
        url = str(request.url)
        llamadas.append(url)
        if url == cap.FEED_ALERTAS:
            return httpx.Response(200, text=_rss(general))
        if url == cap.FEED_ACP_CAP:
            return httpx.Response(200, text=_rss(corto))
        return httpx.Response(200, text=TORMENTA)
    with httpx.Client(transport=httpx.MockTransport(responder)) as http:
        fuente = cap.FuenteSmnCap(http)
        monkeypatch.setattr(fuente, "_urls_recientes", set)
        assert [doc.url for doc in fuente.descargar()] == [corto, general]
    assert llamadas == [*cap.FEEDS, corto, general]
