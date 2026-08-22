"""Tests de `siname_eventos`: capa 1 (`fuente.py`, hecho reportado) y capa 2
(`impactos.py`, verdad de campo -> `impactos`).

Lo que se prueba no es "la fuente anda". Se prueba lo que rompería en
silencio:

1. **Que `ruta`/`km`/`sentido` nunca se inventen.** `normalizar_ruta` sobre un
   párrafo entero sin mención de ruta cae a un fallback que devolvería el
   párrafo completo como si fuera una ruta; `ruta_en_texto` tiene que evitarlo
   siempre.
2. **Que el intercambio verificado de `latitud`/`longitud` se compense** y no
   al revés (que se "arregle" un dato que en realidad ya viene bien).
3. **Que `status` no terminado sea el único filtro de descarga**, y que el
   set de valores terminales sea exactamente el medido, no una lista inventada.
4. **Que el importador de `impactos` nunca duplique** y nunca invente un
   `tramo_id` cuando el punto no matchea ninguno.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from core.dedup import clave_estable_de_observacion
from core.modelos import NaturalezaVentana, Severidad, TipoEvento
from core.registro import FUENTES
from core.runner import DocumentoCrudo
from sources.siname_eventos.fuente import (
    CAMPOS,
    NIVEL1_EXCLUIDOS,
    STATUS_TERMINALES,
    FuenteSinameEventos,
    descripcion_de,
    es_status_terminal,
    ocurrido_hasta_de,
    punto_de,
    ruta_en_texto,
    severidad_de,
    tipo_de,
    where,
)
from sources.siname_eventos.impactos import (
    consecuencia_de,
    fenomeno_de,
    importar_impactos_siname,
)

UTC = timezone.utc
MUESTRA = Path(__file__).parent.parent / "sources" / "siname_eventos" / "muestras" / (
    "eventos_transporte_20260817.json"
)


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------


def _props(**cambios) -> dict:
    base = {
        "globalid": "{ABC-123}",
        "id_evento": None,
        "codigo_evento": "Buenos Aires Campana - Transporte Accidente Vial (2026-06-01)",
        "nivel1": "Transporte",
        "nivel2": "Accidente Vial",
        "provincia": "Buenos Aires",
        "departamento": "Campana",
        "lugar": "Campana",
        "notalugar": None,
        "status": "Terminado",
        "fhinicio": 1780326000000,
        "fhfin": 1780326000000,
        "danio_transporte": None,
        "observestado": None,
        "description": None,
        "notaafectacion": None,
        "personas_heridas_total": None,
        "personas_fallecidas_total": None,
        "personas_aisladas_total": None,
        "fuente": "DC Campana",
        "created_date": 1780336636174,
        "last_edited_date": 1780348640179,
        "latitud": -58.90526427,   # invertido: es la LONGITUD real
        "longitud": -34.25529429,  # invertido: es la LATITUD real
    }
    base.update(cambios)
    return base


def _rasgo(props: dict | None = None, geometria: dict | None = "sin dato") -> dict:
    if geometria == "sin dato":
        geometria = {"type": "Point", "coordinates": [-58.9052643, -34.2552943]}
    return {"type": "Feature", "properties": props or _props(), "geometry": geometria}


def _obs(**cambios):
    return FuenteSinameEventos(cliente=object())._observacion(_rasgo(_props(**cambios)))


def _doc(features: list[dict], **metadatos) -> DocumentoCrudo:
    coleccion = {"type": "FeatureCollection", "features": features}
    return DocumentoCrudo(
        url="https://ejemplo/query",
        contenido_texto=json.dumps(coleccion, ensure_ascii=False),
        content_type="application/json",
        metadatos=metadatos,
    )


# --------------------------------------------------------------------------
# el filtro de descarga
# --------------------------------------------------------------------------


def test_where_trae_todo_el_formulario_menos_incendios():
    """El filtro es una lista NEGRA de `nivel1`, no una blanca.

    Con la lista blanca vieja (`Transporte` + `danio_transporte IS NOT NULL`)
    quedaban afuera 25 de los 104 hechos de 30 días del portal —los 15
    hidrometeorológicos y los 10 de inundación—, y 5 de los 6 que SINAME tenía
    abiertos el 2026-08-19 eran de esos dos `nivel1`. La capa tiene 12 valores
    de `nivel1` y sólo relevamos algunos: una lista blanca vuelve a perder en
    silencio el que aparezca mañana.
    """
    clausula = where()
    assert "nivel1 NOT IN ('Incendio')" in clausula
    # `nivel1` vacío entra: una fila sin clasificar no es un incendio conocido.
    assert "nivel1 IS NULL OR" in clausula
    # Ya no se filtra por Transporte ni por `danio_transporte`.
    assert "nivel1 = 'Transporte'" not in clausula
    assert "danio_transporte" not in clausula
    assert "INTERVAL '30' DAY" in clausula
    for terminal in STATUS_TERMINALES:
        assert terminal in clausula
    assert "status IS NULL OR status NOT IN" in clausula


def test_where_no_pisa_a_snmf():
    """`snmf` lee `nivel1='Incendio'` de la MISMA capa con el MISMO `globalid`.

    Si los dos `where` se solaparan, cada incendio con daño vial entraría dos
    veces al mismo formulario con dos `clave_estable` distintas.
    """
    from sources.snmf.incendios import FuenteSnmf

    assert "nivel1 = 'Incendio'" in FuenteSnmf().where()
    assert "Incendio" in NIVEL1_EXCLUIDOS


def test_status_terminales_es_exactamente_lo_medido():
    """Extinguido/Terminado son los dos únicos valores del histórico (24
    meses, cualquier nivel1) inequívocamente cerrados. Activo/Controlado/
    Contenido NO entran a la lista: un valor ambiguo se trata como "no
    terminado" antes que perder un evento en curso."""
    assert set(STATUS_TERMINALES) == {"Extinguido", "Terminado"}


