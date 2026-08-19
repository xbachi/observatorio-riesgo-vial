"""Tests de las tres fuentes de pasos fronterizos.

Son tests puros: no tocan la red ni la base. Los JSON de ejemplo estan armados
con el esquema real de cada fuente (relevado el 2026-08-15).

Lo mas importante que se cubre aca es la **normalizacion de nombres**: es lo
unico que hace que los tres reportes del mismo paso terminen en un solo evento.
Si se rompe, el cruce entre lados deja de funcionar en silencio.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from core.dedup import son_mismo_evento
from core.modelos import NaturalezaVentana, Severidad, TipoEvento
from core.runner import DocumentoCrudo
from sources.pasos.ar import FuentePasosAr
from sources.pasos.cl import FuentePasosCl
from sources.pasos.comun import (
    cierre_es_estado_normal,
    clave_paso,
    minutos_de_demora,
    nombre_canonico,
    normalizar_nombre_paso,
    regimen_paso,
    revisar_forma,
)
from sources.pasos.gna import DIAS_DATO_VIGENTE, FuentePasosGna


def _epoch_ms_hace(dias: int) -> int:
    """Marca de capa de hace `dias` dias, en epoch ms.

    Se calcula contra el reloj a proposito: los filtros de frescura de
    `pasos_gna` miran la antiguedad del registro, y una constante fija haria
    que el test cambiara de resultado con el paso del tiempo.
    """
    momento = datetime.now(timezone.utc) - timedelta(days=dias)
    return int(momento.timestamp() * 1000)

# --------------------------------------------------------------------------
# normalizacion de nombres
# --------------------------------------------------------------------------


def test_las_tres_fuentes_llegan_a_la_misma_clave():
    """El caso que justifica todo: AR, GNA y CL nombran distinto al mismo paso."""
    assert (
        normalizar_nombre_paso("Sistema Cristo Redentor")       # pasos_ar
        == normalizar_nombre_paso("Cristo Redentor")            # pasos_gna
        == normalizar_nombre_paso("Paso Fronterizo Cristo Redentor")  # pasos_cl
        == "cristo_redentor"
    )


def test_alias_del_yaml_resuelve_lo_que_el_algoritmo_no():
    # Chile escribe "Aguas Negras" donde Argentina escribe "Agua Negra".
    assert normalizar_nombre_paso("Paso Fronterizo Aguas Negras") == "agua_negra"
    assert normalizar_nombre_paso("Agua Negra") == "agua_negra"
    # El lado chileno del Cristo Redentor se llama "Los Libertadores".
    assert normalizar_nombre_paso("Los Libertadores") == "cristo_redentor"
    assert normalizar_nombre_paso("Paso Fronterizo Cardenal Samoré") == "cardenal_antonio_samore"
    assert normalizar_nombre_paso("Cardenal Antonio Samoré") == "cardenal_antonio_samore"


def test_saca_acentos_y_no_le_importan_mayusculas_ni_espacios():
    assert normalizar_nombre_paso("  PICHACHÉN  ") == "pichachen"
    assert normalizar_nombre_paso("Carirriñe") == "carirrine"
    assert normalizar_nombre_paso("futaleufú") == normalizar_nombre_paso("FUTALEUFU")


def test_lo_que_va_entre_parentesis_es_aclaracion_no_nombre():
    # Para el TOPONIMO, el parentesis sobra: "Sistema Cristo Redentor" y
    # "Cristo Redentor" son el mismo lugar. La IDENTIDAD del cruce es otra cosa
    # y la resuelve `clave_paso` (abajo).
    assert normalizar_nombre_paso("Hua Hum (Fluvial)") == "hua_hum"
    assert normalizar_nombre_paso("Paso Fronterizo Huahum") == "hua_hum"


# --- identidad del cruce: la modalidad parte el paso en dos -----------------


def test_la_modalidad_entre_parentesis_da_una_clave_distinta():
    """GNA lista `Hua Hum` (oid 30) y `Hua Hum (Fluvial)` (oid 31) con estado
    operativo INDEPENDIENTE: el 2026-08-19 el terrestre estaba Abierto y el
    fluvial Cerrado. Con una sola clave, el cerrado tapaba al abierto."""
    assert clave_paso("Hua Hum") == "hua_hum"
    assert clave_paso("Hua Hum (Fluvial)") == "hua_hum_fluvial"
    assert clave_paso("Hua Hum") != clave_paso("Hua Hum (Fluvial)")


def test_un_parentesis_que_no_es_modalidad_no_parte_nada():
    """"Río Bella Vista (Ex Radman)" es un nombre anterior, no un cruce
    distinto: sigue siendo el mismo paso que "Río Bella Vista"."""
    assert clave_paso("Río Bella Vista (Ex Radman)") == clave_paso("Río Bella Vista")
    assert clave_paso("Sistema Cristo Redentor") == "cristo_redentor"


def test_el_nombre_para_mostrar_del_fluvial_no_lleva_parentesis():
    """A proposito: `paso_localidad_clave()` (la version SQL de esta
    normalizacion, migracion 077) tambien borra los parentesis, asi que un
    "Hua Hum (Fluvial)" en `localidad` habria vuelto a colapsar contra el
    terrestre del lado de la base."""
    nombre = nombre_canonico(clave_paso("Hua Hum (Fluvial)"))
    assert nombre == "Hua Hum Fluvial"
    assert "(" not in nombre


def test_pasos_distintos_no_colapsan():
    """Jama, Jama Norte y Jama Sur son tres pasos, no uno."""
    claves = {
        normalizar_nombre_paso(n) for n in ("Jama", "Jama Norte", "Jama Sur")
    }
    assert len(claves) == 3
    # La "Concordia" chilena (frontera con Bolivia) NO es la argentina
    # "Concordia - Salto" (frontera con Uruguay).
    assert normalizar_nombre_paso("Paso Fronterizo Concordia") != normalizar_nombre_paso(
        "Concordia - Salto"
    )


def test_es_idempotente():
    """Normalizar dos veces da lo mismo: la clave no se degrada."""
    for nombre in ("Sistema Cristo Redentor", "Paso Fronterizo Aguas Negras", "Jama Norte"):
        una = normalizar_nombre_paso(nombre)
        assert normalizar_nombre_paso(una) == una


def test_nombre_vacio_no_revienta():
    assert normalizar_nombre_paso(None) is None
    assert normalizar_nombre_paso("   ") is None
    # Un nombre hecho solo de palabras de relleno conserva algo antes que nada.
    assert normalizar_nombre_paso("Paso Internacional") == "paso_internacional"


def test_nombre_canonico_es_el_mismo_string_para_las_tres_fuentes():
    """Es la llave del dedup: tiene que salir identico venga de donde venga."""
    desde_ar = nombre_canonico(normalizar_nombre_paso("Sistema Cristo Redentor"))
    desde_gna = nombre_canonico(normalizar_nombre_paso("Cristo Redentor"))
    desde_cl = nombre_canonico(normalizar_nombre_paso("Paso Fronterizo Cristo Redentor"))
    assert desde_ar == desde_gna == desde_cl == "Sistema Cristo Redentor"
    # Sin entrada en `nombres` se capitaliza el id.
    assert nombre_canonico("laurita_casas_viejas") == "Laurita Casas Viejas"


def test_minutos_de_demora():
    assert minutos_de_demora("30minutos") == 30
    assert minutos_de_demora("5minutos") == 5
    assert minutos_de_demora("") is None
    assert minutos_de_demora(None) is None


def test_revisar_forma_avisa_y_no_rompe(caplog):
    faltantes = revisar_forma([{"a": 1}], ("a", "b"), "prueba")
    assert faltantes == {"b"}
    assert "prueba" in caplog.text
    # Si esta todo, no avisa nada.
    assert revisar_forma([{"a": 1, "b": 2}], ("a", "b"), "prueba") == set()


# --------------------------------------------------------------------------
# dedup por localidad (regla nueva en core/dedup.py)
# --------------------------------------------------------------------------


def _obs(tipo, localidad, **extra):
    return {"tipo": tipo, "localidad": localidad, "ruta": None, **extra}


def test_dedup_une_el_mismo_paso_sin_ruta_ni_km():
    a = _obs("frontera_cerrada", "Sistema Cristo Redentor", provincia="Mendoza")
    b = _obs("frontera_cerrada", "Sistema Cristo Redentor", provincia=None)
    assert son_mismo_evento(a, b)


def test_dedup_no_une_pasos_distintos():
    a = _obs("frontera_cerrada", "Jama")
    b = _obs("frontera_cerrada", "Jama Norte")
    assert not son_mismo_evento(a, b)


def test_dedup_no_une_tipos_distintos_del_mismo_paso():
    """Un cierre y una demora del mismo paso son dos hechos: asi se ve la discordancia."""
    a = _obs("frontera_cerrada", "Pino Hachado")
    b = _obs("frontera_demora", "Pino Hachado")
    assert not son_mismo_evento(a, b)


def test_un_paso_nunca_se_fusiona_con_un_corte_de_ruta():
    paso = _obs("frontera_cerrada", "Pino Hachado")
    corte = {"tipo": "corte_total", "ruta": "RN7", "km_desde": 10, "km_hasta": 12,
             "localidad": "Pino Hachado"}
    assert not son_mismo_evento(paso, corte)
    assert not son_mismo_evento(corte, paso)


def test_dedup_de_paso_exige_localidad():
    a = _obs("frontera_cerrada", None)
    b = _obs("frontera_cerrada", None)
    assert not son_mismo_evento(a, b)


# --------------------------------------------------------------------------
# pasos_ar
# --------------------------------------------------------------------------

LISTADO = [
    # origen 2, cerrado de verdad -> evento
    {"id": 29, "origen": 2, "nombre_paso": "Sistema Cristo Redentor", "pais": "CHILE",
     "provincia": "MENDOZA", "estado_prioridad": "CERRADO", "latitud": -32.81, "longitud": -70.07,
     "fecha_schema": 'Mo-Su open 09:00-21:00', "fecha_schema_cancilleria": "Mo-Su 09:00-19:00 open",
     "fecha_hora_consulta": "2026-08-15 17:12:33"},
    # origen 2 pero el padron lo declara NO HABILITADO (`off`) -> se descarta
    # todo el anio. El caso estacional, que depende del mes, se cubre aparte en
    # `test_el_cierre_estacional_solo_es_normal_dentro_de_sus_meses`.
    {"id": 26, "origen": 2, "nombre_paso": "Pircas Negras", "pais": "CHILE",
     "provincia": "LA RIOJA", "estado_prioridad": "CERRADO", "latitud": -28.06, "longitud": -69.29,
     "fecha_schema": "off",
     "fecha_hora_consulta": "2026-08-15 17:12:33"},
    # origen 0 cerrado -> se descarta (no sabemos por que esta cerrado)
    {"id": 83, "origen": 0, "nombre_paso": "Los Azules", "pais": "CHILE",
     "provincia": "SAN JUAN", "estado_prioridad": "CERRADO", "latitud": -31.0, "longitud": -70.0,
     "fecha_schema": "", "fecha_hora_consulta": "2026-08-15 17:12:33"},
    # abierto -> no genera evento
    {"id": 37, "origen": 2, "nombre_paso": "Pino Hachado", "pais": "CHILE",
     "provincia": "NEUQUEN", "estado_prioridad": "ABIERTO", "latitud": -38.66, "longitud": -70.89,
     "fecha_schema": "", "fecha_hora_consulta": "2026-08-15 17:12:33"},
    # origen 1: manda el detalle, no el estado_prioridad
    {"id": 88, "origen": 1, "nombre_paso": "Puerto Alba Posse - Porto Maua", "pais": "BRASIL",
     "provincia": "MISIONES", "estado_prioridad": "CERRADO", "latitud": -27.57, "longitud": -54.67,
     "fecha_schema": "", "fecha_hora_consulta": "2026-08-15 17:12:33"},
    {"id": 90, "origen": 1, "nombre_paso": "Puerto Iguazu - Puerto Meira", "pais": "BRASIL",
     "provincia": "MISIONES", "estado_prioridad": "ABIERTO", "latitud": -25.6, "longitud": -54.5,
     "fecha_schema": "", "fecha_hora_consulta": "2026-08-15 17:12:33"},
]

DETALLE = [
    # cerrado SOLO por horario -> anti-falso-positivo, no genera evento
    {"id": 88, "origen": 1, "nombre": "Puerto Alba Posse - Porto Maua",
     "estado": {"estado": "Cerrado", "demoras": "", "motivo_demora": "",
                "motivo_cierre": "Fuera de Horario de Atención al Público",
                "motivo_cierre_extraordinario": "", "observaciones": "",
                "ultima_actualizacion": "2026-08-14T18:03:11"}},
    # abierto con demora declarada -> frontera_demora
    {"id": 90, "origen": 1, "nombre": "Puerto Iguazu - Puerto Meira",
     "estado": {"estado": "Abierto", "demoras": "30minutos", "motivo_demora": "Otros",
                "motivo_cierre": "", "motivo_cierre_extraordinario": "",
                "observaciones": "", "ultima_actualizacion": "2026-08-15T08:38:00"}},
]


def _doc_ar():
    return DocumentoCrudo(
        url="x",
        contenido_texto=json.dumps({"listado": LISTADO, "detalle": DETALLE}),
        content_type="application/json",
    )


def test_pasos_ar_solo_emite_lo_que_corresponde():
    fuente = FuentePasosAr()
    obs = fuente.extraer(_doc_ar())
    por_localidad = {o.localidad: o for o in obs}

    # cierre real de un paso principal
    assert por_localidad["Sistema Cristo Redentor"].tipo is TipoEvento.FRONTERA_CERRADA
    # demora del Litoral
    # el nombre canonico sale del slug, asi que pierde el guion del original
    demora = por_localidad["Puerto Iguazu Puerto Meira"]
    assert demora.tipo is TipoEvento.FRONTERA_DEMORA
    assert demora.severidad is Severidad.MEDIA  # 30 min

    # lo que NO tiene que salir
    assert "Pircas Negras" not in por_localidad       # el padron lo da no habilitado
    assert "Los Azules" not in por_localidad          # origen 0
    assert "Pino Hachado" not in por_localidad        # abierto
    assert "Puerto Alba Posse Porto Maua" not in por_localidad  # fuera de horario
    assert len(obs) == 2

    assert fuente._descartados_origen0 == 1
    assert fuente._descartados_temporada == 1
    assert "origen 0" in (fuente.nota() or "")


def test_pasos_ar_no_inventa_ruta_y_usa_origen_e_id():
    obs = {o.localidad: o for o in FuentePasosAr().extraer(_doc_ar())}
    cristo = obs["Sistema Cristo Redentor"]
    assert cristo.ruta is None            # ningun paso esta "sobre una ruta" publicada
    assert cristo.id_externo == "2:29"    # `id` solo no es unico en el listado
    assert cristo.provincia == "Mendoza"


# --------------------------------------------------------------------------
# pasos_gna
# --------------------------------------------------------------------------

def _gna_paso(nombre, *, estado="Cerrado", dias=10, objectid=37, coords=(-70.89, -38.66),
              provincia="Neuquen"):
    return {
        "type": "Feature",
        "properties": {"objectid": objectid, "nombre": nombre, "estado_actual": estado,
                       "nombre_provincia": provincia, "pais_limitrofe": "Chile",
                       "motivo_cierre": None, "cierre_motivo": None, "observaciones": None,
                       "actualizacion": _epoch_ms_hace(dias)},
        "geometry": {"type": "Point", "coordinates": list(coords)},
    }


def _gna(*features):
    return DocumentoCrudo(
        url="x",
        contenido_texto=json.dumps({"type": "FeatureCollection", "features": list(features)}),
    )


GNA_GEOJSON = {
    "type": "FeatureCollection",
    "features": [
        _gna_paso("Pino Hachado"),
        _gna_paso("Coyhaique", estado="Abierto", objectid=55, coords=(-71.5, -45.5),
                  provincia="Chubut"),
    ],
}


def test_pasos_gna_solo_los_cerrados_y_con_la_fecha_del_parte():
    obs = FuentePasosGna().extraer(
        DocumentoCrudo(url="x", contenido_texto=json.dumps(GNA_GEOJSON))
    )
    assert len(obs) == 1
    paso = obs[0]
    assert paso.localidad == "Pino Hachado"
    assert paso.tipo is TipoEvento.FRONTERA_CERRADA
    # El nombre canonico, NO el `objectid`: ver `test_pasos_gna_id_externo_*`.
    assert paso.id_externo == "pino_hachado"
    assert paso.lat == -38.66 and paso.lon == -70.89
    # La marca de la capa es la fecha del PARTE, no el inicio del cierre: va a
    # `publicado_en` (que el dashboard muestra con su antiguedad) y NO a
    # `vigencia_desde`, que era de donde salian los "cerrado desde 2021".
    assert paso.vigencia_desde is None
    assert paso.ocurrido_desde is None
    assert paso.publicado_en is not None
    assert paso.naturaleza_ventana is NaturalezaVentana.OBSERVADA


def test_pasos_gna_id_externo_no_depende_del_objectid():
    """El objectid de una capa ArcGIS es un numero de FILA, no un id de negocio,
    y esta capa lo demostro: el 2026-08-18 paso de 99 a 98 registros y se
    renumero entera (San Francisco 89 -> 88; el 89 quedo para San Sebastian, a
    2.900 km). Con `id_externo = objectid`, `dedup._evento_por_id_externo`
    re-vinculo pasos distintos al mismo evento: 14 eventos con un MULTIPOINT de
    dos pasos y 4 tramos forzados a CRITICAL sobre pasos abiertos."""
    antes = FuentePasosGna().extraer(_gna(_gna_paso("San Francisco", objectid=89)))
    despues = FuentePasosGna().extraer(_gna(_gna_paso("San Francisco", objectid=88)))
    assert antes[0].id_externo == despues[0].id_externo == "san_francisco"

    # Y el que se quedo con el 89 es otro paso: otra identidad.
    vecino = FuentePasosGna().extraer(_gna(_gna_paso("San Sebastián", objectid=89)))
    assert vecino[0].id_externo == "san_sebastian"
    assert vecino[0].id_externo != antes[0].id_externo


def test_pasos_gna_el_cruce_fluvial_es_otro_paso():
    """`Hua Hum` y `Hua Hum (Fluvial)` son dos registros con estado propio. Si
    comparten identidad, el cerrado tapa al abierto (que es lo que pasaba: el
    portal daba Hua Hum abierto y nosotros lo mostrabamos cerrado)."""
    obs = FuentePasosGna().extraer(
        _gna(
            _gna_paso("Hua Hum", estado="Abierto", objectid=30),
            _gna_paso("Hua Hum (Fluvial)", objectid=31),
        )
    )
    assert len(obs) == 1  # solo el fluvial esta cerrado
    assert obs[0].id_externo == "hua_hum_fluvial"
    assert obs[0].localidad == "Hua Hum Fluvial"


def test_pasos_gna_el_regimen_del_fluvial_sale_del_toponimo():
    """La tabla `regimen` del YAML esta indexada por toponimo pelado (sale del
    padron del Ministerio, que no desdobla por modalidad): el cruce fluvial de
    un paso `no_habilitado` sigue siendo no habilitado y no se emite."""
    obs = FuentePasosGna().extraer(_gna(_gna_paso("Vergara (Fluvial)")))
    assert obs == []


# --------------------------------------------------------------------------
# pasos_cl
# --------------------------------------------------------------------------


def _cl(**attrs):
    base = {
        "ID_IDE": "PASO_21", "PASO": "PHACHADO", "DESCRIPTION": "Paso Fronterizo Pino Hachado",
        "REGION": "REGIÓN DE LA ARAUCANÍA", "ESTADOINFORME": "ACTUAL",
        "TRANSITABILIDAD": "TRÁNSITO SIN RESTRICCIÓN", "RESTRICCIONES": None,
        "HABILITADO": None, "ESTADOCALZADA": None, "ESTADOTIEMPO": "DESPEJADO",
        "CADENAS": "PORTE OBLIGADO DE CADENAS", "FECHA": 1786614085000,
    }
    base.update(attrs)
    return {"type": "FeatureCollection", "features": [
        {"attributes": base, "geometry": {"x": -71.0, "y": -38.6}}
    ]}


def _extraer_cl(datos):
    return FuentePasosCl().extraer(
        DocumentoCrudo(url="x", contenido_texto=json.dumps(datos))
    )


def test_pasos_cl_transito_interrumpido_es_cierre():
    obs = _extraer_cl(_cl(TRANSITABILIDAD="TRÁNSITO INTERRUMPIDO", RESTRICCIONES="SUSPENDIDO",
                          ESTADOCALZADA="OBSTRUCCIÓN POR NIEVE"))
    assert len(obs) == 1
    assert obs[0].tipo is TipoEvento.FRONTERA_CERRADA
    assert obs[0].severidad is Severidad.ALTA


def test_pasos_cl_restriccion_de_vehiculo_es_demora():
    """El caso Pino Hachado: abierto, pero solo para pesados."""
    obs = _extraer_cl(_cl(TRANSITABILIDAD="TRÁNSITO CON RESTRICCIÓN",
                          RESTRICCIONES="TRÁNSITO CON PRECAUCIÓN",
                          HABILITADO="VEHÍCULOS PESADOS"))
    assert obs[0].tipo is TipoEvento.FRONTERA_DEMORA
    assert obs[0].localidad == "Pino Hachado"


def test_pasos_cl_sin_restriccion_no_genera_evento():
    assert _extraer_cl(_cl()) == []


def test_pasos_cl_las_cadenas_no_disparan_nada():
    """`CADENAS` vale lo mismo en 30 de 31 pasos: no es una senal."""
    assert _extraer_cl(_cl(CADENAS="PORTE OBLIGADO DE CADENAS")) == []


def test_pasos_cl_descarta_los_partes_historicos():
    fuente = FuentePasosCl()
    obs = fuente.extraer(DocumentoCrudo(
        url="x",
        contenido_texto=json.dumps(_cl(ESTADOINFORME="HISTORICO",
                                       TRANSITABILIDAD="TRÁNSITO INTERRUMPIDO")),
    ))
    assert obs == []
    assert fuente._historicos == 1


def test_pasos_cl_no_pisa_la_provincia_argentina():
    obs = _extraer_cl(_cl(TRANSITABILIDAD="TRÁNSITO INTERRUMPIDO"))
    assert obs[0].provincia is None
    assert "Araucan" in obs[0].descripcion_original


def test_las_tres_fuentes_producen_la_misma_localidad_para_pino_hachado():
    """La prueba de fuego del cruce: las tres tienen que coincidir en el string."""
    desde_gna = FuentePasosGna().extraer(
        DocumentoCrudo(url="x", contenido_texto=json.dumps(GNA_GEOJSON))
    )[0]
    desde_cl = _extraer_cl(_cl(TRANSITABILIDAD="TRÁNSITO INTERRUMPIDO"))[0]
    assert desde_gna.localidad == desde_cl.localidad == "Pino Hachado"
    assert son_mismo_evento(
        {"tipo": str(desde_gna.tipo), "localidad": desde_gna.localidad, "ruta": None},
        {"tipo": str(desde_cl.tipo), "localidad": desde_cl.localidad, "ruta": None},
    )


# --------------------------------------------------------------------------
# regimen operativo: cierre que es noticia vs cierre que es el estado normal
# --------------------------------------------------------------------------


def test_el_regimen_sale_del_padron_y_lo_que_no_esta_es_desconocido():
    # horario declarado en `fecha_schema`
    assert regimen_paso("cristo_redentor") == "operativo"
    # `24/7 off`: el padron dice que no abre nunca
    assert regimen_paso("condor_ii") == "no_habilitado"
    # `Jun-Oct off`
    assert regimen_paso("agua_negra") == "estacional"
    # `fecha_schema` vacio: hueco declarado, no se adivina
    assert regimen_paso("ojotas") == "desconocido"
    # paso que no esta en el padron argentino (frontera Chile-Bolivia)
    assert regimen_paso("tambo_quemado") == "desconocido"
    assert regimen_paso(None) == "desconocido"


def test_un_paso_no_habilitado_esta_cerrado_siempre_asi_que_no_es_novedad():
    for mes in (1, 4, 8, 12):
        ahora = datetime(2026, mes, 15, tzinfo=timezone.utc)
        assert cierre_es_estado_normal("condor_ii", ahora) == "no_habilitado"


def test_el_cierre_estacional_solo_es_normal_dentro_de_sus_meses():
    # Agua Negra: 'Jun-Oct off'. En agosto el cierre es el de siempre...
    assert cierre_es_estado_normal("agua_negra", datetime(2026, 8, 15, tzinfo=timezone.utc)) == (
        "estacional"
    )
    # ...pero en enero, con el paso en temporada, un cierre SI es una novedad.
    assert cierre_es_estado_normal("agua_negra", datetime(2026, 1, 15, tzinfo=timezone.utc)) is None


def test_un_paso_operativo_o_desconocido_nunca_se_filtra_por_regimen():
    ahora = datetime(2026, 8, 15, tzinfo=timezone.utc)
    assert cierre_es_estado_normal("cristo_redentor", ahora) is None
    # `desconocido` no es prueba de nada: ante la duda se emite.
    assert cierre_es_estado_normal("ojotas", ahora) is None


def test_pasos_gna_no_emite_el_cierre_estructural_de_un_paso_no_habilitado():
    fuente = FuentePasosGna()
    obs = fuente.extraer(_gna(
        _gna_paso("Pino Hachado"),
        _gna_paso("Cóndor II", objectid=12, provincia="Santa Cruz"),
    ))
    assert [o.localidad for o in obs] == ["Pino Hachado"]
    assert fuente._descartados["no_habilitado"] == 1
    assert "no_habilitado" in (fuente.nota() or "")


def test_pasos_gna_no_emite_un_registro_que_gna_no_toca_hace_anios():
    """El caso Paso Ojotas: dato de 2021 publicado hoy como hecho vigente."""
    fuente = FuentePasosGna()
    obs = fuente.extraer(_gna(
        _gna_paso("Las Ojotas", objectid=1, dias=1786, provincia="San Juan"),
        _gna_paso("Pino Hachado", dias=DIAS_DATO_VIGENTE - 1),
    ))
    assert [o.localidad for o in obs] == ["Pino Hachado"]
    assert sum(fuente._descartados.values()) == 1


def test_pasos_gna_sin_fecha_de_parte_no_se_puede_saber_si_esta_vigente():
    fuente = FuentePasosGna()
    paso = _gna_paso("Pino Hachado")
    paso["properties"]["actualizacion"] = None
    assert fuente.extraer(_gna(paso)) == []
    assert fuente._descartados["sin fecha de parte"] == 1


def test_el_desglose_de_la_corrida_dice_cuantos_y_por_que():
    """El desglose va al log y a `ingestion_runs.nota`: descartar en silencio
    seria tapar el problema en vez de dejarlo medido."""
    fuente = FuentePasosGna()
    fuente.extraer(_gna(
        _gna_paso("Pino Hachado"),                                    # operativo
        _gna_paso("Socompa", objectid=2, provincia="Salta"),          # desconocido
        _gna_paso("Vergara", objectid=3, provincia="Mendoza"),        # no habilitado
        _gna_paso("Agua Negra", objectid=4, provincia="San Juan"),    # estacional (si es Jun-Oct)
        _gna_paso("Las Ojotas", objectid=5, dias=1786),               # dato viejo
    ))
    nota = fuente.nota() or ""
    assert "1 operativo" in nota and "1 desconocido" in nota
    assert "1 no_habilitado" in nota
    assert f"1 dato viejo (>{DIAS_DATO_VIGENTE} d)" in nota


def test_pasos_ar_manda_la_fecha_del_parte_a_publicado_en():
    obs = {o.localidad: o for o in FuentePasosAr().extraer(_doc_ar())}
    cristo = obs["Sistema Cristo Redentor"]
    assert cristo.vigencia_desde is None
    assert cristo.ocurrido_desde is None
    assert cristo.publicado_en is not None
    assert cristo.naturaleza_ventana is NaturalezaVentana.OBSERVADA


def test_pasos_cl_manda_la_fecha_del_parte_a_publicado_en():
    obs = _extraer_cl(_cl(TRANSITABILIDAD="TRÁNSITO INTERRUMPIDO"))
    assert len(obs) == 1
    assert obs[0].vigencia_desde is None
    assert obs[0].ocurrido_desde is None
    assert obs[0].publicado_en is not None
    assert obs[0].naturaleza_ventana is NaturalezaVentana.OBSERVADA
