"""Tests de la fuente `shn` (avisos de crecida del SHN en CAP).

Puros salvo los tres del final, que usan el fixture `cursor` (rollback siempre)
porque el cierre por CESE es SQL contra `events` y no se puede probar de otra
forma.

Lo que se prueba no es "la fuente anda". Se prueba lo que rompería **en
silencio**, que en esta fuente son cuatro cosas y las cuatro ya mordieron a
alguien:

1. **Que el centinela de "no hay avisos" no cancele nada.** Viene con
   `msgType = Cancel`: un parser CAP correcto de manual lo lee como una
   cancelación y cierra el episodio abierto en cada corrida tranquila.
2. **Que el CESE cierre el evento existente y NO cree uno nuevo.** Una alerta
   cancelada que queda viva es un falso positivo que dura horas.
3. **Que un episodio de varios boletines sea UN evento.** El `cap:identifier`
   deriva de `cap:sent` y cambia en cada boletín: usarlo como identidad da un
   evento por boletín y nadie se entera hasta que la métrica de anticipación
   está sucia.
4. **Que el polígono no salga con los ejes dados vuelta.** CAP publica
   `lat,lon` y WKT quiere `lon lat`. Invertido, el área cae en el océano Índico,
   no intersecta ninguna ruta y no da ningún error.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from core.dedup import clave_estable_de_observacion
from core.modelos import ExtraidoPor, NaturalezaVentana, TipoEvento
from core.registro import FUENTES
from core.runner import DocumentoCrudo
from sources.shn.cap import (
    Ciclo,
    ErrorCap,
    clasificar_ciclo,
    es_centinela_vacio,
    numero_de_boletin,
    parsear,
    polygon_a_wkt,
)
from sources.shn.fuente import (
    CLAVE,
    ZONAS,
    FuenteShn,
    clave_de_episodio,
    id_externo_de_episodio,
    resolver_episodio,
    tipo_de_boletin,
)

MUESTRAS = Path(__file__).resolve().parents[1] / "sources" / "shn" / "muestras"

AVISO_RP = MUESTRAS / "aviso_crecida_rp_2022-07-11.xml"
AVISO_COSTA = MUESTRAS / "aviso_crecida_costa_2024-11-06.xml"
VACIO_RP = MUESTRAS / "sin_avisos_rp_2026-08-16.xml"
VACIO_COSTA = MUESTRAS / "sin_avisos_costa_2026-08-16.xml"
CESE = MUESTRAS / "cese_SINTETICO.xml"


def leer(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def doc_de(p: Path, zona: str, episodio: str | None, ciclo: Ciclo, sent: str | None = None):
    return DocumentoCrudo(
        url=ZONAS[zona]["url"],
        contenido_texto=leer(p),
        content_type="text/xml",
        metadatos={"zona": zona, "episodio": episodio, "ciclo": ciclo.value, "sent": sent},
    )


# --------------------------------------------------------------------------
# Las muestras son reales (y una no lo es, y tiene que decirlo)
# --------------------------------------------------------------------------


def test_las_muestras_existen():
    for p in (AVISO_RP, AVISO_COSTA, VACIO_RP, VACIO_COSTA, CESE):
        assert p.is_file(), p


def test_la_muestra_de_cese_se_declara_sintetica():
    """No hay ningún CESE real: el archivo tiene que gritarlo, en el nombre y
    adentro. Si alguien la toma por evidencia, va a creer que verificamos un
    vocabulario que no verificamos."""
    assert "SINTETICO" in CESE.name
    assert "SINTETICO" in leer(CESE)


# --------------------------------------------------------------------------
# Parseo del boletín real
# --------------------------------------------------------------------------


def test_aviso_real_se_parsea_entero():
    b = parsear(leer(AVISO_RP))
    assert b.identifier == "urn:oid:SHN2022.07.11.15.00.00"
    assert b.sender == "pronomarea@hidro.gov.ar"
    assert b.sent == datetime.fromisoformat("2022-07-11T15:00:00-03:00")
    assert b.status == "Actual"
    assert b.msg_type == "AVISO"
    assert b.evento == "AVISO CRECIDA"
    assert b.urgencia == "Expected"
    assert b.certeza == "Possible"
    assert b.titular.startswith("AVISO CRECIDA NUMERO 2 PARA RIO DE LA PLATA")
    assert b.ciclo is Ciclo.AVISO
    assert b.numero_de_boletin == 2
    assert b.area_principal.descripcion.startswith("Franja Costera Sur del Río de la Plata")


def test_la_descripcion_junta_todas_las_secciones_cdata():
    """Ocho CDATA consecutivas. Con `.text` en vez de `itertext()` se pierde
    todo menos la primera y la descripción queda en la fecha sola."""
    b = parsear(leer(AVISO_RP))
    assert "11 DE JULIO DE 2022" in b.descripcion
    assert "CENTRO DE PREVENCION DE CRECIDAS" in b.descripcion
    assert "SAN FERNANDO: 2.20; 06:00; 12/07/2022." in b.descripcion


def test_severidad_unknown_no_se_inventa():
    """Los dos boletines reales traen `Unknown`. Se mapea a None: derivarla del
    texto sería inventar severidad, que es regla dura del proyecto."""
    b = parsear(leer(AVISO_RP))
    assert b.severidad_cap == "Unknown"
    assert b.severidad is None


def test_ningun_boletin_real_trae_references():
    """El mecanismo con el que CAP vincula una cancelación a lo cancelado. Si
    algún día aparece, este test falla y hay que simplificar `resolver_episodio`
    para usarlo, que sería mejor que reconstruir el hilo a mano."""
    for p in (AVISO_RP, AVISO_COSTA, VACIO_RP, VACIO_COSTA):
        assert parsear(leer(p)).referencias == [], p


def test_el_identifier_no_sirve_de_identidad():
    """Deriva de `sent`, así que dos boletines del MISMO episodio traen
    identifiers distintos. Es la razón de ser de `resolver_episodio`."""
    a, b = parsear(leer(AVISO_RP)), parsear(leer(CESE))
    assert a.identifier != b.identifier
    assert a.identifier.endswith("2022.07.11.15.00.00")


def test_xml_basura_levanta_error_cap():
    with pytest.raises(ErrorCap):
        parsear("<html><body>403 Forbidden</body></html>")
    with pytest.raises(ErrorCap):
        parsear("no soy xml")
    with pytest.raises(ErrorCap):
        parsear("")


def test_se_parsea_con_la_pi_de_hoja_de_estilo_delante():
    """La muestra de 2024 trae `<?xml-stylesheet ...?>` y la de 2022 no. El
    parser es namespace-agnóstico justamente para no depender de eso."""
    b = parsear(leer(AVISO_COSTA))
    assert b.ciclo is Ciclo.AVISO
    assert b.numero_de_boletin == 1
    assert b.evento == "AVISO CRECIDA"


# --------------------------------------------------------------------------
# EL CENTINELA: "no hay avisos" viene como Cancel
# --------------------------------------------------------------------------


def test_el_centinela_vacio_no_es_un_cese():
    """LA trampa de esta fuente. `msgType = Cancel` + fecha 1899-12-30 (el cero
    de TDateTime de Delphi, o sea una variable sin inicializar). Leerlo como
    cancelación cerraría el episodio abierto en cada corrida sin novedad."""
    for p in (VACIO_RP, VACIO_COSTA):
        b = parsear(leer(p))
        assert b.msg_type == "Cancel", "si esto cambia, revisar el centinela"
        assert b.vacio is True, p
        assert b.ciclo is Ciclo.VACIO
        assert b.cierra_episodio is False, "el centinela NO puede cerrar nada"
        assert b.abre_o_sostiene is False


def test_el_centinela_se_detecta_por_fecha_y_por_texto_por_separado():
    """Dos señales independientes, con OR. Si el SHN arregla la fecha sin sacar
    el texto (o al revés), la detección tiene que sobrevivir."""
    epoca = datetime(1899, 12, 30, tzinfo=timezone.utc)
    ahora = datetime(2026, 8, 16, tzinfo=timezone.utc)
    assert es_centinela_vacio(epoca, "cualquier cosa") is True
    assert es_centinela_vacio(ahora, "NO HAY NINGUN AVISO / ALERTA o CESE VIGENTE") is True
    # Y con acentos, que es como podría venir el día que lo corrijan.
    assert es_centinela_vacio(ahora, "no hay ningún aviso vigente") is True
    assert es_centinela_vacio(ahora, "AVISO CRECIDA NUMERO 2") is False


def test_el_centinela_no_emite_observacion():
    fuente = FuenteShn()
    for p, zona in ((VACIO_RP, "rp"), (VACIO_COSTA, "costa")):
        assert fuente.extraer(doc_de(p, zona, None, Ciclo.VACIO)) == []


# --------------------------------------------------------------------------
# Ciclo de vida
# --------------------------------------------------------------------------


def test_cese_gana_sobre_aviso_en_el_mismo_titular():
    """"CESE DEL AVISO CRECIDA NUMERO 2" contiene la palabra AVISO. Si ganara
    AVISO, el cese se leería como un aviso vigente y el evento no se cerraría
    nunca: la ambigüedad se rompe a favor de cerrar."""
    assert clasificar_ciclo(None, None, "CESE DEL AVISO CRECIDA NUMERO 2") is Ciclo.CESE
    assert clasificar_ciclo("CESE", "AVISO CRECIDA", "AVISO ...") is Ciclo.CESE


def test_se_acepta_el_vocabulario_castellano_y_el_estandar():
    """El `msgType` del SHN dice `AVISO`, que no es CAP (el estándar admite
    Alert|Update|Cancel|Ack|Error). Hasta su propia hoja de estilo hace un
    `xsl:choose` sobre los cuatro estándar y cae al `otherwise`. Se aceptan los
    dos vocabularios."""
    assert clasificar_ciclo("AVISO", None, None) is Ciclo.AVISO
    assert clasificar_ciclo("ALERTA", None, None) is Ciclo.ALERTA
    assert clasificar_ciclo("Alert", None, None) is Ciclo.ALERTA
    assert clasificar_ciclo("Update", None, None) is Ciclo.AVISO
    assert clasificar_ciclo("Cancel", None, None) is Ciclo.CESE
    assert clasificar_ciclo("Vaya a saber", None, None) is Ciclo.DESCONOCIDO


def test_numero_de_boletin():
    assert numero_de_boletin("AVISO CRECIDA NUMERO 2 PARA RIO DE LA PLATA") == 2
    assert numero_de_boletin("AVISO CRECIDA NÚMERO 12 PARA LA COSTA") == 12
    assert numero_de_boletin("AVISO CRECIDA PARA LA COSTA") is None
    assert numero_de_boletin(None) is None


# --------------------------------------------------------------------------
# Geometría: lat,lon -> lon lat
# --------------------------------------------------------------------------


def test_el_poligono_invierte_los_ejes():
    """CAP publica `lat,lon`; WKT quiere `lon lat`. Al revés, el área cae en el
    océano Índico, no intersecta ninguna ruta y NO da error."""
    wkt = polygon_a_wkt("-34.0,-58.0 -34.0,-59.0 -35.0,-59.0 -35.0,-58.0 -34.0,-58.0")
    assert wkt == (
        "POLYGON((-58.000000 -34.000000, -59.000000 -34.000000, "
        "-59.000000 -35.000000, -58.000000 -35.000000, -58.000000 -34.000000))"
    )


def test_el_poligono_real_queda_sobre_argentina():
    """Control de cordura sobre la muestra real: todas las longitudes en
    [-60,-56] y las latitudes en [-39,-34]. Con los ejes invertidos, las
    longitudes darían -39..-34 y esto fallaría."""
    b = parsear(leer(AVISO_RP))
    wkt = b.area_principal.polygon_wkt
    assert wkt.startswith("POLYGON((")
    pares = [p.split() for p in wkt[len("POLYGON(("):-2].split(", ")]
    for lon, lat in ((float(a), float(b_)) for a, b_ in pares):
        assert -60.0 < lon < -56.0, wkt
        assert -39.0 < lat < -34.0, wkt


def test_el_anillo_abierto_se_cierra():
    wkt = polygon_a_wkt("-34.0,-58.0 -34.0,-59.0 -35.0,-59.0")
    assert wkt.startswith("POLYGON((-58.000000 -34.000000")
    assert wkt.endswith("-58.000000 -34.000000))")


def test_poligonos_invalidos_dan_none():
    assert polygon_a_wkt(None) is None
    assert polygon_a_wkt("") is None
    assert polygon_a_wkt("-34.0,-58.0 -34.0,-59.0") is None          # pocos puntos
    assert polygon_a_wkt("-34.0 -58.0 -34.0 -59.0 -35.0 -59.0") is None  # sin coma
    assert polygon_a_wkt("-34.0,-58.0 hola,-59.0 -35.0,-59.0 -34.0,-58.0") is None
    assert polygon_a_wkt("-999.0,-58.0 -34.0,-59.0 -35.0,-59.0 -999.0,-58.0") is None


# --------------------------------------------------------------------------
# La identidad del episodio
# --------------------------------------------------------------------------


def test_el_primer_boletin_abre_episodio():
    b = parsear(leer(AVISO_RP))
    assert resolver_episodio(b, None) == "2022-07-11T15:00:00-03:00"


def test_un_boletin_posterior_continua_el_mismo_episodio():
    """El corazón de la fuente: dos boletines del mismo episodio tienen que dar
    la MISMA clave, o cada uno crea su evento."""
    b = parsear(leer(AVISO_RP))
    previo = {"episodio": "2022-07-11T09:00:00-03:00", "ciclo": Ciclo.AVISO.value}
    # `NUMERO 2` no es el primero, así que continúa.
    assert resolver_episodio(b, previo) == "2022-07-11T09:00:00-03:00"


def test_despues_de_un_cese_se_abre_un_episodio_nuevo():
    b = parsear(leer(AVISO_RP))
    for ciclo in (Ciclo.CESE.value, Ciclo.VACIO.value):
        previo = {"episodio": "2022-07-01T09:00:00-03:00", "ciclo": ciclo}
        assert resolver_episodio(b, previo) == "2022-07-11T15:00:00-03:00"


def test_numero_1_abre_episodio_aunque_creamos_que_hay_uno_abierto():
    """Control contra un hilo que se nos quedó pegado (por ejemplo si se perdió
    el cese en una corrida fallida)."""
    b = parsear(leer(AVISO_COSTA))
    assert b.numero_de_boletin == 1
    previo = {"episodio": "2024-10-01T09:00:00-03:00", "ciclo": Ciclo.AVISO.value}
    assert resolver_episodio(b, previo) == "2024-11-06T22:30:00-03:00"


def test_el_centinela_no_tiene_episodio():
    assert resolver_episodio(parsear(leer(VACIO_RP)), None) is None


def test_la_clave_estable_sale_de_la_zona_y_el_episodio():
    """`Observacion.id_externo` -> `core.dedup` -> `shn:<zona>:<episodio>`.
    Este test amarra las dos mitades: si alguien cambia el formato de una sola,
    acá se ve."""
    fuente = FuenteShn()
    ep = "2022-07-11T15:00:00-03:00"
    (obs,) = fuente.extraer(doc_de(AVISO_RP, "rp", ep, Ciclo.AVISO))
    assert obs.id_externo == id_externo_de_episodio("rp", ep)
    assert clave_estable_de_observacion(obs, CLAVE) == clave_de_episodio("rp", ep)
    assert clave_estable_de_observacion(obs, CLAVE) == f"shn:rp:{ep}"


def test_las_dos_zonas_no_comparten_identidad():
    """Un aviso simultáneo para el Río de la Plata y para la costa son DOS
    hechos, no uno: la clave lleva la zona adelante."""
    ep = "2022-07-11T15:00:00-03:00"
    assert clave_de_episodio("rp", ep) != clave_de_episodio("costa", ep)


# --------------------------------------------------------------------------
# La observación
# --------------------------------------------------------------------------


def test_el_aviso_de_crecida_es_agua_sobre_calzada():
    assert tipo_de_boletin(parsear(leer(AVISO_RP))) is TipoEvento.AGUA_SOBRE_CALZADA
    assert tipo_de_boletin(parsear(leer(AVISO_COSTA))) is TipoEvento.AGUA_SOBRE_CALZADA


def test_un_boletin_que_no_habla_de_agua_es_otro():
    """Mismo criterio que `sources/smn`: el fenómeno mapea a un tipo vial sólo
    cuando el texto de la fuente afirma el anegamiento. Si no, es contexto."""
    b = parsear(leer(AVISO_RP))
    b.evento, b.titular = "AVISO", "AVISO POR NIEBLA EN EL ESTUARIO"
    assert tipo_de_boletin(b) is TipoEvento.OTRO


def test_la_observacion_no_inventa_ruta_km_ni_horarios():
    """Regla dura de CLAUDE.md, y acá hay una tentación concreta: la descripción
    trae `PUERTO LA PLATA: 2.30; 15:00; 11/07/2022`, o sea horarios de pico. Son
    texto libre, no campos: no entran en la ventana. El fin sale de
    `<cap:expires>` o queda None."""
    fuente = FuenteShn()
    (obs,) = fuente.extraer(doc_de(AVISO_RP, "rp", "2022-07-11T15:00:00-03:00", Ciclo.AVISO))
    assert obs.ruta is None
    assert obs.km_desde is None and obs.km_hasta is None
    assert obs.vigencia_hasta is None, "ningún boletín observado trae cap:expires"
    assert obs.severidad is None
    assert obs.ocurrido_desde is None and obs.ocurrido_hasta is None


def test_la_observacion_tiene_lo_que_la_fuente_si_publica():
    fuente = FuenteShn()
    (obs,) = fuente.extraer(doc_de(AVISO_RP, "rp", "2022-07-11T15:00:00-03:00", Ciclo.AVISO))
    assert obs.tipo is TipoEvento.AGUA_SOBRE_CALZADA
    assert obs.publicado_en == datetime.fromisoformat("2022-07-11T15:00:00-03:00")
    assert obs.vigencia_desde == obs.publicado_en
    assert obs.naturaleza_ventana is NaturalezaVentana.PRONOSTICADA
    assert obs.extraido_por is ExtraidoPor.REGLA
    assert obs.geom_wkt.startswith("POLYGON((")
    assert "AVISO CRECIDA NUMERO 2" in obs.descripcion_original
    assert obs.causa == "AVISO CRECIDA"


def test_la_ventana_es_pronosticada_y_no_observada():
    """Un aviso de crecida dice qué altura va a alcanzar el río dentro de unas
    horas. Marcarlo `observada` inflaría la métrica de anticipación con hechos
    que todavía no pasaron."""
    fuente = FuenteShn()
    (obs,) = fuente.extraer(doc_de(AVISO_COSTA, "costa", "2024-11-06T22:30:00-03:00", Ciclo.AVISO))
    assert obs.naturaleza_ventana is NaturalezaVentana.PRONOSTICADA


def test_el_cese_no_emite_observacion():
    """Si emitiera una, `consolidar_observacion` correría DESPUÉS de
    `persistir_extra` y `_evento_por_clave_estable` reabriría el evento recién
    cerrado. El cese se anularía a sí mismo."""
    fuente = FuenteShn()
    doc = doc_de(CESE, "rp", "2022-07-11T15:00:00-03:00", Ciclo.CESE)
    assert fuente.extraer(doc) == []


def test_sin_episodio_no_se_emite_observacion():
    """Mejor perder un aviso visible en la nota de la corrida que crear un
    evento sin clave estable, que se re-crearía en cada boletín."""
    fuente = FuenteShn()
    assert fuente.extraer(doc_de(AVISO_RP, "rp", None, Ciclo.AVISO)) == []


def test_extraer_es_funcion_pura_del_documento():
    """No mira la base ni el reloj: es lo que hace que `cli.py reprocess`
    recalcule la misma clave y re-vincule el mismo evento."""
    ep = "2022-07-11T15:00:00-03:00"
    a = FuenteShn().extraer(doc_de(AVISO_RP, "rp", ep, Ciclo.AVISO))
    b = FuenteShn().extraer(doc_de(AVISO_RP, "rp", ep, Ciclo.AVISO))
    assert a[0].id_externo == b[0].id_externo
    assert a[0].model_dump() == b[0].model_dump()


# --------------------------------------------------------------------------
# Registro
# --------------------------------------------------------------------------


def test_la_fuente_esta_registrada():
    assert FUENTES[CLAVE] is FuenteShn
    assert FuenteShn.clave == CLAVE
    assert FuenteShn.itera_corredores is False


def test_las_dos_zonas_son_https():
    """HTTP redirige (301) y httpx no sigue redirecciones por defecto; además el
    WAF contesta 403 al User-Agent de una librería. Las dos cosas fallan mudas."""
    for cfg in ZONAS.values():
        assert cfg["url"].startswith("https://")


# --------------------------------------------------------------------------
# Cierre por CESE (necesitan base; rollback siempre)
# --------------------------------------------------------------------------


def _crear_evento(cur, clave: str) -> int:
    cur.execute(
        """
        INSERT INTO events (tipo, clave_estable, estado, primera_vez_visto, ultima_actualizacion)
        VALUES ('agua_sobre_calzada', %s, 'activo', now(), now())
        RETURNING id
        """,
        (clave,),
    )
    return cur.fetchone()["id"]


def test_el_cese_cierra_el_evento_y_no_crea_otro(cursor):
    """LA prueba de la fuente. Después del cese tiene que haber EXACTAMENTE un
    evento con esa clave, y tiene que estar vencido."""
    ep = "2022-07-11T15:00:00-03:00"
    clave = clave_de_episodio("rp", ep)
    event_id = _crear_evento(cursor, clave)

    fuente = FuenteShn()
    doc = doc_de(CESE, "rp", ep, Ciclo.CESE, sent="2022-07-12T09:00:00-03:00")
    # El cese no emite observación...
    assert fuente.extraer(doc) == []
    # ...y cierra el evento desde `persistir_extra`.
    fuente.persistir_extra(cursor, doc)

    cursor.execute(
        "SELECT id, estado::text AS estado, vigencia_hasta FROM events WHERE clave_estable = %s",
        (clave,),
    )
    filas = cursor.fetchall()
    assert len(filas) == 1, "el cese creó un evento nuevo en vez de cerrar el que había"
    assert filas[0]["id"] == event_id, "el cese cerró OTRO evento"
    assert filas[0]["estado"] == "vencido"
    assert filas[0]["vigencia_hasta"] is not None
    assert fuente._cerrados == [event_id]


def test_un_cese_sin_evento_abierto_no_rompe_ni_crea_nada(cursor):
    """Pasa de verdad: el episodio ya se venció por silencio, o el cese llega en
    la primera corrida. Tiene que ser un no-op silencioso."""
    clave = clave_de_episodio("rp", "1999-01-01T00:00:00-03:00")
    fuente = FuenteShn()
    doc = doc_de(CESE, "rp", "1999-01-01T00:00:00-03:00", Ciclo.CESE,
                 sent="1999-01-02T00:00:00-03:00")
    fuente.persistir_extra(cursor, doc)
    cursor.execute("SELECT count(*) AS n FROM events WHERE clave_estable = %s", (clave,))
    assert cursor.fetchone()["n"] == 0


def test_el_cese_respeta_el_veredicto_humano(cursor):
    """`desmentido` es un juicio de una persona sobre si el hecho fue real. Un
    cese dice "terminó", no "era mentira": no puede pisarlo. Mismo criterio que
    `_evento_por_clave_estable`, que tampoco reabre un desmentido."""
    ep = "2022-07-11T15:00:00-03:00"
    clave = clave_de_episodio("rp", ep)
    event_id = _crear_evento(cursor, clave)
    cursor.execute("UPDATE events SET estado = 'desmentido' WHERE id = %s", (event_id,))

    doc = doc_de(CESE, "rp", ep, Ciclo.CESE, sent="2022-07-12T09:00:00-03:00")
    FuenteShn().persistir_extra(cursor, doc)

    cursor.execute("SELECT estado::text AS estado FROM events WHERE id = %s", (event_id,))
    assert cursor.fetchone()["estado"] == "desmentido"


def _raw_document(cur, url: str) -> int:
    """Un crudo mínimo para colgarle observaciones. El rollback lo deshace (el
    trigger de inmutabilidad bloquea UPDATE/DELETE, no INSERT)."""
    import uuid

    cur.execute(
        """
        INSERT INTO raw_documents (source_id, url, contenido_hash, contenido_texto, content_type)
        SELECT id, %s, %s, '', 'text/xml' FROM sources WHERE clave = %s
        RETURNING id
        """,
        (url, f"test-shn-{uuid.uuid4()}", CLAVE),
    )
    return cur.fetchone()["id"]


def _source_id(cur) -> int:
    cur.execute("SELECT id FROM sources WHERE clave = %s", (CLAVE,))
    fila = cur.fetchone()
    if fila is None:
        pytest.skip("falta la fuente shn en `sources` (correr `cli.py db migrate`)")
    return fila["id"]


def _consolidar(cur, obs, url: str) -> int:
    """Mete la observación por el camino real del runner y devuelve el evento."""
    from core.dedup import consolidar_observacion
    from core.runner import _insertar_observacion

    src = _source_id(cur)
    raw_id = _raw_document(cur, url)
    obs_id = _insertar_observacion(cur, obs, raw_id, src)
    return consolidar_observacion(cur, obs_id)


def test_ciclo_de_vida_completo_de_punta_a_punta(cursor):
    """EL test de la fuente: dos boletines del mismo episodio + el cese, por el
    camino real (`_insertar_observacion` -> `consolidar_observacion` ->
    `persistir_extra`), no por mocks.

    Tiene que quedar UN evento, y al final vencido. Los dos modos de fallar son
    los que esta fuente existe para evitar:
      * el boletín 2 crea un evento nuevo (identidad por `identifier`);
      * el cese no cierra nada, o cierra y algo lo reabre.
    """
    ep = "2022-07-11T15:00:00-03:00"
    clave = clave_de_episodio("rp", ep)
    url = ZONAS["rp"]["url"]
    fuente = FuenteShn()

    # --- boletín 1: abre el episodio ---------------------------------------
    (obs1,) = fuente.extraer(doc_de(AVISO_RP, "rp", ep, Ciclo.AVISO))
    evento_1 = _consolidar(cursor, obs1, url)

    cursor.execute("SELECT estado::text AS estado, clave_estable FROM events WHERE id = %s",
                   (evento_1,))
    fila = cursor.fetchone()
    assert fila["estado"] == "activo"
    assert fila["clave_estable"] == clave

    # --- boletín 2 del MISMO episodio: mismo evento -------------------------
    # Otro `identifier` y otro `sent`, como en la realidad; mismo episodio.
    xml2 = leer(AVISO_RP).replace("2022.07.11.15.00.00", "2022.07.11.21.00.00") \
                         .replace("2022-07-11T15:00:00-03:00", "2022-07-11T21:00:00-03:00") \
                         .replace("NUMERO 2", "NUMERO 3")
    doc2 = DocumentoCrudo(
        url=url, contenido_texto=xml2, content_type="text/xml",
        metadatos={"zona": "rp", "episodio": ep, "ciclo": Ciclo.AVISO.value},
    )
    (obs2,) = fuente.extraer(doc2)
    assert obs2.publicado_en != obs1.publicado_en, "el boletín 2 tiene que ser otro boletín"
    evento_2 = _consolidar(cursor, obs2, url)

    assert evento_2 == evento_1, "el segundo boletín creó un evento nuevo"
    cursor.execute("SELECT count(*) AS n FROM events WHERE clave_estable = %s", (clave,))
    assert cursor.fetchone()["n"] == 1
    cursor.execute("SELECT count(*) AS n FROM observations WHERE event_id = %s", (evento_1,))
    assert cursor.fetchone()["n"] == 2, "las dos observaciones cuelgan del mismo evento"

    # --- el CESE: cierra ese evento, no crea otro ---------------------------
    doc_cese = doc_de(CESE, "rp", ep, Ciclo.CESE, sent="2022-07-12T09:00:00-03:00")
    assert fuente.extraer(doc_cese) == [], "el cese no puede emitir observación"
    fuente.persistir_extra(cursor, doc_cese)

    cursor.execute(
        "SELECT id, estado::text AS estado, vigencia_hasta FROM events WHERE clave_estable = %s",
        (clave,),
    )
    filas = cursor.fetchall()
    assert len(filas) == 1, "el cese creó un evento nuevo"
    assert filas[0]["id"] == evento_1
    assert filas[0]["estado"] == "vencido"
    assert filas[0]["vigencia_hasta"] is not None
    # Y la evidencia de los dos boletines sigue colgada del evento cerrado.
    cursor.execute("SELECT count(*) AS n FROM observations WHERE event_id = %s", (evento_1,))
    assert cursor.fetchone()["n"] == 2


def test_el_centinela_no_cierra_nada_aunque_diga_cancel(cursor):
    """El mismo test que arriba pero por el camino que importa: el documento
    real de "no hay avisos", pasado por `persistir_extra`, no puede tocar un
    evento abierto."""
    ep = "2026-08-01T10:00:00-03:00"
    clave = clave_de_episodio("rp", ep)
    event_id = _crear_evento(cursor, clave)

    b = parsear(leer(VACIO_RP))
    assert b.msg_type == "Cancel"
    doc = doc_de(VACIO_RP, "rp", None, b.ciclo)
    FuenteShn().persistir_extra(cursor, doc)

    cursor.execute("SELECT estado::text AS estado FROM events WHERE id = %s", (event_id,))
    assert cursor.fetchone()["estado"] == "activo"