def test_campos_pide_lo_que_se_usa_y_nada_mas():
    assert "globalid" in CAMPOS
    assert "danio_transporte" in CAMPOS
    # Ningun campo de afectacion que no se use (evacuados, superficie...).
    assert "sup_afectada_total_ha" not in CAMPOS
    assert "personas_evacuadas_total" not in CAMPOS


# --------------------------------------------------------------------------
# ruta / km: nunca se inventan
# --------------------------------------------------------------------------


def test_ruta_en_texto_solo_si_hay_mencion_explicita():
    assert ruta_en_texto("sobre RNN°9 km 660, Pilar") == "RN9"
    assert ruta_en_texto("Ruta Panamericana, km 51,500, sentido provincia") is None
    assert ruta_en_texto(None) is None
    assert ruta_en_texto("un texto cualquiera sin ninguna ruta mencionada") is None


def test_ruta_en_texto_no_cae_al_fallback_de_normalizar_ruta():
    """Si esto rompiera, un párrafo largo sin mención de ruta se convertiría
    en una "ruta" con el párrafo entero mayusculizado."""
    parrafo = (
        "Personal de la policía de la provincia de Buenos Aires informó de un "
        "accidente vial en la Ruta Panamericana, con caída de un puente peatonal"
    )
    assert ruta_en_texto(parrafo) is None


def test_km_y_ruta_del_caso_cipet_real():
    """Caso real de la muestra (Río Segundo, Córdoba): 'RNN°9 km 660'."""
    obs = _obs(
        observestado=(
            "CIPET informa que se registró un accidente sobre RNN°9 km 660 "
            "cuando se produce el siniestro."
        )
    )
    assert obs.ruta == "RN9"
    assert obs.km_desde == 660.0 and obs.km_hasta == 660.0


def test_km_se_lee_del_texto_sin_ruta_reconocida():
    obs = _obs(observestado="ocurrido sobre la Ruta Panamericana, kilómetro 74 del Ramal Campana")
    assert obs.ruta is None
    assert obs.km_desde == 74.0 and obs.km_hasta == 74.0


