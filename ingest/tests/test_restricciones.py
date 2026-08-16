"""Tests de las fuentes de restriccion vehicular y de los puentes limitados.

Todos puros: no tocan la red ni la base. Los insumos son las celdas y filas
reales que publican FADEEAC y la DNV el 2026-08-15.
"""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from core.geo import normalizar_ruta
from core.modelos import Sentido
from core.texto import kms_extremos_en_texto
from sources.fadeeac.fuente import (
    anio_probable,
    distancia_edicion,
    fecha_de_celda,
    horario_de_celda,
    kms_de_tramo,
    mes_por_nombre,
    sentido_de_celda,
    vigencias,
)
from sources.vialidad_nacional.puentes import (
    _a_registro,
    descubrir_pdf,
    normalizar_cod_ruta,
    numero,
    sentido_de_texto,
)

TZ_ART = ZoneInfo("America/Argentina/Buenos_Aires")

# `modified` real de la pagina de FADEEAC el 2026-08-15.
MODIFIED = datetime(2026, 8, 10, 11, 17, 1, tzinfo=TZ_ART)


# --------------------------------------------------------------------------
# Meses con erratas
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "texto, esperado",
    [
        ("agosto", 8),
        ("Agosto", 8),
        ("AGOSTO", 8),
        ("diciembre", 12),
        # La errata real del sitio: "Sábado 15 de agsoto".
        ("agsoto", 8),
        # Variantes y abreviaturas legitimas, por tabla.
        ("setiembre", 9),
        ("septiembre", 9),
        ("sept", 9),
        ("ago", 8),
        ("dic", 12),
    ],
)
def test_mes_por_nombre_reconoce_y_corrige(texto, esperado):
    assert mes_por_nombre(texto) == esperado


def test_mes_por_nombre_no_confunde_mayo_con_marzo():
    """`mayo` y `marzo` estan a distancia de edicion 2 entre si.

    El match exacto tiene que ganar siempre: sin eso, la tolerancia a erratas
    haria que un mes valido terminara en otro mes.
    """
    assert distancia_edicion("mayo", "marzo") == 2
    assert mes_por_nombre("mayo") == 5
    assert mes_por_nombre("marzo") == 3


def test_mes_por_nombre_devuelve_none_si_es_ambiguo():
    """Regla de minimo unico: si dos meses empatan, no se elige ninguno.

    'maro' esta a distancia 1 de 'marzo' (insertar z) Y a 1 de 'mayo'
    (sustituir r por y): es genuinamente ambiguo y devuelve None. Preferimos
    una fecha nula, que se registra en la nota de la corrida, antes que elegir
    un mes al azar y publicar una restriccion en la fecha equivocada.
    """
    assert distancia_edicion("maro", "marzo") == 1
    assert distancia_edicion("maro", "mayo") == 1
    assert mes_por_nombre("maro") is None


def test_mes_por_nombre_resuelve_cuando_el_minimo_es_unico():
    """'arzo' -> marzo (1) y 'juno' -> junio (1, contra 2 de julio)."""
    assert mes_por_nombre("arzo") == 3
    assert mes_por_nombre("juno") == 6


def test_mes_por_nombre_devuelve_none_si_no_se_entiende():
    assert mes_por_nombre("xyzzy") is None
    assert mes_por_nombre("") is None
    assert mes_por_nombre(None) is None


# --------------------------------------------------------------------------
# Fechas: erratas + heuristica del año
# --------------------------------------------------------------------------


def test_fecha_de_celda_con_la_errata_real():
    assert fecha_de_celda("Sábado 15 de agsoto", MODIFIED) == date(2026, 8, 15)


def test_fecha_de_celda_normal():
    assert fecha_de_celda("Viernes 14 de agosto", MODIFIED) == date(2026, 8, 14)
    assert fecha_de_celda("Lunes 17 de agosto", MODIFIED) == date(2026, 8, 17)


def test_fecha_de_celda_respeta_el_anio_explicito():
    """Si la celda trae el año, gana el año explicito sobre la heuristica."""
    assert fecha_de_celda("Viernes 14 de agosto de 2028", MODIFIED) == date(2028, 8, 14)


