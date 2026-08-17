"""Tests de las fuentes de restriccion vehicular y de los puentes limitados.

Todos puros: no tocan la red ni la base. Los insumos son las celdas y filas
reales que publican FADEEAC y la DNV el 2026-08-15.
"""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from core.geo import normalizar_ruta
from core.modelos import ClaseVehiculo, Sentido
from core.restricciones import RestriccionExplicita, restriccion_explicita
from core.texto import kms_extremos_en_texto
from sources.fadeeac.fuente import (
    anio_probable,
    clase_vehiculo,
    distancia_edicion,
    fecha_de_celda,
    horario_de_celda,
    kms_de_tramo,
    mes_por_nombre,
    sentido_de_celda,
    tonelaje_max_kg,
    umbral_toneladas,
    vigencias,
)
from sources.vialidad_nacional.puentes import (
    TOLERANCIA_KM_WFS,
    _a_registro,
    descubrir_pdf,
    mejor_ancla_wfs,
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
# Restriccion vehicular estructurada (migracion 069)
#
# El caso real: el parrafo y las dos tablas del `raw_documents` 499 (FADEEAC,
# capturado el 2026-08-15). Hasta ahora el umbral de 7 toneladas y la clase de
# vehiculo vivian SOLO adentro de `causa`, que es prosa. La regla del golden
# test: `causa` no se toca (sigue con su texto entero) y ADEMAS salen los
# campos estructurados.
# --------------------------------------------------------------------------

# Copiado del crudo, sin reescribir.
PARRAFO_REAL = (
    "La Agencia Provincial de Transporte de la Provincia de Buenos Aires "
    "establece periódicamente restricciones a la circulación de vehículos de "
    "transporte de cargas de peso bruto mayor a 7 toneladas principalmente en "
    "las rutas provincias de acceso a los balnearios de la Costa Atlántica."
)

HTML_REAL = f"""
<h1>RESTRICCIONES A LA CIRCULACIÓN</h1>
<p>{PARRAFO_REAL}</p>
<table>
  <tr><th>FECHA</th><th>HORARIO</th><th>SENTIDO DE FLUJO VEHICULAR</th></tr>
  <tr><td>Viernes 14 de agosto</td><td>De 18:00 a 23:59</td><td>ASCENDENTE (SALIDA)</td></tr>
</table>
<table>
  <tr><th>RUTA PROVINCIAL</th><th>TRAMO</th></tr>
  <tr><td>RP N.º 2 (Autovía 2)</td>
      <td>Desde Km. 40,5 del Ramal Bs.As. – Mar del Plata de la Autopista
          Buenos Aires – La Plata hasta el Km 400 (Camet)</td></tr>
</table>
<p>Excepciones de la restricción:</p>
<ul><li>Transporte de leche cruda, sus productos derivados y envases asociados;</li>
    <li>Transporte de animales vivos;</li></ul>
"""


def test_tonelaje_max_kg_del_texto_real_de_fadeeac():
    """'peso bruto mayor a 7 toneladas' -> 7000 kg.

    Pasar de toneladas a kilogramos es aritmetica sobre un numero que la fuente
    escribio; no es inferir nada.
    """
    assert umbral_toneladas(HTML_REAL) == 7.0
    assert tonelaje_max_kg(HTML_REAL) == 7000


def test_tonelaje_max_kg_sin_cifra_no_inventa_un_umbral():
    """"Camiones pesados" sin numero es `None`, no un umbral tipico."""
    assert tonelaje_max_kg("<p>Restricción a la circulación de camiones pesados</p>") is None
    assert tonelaje_max_kg("") is None


def test_clase_vehiculo_del_texto_real_de_fadeeac():
    """La pagina dice a que alcanza: "vehiculos de transporte de cargas"."""
    assert clase_vehiculo(HTML_REAL) is ClaseVehiculo.PESADO


def test_clase_vehiculo_no_se_cablea_si_la_pagina_deja_de_decirlo():
    """Si el parrafo desaparece, el campo va en null y no en `pesado` por
    costumbre: el dato es de la fuente, no nuestro."""
    assert clase_vehiculo("<p>Restricciones a la circulación en la Costa</p>") is None


def _observacion_del_html_real():
    """Corre la fuente entera sobre el HTML real (sin red ni base)."""
    import json

    from core.runner import DocumentoCrudo
    from sources.fadeeac.fuente import FuenteFadeeac

    curado = {"id": 1, "modified": "2026-08-10T11:17:01", "html": HTML_REAL}
    doc = DocumentoCrudo(
        url="https://www.fadeeac.org.ar/wp-json/wp/v2/pages",
        contenido_texto=json.dumps(curado, ensure_ascii=False),
        content_type="application/json",
    )
    observaciones = FuenteFadeeac().extraer(doc)
    assert len(observaciones) == 1
    return observaciones[0]


def test_golden_el_dato_estructurado_convive_con_la_causa_textual():
    """EL golden test de la migracion 069.

    El mismo texto que hoy va a `causa` tiene que producir ADEMAS los campos
    estructurados. `causa` no se recorta ni se reemplaza: es el respaldo
    textual del dato, y sin ella no se puede auditar de donde salio el 7000.
    """
    obs = _observacion_del_html_real()

    # Lo que ya habia: la causa entera, con el umbral y las excepciones.
    assert "mayor a 7 toneladas" in obs.causa
    assert "Transporte de animales vivos" in obs.causa

    # Lo que agrega la 069: el mismo dato, consultable.
    assert obs.restriccion_tonelaje_max_kg == 7000
    assert obs.restriccion_clase_vehiculo is ClaseVehiculo.PESADO
    # FADEEAC no habla de cadenas: `None` = la fuente no dice nada, que NO es
    # lo mismo que "no se exigen" (`False`).
    assert obs.restriccion_cadenas is None


def test_golden_sin_umbral_en_el_texto_la_observacion_no_lo_inventa():
    """Si el parrafo del umbral no esta, el campo queda vacio.

    La causa sigue existiendo (con su texto generico) y el campo estructurado
    va en null: preferimos el hueco declarado antes que un numero inventado.
    """
    import json

    from core.runner import DocumentoCrudo
    from sources.fadeeac.fuente import FuenteFadeeac

    html = HTML_REAL.replace(PARRAFO_REAL, "Restricciones vigentes este fin de semana.")
    curado = {"id": 1, "modified": "2026-08-10T11:17:01", "html": html}
    doc = DocumentoCrudo(
        url="https://www.fadeeac.org.ar/wp-json/wp/v2/pages",
        contenido_texto=json.dumps(curado, ensure_ascii=False),
        content_type="application/json",
    )
    obs = FuenteFadeeac().extraer(doc)[0]
    assert obs.causa.startswith("Restriccion a vehiculos de transporte de cargas")
    assert obs.restriccion_tonelaje_max_kg is None
    assert obs.restriccion_clase_vehiculo is None


def test_el_modelo_valida_el_vocabulario_cerrado_de_clase():
    """No alcanza con documentarlo: una clase fuera del enum tiene que fallar."""
    import pydantic

    from core.modelos import Observacion, TipoEvento

    with pytest.raises(pydantic.ValidationError):
        Observacion(
            tipo=TipoEvento.RESTRICCION_VEHICULAR,
            descripcion_original="x",
            restriccion_clase_vehiculo="bitren",
        )


def test_el_modelo_rechaza_un_tonelaje_no_positivo():
    """Un tope de 0 kg no es una restriccion, es un error de parseo o de unidad."""
    import pydantic

    from core.modelos import Observacion, TipoEvento

    for valor in (0, -1):
        with pytest.raises(pydantic.ValidationError):
            Observacion(
                tipo=TipoEvento.RESTRICCION_VEHICULAR,
                descripcion_original="x",
                restriccion_tonelaje_max_kg=valor,
            )


def test_cadenas_tiene_tres_estados_y_none_no_es_false():
    """`None` (la fuente calla) y `False` (dice que no hacen falta) son cosas
    distintas y el modelo las conserva distintas."""
    from core.modelos import Observacion, TipoEvento

    def obs(valor):
        return Observacion(
            tipo=TipoEvento.RESTRICCION_VEHICULAR,
            descripcion_original="x",
            restriccion_cadenas=valor,
        ).restriccion_cadenas

    assert obs(True) is True
    assert obs(False) is False
    assert obs(None) is None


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


# --------------------------------------------------------------------------
# geolocalizacion contra el WFS dnv:Puentes_2024 (spike 2026-08-17)
# --------------------------------------------------------------------------
#
# `anclas` son tuplas (ruta, km, lon, lat, capa, categoria, id_externo), el
# mismo formato que devuelve `sigvial.anclas_puentes()`.


def _ancla(ruta, km, lon=-60.0, lat=-33.0, id_externo="1"):
    return (ruta, km, lon, lat, "puentes", "estructura", id_externo)


def test_mejor_ancla_wfs_match_exacto():
    anclas = [_ancla("RN178", 176.54, lon=-61.5, lat=-32.9, id_externo="42")]
    resultado = mejor_ancla_wfs(anclas, "RN178", 176.54)
    assert resultado == ("POINT(-61.5 -32.9)", "42", 0.0)


def test_mejor_ancla_wfs_dentro_de_tolerancia():
    """1,5 km de diferencia: adentro de los 2 km de tolerancia."""
    anclas = [_ancla("RN178", 178.04, id_externo="42")]
    resultado = mejor_ancla_wfs(anclas, "RN178", 176.54)
    assert resultado is not None
    assert resultado[1] == "42"
    assert resultado[2] == pytest.approx(1.5)


def test_mejor_ancla_wfs_fuera_de_tolerancia():
    """3 km de diferencia: no matchea aunque sea la unica ancla de la ruta."""
    anclas = [_ancla("RN178", 179.54, id_externo="42")]
    assert mejor_ancla_wfs(anclas, "RN178", 176.54) is None


def test_mejor_ancla_wfs_ruta_distinta_no_matchea():
    """Ancla mas cerca en km pero de OTRA ruta: nunca cruza rutas."""
    anclas = [_ancla("RN38", 176.54, id_externo="42")]
    assert mejor_ancla_wfs(anclas, "RN178", 176.54) is None


def test_mejor_ancla_wfs_elige_la_mas_cercana_entre_varias():
    anclas = [
        _ancla("RN178", 174.0, id_externo="lejos"),
        _ancla("RN178", 177.0, id_externo="cerca"),
        _ancla("RN38", 176.54, id_externo="otra_ruta"),
    ]
    resultado = mejor_ancla_wfs(anclas, "RN178", 176.54)
    assert resultado[1] == "cerca"
    assert resultado[2] == pytest.approx(0.46)


def test_mejor_ancla_wfs_respeta_tolerancia_configurable():
    anclas = [_ancla("RN178", 179.54, id_externo="42")]
    assert mejor_ancla_wfs(anclas, "RN178", 176.54, tolerancia_km=5.0) is not None
    assert TOLERANCIA_KM_WFS == 2.0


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


# --------------------------------------------------------------------------
# `core/restricciones.py`: extractor determinista y GENERICO de las tres
# columnas de la migracion 069, sobre texto libre en castellano rioplatense.
#
# Distinto de las funciones de arriba (`tonelaje_max_kg`, `clase_vehiculo`),
# que estan calibradas sobre el vocabulario exacto de FADEEAC: este es el que
# corren TODAS las fuentes de restriccion como red de resguardo generica (ver
# el docstring de `core/restricciones.py` y de `core.modelos.ClaseVehiculo`).
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "texto, tonelaje_kg_esperado",
    [
        ("Peso máximo 45 t", 45000),
        ("Carga máxima hasta 30 toneladas", 30000),
        ("Tonelaje máximo: 45,5 tn", 45500),
        ("Peso no mayor a 20 toneladas", 20000),
        ("Peso bruto superior a 12 toneladas", 12000),
    ],
)
def test_restriccion_explicita_reconoce_el_tope_de_peso(texto, tonelaje_kg_esperado):
    resultado = restriccion_explicita(texto)
    assert resultado is not None
    assert resultado.tonelaje_max_kg == tonelaje_kg_esperado