# --------------------------------------------------------------------------
# el intercambio de latitud/longitud, compensado
# --------------------------------------------------------------------------


def test_punto_usa_la_geometria_cuando_esta():
    rasgo = _rasgo()
    lon, lat = punto_de(rasgo, rasgo["properties"])
    assert (lon, lat) == (-58.9052643, -34.2552943)


def test_punto_cae_a_columnas_compensando_el_intercambio_verificado():
    """`properties.latitud` trae la LONGITUD real y viceversa (verificado en
    vivo, 3 provincias distintas, ver FUENTE.md). Sin compensar, el punto
    caería en el Atlántico o la Antártida."""
    props = _props(latitud=-58.90526427, longitud=-34.25529429)
    lon, lat = punto_de(_rasgo(props, geometria=None), props)
    assert lon == pytest.approx(-58.90526427)
    assert lat == pytest.approx(-34.25529429)


def test_punto_sin_geometria_ni_columnas_da_none():
    props = _props(latitud=None, longitud=None)
    assert punto_de(_rasgo(props, geometria=None), props) == (None, None)


# --------------------------------------------------------------------------
# tipo / severidad: mapeo conservador, sin inventar
# --------------------------------------------------------------------------


def test_tipo_de_mapea_solo_los_subtipos_que_nombran_el_efecto_vial():
    assert tipo_de("Colapso Sistema Vial") is TipoEvento.CORTE_TOTAL
    assert tipo_de("Corte de Ruta") is TipoEvento.CORTE_TOTAL
    assert tipo_de("Accidente Vial") is TipoEvento.ACCIDENTE
    # "Nevadas Intensas" nombra el efecto sobre la calzada, igual que el
    # fenomeno 42 del SMN que `sources/smn` mapea fijo a `nieve_hielo`.
    assert tipo_de("Nevadas Intensas") is TipoEvento.NIEVE_HIELO
    # Todo lo demas es `otro`: nunca se inventan valores nuevos del enum.
    assert tipo_de("Accidente Ferroviario") is TipoEvento.OTRO
    assert tipo_de("Sismo") is TipoEvento.OTRO
    assert tipo_de("Erupción Volcánica") is TipoEvento.OTRO
    assert tipo_de("Remoción en Masa") is TipoEvento.OTRO
    assert tipo_de(None) is TipoEvento.OTRO


def test_crecida_y_zonda_solo_son_tipo_vial_si_la_fuente_declara_dano_vial():
    """Una crecida del Paraná y un zonda en Jáchal son hechos reales que
    pueden no tocar ninguna ruta. Sin `danio_transporte` van a `otro` con
    `causa=nivel2`; el texto libre NO se lee (misma razón que `severidad_de`).
    """
    vial = {"danio_transporte": "daño_interrupcióndelsistemavial"}
    ferro = {"danio_transporte": "daño_interrupcióndesistemaferroviario"}

    assert tipo_de("Crecida Fluvial") is TipoEvento.OTRO
    assert tipo_de("Crecida Fluvial", {}) is TipoEvento.OTRO
    assert tipo_de("Crecida Fluvial", ferro) is TipoEvento.OTRO
    assert tipo_de("Crecida Fluvial", vial) is TipoEvento.AGUA_SOBRE_CALZADA
    assert tipo_de("Inundación", vial) is TipoEvento.AGUA_SOBRE_CALZADA

    assert tipo_de("Viento Zonda") is TipoEvento.OTRO
    assert tipo_de("Tormenta Severa") is TipoEvento.OTRO
    assert tipo_de("Avalancha") is TipoEvento.OTRO  # sigue sin tipo propio
    assert tipo_de("Viento Zonda", vial) is TipoEvento.VIENTO_FUERTE
    assert tipo_de("Tormenta Severa", vial) is TipoEvento.VIENTO_FUERTE


# --------------------------------------------------------------------------
# status: cierre EXPLICITO, nunca por silencio (GAP 7, evento 174336)
# --------------------------------------------------------------------------


