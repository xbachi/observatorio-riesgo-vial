"""GAP 3: una alerta del SMN que el portal LEVANTA tiene que cerrarse.

La capa `Alertas_SMN` es un snapshot de 168 zonas x 4 dias. Que una zona-dia
deje de tener nivel >= amarillo no es silencio de la fuente: es la fuente
diciendo que ahi ya no hay alerta. Hasta la auditoria del 2026-08-19 eso no se
leia y el evento seguia `activo` hasta su `ocurrido_hasta` declarado (las 00:00
del dia siguiente), aportando `alerta_smn` —la señal mas grande del motor— por
un aviso que ya no existia. Medido ese dia: **17 eventos zona-dia activos que el
portal ya habia levantado**, y el motor los uso a las 12:06.

Lo que se prueba aca es lo que romperia en silencio:

1. Que el conjunto que se CONSERVA sea exactamente el que se ESCRIBE (misma
   funcion, `_observaciones_de_zona`): si se separaran, el cierre borraria
   alertas vivas.
2. Que un snapshot SIN ZONAS no cierre nada (respuesta rota del portal), pero
   que 168 zonas y CERO alertas SI cierren todo (estado real del pais).
3. Que el cierre no toque `ocurrido_desde` y no invierta la ventana de un
   aviso para mañana que se levanta hoy.
4. Que el hook no corra en un reproceso (un crudo viejo no decide que alerta
   esta levantada hoy).

Los cuatro tests que usan el fixture `cursor` **siempre hacen rollback**, pero
el UPDATE toma lock sobre todos los eventos activos de `smn_alertas` mientras
dura la transaccion: si el scheduler esta ingiriendo esa misma fuente en ese
momento, uno de los dos puede rebotar contra el `statement_timeout` de 30 s
(paso una vez al escribirlos). Es el mismo riesgo que tiene cualquier test que
escribe en `events` y es la razon por la que la suite no se corre entera al
lado de una ingesta viva.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone



from core.runner import DocumentoCrudo
from sources.smn.fuente import PREFIJO_CLAVE, FuenteSmnAlertas


def _zona(nombre: str, id_zona: int, **cambios) -> dict:
    props = {
        "id": id_zona, "name": nombre, "objectid": id_zona,
        "date1": "2026-08-19", "date2": "2026-08-20",
        "date3": "2026-08-21", "date4": "2026-08-22",
        "event_id": "", "heatlevel": "1", "cold_level": "1",
    }
    for cod in ("37", "39", "40", "41", "42", "47"):
        for n in (1, 2, 3, 4):
            props[f"max_level{n}_{cod}"] = "1"
            props[f"desc{n}_{cod}"] = "Sin datos"
    props.update(cambios)
    return {
        "type": "Feature",
        "properties": props,
        "geometry": {
            "type": "Polygon",
            "coordinates": [[[-70.0, -36.0], [-69.0, -36.0], [-69.0, -37.0],
                             [-70.0, -37.0], [-70.0, -36.0]]],
        },
    }


def _doc(zonas: list[dict]) -> DocumentoCrudo:
    return DocumentoCrudo(
        contenido_texto=json.dumps({"type": "FeatureCollection", "features": zonas})
    )


def _fuente() -> FuenteSmnAlertas:
    return FuenteSmnAlertas(cliente=object())


# --------------------------------------------------------------------------
# 1. el conjunto que se conserva es el mismo que el que se escribe
# --------------------------------------------------------------------------


def test_las_claves_vigentes_son_las_de_las_observaciones_que_se_escriben():
    zonas = [
        _zona("CORDILLERA NEUQUEN NORTE", 990827, max_level1_42="4", max_level3_42="3"),
        _zona("MAR DEL PLATA", 990100),  # sin ninguna alerta
        _zona("CORDILLERA SANTA CRUZ NORTE", 990055, cold_level="2"),
    ]
    fuente = _fuente()
    doc = _doc(zonas)
    escritas = {
        f"{PREFIJO_CLAVE}{o.id_externo}" for o in fuente.extraer(doc) if o.id_externo
    }
    conservadas = fuente.claves_vigentes(json.loads(doc.contenido_texto))

    assert conservadas == escritas
    assert conservadas == {
        f"{PREFIJO_CLAVE}990827:42:2026-08-19",
        f"{PREFIJO_CLAVE}990827:42:2026-08-21",
        f"{PREFIJO_CLAVE}990055:cold:2026-08-19",
    }


def test_nivel_1_no_conserva_nada():
    """Nivel 1 es "sin alerta": la zona-dia no entra al conjunto vigente y por
    lo tanto su evento (si existia) se cierra."""
    assert _fuente().claves_vigentes(
        json.loads(_doc([_zona("MAR DEL PLATA", 990100)]).contenido_texto)
    ) == set()


# --------------------------------------------------------------------------
# 2. las dos guardas, que NO son la misma
# --------------------------------------------------------------------------


def test_un_snapshot_sin_zonas_no_cierra_nada():
    """Cero zonas es una respuesta rota del portal, no un pais sin alertas."""
    assert _fuente().cerrar_levantadas(object(), _doc([])) == []


def test_un_documento_ilegible_no_cierra_nada():
    doc = DocumentoCrudo(contenido_texto="{no es json")
    assert _fuente().cerrar_levantadas(object(), doc) == []


def test_zonas_sin_ninguna_alerta_si_cierran_todo(cursor):
    """168 zonas y cero alertas SI es un estado real: hay que cerrar todo.

    La asimetria con el test de arriba es deliberada y es la parte facil de
    romper si alguien "simplifica" la guarda a `if not claves: return`.
    """
    clave = f"{PREFIJO_CLAVE}TEST-SIN-ALERTAS:42:2026-08-19"
    _evento(cursor, clave, desde="2026-08-19 00:00-03", hasta="2026-08-20 00:00-03")
    cerradas = _fuente().cerrar_levantadas(cursor, _doc([_zona("MAR DEL PLATA", 990100)]))
    assert clave in cerradas


# --------------------------------------------------------------------------
# 3. el cierre contra la base real (rollback siempre)
# --------------------------------------------------------------------------


def _evento(cursor, clave: str, *, desde: str, hasta: str | None = None) -> int:
    cursor.execute(
        """
        INSERT INTO events (tipo, severidad, estado, clave_estable,
                            ocurrido_desde, ocurrido_hasta,
                            vigencia_desde, vigencia_hasta,
                            naturaleza_ventana, resumen)
        VALUES ('nieve_hielo', 'media', 'activo', %(clave)s,
                %(desde)s::timestamptz, %(hasta)s::timestamptz,
                %(desde)s::timestamptz, %(hasta)s::timestamptz,
                'pronosticada', 'alerta de prueba')
        RETURNING id
        """,
        {"clave": clave, "desde": desde, "hasta": hasta},
    )
    return cursor.fetchone()["id"]


def test_la_alerta_levantada_se_cierra_y_la_vigente_no(cursor):
    # Las fechas son RELATIVAS a ahora, no fijas. Con `hasta` clavado en
    # 2026-08-20 el test pasó hasta esa medianoche y falló el 2026-08-20 a la
    # mañana: `LEAST(ocurrido_hasta, GREATEST(now(), ocurrido_desde))` ya no
    # podía acortar nada porque el fin declarado había quedado en el pasado.
    # La invariante que se afirma abajo —la ventana se acorta, nunca se
    # extiende— sigue siendo la misma; lo que estaba mal era el fixture.
    ahora = datetime.now(timezone.utc)
    desde = (ahora - timedelta(hours=12)).isoformat()
    hasta = (ahora + timedelta(hours=12)).isoformat()
    viva = f"{PREFIJO_CLAVE}990827:42:2026-08-19"
    levantada = f"{PREFIJO_CLAVE}990999:42:2026-08-19"
    id_viva = _evento(cursor, viva, desde=desde, hasta=hasta)
    id_levantada = _evento(cursor, levantada, desde=desde, hasta=hasta)

    zonas = [_zona("CORDILLERA NEUQUEN NORTE", 990827, max_level1_42="4")]
    cerradas = _fuente().cerrar_levantadas(cursor, _doc(zonas))

    assert levantada in cerradas
    assert viva not in cerradas

    cursor.execute(
        "SELECT id, estado, ocurrido_desde, ocurrido_hasta FROM events WHERE id = ANY(%s)",
        ([id_viva, id_levantada],),
    )
    filas = {f["id"]: f for f in cursor.fetchall()}
    assert filas[id_viva]["estado"] == "activo"
    # `ocurrido_desde` NO se toca nunca: es la base de toda la anticipacion.
    assert filas[id_levantada]["estado"] == "vencido"
    assert filas[id_levantada]["ocurrido_desde"] == filas[id_viva]["ocurrido_desde"]
    # Y la ventana se ACORTA, nunca se extiende.
    assert filas[id_levantada]["ocurrido_hasta"] < filas[id_viva]["ocurrido_hasta"]


def test_un_aviso_futuro_levantado_no_queda_con_la_ventana_invertida(cursor):
    """Un aviso para dentro de tres dias que se levanta HOY.

    `ocurrido_hasta = now()` a secas dejaria `hasta < desde`. La guarda
    `GREATEST(now(), ocurrido_desde)` lo deja en una ventana de largo cero, que
    es lo que corresponde a un pronostico retirado antes de empezar.
    """
    clave = f"{PREFIJO_CLAVE}990998:42:2099-01-01"
    ident = _evento(cursor, clave, desde="2099-01-01 00:00-03", hasta="2099-01-02 00:00-03")

    assert clave in _fuente().cerrar_levantadas(cursor, _doc([_zona("MAR DEL PLATA", 990100)]))

    cursor.execute(
        "SELECT estado, ocurrido_desde, ocurrido_hasta FROM events WHERE id = %s", (ident,)
    )
    fila = cursor.fetchone()
    assert fila["estado"] == "vencido"
    assert fila["ocurrido_hasta"] == fila["ocurrido_desde"]


# --------------------------------------------------------------------------
# 4. un crudo viejo no cierra lo de hoy
# --------------------------------------------------------------------------


def test_el_hook_no_corre_en_un_reproceso():
    assert FuenteSmnAlertas.persistir_extra_en_reproceso is False