@pytest.mark.parametrize(
    "texto",
    [
        "Uso obligatorio de cadenas",
        "Cadenas obligatorias para circular por el paso",
        "Tránsito habilitado sólo con cadenas colocadas",
    ],
)
def test_restriccion_explicita_reconoce_cadenas_obligatorias(texto):
    resultado = restriccion_explicita(texto)
    assert resultado is not None
    assert resultado.cadenas_obligatorias is True


def test_restriccion_explicita_reconoce_solo_vehiculos_livianos():
    resultado = restriccion_explicita("Sólo vehículos livianos pueden circular por la RP 6")
    assert resultado is not None
    assert resultado.clase_vehiculo is ClaseVehiculo.LIVIANO
    assert resultado.rutas == ("RP6",)


@pytest.mark.parametrize(
    "texto, rutas_esperadas",
    [
        ("Prohibida la circulación de camiones por el mal estado de la calzada", ()),
        ("Restringido el paso de vehículos pesados en RN 40", ("RN40",)),
        ("No podrán circular camiones por la RN 7", ("RN7",)),
    ],
)
def test_restriccion_explicita_reconoce_prohibicion_a_pesados(texto, rutas_esperadas):
    resultado = restriccion_explicita(texto)
    assert resultado is not None
    assert resultado.clase_vehiculo is ClaseVehiculo.PESADO
    assert resultado.rutas == rutas_esperadas