def test_status_no_terminal_no_cierra_aunque_venga_fhfin():
    """"Guardia de Cenizas"/"Controlado"/"Activo" siguen abiertos para SINAME.

    Un `fhfin` cargado en un hecho que la fuente da por abierto es un fin
    ANUNCIADO, no un hecho cerrado: si entrara a `ocurrido_hasta`,
    `marcar_vencidos` cerraría el evento cuando esa hora pase mientras el
    portal lo sigue publicando (es lo que le pasó al evento 174336).
    """
    for status in ("Activo", "Controlado", "Guardia de Cenizas", "Contenido", None, ""):
        assert not es_status_terminal(status)
        assert ocurrido_hasta_de({"status": status, "fhfin": 1780326000000}) is None


def test_status_terminal_sin_fhfin_cierra_con_capturado_en_y_no_con_now():
    capturado = datetime(2026, 8, 19, 12, 0, tzinfo=UTC)
    assert ocurrido_hasta_de({"status": "Extinguido", "fhfin": None}, capturado) == capturado
    # Con `fhfin` manda `fhfin`, no el reloj.
    assert ocurrido_hasta_de(
        {"status": "Terminado", "fhfin": 1780326000000}, capturado
    ) == datetime.fromtimestamp(1780326000000 / 1000, tz=UTC)
    # Sin `fhfin` y sin `capturado_en` (documento de una corrida en vivo) el
    # runner ya pone `now()` al insertar: acá queda `None`, nunca un reloj
    # leído dentro del extractor (`extraer` tiene que ser función pura).
    assert ocurrido_hasta_de({"status": "Extinguido", "fhfin": None}) is None


def test_severidad_alta_solo_si_declara_dano_vial_no_ferroviario():
    assert severidad_de(_props(danio_transporte="daño_interrupcióndelsistemavial")) is Severidad.ALTA
    # El valor real observado para dano FERROVIARIO no cuenta como vial.
    assert severidad_de(_props(danio_transporte="daño_interrupcióndesistemaferroviario")) is not Severidad.ALTA


def test_la_severidad_NO_se_deduce_de_heridos_ni_fallecidos():
    """Este test decía lo contrario y se dio vuelta a propósito.

    La capa publica `personas_heridas_total` y `personas_fallecidas_total`, y una
    versión anterior graduaba `MEDIA` cuando había víctimas. Se sacó, y los
    campos ya ni se piden en `CAMPOS`:

    * es dato de **emergencia y rescate**, que está fuera del alcance declarado
      del observatorio — un choque con un herido y uno sin heridos cortan la ruta
      por razones que no dependen de la cantidad de víctimas;
    * son **datos personales sensibles** que no cambian ninguna decisión de
      despacho, y pedirlos los deposita en `raw_documents`, que no se borra nunca;
    * `danio_transporte` ya contesta lo que importa —si el hecho dañó la
      infraestructura vial— y es un campo estructurado.

    Efecto medido al sacarlo: `siname_eventos` produce 0 observaciones hoy, así
    que no cambió ningún estado vigente.
    """
    assert severidad_de(_props(danio_transporte=None, personas_heridas_total=21)) is Severidad.BAJA
    assert severidad_de(_props(danio_transporte=None, personas_fallecidas_total=1)) is Severidad.BAJA


def test_no_se_piden_los_campos_de_personas():
    """Que no se usen no alcanza: pedirlos ya los mete en el crudo."""
    from sources.siname_eventos.fuente import CAMPOS

    for campo in ("personas_heridas_total", "personas_fallecidas_total",
                  "personas_aisladas_total"):
        assert campo not in CAMPOS, f"{campo} sigue en CAMPOS"


def test_severidad_no_se_deduce_del_texto_libre():
    """Caso real (Belén de Escobar): el texto describe 'obstrucción total de
    la traza' y un puente caído, pero `danio_transporte` es NULL y no hay
    heridos/fallecidos declarados. Deducir severidad de la prosa sería
    exactamente la inferencia que CLAUDE.md prohíbe."""
    props = _props(
        danio_transporte=None,
        personas_heridas_total=None,
        personas_fallecidas_total=None,
        observestado="se constata la caída de un puente peatonal y la obstrucción total de la traza",
    )
    assert severidad_de(props) is Severidad.BAJA


