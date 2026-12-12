"""Capa de aforo de la DNV y publicación atómica de una edición."""
import httpx
import pytest

from sources.red_vial import tmda


def seccion(**cambios):
    p = {"cod_ruta": "0009", "progresiva_i": 335., "progresiva_f": 345., "tmda": 14801}
    return {"properties": {**p, **cambios}}


def test_capa_de_aforos_y_codigos_ordenados_por_progresiva():
    def responder(req):
        p = req.url.params
        assert p["typeNames"] == "dnv:TMDA_2025_DNV"
        assert p["sortBy"] == "cod_ruta,progresiva_i,progresiva_f"
        return httpx.Response(200, json={"numberMatched": 2, "features": [
            seccion(cod_ruta="A001", progresiva_i=0.0), seccion(),
        ]})

    with httpx.Client(transport=httpx.MockTransport(responder)) as cli:
        acceso, tramo = tmda.descargar_sigvial(2025, cli)
        assert not cli.is_closed
    assert acceso["ruta"] == "A001" and acceso["km_desde"] == 0
    assert tramo["ruta"] == "RN9"
    assert tramo["tmda"] == 14801
    assert tramo["detalle"]["atributos"] == seccion()["properties"]


@pytest.mark.parametrize("cantidad", [None, "unknown", 2])
def test_un_lote_corto_o_sin_conteo_no_llega_a_la_base(cantidad):
    datos = {"numberMatched": cantidad, "features": [seccion()]}
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=datos))) as cli:
        with pytest.raises(ValueError):
            tmda.descargar_sigvial(2025, cli)


@pytest.mark.parametrize("cambios", [
    {"tmda": False}, {"tmda": None}, {"tmda": 0}, {"tmda": -24},
    {"tmda": 2.5}, {"cod_ruta": ""}, {"progresiva_i": -2},
    {"progresiva_i": 345}, {"progresiva_f": float("nan")},
])
def test_rechazar_seccion_rota_sin_imputar_transito(cambios):
    with pytest.raises(ValueError):
        tmda.secciones_sigvial({"features": [seccion(**cambios)]}, 2025)


@pytest.mark.parametrize("inicio", [335, 342])
def test_rechazar_paginas_repetidas_y_solapes(inicio):
    with pytest.raises(ValueError, match="superpuestas"):
        tmda.secciones_sigvial({"features": [seccion(), seccion(progresiva_i=inicio)]}, 2025)


def test_anio_equivocado_o_no_validado_no_sustituye_la_carga():
    with pytest.raises(ValueError, match="otra edición"):
        tmda.cargar_tmda(2025, [{"anio": 2024}])
    with pytest.raises(ValueError, match="Sin capa"):
        tmda.descargar_sigvial(2027)


def test_selce_no_confunde_caida_de_una_pagina_con_seccion_retirada():
    def responder(req):
        if req.url.path.endswith("index.html"):
            return httpx.Response(200, text='<a href="html_rutas/0009.html">RN 9</a>')
        return httpx.Response(503)

    with httpx.Client(transport=httpx.MockTransport(responder)) as cli:
        with pytest.raises(httpx.HTTPStatusError):
            tmda.descargar_anio(2025, cli)


def test_mapeo_por_solape_de_esta_descarga_y_solo_en_progresivas_nacionales(cursor):
    # Sombreamos ambas tablas en esta transacción para ejercitar el SQL real.
    cursor.execute("""
        CREATE TEMP TABLE red_vial (LIKE public.red_vial INCLUDING DEFAULTS INCLUDING IDENTITY);
        CREATE TEMP TABLE tmda_secciones (LIKE public.tmda_secciones INCLUDING DEFAULTS INCLUDING IDENTITY);
        INSERT INTO red_vial(ruta,km_desde,km_hasta,jurisdiccion,km_oficial,origen)
        VALUES ('RN9',330,340,'nacional',true,'prueba'), ('RN9',340,350,'nacional',true,'prueba'),
               ('RN9',330,340,'provincial',true,'prueba'), ('RN9',330,340,'nacional',false,'prueba');
        INSERT INTO tmda_secciones(fuente,anio,ruta,km_desde,km_hasta,tmda,seccion)
        VALUES ('dnv-sigvial',2025,'RN9',323,332,100,'corta'),
               ('dnv-sigvial',2025,'RN9',332,340,500,'larga'),
               ('dnv-sigvial',2025,'RN9',333,345,3000,'edición previa');
    """)
    cursor.execute(tmda.SQL_MAPEAR, {"fuente": tmda.FUENTE_SIGVIAL, "anio": 2025, "secciones": [1, 2]})
    assert cursor.rowcount == 1
    cursor.execute(tmda.SQL_EXPOSICION)
    cursor.execute("SELECT tmda,tmda_estacion,exposicion FROM red_vial ORDER BY id")
    primera, *resto = cursor.fetchall()
    assert primera == {"tmda": 420, "tmda_estacion": "larga", "exposicion": 1}
    assert all(f["tmda"] is None and f["exposicion"] is None for f in resto)


def test_publicacion_reutiliza_intervalos_y_revierte_si_pierde_la_cobertura(cursor, monkeypatch):
    """Una transacción dentro de otra permite comprobar también el rollback real."""
    from types import SimpleNamespace

    cursor.execute("""
        CREATE TEMP TABLE red_vial (LIKE public.red_vial INCLUDING ALL);
        CREATE TEMP TABLE tmda_secciones (LIKE public.tmda_secciones INCLUDING ALL);
        INSERT INTO red_vial(ruta,km_desde,km_hasta,jurisdiccion,km_oficial,origen)
        VALUES ('RN9',330,340,'nacional',true,'prueba'), ('RN9',340,350,'nacional',true,'prueba');
    """)

    def conectar():
        cursor.execute("SAVEPOINT carga_tmda")
        return SimpleNamespace(
            cursor=cursor.connection.cursor,
            commit=lambda: cursor.execute("RELEASE SAVEPOINT carga_tmda"),
            rollback=lambda: cursor.execute("ROLLBACK TO SAVEPOINT carga_tmda"),
            close=lambda: None,
        )

    monkeypatch.setattr(tmda, "obtener_conexion", conectar)

    def cargar(valor, con_segunda=True, minimo=2):
        datos = [seccion(progresiva_i=330, progresiva_f=340, tmda=valor)]
        if con_segunda:
            datos.append(seccion(progresiva_i=340, progresiva_f=350, tmda=500))
        return tmda.cargar_tmda(2025, tmda.secciones_sigvial({"features": datos}, 2025),
                                tramos_minimos=minimo, origen="sigvial")

    assert cargar(200)["con_exposicion"] == 2
    assert cargar(400)["con_tmda"] == 2
    with pytest.raises(ValueError, match="Aforo insuficiente"):
        cargar(100, con_segunda=False)
    cursor.execute("SELECT tmda FROM tmda_secciones ORDER BY km_desde")
    assert [r["tmda"] for r in cursor] == [400, 500]
    cursor.execute("SELECT tmda, exposicion FROM red_vial ORDER BY km_desde")
    assert [(r["tmda"], r["exposicion"]) for r in cursor] == [(400, 0.5), (500, 1)]
    # Si el segundo tramo deja de tener medición en una entrega aceptada,
    # la fila de archivo no debe volver a agregarlo al cálculo de exposición.
    assert cargar(200, con_segunda=False, minimo=1)["con_tmda"] == 1
    cursor.execute("SELECT tmda, exposicion FROM red_vial ORDER BY km_desde")
    assert [(r["tmda"], r["exposicion"]) for r in cursor] == [(200, 1), (None, None)]