def test_restriccion_explicita_junta_varias_rutas_normalizadas():
    """Las rutas se normalizan con `core.geo.normalizar_ruta` (no hay un
    segundo normalizador): solo aparecen si el texto ademas declara una
    restriccion real."""
    resultado = restriccion_explicita("Restricción de peso máximo 12 t en RN 7 y RP 5")
    assert resultado is not None
    assert resultado.tonelaje_max_kg == 12000
    assert resultado.rutas == ("RN7", "RP5")


@pytest.mark.parametrize(
    "texto",
    [
        "Camiones pesados circulan con precaución",
        "Velocidad máxima 45 km/h",
        "Cadenas de montaña nevadas en la zona",
        "La ruta RN 7 está en buen estado",
        "",
        None,
    ],
)
def test_restriccion_explicita_nunca_infiere_una_restriccion_que_no_esta(texto):
    """El caso negativo del proyecto: mencionar camiones, o una ruta, o
    "cadena" en otro sentido, no es declarar una restriccion."""
    assert restriccion_explicita(texto) is None


def test_restriccion_explicita_cadenas_nunca_es_false():
    """Vocabulario de dos valores para este extractor (`True`/`None`), no los
    tres que admite `Observacion.restriccion_cadenas`: la ausencia de mencion
    no autoriza a leerla como "no hacen falta"."""
    campos = {f.name for f in RestriccionExplicita.__dataclass_fields__.values()}
    assert "cadenas_obligatorias" in campos
    # Ningun caso de esta suite (positivo o negativo) produce `False`.
    for texto in ("Sin cadenas no se puede subir", "cadenas de montaña", ""):
        resultado = restriccion_explicita(texto)
        assert resultado is None or resultado.cadenas_obligatorias in (True, None)