# --------------------------------------------------------------------------
# identidad e id_externo
# --------------------------------------------------------------------------


def test_id_externo_es_globalid_no_id_evento():
    """`id_evento` esta vacio en la practica (0 de >21.500 filas medidas);
    `codigo_evento` falta en el 98% de las filas. `globalid` es el unico
    identificador siempre presente."""
    obs = _obs(id_evento=None, codigo_evento=None)
    assert obs.id_externo == "{ABC-123}"
    assert clave_estable_de_observacion(obs, fuente="siname_eventos") == "siname_eventos:{ABC-123}"


def test_evento_sin_globalid_se_descarta():
    fuente = FuenteSinameEventos(cliente=object())
    assert fuente._observacion(_rasgo(_props(globalid=None))) is None
    assert fuente._observacion(_rasgo(_props(globalid="   "))) is None


# --------------------------------------------------------------------------
# ejes temporales
# --------------------------------------------------------------------------


def test_ejes_temporales_y_naturaleza_observada():
    obs = _obs()
    assert obs.ocurrido_desde == datetime.fromtimestamp(1780326000000 / 1000, tz=UTC)
    assert obs.ocurrido_hasta == datetime.fromtimestamp(1780326000000 / 1000, tz=UTC)
    assert obs.publicado_en == datetime.fromtimestamp(1780336636174 / 1000, tz=UTC)
    assert obs.naturaleza_ventana is NaturalezaVentana.OBSERVADA


def test_hash_del_crudo_no_depende_de_la_hora_de_la_corrida():
    rasgos = [_rasgo()]
    a = _doc(rasgos, desde="2026-08-17T00:00:00+00:00")
    b = _doc(rasgos, desde="2026-08-17T05:00:00+00:00")
    assert a.hash() == b.hash()


# --------------------------------------------------------------------------
# descripcion
# --------------------------------------------------------------------------


def test_descripcion_no_pierde_lugar_ni_estado():
    texto = descripcion_de(_props(observestado="siniestro vial múltiple"))
    assert "Accidente Vial" in texto
    assert "Campana" in texto
    assert "estado: Terminado" in texto
    assert "siniestro vial múltiple" in texto


# --------------------------------------------------------------------------
# parseo de la muestra real (>= 10 features)
# --------------------------------------------------------------------------


def test_parsea_la_muestra_real_completa():
    if not MUESTRA.is_file():
        pytest.skip(f"muestra ausente: {MUESTRA}")
    datos = json.loads(MUESTRA.read_text(encoding="utf-8"))
    rasgos = datos["features"]
    assert len(rasgos) >= 10

    fuente = FuenteSinameEventos(cliente=object())
    observaciones = fuente.extraer(_doc(rasgos))
    # Todas las filas de la muestra tienen globalid: ninguna se descarta.
    assert len(observaciones) == len(rasgos)
    for obs in observaciones:
        assert obs.id_externo
        assert obs.naturaleza_ventana is NaturalezaVentana.OBSERVADA
        assert obs.tipo in TipoEvento
        # Nunca se inventa un km sin texto que lo respalde: si hay km, tiene
        # que venir acompañado de que kms_en_texto lo haya podido leer (no se
        # verifica el valor puntual acá, sólo que no reviente el pipeline).
        if obs.km_desde is not None:
            assert obs.km_hasta is not None


