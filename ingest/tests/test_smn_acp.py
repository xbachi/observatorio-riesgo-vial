"""Tests de la fuente `smn_acp` (Avisos a muy Corto Plazo del SMN).

Puros salvo los del final, que usan el fixture `cursor` (rollback siempre)
porque la identidad del evento y el cierre por ausencia son SQL contra
`events` y no se pueden probar de otra forma.

Lo que se prueba no es "la fuente anda". Se prueba lo que rompería **en
silencio**, que en esta fuente son cuatro cosas:

1. **Que la capa refrescándose cada 5 minutos no genere un evento por
   refresco.** Es el modo de falla caro: con ese ritmo, un error de identidad
   son cientos de eventos duplicados por día y nadie se entera hasta que la
   métrica de anticipación está sucia.
2. **Que dos ACP distintos no se fusionen.** El SMN documenta que un ACP nuevo
   se puede dibujar encima de uno vigente (Nota Técnica SMN 2022-134), así que
   una identidad basada en el solape geométrico habría juntado dos avisos.
3. **Que el snapshot vacío llegue al cierre.** El runner saltea el documento
   repetido ANTES de llamar a `persistir_extra`, y el snapshot sin avisos es
   byte a byte idéntico siempre: sin el `lastEditDate` adentro del documento,
   el caso "se apagaron todos los avisos" nunca se procesaría.
4. **Que no se invente el fin de la ventana.** La duración (1, 2 o 3 h) la
   elige el pronosticador y no se publica en ningún campo.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from core.dedup import clave_estable_de_observacion
from core.modelos import ExtraidoPor, NaturalezaVentana, Severidad, TipoEvento
from core.registro import FUENTES
from core.runner import DocumentoCrudo
from sources.smn_acp.fuente import (
    CLAVE,
    HORAS_VALIDEZ_MAXIMA,
    TZ_ART,
    URL_CAPA,
    FuenteSmnAcp,
    ancla_geografica,
    clave_de_aviso,
    clave_estable,
    claves_vigentes,
    parsear_fecha,
    severidad_de_titulo,
    tipo_de_titulo,
)

MUESTRAS = Path(__file__).resolve().parents[1] / "sources" / "smn_acp" / "muestras"
SINTETICA = MUESTRAS / "aviso_SINTETICO.json"
VACIA = MUESTRAS / "sin_avisos_2026-08-16.json"


def _cargar(ruta: Path) -> dict:
    return json.loads(ruta.read_text(encoding="utf-8"))


def _doc(datos: dict) -> DocumentoCrudo:
    return DocumentoCrudo(
        url=f"{URL_CAPA}/query?where=1=1",
        contenido_texto=json.dumps(datos, ensure_ascii=False, sort_keys=True),
        content_type="application/json",
    )


def _fuente() -> FuenteSmnAcp:
    # `cliente=object()` para que no intente autenticarse: ningún test puro
    # llama a `descargar`.
    return FuenteSmnAcp(cliente=object())


def _observaciones(datos: dict):
    return _fuente().extraer(_doc(datos))


# --------------------------------------------------------------------------
# Muestras y registro
# --------------------------------------------------------------------------


def test_la_fuente_esta_registrada():
    assert FUENTES[CLAVE] is FuenteSmnAcp


def test_la_capa_es_la_que_tiene_datos():
    """Hay una capa homónima vacía (`SMN_Avisos_a_corto_plazo`, una cáscara de
    Collector sin campos de dato). Apuntar ahí da una fuente que nunca falla y
    nunca reporta nada, que es el peor de los dos errores."""
    assert URL_CAPA.endswith("/SMN_aviso_corto_plazo/FeatureServer/0")
    assert "SMN_Avisos_a_corto_plazo" not in URL_CAPA


def test_las_muestras_existen():
    assert SINTETICA.exists() and VACIA.exists()


def test_la_muestra_sintetica_se_declara_sintetica():
    """Igual que `shn/muestras/cese_SINTETICO.xml`: si un día alguien la lee
    como evidencia de campo, tiene que tropezarse con la advertencia."""
    datos = _cargar(SINTETICA)
    assert "SINTETICO" in SINTETICA.name
    assert "SINTETICA" in datos["_ADVERTENCIA"].upper()


def test_el_snapshot_vacio_real_no_produce_observaciones():
    """La captura real del 2026-08-16: la capa contesta bien y no hay avisos.
    Eso NO es un error y no tiene que emitir nada."""
    datos = _cargar(VACIA)
    assert datos["geojson"]["features"] == []
    assert _observaciones(datos) == []
    assert claves_vigentes(datos) == []


# --------------------------------------------------------------------------
# Vocabulario oficial (Tabla A.II de la Nota Técnica SMN 2022-134)
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "titulo, tipo, severidad",
    [
        ("LLUVIAS INTENSAS", TipoEvento.LLUVIA, None),
        ("TORMENTAS FUERTES CON RÁFAGAS", TipoEvento.VIENTO_FUERTE, Severidad.ALTA),
        ("TORMENTAS SEVERAS CON RÁFAGAS", TipoEvento.VIENTO_FUERTE, Severidad.CRITICA),
        ("TORMENTAS FUERTES CON LLUVIAS INTENSAS",
         TipoEvento.TORMENTA, Severidad.ALTA),
        ("TORMENTAS SEVERAS CON LLUVIAS INTENSAS",
         TipoEvento.TORMENTA, Severidad.CRITICA),
        ("TORMENTAS FUERTES CON OCASIONAL CAÍDA DE GRANIZO",
         TipoEvento.OTRO, Severidad.ALTA),
        ("TORMENTAS SEVERAS, LLUVIAS INTENSAS CON RÁFAGAS, CAÍDA DE GRANIZO Y "
         "POSIBLE FORMACIÓN DE TORNADOS", TipoEvento.VIENTO_FUERTE, Severidad.CRITICA),
    ],
)
def test_los_titulos_oficiales_dan_tipo_y_severidad(titulo, tipo, severidad):
    assert tipo_de_titulo(titulo) is tipo
    assert severidad_de_titulo(titulo) is severidad


def test_las_erratas_documentadas_del_smn_no_rompen_el_tipo():
    """La propia Nota Técnica lista títulos reales con erratas ("RAGAFAS",
    "CIADA DE GRANIZO"). El matcheo es por raíz sin acentos justamente para
    que un acento perdido no cambie el tipo del evento."""
    assert tipo_de_titulo("TORMENTAS FUERTES CON RAFAGAS") is TipoEvento.VIENTO_FUERTE
    assert tipo_de_titulo("Tormentas fuertes con lluvias intensas") is (
        TipoEvento.TORMENTA
    )


def test_un_titulo_de_texto_libre_no_inventa_severidad():
    """La opción 14 del SMN es texto libre y ahí el organismo no declara
    intensidad. `None` y no un default: mismo criterio que `shn` con
    `severity = Unknown`."""
    assert severidad_de_titulo("Visibilidad reducida por humo en la zona") is None
    assert severidad_de_titulo(None) is None
    assert tipo_de_titulo("Visibilidad reducida por humo") is (
        TipoEvento.VISIBILIDAD_REDUCIDA
    )


# --------------------------------------------------------------------------
# Fechas
# --------------------------------------------------------------------------


def test_la_fecha_sin_offset_se_interpreta_en_hora_argentina():
    """El SMN declara emitir en Hora Oficial Argentina. Leerla como UTC
    correría el aviso tres horas y no daría ningún error: el evento quedaría
    "vigente" cuando ya pasó, o al revés."""
    fecha = parsear_fecha("2026-08-16 14:35:00")
    assert fecha is not None
    assert fecha.utcoffset() == timedelta(hours=-3)


@pytest.mark.parametrize(
    "crudo",
    ["2026-08-16T14:35:00-03:00", "2026-08-16 14:35:00", "16/08/2026 14:35",
     "2026-08-16T17:35:00Z"],
)
def test_formatos_de_dc_date_aceptados(crudo):
    fecha = parsear_fecha(crudo)
    assert fecha is not None
    assert fecha.astimezone(TZ_ART).hour == 14


def test_una_fecha_ilegible_no_rompe():
    assert parsear_fecha("cuando el sol se ponga") is None
    assert parsear_fecha(None) is None
    assert parsear_fecha("") is None


# --------------------------------------------------------------------------
# LA identidad
# --------------------------------------------------------------------------


def test_el_mismo_aviso_visto_dos_veces_tiene_la_misma_clave():
    """El corazón de la fuente. La capa se refresca cada 5 minutos: si la clave
    dependiera de algo de la corrida (objectid, globalid, hora de captura),
    serían ~12 eventos por hora por aviso."""
    datos = _cargar(SINTETICA)
    primeras = [o.id_externo for o in _observaciones(datos)]
    segundas = [o.id_externo for o in _observaciones(_cargar(SINTETICA))]
    assert primeras == segundas
    assert len(set(primeras)) == 2


def test_la_clave_no_usa_el_objectid_ni_el_globalid():
    """El ETL del Ministerio reescribe la capa entera (borra e inserta), así
    que `objectid` y `globalid` se regeneran. Usarlos como identidad es el
    error que hace explotar la fuente."""
    datos = _cargar(SINTETICA)
    antes = [o.id_externo for o in _observaciones(datos)]
    for i, f in enumerate(datos["geojson"]["features"]):
        f["id"] = 9000 + i
        f["properties"]["objectid"] = 9000 + i
        f["properties"]["globalid"] = "{%s}" % uuid.uuid4()
    assert [o.id_externo for o in _observaciones(datos)] == antes


def test_dos_avisos_simultaneos_en_areas_distintas_no_colapsan():
    """Mismo título y misma hora de emisión sobre dos provincias: son dos
    avisos. El ancla geográfica es lo único que los separa."""
    datos = _cargar(SINTETICA)
    datos["geojson"]["features"][1]["properties"]["title"] = (
        datos["geojson"]["features"][0]["properties"]["title"]
    )
    claves = {o.id_externo for o in _observaciones(datos)}
    assert len(claves) == 2


def test_un_aviso_nuevo_sobre_la_misma_area_es_OTRO_evento():
    """La Nota Técnica describe el solape de un ACP nuevo con el perímetro de
    otro vigente como un problema conocido del producto. Son DOS avisos: una
    identidad por continuidad geométrica los habría fusionado."""
    datos = _cargar(SINTETICA)
    original = _observaciones(datos)[0].id_externo
    datos["geojson"]["features"][0]["properties"]["dc_date"] = "2026-08-16T15:35:00-03:00"
    assert _observaciones(datos)[0].id_externo != original


def test_la_clave_aguanta_que_el_etl_reescriba_el_poligono_con_otra_precision():
    """El ancla es el centroide redondeado a 0,1° (~11 km) a propósito: un
    reescrito con otro redondeo no puede partir la identidad del aviso."""
    datos = _cargar(SINTETICA)
    antes = _observaciones(datos)[0].id_externo
    anillo = datos["geojson"]["features"][0]["geometry"]["coordinates"][0]
    datos["geojson"]["features"][0]["geometry"]["coordinates"][0] = [
        [round(x + 0.0004, 6), round(y - 0.0003, 6)] for x, y in anillo
    ]
    assert _observaciones(datos)[0].id_externo == antes


def test_el_ancla_geografica_sin_geometria_no_revienta():
    assert ancla_geografica(None) == "sin-geom"


def test_el_ancla_se_parte_si_el_centroide_cae_justo_en_el_borde_de_la_grilla():
    """La fragilidad conocida del ancla, escrita para que no sea una sorpresa.

    Toda grilla tiene bordes: un centroide a 0,0001° de un múltiplo de 0,05°
    cambia de celda con un reescrito de 10 metros y el aviso quedaría partido
    en dos eventos. Es acotado (pasa en ~0,2 % de los centroides posibles), se
    apaga solo (el aviso dura como mucho 3 h) y el precio es un evento de más,
    no un aviso perdido. Se documenta en FUENTE.md."""
    from shapely.geometry import box

    justo = box(-61.0, -32.30, -60.0, -32.20)  # centroide en -32.25
    apenas_movido = box(-61.0, -32.3006, -60.0, -32.2006)
    assert ancla_geografica(justo) != ancla_geografica(apenas_movido)


def test_sin_fecha_la_clave_queda_degradada_pero_el_aviso_se_emite():
    """Se prefiere un aviso con clave degradada a perder el producto más
    anticipado que tenemos. Queda contado en la nota de la corrida."""
    datos = _cargar(SINTETICA)
    datos["geojson"]["features"][0]["properties"]["dc_date"] = "???"
    fuente = _fuente()
    obs = fuente.extraer(_doc(datos))
    assert len(obs) == 2
    assert obs[0].id_externo.startswith("sin-fecha|")
    assert obs[0].publicado_en is None
    assert fuente._sin_fecha == 1
    assert "clave degradada" in (fuente.nota() or "")


def test_la_clave_estable_del_evento_sale_del_id_externo():
    obs = _observaciones(_cargar(SINTETICA))[0]
    esperada = clave_estable(obs.id_externo)
    assert esperada.startswith("smn_acp:")
    assert clave_estable_de_observacion(obs, fuente=CLAVE) == esperada


def test_claves_vigentes_dice_exactamente_lo_mismo_que_extraer():
    """`persistir_extra` usa `claves_vigentes` (pura, sin contadores) y no
    `extraer`. Si las dos vías se separan, el cierre por ausencia cerraría
    avisos que SÍ están en el snapshot."""
    datos = _cargar(SINTETICA)
    por_extraer = [clave_estable(o.id_externo) for o in _observaciones(datos)]
    assert claves_vigentes(datos) == por_extraer


def test_un_duplicado_en_el_snapshot_no_emite_dos_observaciones():
    datos = _cargar(SINTETICA)
    datos["geojson"]["features"].append(json.loads(json.dumps(datos["geojson"]["features"][0])))
    fuente = _fuente()
    assert len(fuente.extraer(_doc(datos))) == 2
    assert fuente._duplicados == 1


def test_un_feature_sin_titulo_ni_descripcion_no_es_un_aviso():
    datos = _cargar(SINTETICA)
    datos["geojson"]["features"][0]["properties"]["title"] = None
    datos["geojson"]["features"][0]["properties"]["descriptio"] = "   "
    assert len(_observaciones(datos)) == 1


# --------------------------------------------------------------------------
# Ventana y campos que NO se inventan
# --------------------------------------------------------------------------


def test_no_se_inventa_el_fin_de_la_ventana():
    """La duración del ACP (1, 2 o 3 h) la elige el pronosticador y NO está en
    ningún campo de la capa. `ocurrido_hasta` tiene que quedar en None."""
    for obs in _observaciones(_cargar(SINTETICA)):
        assert obs.ocurrido_hasta is None


def test_vigencia_hasta_es_la_cota_publicada_y_no_una_duracion_inventada():
    """`vigencia_hasta` (deprecada, pero la que usa `marcar_vencidos` como
    regla 1) lleva emisión + 3 h, que es el máximo que el SMN declara. Sin eso
    un aviso de 1 h se quedaría vivo las 6 h de la regla de silencio."""
    for obs in _observaciones(_cargar(SINTETICA)):
        assert obs.vigencia_hasta == obs.publicado_en + timedelta(
            hours=HORAS_VALIDEZ_MAXIMA
        )


def test_la_ventana_es_pronosticada_y_empieza_en_la_emision():
    """Es nowcasting: el fenómeno todavía no pasó. Marcarlo `observada`
    ensuciaría la métrica de anticipación del observatorio."""
    for obs in _observaciones(_cargar(SINTETICA)):
        assert obs.naturaleza_ventana is NaturalezaVentana.PRONOSTICADA
        assert obs.ocurrido_desde == obs.publicado_en


def test_no_se_infiere_ruta_ni_km_ni_localidad():
    """El ACP es un polígono. El cruce con `red_vial` lo hace el motor por
    geometría; la capa no publica ruta, progresiva, localidad ni provincia."""
    for obs in _observaciones(_cargar(SINTETICA)):
        assert obs.ruta is None
        assert obs.km_desde is None and obs.km_hasta is None
        assert obs.localidad is None and obs.provincia is None
        assert obs.geom_wkt and obs.geom_wkt.startswith("POLYGON")


def test_no_se_inventa_probabilidad_de_ocurrencia():
    """Sólo TomTom informa una probabilidad real (ver CLAUDE.md). None no es 0."""
    for obs in _observaciones(_cargar(SINTETICA)):
        assert obs.probabilidad_ocurrencia is None
        assert obs.extraido_por is ExtraidoPor.REGLA


def test_el_poligono_cae_sobre_argentina():
    """El error clásico y mudo: los ejes dados vuelta. Con lon/lat invertidos
    el área cae en el océano Índico, no intersecta ninguna ruta y no da
    ningún error."""
    from shapely import wkt as _wkt

    for obs in _observaciones(_cargar(SINTETICA)):
        minx, miny, maxx, maxy = _wkt.loads(obs.geom_wkt).bounds
        assert -74 < minx < -53 and -74 < maxx < -53
        assert -56 < miny < -21 and -56 < maxy < -21


# --------------------------------------------------------------------------
# El documento
# --------------------------------------------------------------------------


def test_extraer_es_funcion_pura_del_documento():
    """Lo que hace que `cli.py reprocess` re-vincule los mismos eventos en vez
    de crear otros (migración 038): la identidad sale del documento y de nada
    más."""
    datos = _cargar(SINTETICA)
    doc = _doc(datos)
    una = [(o.id_externo, o.tipo, o.publicado_en) for o in _fuente().extraer(doc)]
    otra = [(o.id_externo, o.tipo, o.publicado_en) for o in _fuente().extraer(doc)]
    assert una == otra


def test_el_documento_lleva_el_last_edit_date_para_que_el_vacio_llegue_al_cierre():
    """El runner saltea el crudo repetido ANTES de `persistir_extra`, y el
    snapshot sin avisos es byte a byte idéntico siempre. Sin el `lastEditDate`
    adentro, "se apagaron todos los avisos" no se procesaría nunca."""
    vacio = _cargar(VACIA)
    assert "last_edit_date" in vacio

    otro = _cargar(VACIA)
    otro["last_edit_date"] = (vacio["last_edit_date"] or 0) + 300000
    assert _doc(vacio).hash() != _doc(otro).hash()

    igual = _cargar(VACIA)
    assert _doc(vacio).hash() == _doc(igual).hash()


def test_un_documento_ilegible_no_tira_la_corrida():
    doc = DocumentoCrudo(url="x", contenido_texto="no soy json")
    assert _fuente().extraer(doc) == []
    assert _fuente().extraer(DocumentoCrudo(url="x", contenido_texto=None)) == []


# --------------------------------------------------------------------------
# Identidad y cierre contra la base (rollback siempre)
# --------------------------------------------------------------------------


def _source_id(cur) -> int:
    cur.execute("SELECT id FROM sources WHERE clave = %s", (CLAVE,))
    fila = cur.fetchone()
    if fila is None:
        pytest.skip("falta la fuente smn_acp en `sources` (correr `cli.py db migrate`)")
    return fila["id"]


def _raw_document(cur) -> int:
    cur.execute(
        """
        INSERT INTO raw_documents (source_id, url, contenido_hash, contenido_texto, content_type)
        SELECT id, %s, %s, '', 'application/json' FROM sources WHERE clave = %s
        RETURNING id
        """,
        (URL_CAPA, f"test-smn-acp-{uuid.uuid4()}", CLAVE),
    )
    return cur.fetchone()["id"]


def _consolidar(cur, obs) -> int:
    """Mete la observación por el camino real del runner y devuelve el evento."""
    from core.dedup import consolidar_observacion
    from core.runner import _insertar_observacion

    obs_id = _insertar_observacion(cur, obs, _raw_document(cur), _source_id(cur))
    return consolidar_observacion(cur, obs_id)


def test_dos_corridas_del_mismo_aviso_no_crean_dos_eventos(cursor):
    """LA prueba de la fuente. Con refresco de 5 minutos, fallar acá son
    cientos de eventos duplicados por día."""
    datos = _cargar(SINTETICA)
    primera = [_consolidar(cursor, o) for o in _observaciones(datos)]
    segunda = [_consolidar(cursor, o) for o in _observaciones(_cargar(SINTETICA))]

    assert primera == segunda, "el mismo aviso creó eventos distintos entre corridas"
    assert len(set(primera)) == 2, "los dos avisos del snapshot colapsaron en uno"

    for clave in claves_vigentes(datos):
        cursor.execute("SELECT count(*) AS n FROM events WHERE clave_estable = %s", (clave,))
        assert cursor.fetchone()["n"] == 1


def test_diez_refrescos_seguidos_dejan_dos_eventos(cursor):
    """Media hora de capa a 5 minutos, que es el caso real."""
    eventos = set()
    for _ in range(10):
        for obs in _observaciones(_cargar(SINTETICA)):
            eventos.add(_consolidar(cursor, obs))
    assert len(eventos) == 2


def test_un_aviso_reemitido_con_la_ventana_extendida_actualiza_el_mismo_evento(cursor):
    """El SMN **no puede** extender la ventana de un ACP en vigencia (Nota
    Técnica 2022-134), así que en este producto el caso no existe. Se prueba
    igual el mecanismo que lo absorbería si el producto cambiara: dos
    observaciones con la misma clave van al MISMO evento y el evento se queda
    con la ventana más larga (`recalcular_evento` toma el máximo)."""
    obs = _observaciones(_cargar(SINTETICA))[0]
    primero = _consolidar(cursor, obs)

    extendida = obs.model_copy(
        update={"vigencia_hasta": obs.vigencia_hasta + timedelta(hours=1)}
    )
    segundo = _consolidar(cursor, extendida)

    assert segundo == primero, "la re-emisión creó un evento nuevo"
    cursor.execute(
        "SELECT vigencia_hasta, estado::text AS estado FROM events WHERE id = %s",
        (primero,),
    )
    fila = cursor.fetchone()
    assert fila["vigencia_hasta"] == extendida.vigencia_hasta
    assert fila["estado"] == "activo"


def test_un_aviso_que_desaparece_de_la_capa_cierra_su_evento(cursor):
    """El SMN no cancela un ACP: la única señal de que terminó es que ya no
    está en la capa. Sin esto, un aviso de 1 h queda vivo hasta la cota de 3 h.

    El cierre por ausencia barre TODOS los eventos activos de la fuente que no
    estén en el snapshot, que es exactamente lo que tiene que hacer: si el
    scheduler supervisado dejó un ACP real vivo, este snapshot sintético también
    lo cierra (dentro de la transacción, que hace rollback). Por eso la aserción
    se acota a los eventos que creó el test —el mismo filtrado por ids que usan
    `test_el_snapshot_vacio_cierra_todo_lo_de_la_fuente` y
    `test_el_cierre_no_toca_eventos_de_otras_fuentes`— en vez de comparar contra
    la lista entera de cerrados, que depende de lo que haya vivo en la base."""
    datos = _cargar(SINTETICA)
    eventos = {o.id_externo: _consolidar(cursor, o) for o in _observaciones(datos)}

    # Snapshot siguiente: se apagó el primero y sigue el segundo.
    datos["geojson"]["features"] = datos["geojson"]["features"][1:]
    datos["last_edit_date"] = datos["last_edit_date"] + 300000
    fuente = _fuente()
    fuente.persistir_extra(cursor, _doc(datos))

    ids = list(eventos.values())
    cursor.execute(
        "SELECT id, estado::text AS estado, vigencia_hasta FROM events "
        "WHERE id = ANY(%s) ORDER BY id",
        (ids,),
    )
    por_id = {f["id"]: f for f in cursor.fetchall()}
    apagado, vigente = ids[0], ids[1]
    assert por_id[apagado]["estado"] == "vencido"
    assert por_id[vigente]["estado"] == "activo"
    assert [c for c in fuente._cerrados if c in set(ids)] == [apagado]

    # El fin queda en la cota MAS AJUSTADA de las dos que tenemos: la publicada
    # (emisión + 3 h) y el momento en que vimos que el aviso ya no estaba.
    obs = _observaciones(_cargar(SINTETICA))[0]
    cursor.execute("SELECT now() AS ahora")
    assert por_id[apagado]["vigencia_hasta"] <= min(
        obs.vigencia_hasta, cursor.fetchone()["ahora"]
    )


def test_el_snapshot_vacio_cierra_todo_lo_de_la_fuente(cursor):
    datos = _cargar(SINTETICA)
    ids = [_consolidar(cursor, o) for o in _observaciones(datos)]
    _fuente().persistir_extra(cursor, _doc(_cargar(VACIA)))
    cursor.execute(
        "SELECT count(*) AS n FROM events WHERE id = ANY(%s) AND estado = 'activo'",
        (ids,),
    )
    assert cursor.fetchone()["n"] == 0


def test_el_aviso_que_reaparece_reabre_el_mismo_evento(cursor):
    """El cierre por ausencia es reversible por construcción: como la clave se
    deriva del contenido del aviso, caer justo en el medio de una reescritura
    del ETL cuesta una revisión, no un evento duplicado.

    El `dc_date` de la muestra se pisa por uno reciente. La reapertura pasa
    ahora por `evidencia_sostiene_el_evento` (`core.dedup._evento_por_clave_estable`
    ya no distingue reproceso de ingesta normal), que exige que la propia
    ventana del aviso (emisión + `HORAS_VALIDEZ_MAXIMA`) todavía no haya
    vencido. Con la fecha fija de la muestra (2026-08-16) el aviso queda
    vencido por sí mismo apenas se aleja esa fecha, y reabrirlo igual sería
    la misma resurrección de evidencia vieja que el bug de `snmf` — no lo que
    este test prueba (que el evento sobrevive a un hueco de un ciclo de
    polling, con el aviso todavía dentro de su ventana real)."""
    datos = _cargar(SINTETICA)
    datos["geojson"]["features"][0]["properties"]["dc_date"] = (
        datetime.now(TZ_ART) - timedelta(minutes=5)
    ).isoformat()
    obs = _observaciones(datos)[0]
    original = _consolidar(cursor, obs)

    _fuente().persistir_extra(cursor, _doc(_cargar(VACIA)))
    cursor.execute("SELECT estado::text AS estado FROM events WHERE id = %s", (original,))
    assert cursor.fetchone()["estado"] == "vencido"

    assert _consolidar(cursor, obs) == original
    cursor.execute("SELECT estado::text AS estado FROM events WHERE id = %s", (original,))
    assert cursor.fetchone()["estado"] == "activo"


def test_el_cierre_respeta_el_veredicto_humano(cursor):
    """`desmentido` es un juicio de una persona sobre si el hecho fue real. Que
    el aviso se apague dice "terminó", no "era mentira"."""
    obs = _observaciones(_cargar(SINTETICA))[0]
    event_id = _consolidar(cursor, obs)
    cursor.execute("UPDATE events SET estado = 'desmentido' WHERE id = %s", (event_id,))

    _fuente().persistir_extra(cursor, _doc(_cargar(VACIA)))

    cursor.execute("SELECT estado::text AS estado FROM events WHERE id = %s", (event_id,))
    assert cursor.fetchone()["estado"] == "desmentido"


def test_el_cierre_no_toca_eventos_de_otras_fuentes(cursor):
    """El filtro es por el prefijo de la clave estable. Un bug acá cerraría
    media base desde una fuente que no reportó nada."""
    cursor.execute(
        """
        INSERT INTO events (tipo, clave_estable, estado, primera_vez_visto, ultima_actualizacion)
        VALUES ('corte_total', %s, 'activo', now(), now())
        RETURNING id
        """,
        (f"smn_alertas:test-{uuid.uuid4()}",),
    )
    ajeno = cursor.fetchone()["id"]

    _fuente().persistir_extra(cursor, _doc(_cargar(VACIA)))

    cursor.execute("SELECT estado::text AS estado FROM events WHERE id = %s", (ajeno,))
    assert cursor.fetchone()["estado"] == "activo"


def test_el_dry_run_no_escribe_nada(cursor):
    """`cur = None` es como el runner señala dry-run."""
    obs = _observaciones(_cargar(SINTETICA))[0]
    event_id = _consolidar(cursor, obs)
    _fuente().persistir_extra(None, _doc(_cargar(VACIA)))
    cursor.execute("SELECT estado::text AS estado FROM events WHERE id = %s", (event_id,))
    assert cursor.fetchone()["estado"] == "activo"


def test_el_poligono_cruza_la_red_vial(cursor):
    """Que el aviso sirva para algo depende de que su polígono intersecte
    tramos de `red_vial`: es el único enganche entre un aviso meteorológico sin
    ruta y una decisión de viaje.

    Es un test de CÓDIGO aunque lea la base: el polígono viene del fixture fijo
    `SINTETICA` y `red_vial` es la unidad espacial estable que ningún job del
    scheduler escribe (sólo `cli.py red-vial cargar`, a mano). Lo que puede
    ponerlo rojo es una regresión del parseo del aviso —un lat/lon invertido, un
    anillo mal cerrado— y eso es justo lo que tiene que avisar. Lo único que se
    agrega es la guarda de red sin cargar, el mismo `skip` condicional que ya usa
    `test_dnv_obras.test_la_traza_real_cruza_la_red_vial`: sin ella, una base sin
    `red-vial cargar` no se distingue de un polígono que cayó al mar.
    """
    obs = _observaciones(_cargar(SINTETICA))[0]
    cursor.execute("SELECT count(*) AS n FROM red_vial WHERE geom IS NOT NULL")
    if cursor.fetchone()["n"] == 0:
        pytest.skip("red_vial sin geometría (correr `cli.py red-vial cargar`)")
    cursor.execute(
        """
        SELECT count(*) AS tramos, count(DISTINCT ruta) AS rutas
          FROM red_vial
         WHERE geom IS NOT NULL
           AND ST_Intersects(geom, ST_GeogFromText('SRID=4326;' || %s))
        """,
        (obs.geom_wkt,),
    )
    fila = cursor.fetchone()
    assert fila["tramos"] > 0 and fila["rutas"] > 0