def test_restriccion_explicita_evidencia_trae_el_fragmento_que_disparo_el_campo():
    resultado = restriccion_explicita("Peso máximo 45 t, uso obligatorio de cadenas")
    assert resultado is not None
    assert any("45" in fragmento for fragmento in resultado.evidencia)
    assert any("cadenas" in fragmento for fragmento in resultado.evidencia)


# --------------------------------------------------------------------------
# Consumidores: rellenan solo lo que vino vacio, nunca pisan lo ya extraido.
# --------------------------------------------------------------------------


def test_vialidad_nacional_completa_restriccion_desde_observaciones_y_estado():
    from sources.vialidad_nacional.fuente import (
        CLAVE_ACTUALIZADO,
        CLAVE_ESTADO,
        CLAVE_PROVINCIA,
        CLAVE_RUTA,
        CLAVE_TRAMO,
        FuenteVialidadNacional,
    )

    tramo = {
        CLAVE_PROVINCIA: "Mendoza",
        CLAVE_RUTA: "7",
        CLAVE_TRAMO: "Uspallata - Las Cuevas",
        CLAVE_ESTADO: "RESTRINGIDA",
        CLAVE_ACTUALIZADO: "16/08/2026 09:00",
    }
    fuente = FuenteVialidadNacional(dry_run=True)
    obs = fuente._observacion_de_regla(
        tramo, "Mendoza", "RESTRINGIDA",
        "Habilitado con cadenas obligatorias, peso máximo 30 toneladas",
    )
    assert obs.restriccion_cadenas is True
    assert obs.restriccion_tonelaje_max_kg == 30000