def test_la_muestra_trae_los_dos_hechos_que_el_where_viejo_perdia():
    """Los dos casos REALES del 2026-08-19 que motivaron ampliar el `where`.

    El Bolsón (`Fenómeno Hidrometeorológico`/`Nevadas Intensas`, activo desde
    el 13/08, cargado por Vialidad Nacional) no existía para nosotros: lo más
    cercano era un corte de la RN40 por nieve a 69 km. San Pedro
    (`Inundación`/`Crecida Fluvial`, activo) tampoco.
    """
    if not MUESTRA.is_file():
        pytest.skip(f"muestra ausente: {MUESTRA}")
    datos = json.loads(MUESTRA.read_text(encoding="utf-8"))
    fuente = FuenteSinameEventos(cliente=object())
    por_id = {o.id_externo: o for o in fuente.extraer(_doc(datos["features"]))}

    nevada = por_id["{1F126212-C950-4D0B-8B31-74A19B777EFB}"]
    assert nevada.tipo is TipoEvento.NIEVE_HIELO
    assert nevada.provincia == "Río Negro"
    # Activo y sin `fhfin`: no se le inventa un fin.
    assert nevada.ocurrido_hasta is None

    crecida = por_id["{7253CB1D-3FD9-4C59-8054-9816541A50E3}"]
    # Sin `danio_transporte` la crecida NO afirma agua sobre la calzada.
    assert crecida.tipo is TipoEvento.OTRO
    assert crecida.causa == "Crecida Fluvial"
    assert crecida.ocurrido_hasta is None


# --------------------------------------------------------------------------
# capa 2: consecuencia_de
# --------------------------------------------------------------------------


def test_consecuencia_corte_total_por_nivel2_o_por_dano_declarado():
    assert consecuencia_de(_props(nivel2="Colapso Sistema Vial")) == "corte_total"
    assert consecuencia_de(_props(nivel2="Corte de Ruta")) == "corte_total"
    assert consecuencia_de(
        _props(nivel2="Tormenta Severa", danio_transporte="daño_interrupcióndelsistemavial")
    ) == "corte_total"


def test_consecuencia_por_defecto_es_precaucion():
    assert consecuencia_de(_props(nivel2="Accidente Vial", danio_transporte=None)) == "precaucion"


# --------------------------------------------------------------------------
# `fenomeno_de`: la causa declarada -> el eje con el que se calibra
# --------------------------------------------------------------------------
# Hasta el 2026-08-22 TODO entraba como `vial`. El backtest arma episodios por
# `(tramo, fenomeno, desde)`, asi que una inundacion etiquetada `vial` no
# apareaba jamas con las cinco senales de crecida del motor: se traia la verdad
# de campo y se tiraba. Estos tests fijan el mapeo.


def test_inundacion_es_crecida_que_es_el_fenomeno_del_motor():
    """El caso que justifica todo el cambio: 160 hechos que antes no aparearian."""
    assert fenomeno_de(_props(nivel1="Inundación", nivel2="Crecida Fluvial")) == "crecida"
    assert fenomeno_de(_props(nivel1="Inundación", nivel2="Urbana")) == "crecida"


def test_el_nivel2_gana_sobre_el_nivel1():
    """Adentro de `Fenomeno Hidrometeorologico` conviven lluvia, viento y nieve.

    Verificar las tres contra la misma variable seria inventar, asi que el
    subtipo desempata.
    """
    hidro = "Fenómeno Hidrometeorológico"
    assert fenomeno_de(_props(nivel1=hidro, nivel2="Tormenta Severa")) == "lluvia"
    assert fenomeno_de(_props(nivel1=hidro, nivel2="Vientos Intensos")) == "rafaga"
    assert fenomeno_de(_props(nivel1=hidro, nivel2="Tornado")) == "rafaga"
    assert fenomeno_de(_props(nivel1=hidro, nivel2="Viento Zonda")) == "rafaga"
    assert fenomeno_de(_props(nivel1=hidro, nivel2="Nevadas Intensas")) == "nieve"
    assert fenomeno_de(_props(nivel1=hidro, nivel2="Niebla")) == "visibilidad"


def test_crecida_fluvial_catalogada_bajo_otro_nivel1():
    """El portal usa el mismo `nivel2` bajo dos `nivel1`. Visto en el dry-run."""
    assert fenomeno_de(
        _props(nivel1="Fenómeno Hidrometeorológico", nivel2="Crecida Fluvial")
    ) == "crecida"