def test_fecha_de_celda_ilegible_no_inventa():
    assert fecha_de_celda("Viernes 14 de xyzzy", MODIFIED) is None
    assert fecha_de_celda("proximamente", MODIFIED) is None
    assert fecha_de_celda("", MODIFIED) is None
    # 31 de febrero no existe: tampoco se corrige, se descarta.
    assert fecha_de_celda("31 de febrero", MODIFIED) is None


def test_anio_probable_salta_al_siguiente_si_quedaria_muy_en_el_pasado():
    """Feriado de enero anunciado en diciembre."""
    diciembre = datetime(2026, 12, 20, tzinfo=TZ_ART)
    assert anio_probable(1, 1, diciembre) == 2027
    assert fecha_de_celda("Viernes 1 de enero", diciembre) == date(2027, 1, 1)


def test_anio_probable_no_salta_por_un_pasado_reciente():
    """La pagina sigue publicada unos dias despues del finde largo.

    Diez dias en el pasado estan dentro de la tolerancia de 30: el año no cambia.
    """
    referencia = datetime(2026, 8, 20, tzinfo=TZ_ART)
    assert anio_probable(10, 8, referencia) == 2026
    assert fecha_de_celda("Lunes 10 de agosto", referencia) == date(2026, 8, 10)


def test_anio_probable_usa_el_anio_de_la_referencia_para_el_futuro():
    assert anio_probable(25, 12, MODIFIED) == 2026


def test_anio_probable_no_manda_al_año_siguiente_una_fecha_del_mes_pasado():
    """Caso del QA: la pagina republicada mes y medio despues del finde largo.

    FADEEAC sobreescribe UNA sola pagina, asi que `modified` avanza mientras las
    filas siguen nombrando el fin de semana ya pasado. Con la regla vieja
    ("si quedo mas de 30 dias atras, es el año que viene") esto daba 2027-08-14:
    once meses en el futuro. El 14 de agosto mas cercano al 20 de septiembre de
    2026 es el de 2026, no el de 2027.
    """
    republicada = datetime(2026, 9, 20, 10, 0, tzinfo=TZ_ART)
    assert anio_probable(14, 8, republicada) == 2026
    assert fecha_de_celda("Viernes 14 de agosto", republicada) == date(2026, 8, 14)


def test_anio_probable_no_inventa_anticipacion_de_ocho_mil_horas():
    """Lo que costaba el bug medido en la metrica que define el proyecto.

    La anticipacion es `vigencia_desde - primera_vez_visto`. Con el año mal
    elegido, una restriccion ya ocurrida se publicaba como futura con ~8.700 h
    de ventaja y sola desplazaba el promedio.
    """
    republicada = datetime(2026, 9, 20, 10, 0, tzinfo=TZ_ART)
    fecha = fecha_de_celda("Viernes 14 de agosto", republicada)
    desde, _ = vigencias(fecha, ((18, 0), (23, 59)))
    horas = (desde - republicada).total_seconds() / 3600
    assert horas < 0  # la ventana ya paso, no se anticipa nada
    assert abs(horas) < 24 * 45


def test_anio_probable_cruza_el_fin_de_anio_en_los_dos_sentidos():
    """Enero anunciado en diciembre salta de año; diciembre no."""
    fin_de_anio = datetime(2026, 12, 28, 9, 0, tzinfo=TZ_ART)
    assert anio_probable(2, 1, fin_de_anio) == 2027
    assert fecha_de_celda("Sábado 2 de enero", fin_de_anio) == date(2027, 1, 2)
    # Y el feriado de fin de año del mismo diciembre se queda en 2026.
    assert anio_probable(30, 12, fin_de_anio) == 2026
    # La pagina sigue publicada en los primeros dias de enero: la restriccion de
    # los ultimos dias de diciembre es la que acaba de pasar, no la del año que viene.
    principio_de_anio = datetime(2027, 1, 3, 9, 0, tzinfo=TZ_ART)
    assert anio_probable(30, 12, principio_de_anio) == 2026


# --------------------------------------------------------------------------
# Horarios y vigencias
# --------------------------------------------------------------------------


def test_horario_de_celda():
    assert horario_de_celda("De 18:00 a 23:59") == ((18, 0), (23, 59))
    assert horario_de_celda("De 06:00 a 14:00") == ((6, 0), (14, 0))
    assert horario_de_celda("18:00 – 23:59") == ((18, 0), (23, 59))
    assert horario_de_celda("sin horario") is None