def test_vialidad_nacional_no_pisa_un_campo_que_ya_vino_puesto():
    from core.modelos import Observacion, TipoEvento
    from sources.vialidad_nacional.fuente import _completar_restriccion

    obs = Observacion(
        tipo=TipoEvento.RESTRICCION_VEHICULAR,
        descripcion_original="x",
        restriccion_tonelaje_max_kg=5000,
    )
    _completar_restriccion(obs, "peso máximo 30 toneladas")
    assert obs.restriccion_tonelaje_max_kg == 5000  # no lo pisa


def test_dvba_completa_restriccion_si_el_llm_la_dejo_vacia():
    from sources.dvba.fuente import _completar_restriccion as completar_dvba

    datos = {
        "restriccion_tonelaje_max_kg": None,
        "restriccion_cadenas": None,
        "restriccion_clase_vehiculo": None,
    }
    completar_dvba(datos, "La Agencia informa peso máximo 28 toneladas para camiones en la Ruta 2")
    assert datos["restriccion_tonelaje_max_kg"] == 28000


def test_dvba_no_pisa_lo_que_el_llm_ya_extrajo():
    from sources.dvba.fuente import _completar_restriccion as completar_dvba

    datos = {
        "restriccion_tonelaje_max_kg": 12000,
        "restriccion_cadenas": None,
        "restriccion_clase_vehiculo": None,
    }
    completar_dvba(datos, "peso máximo 28 toneladas")
    assert datos["restriccion_tonelaje_max_kg"] == 12000


def test_fadeeac_se_queda_con_el_tonelaje_mas_estricto():
    """Cuando el calculo especifico de FADEEAC (arriba, 7 t) y el generico
    (5 t, otra frase de la misma pagina) difieren, gana el MENOR: la lectura
    mas restrictiva, no la que se calculo primero."""
    import json

    from core.runner import DocumentoCrudo
    from sources.fadeeac.fuente import FuenteFadeeac

    html = HTML_REAL.replace(
        f"<p>{PARRAFO_REAL}</p>",
        f"<p>En la Ruta Provincial 11 el tonelaje máximo es de 5 toneladas.</p>\n"
        f"<p>{PARRAFO_REAL}</p>",
    )
    curado = {"id": 1, "modified": "2026-08-10T11:17:01", "html": html}
    doc = DocumentoCrudo(
        url="https://www.fadeeac.org.ar/wp-json/wp/v2/pages",
        contenido_texto=json.dumps(curado, ensure_ascii=False),
        content_type="application/json",
    )
    obs = FuenteFadeeac().extraer(doc)[0]
    assert obs.restriccion_tonelaje_max_kg == 5000
    # El cruce con el generico solo toca las columnas estructuradas: `causa`
    # sigue siendo la prosa del calculo especifico de FADEEAC.
    assert "mayor a 7 toneladas" in obs.causa