def test_sin_causa_declarada_es_vial_y_no_se_adivina():
    """Ante la duda no se infiere del texto libre: mismo criterio que mantiene
    `restriccion` sin implementar."""
    assert fenomeno_de(_props(nivel1="Transporte", nivel2="Accidente Vial")) == "vial"
    assert fenomeno_de(_props(nivel1=None, nivel2=None)) == "vial"
    assert fenomeno_de(_props(nivel1="Vaya A Saber", nivel2="Vaya A Saber")) == "vial"


def test_el_fenomeno_es_del_vocabulario_que_usa_el_motor():
    """Un impacto con un nombre que ninguna amenaza usa no aparea con nada."""
    from core.impactos import FENOMENOS

    conocidos = set(FENOMENOS) | {"crecida", "vial"}
    for n1, n2 in [
        ("Inundación", "Crecida Fluvial"),
        ("Fenómeno Hidrometeorológico", "Tormenta Severa"),
        ("Fenómeno Hidrometeorológico", "Tornado"),
        ("Nevadas", "Nevadas Intensas"),
        ("Transporte", "Accidente Vial"),
    ]:
        assert fenomeno_de(_props(nivel1=n1, nivel2=n2)) in conocidos


# --------------------------------------------------------------------------
# capa 2: importar_impactos_siname (SQL real, rollback siempre)
# --------------------------------------------------------------------------


def _crear_tramo_sintetico(cursor, ruta: str = "RN9-TEST-SINAME") -> tuple[int, float, float]:
    """Un tramo de `red_vial` con geometria conocida; devuelve (id, lon, lat)
    de un punto sobre la traza. Coordenada en pleno Atlantico Sur, medida a
    mas de 1.000 km del tramo real mas cercano: sin esto, un punto sobre la
    RN9 real (Campana) matchea el tramo sintetico Y EL REAL de la base de
    dev, y el test cuenta 2 en vez de 1."""
    lon, lat = -52.0, -52.0
    cursor.execute(
        """
        INSERT INTO red_vial (ruta, km_desde, km_hasta, geom, origen, km_oficial)
        VALUES (%(ruta)s, 0, 10,
                ST_SetSRID(ST_MakeLine(
                    ST_MakePoint(%(lon)s - 0.01, %(lat)s),
                    ST_MakePoint(%(lon)s + 0.01, %(lat)s)
                ), 4326)::geography,
                'test', false)
        RETURNING id
        """,
        {"ruta": ruta, "lon": lon, "lat": lat},
    )
    tramo_id = cursor.fetchone()["id"]
    return tramo_id, lon, lat


def test_importar_impactos_siname_matchea_inserta_y_no_duplica(cursor):
    tramo_id, lon, lat = _crear_tramo_sintetico(cursor)

    feature = {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [lon, lat]},
        "properties": _props(
            globalid="{SINTETICO-1}",
            codigo_evento="Test Sintetico - Transporte Colapso Sistema Vial",
            nivel2="Colapso Sistema Vial",
            danio_transporte="daño_interrupcióndelsistemavial",
            fhinicio=1780326000000,
            fhfin=1780412400000,
        ),
    }

    resumen = importar_impactos_siname(
        cursor,
        datetime(2026, 1, 1, tzinfo=UTC),
        datetime(2026, 12, 31, tzinfo=UTC),
        dry_run=False,
        features=[feature],
    )
    assert resumen["vistos"] == 1
    assert resumen["sin_tramo"] == 0
    assert resumen["insertados"] == 1

    cursor.execute(
        "SELECT tramo_id, consecuencia, origen, hecho_id, magnitud_fuente, "
        "detalle ->> 'id_evento' AS id_evento "
        "FROM impactos WHERE tramo_id = %s", (tramo_id,),
    )
    fila = cursor.fetchone()
    assert fila["tramo_id"] == tramo_id
    assert fila["consecuencia"] == "corte_total"
    # `parte_oficial` desde la migración 133 (2026-08-22), NO `corroborado`: ese
    # valor significa "un humano DEL OBSERVATORIO revisó una fila automática y la
    # firmó", y esto lo atestigua un tercero. Son las dos únicas poblaciones de
    # etiquetas no circulares que tiene el proyecto y no pueden ir mezcladas.
    assert fila["origen"] == "parte_oficial"
    assert fila["hecho_id"] is None
    assert fila["magnitud_fuente"] == "siname_formulario"
    # `id_evento` esta siempre vacio en la practica: la clave de detalle cae a
    # `codigo_evento` (poblado en este feature) antes que a `globalid`.
    assert fila["id_evento"] == "Test Sintetico - Transporte Colapso Sistema Vial"

    # Segunda pasada, mismo feature: no duplica.
    resumen2 = importar_impactos_siname(
        cursor,
        datetime(2026, 1, 1, tzinfo=UTC),
        datetime(2026, 12, 31, tzinfo=UTC),
        dry_run=False,
        features=[feature],
    )
    assert resumen2["insertados"] == 0
    assert resumen2["duplicados"] == 1

    cursor.execute("SELECT count(*) AS n FROM impactos WHERE tramo_id = %s", (tramo_id,))
    assert cursor.fetchone()["n"] == 1