def test_vigencias_arma_la_ventana_en_art():
    desde, hasta = vigencias(date(2026, 8, 14), ((18, 0), (23, 59)))
    assert desde == datetime(2026, 8, 14, 18, 0, tzinfo=TZ_ART)
    assert hasta == datetime(2026, 8, 14, 23, 59, tzinfo=TZ_ART)


def test_vigencias_cruza_la_medianoche():
    """Si el fin es menor que el inicio, la ventana termina al dia siguiente."""
    desde, hasta = vigencias(date(2026, 8, 14), ((22, 0), (6, 0)))
    assert desde == datetime(2026, 8, 14, 22, 0, tzinfo=TZ_ART)
    assert hasta == datetime(2026, 8, 15, 6, 0, tzinfo=TZ_ART)


def test_vigencias_sin_fecha_no_inventa_nada():
    assert vigencias(None, ((18, 0), (23, 59))) == (None, None)


def test_sentido_de_celda():
    assert sentido_de_celda("ASCENDENTE (SALIDA)") == Sentido.ASCENDENTE
    assert sentido_de_celda("DESCENDENTE (REGRESO)") == Sentido.DESCENDENTE
    assert sentido_de_celda("") == Sentido.DESCONOCIDO


# --------------------------------------------------------------------------
# Km del tramo
# --------------------------------------------------------------------------


def test_kms_extremos_toma_los_dos_extremos_del_tramo():
    """Celda real de la RP2: los km estan separados por media oracion.

    `kms_en_texto` devolvia (40.5, 40.5) porque su regex de rango exige los dos
    extremos pegados.
    """
    tramo = (
        "Desde Km. 40,5 del Ramal Bs.As. – Mar del Plata de la Autopista "
        "Buenos Aires – La Plata hasta el Km 400 (Camet)"
    )
    assert kms_extremos_en_texto(tramo) == (40.5, 400.0)


def test_kms_extremos_con_un_solo_km():
    tramo = "Desde intersección con RP N.º 36 (Pipinas) hasta el Km. 537 (Chapadmalal)"
    assert kms_extremos_en_texto(tramo) == (537.0, 537.0)


def test_kms_de_tramo_no_colapsa_el_tramo_en_un_punto():
    """RP11 real: el unico km que la celda nombra es el FINAL.

    `kms_extremos_en_texto` sobre la celda entera daba (537, 537) y en la base
    quedo `km_desde = km_hasta = 537`: un tramo que arranca en Pipinas y termina
    en Chapadmalal (~400 km) declarado como si empezara y terminara en el mismo
    mojon. La celda dice de que lado esta cada km; el extremo que no tiene km
    queda en null y no se inventa.
    """
    tramo = "Desde intersección con RP N.º 36 (Pipinas) hasta el Km. 537 (Chapadmalal)"
    assert kms_de_tramo(tramo) == (None, 537.0)


def test_kms_de_tramo_con_el_km_del_lado_del_desde():
    tramo = "Desde el Km 40,5 de la Autopista hasta Mar del Plata"
    assert kms_de_tramo(tramo) == (40.5, None)


def test_kms_de_tramo_con_los_dos_extremos_declarados():
    """La RP2 declara los dos: ese caso no cambia."""
    tramo = (
        "Desde Km. 40,5 del Ramal Bs.As. – Mar del Plata de la Autopista "
        "Buenos Aires – La Plata hasta el Km 400 (Camet)"
    )
    assert kms_de_tramo(tramo) == (40.5, 400.0)


def test_kms_de_tramo_sin_km_no_inventa():
    tramo = (
        "Desde Rotonda RP N.º 10 (Prolongación Av. 66 - La Plata) hasta la "
        "intersección con RP Nº 11 (Pipinas)"
    )
    assert kms_de_tramo(tramo) == (None, None)
    assert kms_de_tramo("") == (None, None)
    assert kms_de_tramo(None) == (None, None)