def test_importar_impactos_siname_dry_run_no_escribe(cursor):
    tramo_id, lon, lat = _crear_tramo_sintetico(cursor, ruta="RN9-TEST-DRYRUN")
    feature = {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [lon, lat]},
        "properties": _props(globalid="{SINTETICO-DRYRUN}", fhinicio=1780326000000, fhfin=1780412400000),
    }
    resumen = importar_impactos_siname(
        cursor,
        datetime(2026, 1, 1, tzinfo=UTC),
        datetime(2026, 12, 31, tzinfo=UTC),
        dry_run=True,
        features=[feature],
    )
    assert resumen["a_insertar"] == 1
    assert resumen["insertados"] == 0
    cursor.execute("SELECT count(*) AS n FROM impactos WHERE tramo_id = %s", (tramo_id,))
    assert cursor.fetchone()["n"] == 0


def test_importar_impactos_siname_sin_tramo_cercano_no_inventa(cursor):
    feature = {
        "type": "Feature",
        # En medio del Atlántico: no hay ningún tramo de red_vial cerca.
        "geometry": {"type": "Point", "coordinates": [-40.0, -40.0]},
        "properties": _props(globalid="{SINTETICO-MAR}", fhinicio=1780326000000, fhfin=1780412400000),
    }
    resumen = importar_impactos_siname(
        cursor,
        datetime(2026, 1, 1, tzinfo=UTC),
        datetime(2026, 12, 31, tzinfo=UTC),
        dry_run=False,
        features=[feature],
    )
    assert resumen["sin_tramo"] == 1
    assert resumen["insertados"] == 0


def test_importar_impactos_siname_evento_abierto_se_saltea(cursor):
    """`fhfin` ausente = evento todavia no cerrado: no tiene una consecuencia
    asentada, y `impactos.hasta` es NOT NULL -- no hay valor honesto que
    inventarle."""
    tramo_id, lon, lat = _crear_tramo_sintetico(cursor, ruta="RN9-TEST-ABIERTO")
    feature = {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [lon, lat]},
        "properties": _props(globalid="{SINTETICO-ABIERTO}", fhinicio=1780326000000, fhfin=None),
    }
    resumen = importar_impactos_siname(
        cursor,
        datetime(2026, 1, 1, tzinfo=UTC),
        datetime(2026, 12, 31, tzinfo=UTC),
        dry_run=False,
        features=[feature],
    )
    assert resumen["fechas_invalidas"] == 1
    assert resumen["insertados"] == 0


# --------------------------------------------------------------------------
# registro
# --------------------------------------------------------------------------


def test_la_fuente_esta_registrada():
    assert FUENTES["siname_eventos"] is FuenteSinameEventos