def test_kms_de_tramo_acepta_una_observacion_valida():
    """Los extremos que salen de aca tienen que pasar la validacion del modelo."""
    from core.modelos import Observacion, TipoEvento

    km_desde, km_hasta = kms_de_tramo(
        "Desde intersección con RP N.º 36 (Pipinas) hasta el Km. 537 (Chapadmalal)"
    )
    obs = Observacion(
        tipo=TipoEvento.RESTRICCION_VEHICULAR,
        descripcion_original="RP11",
        km_desde=km_desde,
        km_hasta=km_hasta,
    )
    assert (obs.km_desde, obs.km_hasta) == (None, 537.0)


def test_kms_extremos_sin_km_no_inventa():
    """Tramo descrito por intersecciones: no hay km y no se deduce ninguno."""
    tramo = (
        "Desde Rotonda RP N.º 10 (Prolongación Av. 66 - La Plata) hasta la "
        "intersección con RP Nº 11 (Pipinas)"
    )
    assert kms_extremos_en_texto(tramo) == (None, None)
    assert kms_extremos_en_texto("") == (None, None)
    assert kms_extremos_en_texto(None) == (None, None)


# --------------------------------------------------------------------------
# Normalizacion de rutas (fix de _RE_RUTA + alias)
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "texto, esperado",
    [
        # Las 8 filas de FADEEAC vienen con "N.º" / "N.°": el patron viejo no
        # las matcheaba y devolvia basura ("RPN.º2(AUTOVÍA2)").
        ("RP N.º 2 (Autovía 2)", "RP2"),
        ("RP N.º 11", "RP11"),
        ("RP N.º 36", "RP36"),
        ("RP N.° 88", "RP88"),
        ("Ruta Provincial N º 11", "RP11"),
        ("Ruta Provincial Nº36", "RP36"),
        ("Ruta Nacional Nº 3", "RN3"),
        # Lo que ya funcionaba tiene que seguir igual.
        ("RN 9", "RN9"),
        ("rn9", "RN9"),
        ("Ruta Nacional 9", "RN9"),
        ("RN 9A", "RN9A"),
        ("Ruta 9", "RN9"),
    ],
)
def test_normalizar_ruta_con_abreviatura_de_numero(texto, esperado):
    assert normalizar_ruta(texto) == esperado


def test_alias_de_la_autopista_la_plata_cruza_las_dos_fuentes():
    """FADEEAC la escribe distinto que DVBA; sin alias el dedup no las unia."""
    desde_fadeeac = normalizar_ruta("Autopista Bs.As. – La Plata")
    desde_dvba = normalizar_ruta("Autopista Buenos Aires – La Plata")
    assert desde_fadeeac == desde_dvba == "AU BS.AS.-LA PLATA"
    # Idempotente: normalizar el valor ya canonico no lo rompe.
    assert normalizar_ruta(desde_fadeeac) == "AU BS.AS.-LA PLATA"


def test_alias_de_la_autovia_2():
    assert normalizar_ruta("Autovía 2") == "RP2"


# --------------------------------------------------------------------------
# Puentes limitados
# --------------------------------------------------------------------------


def test_numero_normaliza_miles_y_decimales_del_pdf():
    assert numero("1.243,03") == 1243.03
    assert numero("55,5") == 55.5
    assert numero("60") == 60.0
    # Errata real del PDF (fila 109): punto decimal en vez de coma.
    assert numero("8.73") == 8.73
    assert numero("0.00") == 0.0
    assert numero("") is None
    assert numero("Clausurado") is None


def test_numero_lee_el_punto_de_miles_sin_coma():
    """`'1.243'` es el km 1243, no el km 1,243.

    El PDF no escribe los decimales cuando son cero, asi que los km de cuatro
    cifras llegan como `1.243` y el parseo los tomaba como decimal: 1.242 km de
    error, un puente de la RN3 aparecido a 1 km del origen.
    """
    assert numero("1.243") == 1243.0
    assert numero("3.244") == 3244.0
    assert numero("12.345.678") == 12345678.0
    # Y no se rompen los decimales legitimos: el punto con menos (o mas) de tres
    # digitos detras sigue siendo decimal.
    assert numero("8.73") == 8.73
    assert numero("1.5") == 1.5
    assert numero("55,5") == 55.5
    assert numero("1.243,03") == 1243.03


def test_registro_de_puente_con_km_de_cuatro_cifras_sin_decimales():
    """Misma fila que `test_registro_de_puente_clausurado` pero con el km entero."""
    fila = ["64", "40", "3.244", "4", "Mendoza", 's/A° Los Chañares Sur "A"', "45", ""]
    assert _a_registro(fila)["km"] == 3244.0


def test_normalizar_cod_ruta():
    assert normalizar_cod_ruta("3") == "RN3"
    assert normalizar_cod_ruta("205") == "RN205"
    # Codigos no numericos de DNV: se guardan tal cual, igual que en mojones_km.
    assert normalizar_cod_ruta("1V09") == "1V09"
    assert normalizar_cod_ruta("A001") == "A001"
    assert normalizar_cod_ruta("PEPS") == "PEPS"
    assert normalizar_cod_ruta("") is None


def test_sentido_de_texto_del_nombre_del_puente():
    assert sentido_de_texto("s/ Canal Maldonado Pte. Bailey (sentido ascendente)") == (
        Sentido.ASCENDENTE
    )
    assert sentido_de_texto("S/R° Neuquén- Máx. 60 ton. (Descendente)") == Sentido.DESCENDENTE
    assert sentido_de_texto("s/Aº del Medio-Máx. 75 ton. (Ambos)") == Sentido.AMBOS
    assert sentido_de_texto("s/Río Salado -Máx.55,50 ton.") == Sentido.DESCONOCIDO


def test_registro_del_puente_rn3_km_692():
    """La fila real del caso que ya tenemos como evento."""
    fila = [
        "6", "3", "692,01", "19", "Bs.As. (Dto.\nBa. Blanca)",
        "s/ Canal Maldonado Pte. H° A°\n(sentido descendente)", "40", "11",
    ]
    r = _a_registro(fila)
    assert r["ruta"] == "RN3"
    assert r["km"] == 692.01
    assert r["limite_ton"] == 40.0
    assert r["limite_ton_por_eje"] == 11.0
    assert r["sentido"] == str(Sentido.DESCENDENTE)
    assert r["provincia"] == "Bs.As. (Dto. Ba. Blanca)"
    assert r["clausurado"] is False


def test_registro_de_puente_clausurado():
    fila = ["64", "40", "3.244,64", "4", "Mendoza", 's/A° Los Chañares Sur "A"', "Clausurado", ""]
    r = _a_registro(fila)
    assert r["clausurado"] is True
    assert r["limite_ton"] is None
    assert r["limitacion"] == "Clausurado"


def test_registro_descarta_la_cabecera_y_las_filas_vacias():
    cabecera = [
        "Nº DE\nORDEN", "RN", "UBICACIÓN", "DISTRITO\nDNV", "PROVINCIA",
        "NOMBRE DEL PUENTE", "LIMITACIÓN", "LIMITACIÓN\nX EJE",
    ]
    assert _a_registro(cabecera) is None
    assert _a_registro(["75", None, None, None, None, None, None, None]) is None
    assert _a_registro([]) is None


def test_descubrir_pdf_usa_el_contexto_no_el_nombre_del_archivo():
    """El anchor dice "listado actualizado": lo que nombra a los puentes es el
    parrafo que lo contiene. Y el nombre del PDF cambia todos los meses."""
    html = """
    <p><strong>¿Dónde consulto los pesos máximos?</strong><br />
    Accedé al <a href="https://x/sites/default/files/pesos_maximos.pdf">listado</a>.</p>
    <p><strong>¿Dónde consulto la capacidad de los Puentes de la Red Vial Nacional?</strong><br />
    Accedé al <a href="https://x/sites/default/files/2023/01/puentes_limitados_mayo2026_ok.pdf">listado actualizado</a>.</p>
    """
    assert descubrir_pdf(html).endswith("puentes_limitados_mayo2026_ok.pdf")


def test_descubrir_pdf_cae_al_basename_si_no_hay_contexto():
    html = '<a href="/files/puentes_limitados_junio2027.pdf">acá</a>'
    assert descubrir_pdf(html, base="https://www.argentina.gob.ar/x").endswith(
        "/files/puentes_limitados_junio2027.pdf"
    )


def test_descubrir_pdf_falla_claro_si_no_encuentra_nada():
    from sources.vialidad_nacional.puentes import ErrorPuentes

    with pytest.raises(ErrorPuentes):
        descubrir_pdf('<a href="/files/otra_cosa.pdf">x</a>')
