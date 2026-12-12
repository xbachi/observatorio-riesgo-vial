"""Tests del productor de alertas (core/alertas.py).

Casi todos puros. Los tres que tocan Postgres usan el fixture `cursor` de
conftest.py, que siempre hace rollback: no dejan filas escritas.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

import pytest

from core.alertas import (
    CONSECUENCIAS,
    FENOMENOS_DEL_MOTOR,
    DECISIONES,
    LEYENDA,
    Candidato,
    DestinoInvalido,
    Grupo,
    _fenomeno_para_impacto,
    agrupar,
    antiguedad_de_evidencia,
    calcular_expiracion,
    clave_episodio,
    config_por_defecto,
    cuerpo_de_alerta,
    enviar_webhook,
    es_ascenso,
    listar,
    orden_estado,
    pasa_exigencias,
    redactar,
    responder,
    silenciada,
    texto_de_alerta,
    validar_destino,
)

AHORA = datetime(2026, 8, 16, 12, 0, tzinfo=timezone.utc)


def candidato(
    tramo_id: int = 1,
    ruta: str = "RN9",
    km_desde: float = 0.0,
    estado: str = "WATCH",
    estado_previo: str | None = "INFO",
    fenomenos: tuple[str, ...] = ("lluvia",),
    roles: tuple[str, ...] = ("pronostico",),
    riesgo: float | None = None,
    probabilidad: float = 0.5,
    forzada: bool = False,
    provincia: str | None = "Santa Fe",
) -> Candidato:
    return Candidato(
        amenaza_id=tramo_id * 10,
        tramo_id=tramo_id,
        ruta=ruta,
        km_desde=km_desde,
        km_hasta=km_desde + 10,
        provincia=provincia,
        estado=estado,
        estado_previo=estado_previo,
        probabilidad=probabilidad,
        riesgo=riesgo,
        forzada_por_cierre=forzada,
        fenomenos=list(fenomenos),
        roles=list(roles),
        corroborada=len(roles) > 1,
        desde=AHORA,
        hasta=AHORA + timedelta(hours=24),
        version_reglas="3",
    )


CFG = config_por_defecto()


# ---------------------------------------------------------------------------
# El antispam: solo el ASCENSO alerta
# ---------------------------------------------------------------------------


def test_ascenso_alerta():
    assert es_ascenso("WATCH", "INFO")
    assert es_ascenso("CRITICAL", "WATCH")


def test_descenso_no_alerta():
    # Nadie tiene que hacer nada porque una ruta este mejor.
    assert not es_ascenso("INFO", "WATCH")
    assert not es_ascenso("WATCH", "CRITICAL")


def test_mismo_estado_no_alerta():
    """El corazon del antispam. Una fila nueva de `amenazas` puede ser un
    movimiento de probabilidad dentro del mismo estado o el latido de 12 h: ni
    una ni otra merecen despertar a nadie."""
    assert not es_ascenso("WATCH", "WATCH")


def test_primera_vez_alerta_y_se_distingue():
    assert es_ascenso("CRITICAL", None)
    assert candidato(estado_previo=None).motivo == "primera_vez"
    assert candidato(estado_previo="INFO").motivo == "ascenso"


# ---------------------------------------------------------------------------
# El agrupamiento: veinte tramos contiguos son UN aviso
# ---------------------------------------------------------------------------


def test_veinte_tramos_contiguos_dan_una_sola_alerta():
    tramos = [candidato(tramo_id=i, km_desde=i * 10.0) for i in range(20)]
    grupos = agrupar(tramos, CFG)
    assert len(grupos) == 1
    assert grupos[0].km_desde == 0 and grupos[0].km_hasta == 200
    assert len(grupos[0].tramos) == 20


def test_tramos_de_rutas_distintas_no_se_funden():
    grupos = agrupar(
        [candidato(tramo_id=1, ruta="RN9"), candidato(tramo_id=2, ruta="RN33")], CFG
    )
    assert len(grupos) == 2


def test_tramos_separados_por_un_hueco_no_se_funden():
    grupos = agrupar(
        [candidato(tramo_id=1, km_desde=0), candidato(tramo_id=2, km_desde=90)], CFG
    )
    assert len(grupos) == 2


def test_fenomenos_distintos_no_se_funden_aunque_sean_contiguos():
    """Un incendio y una crecida no son el mismo problema por pasar por el
    mismo kilometro."""
    grupos = agrupar(
        [
            candidato(tramo_id=1, km_desde=0, fenomenos=("fuego",)),
            candidato(tramo_id=2, km_desde=10, fenomenos=("crecida",)),
        ],
        CFG,
    )
    assert len(grupos) == 2


def test_fenomenos_que_solapan_si_se_funden():
    """Un temporal que ademas tira viento en la mitad del tramo sigue siendo el
    mismo temporal: se pide interseccion, no igualdad de conjuntos."""
    grupos = agrupar(
        [
            candidato(tramo_id=1, km_desde=0, fenomenos=("lluvia",)),
            candidato(tramo_id=2, km_desde=10, fenomenos=("lluvia", "viento")),
        ],
        CFG,
    )
    assert len(grupos) == 1
    assert grupos[0].fenomenos == ["lluvia", "viento"]


def test_estados_distintos_no_se_funden():
    grupos = agrupar(
        [
            candidato(tramo_id=1, km_desde=0, estado="WATCH"),
            candidato(tramo_id=2, km_desde=10, estado="CRITICAL"),
        ],
        CFG,
    )
    assert len(grupos) == 2


def test_cierre_confirmado_no_se_mezcla_con_inferencia():
    grupos = agrupar(
        [
            candidato(tramo_id=1, km_desde=0, estado="CRITICAL", forzada=True, fenomenos=()),
            candidato(tramo_id=2, km_desde=10, estado="CRITICAL", forzada=False, fenomenos=()),
        ],
        CFG,
    )
    assert len(grupos) == 2


def test_grupo_muy_largo_se_parte():
    cfg = json.loads(json.dumps(CFG)) | {"agrupamiento": {"tolerancia_km": 0.5, "largo_maximo_km": 50}}
    grupos = agrupar([candidato(tramo_id=i, km_desde=i * 10.0) for i in range(12)], cfg)
    assert len(grupos) > 1


def test_lider_es_el_de_mayor_riesgo():
    g = agrupar(
        [
            candidato(tramo_id=1, km_desde=0, riesgo=0.1, probabilidad=0.9),
            candidato(tramo_id=2, km_desde=10, riesgo=0.5, probabilidad=0.5),
        ],
        CFG,
    )[0]
    assert g.lider.tramo_id == 2


def test_lider_sin_aforo_no_le_gana_a_uno_con_riesgo_medido():
    """`riesgo = None` es "no sabemos cuanto transita", que NO es cero, pero
    tampoco puede desplazar a un tramo con riesgo medido."""
    g = agrupar(
        [
            candidato(tramo_id=1, km_desde=0, riesgo=None, probabilidad=0.99),
            candidato(tramo_id=2, km_desde=10, riesgo=0.2, probabilidad=0.5),
        ],
        CFG,
    )[0]
    assert g.lider.tramo_id == 2


# ---------------------------------------------------------------------------
# Las exigencias: que WATCH merece molestar a una persona
# ---------------------------------------------------------------------------


def test_watch_de_puro_pronostico_no_alerta():
    g = agrupar([candidato(roles=("pronostico",))], CFG)[0]
    assert not pasa_exigencias(g, CFG)


def test_watch_corroborado_por_dos_roles_si_alerta():
    g = agrupar([candidato(roles=("pronostico", "observacion"))], CFG)[0]
    assert pasa_exigencias(g, CFG)


def test_cierre_confirmado_por_autoridad_siempre_alerta():
    g = agrupar([candidato(estado="WATCH", forzada=True, roles=("reporte",))], CFG)[0]
    assert pasa_exigencias(g, CFG)


def test_critical_no_necesita_corroboracion():
    """Si el motor llego hasta ahi, pedirle un segundo testigo seria callarnos
    justo lo mas grave."""
    g = agrupar([candidato(estado="CRITICAL", roles=("pronostico",))], CFG)[0]
    assert pasa_exigencias(g, CFG)


def test_la_exigencia_se_puede_apagar_desde_el_yaml():
    cfg = json.loads(json.dumps(CFG)) | {"exigencias": {"watch_requiere_corroboracion": False}}
    g = agrupar([candidato(roles=("pronostico",))], cfg)[0]
    assert pasa_exigencias(g, cfg)


# ---------------------------------------------------------------------------
# La ventana de silencio y la oscilacion
# ---------------------------------------------------------------------------


def test_sin_alerta_previa_no_hay_silencio():
    g = agrupar([candidato()], CFG)[0]
    assert not silenciada(g, None, AHORA, CFG)


def test_repetir_el_mismo_estado_dentro_de_la_ventana_se_calla():
    """El tramo que oscila WATCH -> INFO -> WATCH cada media hora avisa una vez."""
    g = agrupar([candidato()], CFG)[0]
    previa = {"estado": "WATCH", "emitida_en": AHORA - timedelta(hours=1)}
    assert silenciada(g, previa, AHORA, CFG)


def test_un_ascenso_de_estado_rompe_el_silencio():
    g = agrupar([candidato(estado="CRITICAL")], CFG)[0]
    previa = {"estado": "WATCH", "emitida_en": AHORA - timedelta(minutes=10)}
    assert not silenciada(g, previa, AHORA, CFG)


def test_pasada_la_ventana_vuelve_a_avisar():
    g = agrupar([candidato()], CFG)[0]
    previa = {"estado": "WATCH", "emitida_en": AHORA - timedelta(hours=7)}
    assert not silenciada(g, previa, AHORA, CFG)


def test_la_clave_del_episodio_no_depende_de_los_km():
    """Un temporal avanza: si los km entraran, cada corrida veria un episodio
    nuevo y el silencio no serviria para nada."""
    a = agrupar([candidato(km_desde=0)], CFG)[0]
    b = agrupar([candidato(km_desde=300)], CFG)[0]
    assert clave_episodio(a, 24, CFG) == clave_episodio(b, 24, CFG)


def test_la_clave_separa_cierre_confirmado_de_inferencia():
    a = agrupar([candidato(estado="CRITICAL", forzada=True, fenomenos=())], CFG)[0]
    b = agrupar([candidato(estado="CRITICAL", forzada=False, fenomenos=())], CFG)[0]
    assert clave_episodio(a, 24, CFG) != clave_episodio(b, 24, CFG)


# ---------------------------------------------------------------------------
# El mensaje
# ---------------------------------------------------------------------------


def test_el_cuerpo_lleva_la_leyenda_textual():
    g = agrupar([candidato()], CFG)[0]
    cuerpo = cuerpo_de_alerta(g, 24, [], AHORA, CFG)
    assert cuerpo["leyenda"] == LEYENDA
    assert cuerpo["leyenda"] == "Una ausencia de alerta no autoriza el despacho."


def test_el_cuerpo_dice_el_porque_con_su_antiguedad():
    g = agrupar([candidato(roles=("pronostico", "observacion"))], CFG)[0]
    evidencia = [
        {
            "senal": "clima_nieve",
            "fenomeno": "nieve",
            "rol": "pronostico",
            "aporte": 0.4,
            "event_id": None,
            "detalle": {"horas_desde_medicion": 1.5},
        },
        {
            "senal": "evento_corte_total",
            "fenomeno": "bloqueo",
            "rol": "reporte",
            "aporte": 0.6,
            "event_id": 7,
            "detalle": {"medido_en": (AHORA - timedelta(hours=3)).isoformat()},
        },
    ]
    cuerpo = cuerpo_de_alerta(g, 24, evidencia, AHORA, CFG)
    assert cuerpo["corroborada"] is True
    assert cuerpo["roles"] == ["observacion", "pronostico"]
    # Ordenadas por aporte: primero la que mas pesa.
    assert cuerpo["senales"][0]["senal"] == "evento_corte_total"
    assert cuerpo["senales"][0]["antiguedad_horas"] == 3.0
    assert cuerpo["senales"][1]["antiguedad_horas"] == 1.5


def test_el_cuerpo_dice_quien_firmo_que_paso():
    """`impactos.verificado_*` viaja en el aviso, aparte de las señales.

    No es evidencia: no entro al calculo ni corrobora nada. Es la otra mitad
    —que paso de verdad— y quien recibe la alerta tiene que poder distinguir una
    consecuencia que un humano MIRO de una que salio del pipeline.
    """
    g = agrupar([candidato()], CFG)[0]
    verificacion = [
        {
            "id": 1,
            "tramo_id": 1,
            "fenomeno": "nieve",
            "consecuencia": "corte_total",
            "origen": "corroborado",
            "verificado_por": "dashboard",
            "verificado_en": AHORA - timedelta(hours=2),
            "nota": "Confirmado con Vialidad.",
        }
    ]
    cuerpo = cuerpo_de_alerta(g, 24, [], AHORA, CFG, verificacion)
    assert cuerpo["verificacion_humana"] == verificacion
    # No se cuela entre las señales: son capas distintas.
    assert cuerpo["senales"] == []
    texto = texto_de_alerta(cuerpo)
    assert "verificado por dashboard" in texto
    assert "corte_total" in texto


def test_sin_firma_el_cuerpo_lo_dice_en_vez_de_callarlo():
    """La ausencia se declara. Una clave ausente o un texto mudo se leerian
    como "no aplica"; lo que corresponde leer es que nadie miro todavia."""
    g = agrupar([candidato()], CFG)[0]
    cuerpo = cuerpo_de_alerta(g, 24, [], AHORA, CFG)
    assert cuerpo["verificacion_humana"] == []
    assert "sin verificacion humana" in texto_de_alerta(cuerpo)


def test_antiguedad_sin_dato_es_none_y_no_se_inventa():
    assert antiguedad_de_evidencia({}, AHORA) is None
    assert antiguedad_de_evidencia({"medido_en": "no es una fecha"}, AHORA) is None


def test_una_marca_del_futuro_no_es_antiguedad():
    """Un pronostico valido dentro de 10 minutos no tiene -0,2 h de
    antiguedad: no es un dato viejo ni fresco, es otra cosa."""
    futuro = (AHORA + timedelta(hours=2)).isoformat()
    assert antiguedad_de_evidencia({"emitido_en": futuro}, AHORA) is None


def test_valido_en_no_cuenta_como_antiguedad():
    """`valido_en` es el instante PARA EL QUE vale un pronostico, no cuando se
    lo hizo."""
    assert antiguedad_de_evidencia({"valido_en": AHORA.isoformat()}, AHORA) is None


# ---------------------------------------------------------------------------
# El canal: las guardas del webhook
# ---------------------------------------------------------------------------

WCFG = {"hosts_permitidos": ["avisos.example.com"], "permitir_http_loopback": True}


def test_http_contra_un_host_externo_se_rechaza():
    with pytest.raises(DestinoInvalido, match="https"):
        validar_destino("http://avisos.example.com/hook", WCFG)


def test_host_fuera_de_la_allowlist_se_rechaza():
    with pytest.raises(DestinoInvalido, match="allowlist"):
        validar_destino("https://atacante.net/hook", WCFG)


def test_la_allowlist_no_admite_sufijos():
    """"termina en example.com" lo cumple tambien example.com.atacante.net."""
    with pytest.raises(DestinoInvalido, match="allowlist"):
        validar_destino("https://avisos.example.com.atacante.net/hook", WCFG)


def test_allowlist_vacia_no_envia_a_ningun_lado():
    with pytest.raises(DestinoInvalido):
        validar_destino("https://avisos.example.com/hook", {"hosts_permitidos": []})


def test_credenciales_en_la_url_se_rechazan():
    with pytest.raises(DestinoInvalido, match="credenciales"):
        validar_destino("https://u:p@avisos.example.com/hook", WCFG)


def test_esquema_raro_se_rechaza():
    with pytest.raises(DestinoInvalido, match="esquema"):
        validar_destino("ftp://avisos.example.com/hook", WCFG)


def test_url_sin_host_se_rechaza():
    with pytest.raises(DestinoInvalido, match="host"):
        validar_destino("file:///etc/passwd", WCFG)


def test_loopback_por_http_solo_con_el_flag_explicito():
    cfg = {"hosts_permitidos": ["127.0.0.1"], "permitir_http_loopback": True}
    assert validar_destino("http://127.0.0.1:9099/h", cfg, permitir_http_local=True) == "127.0.0.1"
    with pytest.raises(DestinoInvalido):
        validar_destino("http://127.0.0.1:9099/h", cfg, permitir_http_local=False)


def test_redaccion_de_secretos_antes_de_enviar():
    sucio = {
        "token": "abc",
        "Authorization": "Bearer x",
        "anidado": {"api_key": "k", "ruta": "RN9"},
        "lista": [{"password": "p"}],
    }
    limpio = redactar(sucio, ["token", "password", "authorization", "api_key"])
    assert limpio["token"] == "[redactado]"
    assert limpio["Authorization"] == "[redactado]"
    assert limpio["anidado"]["api_key"] == "[redactado]"
    assert limpio["anidado"]["ruta"] == "RN9"
    assert limpio["lista"][0]["password"] == "[redactado]"


def test_sin_webhook_configurado_no_es_un_error(monkeypatch):
    """El registro NO depende del canal: sin URL la alerta se guarda igual."""
    monkeypatch.delenv("ALERTAS_WEBHOOK_URL", raising=False)
    salida = enviar_webhook({"titulo": "x"}, CFG)
    assert salida["entrega"] == "sin_canal"


def test_un_destino_invalido_no_tira_la_corrida(monkeypatch):
    monkeypatch.setenv("ALERTAS_WEBHOOK_URL", "https://atacante.net/hook")
    salida = enviar_webhook({"titulo": "x"}, CFG)
    assert salida["entrega"] == "fallida"
    assert salida["detalle"]["guarda"] is True


def test_cuerpo_demasiado_grande_no_se_envia(monkeypatch):
    # Contra loopback para no depender de DNS ni de la red.
    monkeypatch.setenv("ALERTAS_WEBHOOK_URL", "http://127.0.0.1:9/hook")
    monkeypatch.setenv("ALERTAS_WEBHOOK_PERMITIR_HTTP_LOCAL", "1")
    cfg = json.loads(json.dumps(CFG))
    cfg["webhook"] = dict(cfg["webhook"]) | {
        "hosts_permitidos": ["127.0.0.1"],
        "cuerpo_maximo_bytes": 10,
    }
    salida = enviar_webhook({"titulo": "x" * 500}, cfg)
    assert salida["entrega"] == "fallida"
    assert "tope" in salida["detalle"]["error"]


# ---------------------------------------------------------------------------
# El cierre del circulo (toca Postgres; el fixture hace rollback)
# ---------------------------------------------------------------------------


def _alerta_de_prueba(cur, vencida: bool = False) -> int:
    """Inserta una amenaza y una alerta minimas sobre un tramo real.

    Con `vencida=True` la ventana de la amenaza ya termino hace dos dias y la
    alerta se emitio en ese momento, con su `expira_en` calculado con el mismo
    criterio que `calcular_expiracion` (fin de ventana + 12 h de gracia): o sea
    una alerta que hoy esta VENCIDA, no una construida a mano para que el filtro
    diga que si.
    """
    cur.execute("SELECT id FROM red_vial ORDER BY id LIMIT 1")
    fila = cur.fetchone()
    if fila is None:
        pytest.skip("no hay red_vial cargada")
    tramo = fila["id"]
    # Un solo desplazamiento para la amenaza, la alerta y su vencimiento: asi la
    # fila vencida es coherente en sus tres ejes y no un Frankenstein.
    corrimiento = "interval '3 days'" if vencida else "interval '0'"
    cur.execute(
        f"""
        INSERT INTO amenazas (tramo_id, ventana_horas, calculado_en, desde, hasta,
                              probabilidad, estado, version_reglas)
        VALUES (%s, 24, now() - {corrimiento},
                now() - interval '2 hours' - {corrimiento},
                now() + interval '2 hours' - {corrimiento},
                0.6, 'WATCH', 'test')
        RETURNING id
        """,
        (tramo,),
    )
    amenaza = cur.fetchone()["id"]
    cur.execute(
        f"""
        INSERT INTO alertas (clave, emitida_en, calculado_en, ventana_horas, estado,
                             estado_previo, motivo, ruta, km_desde, km_hasta,
                             fenomenos, roles, tramos, tramo_id, amenaza_id,
                             probabilidad_max, desde, hasta, expira_en,
                             version_reglas, cuerpo)
        VALUES ('test|RN9|lluvia', now() - {corrimiento}, now() - {corrimiento},
                24, 'WATCH', 'INFO', 'ascenso', 'RN9',
                0, 10, ARRAY['lluvia'], ARRAY['pronostico','observacion'], 1, %s, %s,
                0.6, now() - interval '2 hours' - {corrimiento},
                now() + interval '2 hours' - {corrimiento},
                now() + interval '14 hours' - {corrimiento},
                'test', '{{}}'::jsonb)
        RETURNING id
        """,
        (tramo, amenaza),
    )
    return cur.fetchone()["id"]


def test_responder_escribe_verdad_de_campo_en_impactos(cursor):
    """EL NUMERO QUE TIENE QUE MOVERSE DE CERO."""
    alerta_id = _alerta_de_prueba(cursor)
    salida = responder(
        cursor,
        alerta_id=alerta_id,
        decision="cancela",
        respondido_por="test",
        que_paso="corte_total",
        nota="probado",
    )
    assert salida["impacto_id"] is not None
    cursor.execute(
        "SELECT origen::text AS origen, verificado_por, hecho_id, consecuencia::text AS c, detalle "
        "FROM impactos WHERE id = %s",
        (salida["impacto_id"],),
    )
    fila = cursor.fetchone()
    assert fila["origen"] == "manual"
    assert fila["verificado_por"] == "test"
    # `hecho_id` en NULL: la verdad de campo NO se materializa como efecto
    # colateral de la consolidacion de eventos. Es un dato independiente.
    assert fila["hecho_id"] is None
    assert fila["c"] == "corte_total"
    assert fila["detalle"]["origen_dato"] == "respuesta_a_alerta"
    assert fila["detalle"]["alerta_id"] == alerta_id


def test_una_respuesta_escribe_un_solo_impacto_aunque_el_grupo_tenga_veinte(cursor):
    """Una persona que contesta hizo UNA observacion, no veinte."""
    alerta_id = _alerta_de_prueba(cursor)
    cursor.execute("UPDATE alertas SET tramos = 20 WHERE id = %s", (alerta_id,))
    responder(cursor, alerta_id, "demora", "test", que_paso="restriccion")
    cursor.execute(
        "SELECT count(*) AS n FROM impactos WHERE detalle->>'alerta_id' = %s",
        (str(alerta_id),),
    )
    assert cursor.fetchone()["n"] == 1


def test_decidir_sin_saber_que_paso_no_escribe_impacto(cursor):
    """La decision se toma ahora, el resultado se sabe despues. Y que el
    operador haya cancelado NO dice que la ruta estuviera cortada."""
    alerta_id = _alerta_de_prueba(cursor)
    salida = responder(cursor, alerta_id, "cancela", "test")
    assert salida["impacto_id"] is None
    cursor.execute(
        "SELECT decision::text AS d, que_paso FROM alerta_respuestas WHERE alerta_id = %s",
        (alerta_id,),
    )
    fila = cursor.fetchone()
    assert fila["d"] == "cancela" and fila["que_paso"] is None


def test_el_resultado_puede_llegar_despues_sin_perder_la_decision(cursor):
    alerta_id = _alerta_de_prueba(cursor)
    responder(cursor, alerta_id, "demora", "test")
    salida = responder(cursor, alerta_id, "demora", "test", que_paso="sin_impacto")
    assert salida["impacto_id"] is not None
    cursor.execute("SELECT count(*) AS n FROM alerta_respuestas WHERE alerta_id = %s", (alerta_id,))
    assert cursor.fetchone()["n"] == 1


def test_decision_invalida_se_rechaza(cursor):
    alerta_id = _alerta_de_prueba(cursor)
    with pytest.raises(ValueError):
        responder(cursor, alerta_id, "lo_pense", "test")


def test_enums_del_codigo_coinciden_con_los_de_postgres(cursor):
    cursor.execute(
        "SELECT enumlabel FROM pg_enum e JOIN pg_type t ON t.oid = e.enumtypid "
        "WHERE t.typname = 'decision_operador' ORDER BY e.enumsortorder"
    )
    assert tuple(f["enumlabel"] for f in cursor.fetchall()) == DECISIONES
    cursor.execute(
        "SELECT enumlabel FROM pg_enum e JOIN pg_type t ON t.oid = e.enumtypid "
        "WHERE t.typname = 'consecuencia_impacto' ORDER BY e.enumsortorder"
    )
    assert tuple(f["enumlabel"] for f in cursor.fetchall()) == CONSECUENCIAS


# ---------------------------------------------------------------------------
# El vencimiento: cuando la alerta deja de pedir algo
# ---------------------------------------------------------------------------


def test_expira_al_terminar_la_ventana_mas_la_gracia():
    """La alerta afirma algo sobre [desde, hasta]. Despues ya no pide nada."""
    hasta = AHORA + timedelta(hours=24)
    assert calcular_expiracion(hasta, AHORA, 24, CFG) == hasta + timedelta(hours=12)


def test_la_gracia_no_es_cero_porque_el_que_paso_se_sabe_despues():
    """Si venciera junto con la ventana se perderia justo la respuesta que vale:
    el `que_paso` SOLO se puede contestar una vez terminada la ventana."""
    assert float(CFG["gracia_expiracion_horas"]) > 0


def test_la_gracia_sale_del_yaml():
    hasta = AHORA + timedelta(hours=6)
    expira = calcular_expiracion(hasta, AHORA, 6, {"gracia_expiracion_horas": 1})
    assert expira == hasta + timedelta(hours=1)


def test_una_ventana_ya_terminada_al_emitir_no_nace_expirada():
    """Una corrida se evalua hasta `frescura_maxima_horas` despues de calculada:
    con una ventana corta el `hasta` ya puede haber pasado. Sin el max(), esa
    alerta nacia vencida y no la veia NADIE, que es peor que no tener plazo."""
    hasta = AHORA - timedelta(hours=5)
    expira = calcular_expiracion(hasta, AHORA, 6, CFG)
    assert expira > AHORA
    assert expira == AHORA + timedelta(hours=12)


def test_sin_hasta_utilizable_igual_vence():
    """La decision NO puede ser 'que viva para siempre en silencio'. Sin `hasta`
    se usa la duracion nominal de la ventana, que es lo que la alerta afirma."""
    expira = calcular_expiracion(None, AHORA, 24, CFG)
    assert expira == AHORA + timedelta(hours=24) + timedelta(hours=12)


def test_el_cuerpo_congela_el_vencimiento():
    """Lo que dice el mensaje y lo que dice la columna tienen que ser lo mismo:
    si el aviso prometio un plazo, el listado no puede opinar otro."""
    g = agrupar([candidato()], CFG)[0]
    cuerpo = cuerpo_de_alerta(g, 24, [], AHORA, CFG)
    assert cuerpo["expira_en"] == calcular_expiracion(cuerpo["hasta"], AHORA, 24, CFG)


# Toca Postgres (el fixture hace rollback). Es el test que define el punto: una
# alerta vencida NO esta en el listado por defecto y SI en el historico.
# `limite` alto a proposito: la tabla real tiene decenas de filas y lo que se
# verifica es la PERTENENCIA de un id, no la posicion.
LIMITE_AMPLIO = 1000


def test_una_alerta_vencida_sale_del_listado_pero_no_del_historico(cursor):
    vencida = _alerta_de_prueba(cursor, vencida=True)
    cursor.execute("SELECT expira_en < now() AS paso FROM alertas WHERE id = %s", (vencida,))
    assert cursor.fetchone()["paso"] is True

    ids_por_defecto = {f["id"] for f in listar(cursor, limite=LIMITE_AMPLIO)}
    assert vencida not in ids_por_defecto

    historico = {f["id"]: f for f in listar(cursor, limite=LIMITE_AMPLIO, incluir_expiradas=True)}
    # Nunca se borra ni se esconde para siempre: el historico la tiene, marcada.
    assert vencida in historico
    assert historico[vencida]["vigencia"] == "expirada"


def test_una_alerta_vigente_si_esta_en_el_listado_por_defecto(cursor):
    """La contracara: el filtro no puede vaciar la cola de lo que si pide algo."""
    viva = _alerta_de_prueba(cursor)
    filas = {f["id"]: f for f in listar(cursor, limite=LIMITE_AMPLIO)}
    assert viva in filas
    assert filas[viva]["vigencia"] == "vigente"


def test_sin_vencimiento_no_es_ni_vigente_ni_expirada(cursor):
    """`expira_en` NULL significa 'no se pudo calcular'. Esconderla seria
    tratarla como expirada; contarla como vigente seria dejarla viva para
    siempre. Se lista, marcada, y el llamador decide como mostrarla."""
    alerta = _alerta_de_prueba(cursor)
    cursor.execute("UPDATE alertas SET expira_en = NULL WHERE id = %s", (alerta,))
    filas = {f["id"]: f for f in listar(cursor, limite=LIMITE_AMPLIO)}
    assert filas[alerta]["vigencia"] == "sin_vencimiento"


def test_una_alerta_vencida_se_puede_seguir_respondiendo(cursor):
    """Expirar no es cerrar. La verdad de campo llega tarde muchas veces y
    rechazarla seria tirar justo el dato que falta."""
    vencida = _alerta_de_prueba(cursor, vencida=True)
    salida = responder(cursor, vencida, "demora", "test", que_paso="corte_parcial")
    assert salida["impacto_id"] is not None


def test_el_viento_entra_al_catalogo_como_rafaga():
    """El motor lo llama `viento`; en el catalogo la magnitud medible es la
    rafaga. Traducir solo lo que cambia de nombre."""
    assert _fenomeno_para_impacto(["viento"]) == "rafaga"
    assert _fenomeno_para_impacto(["lluvia", "viento"]) == "lluvia"
    assert _fenomeno_para_impacto([]) == "reporte_vial"


def test_un_nombre_de_senal_no_entra_al_catalogo_como_fenomeno():
    """`alertas.fenomenos` mezcla fenomenos con nombres de señal (para poder
    etiquetar el aviso). En `impactos.fenomeno` eso inventaria un fenomeno
    meteorologico que no existe y ensuciaria la tabla de calibracion."""
    assert _fenomeno_para_impacto(["cierre_confirmado"]) == "reporte_vial"
    assert _fenomeno_para_impacto(["cierre_confirmado", "nieve"]) == "nieve"


def test_la_lista_de_fenomenos_no_se_desincroniza_del_motor():
    from core.probabilidad import FENOMENOS as DEL_MOTOR

    assert FENOMENOS_DEL_MOTOR == frozenset(DEL_MOTOR)


def test_orden_de_los_estados():
    assert orden_estado("INFO") < orden_estado("WATCH") < orden_estado("CRITICAL")
    assert orden_estado(None) == -1


# ---------------------------------------------------------------------------
# El pipeline entero contra Postgres, en una ventana inventada (999 h) para no
# tocar las de produccion. El fixture hace rollback.
# ---------------------------------------------------------------------------

VENTANA_FICTICIA = 999


def _amenaza(cur, tramo: int, cuando: datetime, estado: str, prob: float) -> int:
    cur.execute(
        """
        INSERT INTO amenazas (tramo_id, ventana_horas, calculado_en, desde, hasta,
                              probabilidad, estado, version_reglas)
        VALUES (%s, %s, %s, %s, %s, %s, %s::estado_amenaza, 'test')
        RETURNING id
        """,
        (tramo, VENTANA_FICTICIA, cuando, cuando, cuando + timedelta(hours=6), prob, estado),
    )
    amenaza_id = cur.fetchone()["id"]
    # Dos roles: asi el grupo pasa las exigencias sin depender de un cierre.
    for senal, fen, rol in (
        ("clima_nieve", "nieve", "pronostico"),
        ("evento_corte_total", "nieve", "reporte"),
    ):
        cur.execute(
            "INSERT INTO amenaza_evidencia (amenaza_id, senal, fenomeno, rol, aporte, detalle) "
            "VALUES (%s, %s, %s, %s, 0.3, '{}'::jsonb)",
            (amenaza_id, senal, fen, rol),
        )
    return amenaza_id


def _cfg_test() -> dict:
    cfg = json.loads(json.dumps(config_por_defecto()))
    cfg["ventanas"] = [VENTANA_FICTICIA]
    cfg["frescura_maxima_horas"] = 10_000
    return cfg


def _tramos_contiguos(cur, cuantos: int):
    cur.execute(
        """
        SELECT id, ruta, km_desde FROM red_vial
         WHERE ruta = (
               SELECT ruta FROM red_vial GROUP BY ruta
                HAVING count(*) >= %s ORDER BY count(*) DESC LIMIT 1)
         ORDER BY km_desde LIMIT %s
        """,
        (cuantos, cuantos),
    )
    filas = cur.fetchall()
    if len(filas) < cuantos:
        pytest.skip("no hay suficientes tramos contiguos cargados")
    return [f["id"] for f in filas]


def test_veinte_tramos_contiguos_producen_una_alerta_end_to_end(cursor):
    """La prueba del agrupamiento, contra la base real."""
    from core.alertas import evaluar

    tramos = _tramos_contiguos(cursor, 20)
    momento = datetime.now(timezone.utc) - timedelta(minutes=5)
    for t in tramos:
        _amenaza(cursor, t, momento, "CRITICAL", 0.9)

    resumen = evaluar(cursor, cfg=_cfg_test(), ahora=momento, enviar=False)
    assert resumen["candidatos"] == 20
    assert resumen["emitidas"] == 1
    cursor.execute(
        "SELECT tramos FROM alertas WHERE ventana_horas = %s", (VENTANA_FICTICIA,)
    )
    assert cursor.fetchone()["tramos"] == 20


def test_el_mismo_tramo_sin_cambiar_de_estado_no_vuelve_a_avisar(cursor):
    """La prueba del antispam, contra la base real.

    Segunda corrida, mismo estado: `core/probabilidad.cambio_significativo` ni
    siquiera habria escrito la fila; aca se la escribe a mano para probar que el
    productor tampoco alerta si estuviera."""
    from core.alertas import evaluar

    tramo = _tramos_contiguos(cursor, 1)[0]
    cfg = _cfg_test()
    t0 = datetime.now(timezone.utc) - timedelta(minutes=20)
    t1 = t0 + timedelta(minutes=10)

    _amenaza(cursor, tramo, t0, "CRITICAL", 0.9)
    primera = evaluar(cursor, cfg=cfg, ahora=t0, enviar=False)
    assert primera["emitidas"] == 1

    _amenaza(cursor, tramo, t1, "CRITICAL", 0.9)
    segunda = evaluar(cursor, cfg=cfg, ahora=t1, enviar=False)
    assert segunda["candidatos"] == 0
    assert segunda["emitidas"] == 0


def test_reprocesar_la_misma_corrida_no_emite_dos_veces(cursor):
    from core.alertas import evaluar

    tramo = _tramos_contiguos(cursor, 1)[0]
    cfg = _cfg_test()
    momento = datetime.now(timezone.utc) - timedelta(minutes=5)
    _amenaza(cursor, tramo, momento, "CRITICAL", 0.9)
    assert evaluar(cursor, cfg=cfg, ahora=momento, enviar=False)["emitidas"] == 1
    assert evaluar(cursor, cfg=cfg, ahora=momento, enviar=False)["emitidas"] == 0


def test_un_descenso_no_emite(cursor):
    from core.alertas import evaluar

    tramo = _tramos_contiguos(cursor, 1)[0]
    cfg = _cfg_test()
    t0 = datetime.now(timezone.utc) - timedelta(minutes=20)
    _amenaza(cursor, tramo, t0, "CRITICAL", 0.9)
    evaluar(cursor, cfg=cfg, ahora=t0, enviar=False)
    _amenaza(cursor, tramo, t0 + timedelta(minutes=10), "INFO", 0.1)
    r = evaluar(cursor, cfg=cfg, ahora=t0 + timedelta(minutes=10), enviar=False)
    assert r["emitidas"] == 0


def test_las_corridas_viejas_se_saltean_y_el_cursor_avanza(cursor):
    """Un aviso sobre un cambio de hace 15 h no es una alerta, es historia."""
    from core.alertas import evaluar

    tramo = _tramos_contiguos(cursor, 1)[0]
    cfg = _cfg_test()
    cfg["frescura_maxima_horas"] = 3
    viejo = datetime.now(timezone.utc) - timedelta(hours=15)
    _amenaza(cursor, tramo, viejo, "CRITICAL", 0.9)
    r = evaluar(cursor, cfg=cfg, ahora=datetime.now(timezone.utc), enviar=False)
    assert r["emitidas"] == 0
    assert r["corridas_salteadas"] == 1
    cursor.execute(
        "SELECT suprimidas FROM alertas_corridas WHERE ventana_horas = %s",
        (VENTANA_FICTICIA,),
    )
    assert cursor.fetchone()["suprimidas"] == {"antiguedad": 1}


def test_dry_run_no_escribe_nada(cursor):
    from core.alertas import evaluar

    tramo = _tramos_contiguos(cursor, 1)[0]
    momento = datetime.now(timezone.utc) - timedelta(minutes=5)
    _amenaza(cursor, tramo, momento, "CRITICAL", 0.9)
    r = evaluar(cursor, cfg=_cfg_test(), ahora=momento, dry_run=True, enviar=False)
    assert r["emitidas"] == 1
    cursor.execute(
        "SELECT count(*) AS n FROM alertas WHERE ventana_horas = %s", (VENTANA_FICTICIA,)
    )
    assert cursor.fetchone()["n"] == 0
    cursor.execute(
        "SELECT count(*) AS n FROM alertas_corridas WHERE ventana_horas = %s",
        (VENTANA_FICTICIA,),
    )
    assert cursor.fetchone()["n"] == 0


def test_la_misma_ruta_lejos_o_fuera_del_intervalo_no_se_silencia():
    g = agrupar([candidato(km_desde=600)], CFG)[0]
    anterior = {"estado": "WATCH", "emitida_en": AHORA - timedelta(hours=1),
                "km_desde": 100, "km_hasta": 110, "hasta": AHORA + timedelta(hours=8)}
    assert not silenciada(g, anterior, AHORA, CFG)
    anterior.update(km_desde=590, km_hasta=600)
    assert silenciada(g, anterior, AHORA, CFG)
    anterior["hasta"] = AHORA
    assert not silenciada(g, anterior, AHORA, CFG)


def test_dos_roles_de_tramos_diferentes_no_se_corroboran():
    g, = agrupar([candidato(1, roles=("pronostico",)),
                  candidato(2, km_desde=10, roles=("observacion",))], CFG)
    assert not g.corroborada and not pasa_exigencias(g, CFG)


def test_retiro_parcial_y_retiro_total_preservan_respuestas(cursor):
    from core.alertas import evaluar
    ids = []
    for km in (10, 20):
        cursor.execute("""INSERT INTO red_vial(ruta,km_desde,km_hasta,provincia,origen)
                       VALUES ('RPT',%s,%s,'Santa Fe','test_vigencia') RETURNING id""", (km, km+10))
        ids.append(cursor.fetchone()["id"])
    momento = datetime.now(timezone.utc) - timedelta(minutes=10)
    for t in ids:
        _amenaza(cursor, t, momento, "CRITICAL", .9)
    resultado = evaluar(cursor, cfg=_cfg_test(), ahora=momento, enviar=False)
    assert resultado["emitidas"] == 1
    alerta = resultado["alertas"][0]["alerta_id"]
    responder(cursor, alerta, "demora", "prueba")
    for n, t in enumerate(ids, 1):
        _amenaza(cursor, t, momento + timedelta(minutes=n), "INFO", .1)
        cursor.execute("""SELECT vigencia, tramo_ids_vigentes, decision
                         FROM alertas_con_respuesta WHERE id=%s""", (alerta,))
        actual = cursor.fetchone()
        assert actual["tramo_ids_vigentes"] == ids[n:]
        assert actual["vigencia"] == ("parcial" if n == 1 else "retirada")
        assert actual["decision"] == "demora"
    assert alerta not in [f["id"] for f in listar(cursor)]
    assert alerta in [f["id"] for f in listar(cursor, incluir_expiradas=True)]


def test_reporte_retirado_en_la_cola_no_genera_aviso(cursor):
    from core.alertas import evaluar
    tramo = _tramos_contiguos(cursor, 1)[0]
    momento = datetime.now(timezone.utc) - timedelta(minutes=20)
    _amenaza(cursor, tramo, momento, "CRITICAL", .9)
    _amenaza(cursor, tramo, momento + timedelta(minutes=2), "INFO", .01)
    resultado = evaluar(cursor, cfg=_cfg_test(), ahora=momento + timedelta(minutes=4), enviar=False)
    assert resultado["emitidas"] == 0
    assert resultado["suprimidas"]["superada"] == 1


@pytest.mark.parametrize("senal,valor", [("rio_relativo", .5), ("nivel", 0)])
def test_senales_en_sombra_o_sin_aporte_no_corroboran(senal, valor):
    from core.alertas import _resumir_senales
    evidencia = [
        dict(senal="caudal", rol="pronostico", fenomeno="crecida", aporte=.5),
        dict(senal=senal, rol="observacion", fenomeno="crecida", aporte=valor),
    ]
    assert _resumir_senales(evidencia) == (["crecida"], ["pronostico"], set())


def test_decision_corregible_misma_identidad_hora_y_autoria(cursor):
    aviso = _alerta_de_prueba(cursor)
    datos = dict(alerta_id=aviso, decision="demora", respondido_por="guardia",
                 que_paso="corte_total")
    fila = responder(cursor, **datos, ahora=AHORA)
    assert fila == responder(cursor, **datos, ahora=AHORA + timedelta(minutes=2))
    cursor.execute("SELECT testimonio FROM historial_respuesta_alerta WHERE alerta_id=%s", (aviso,))
    primera, = cursor.fetchall()
    assert primera["testimonio"]["observado_desde"] is None
    inicio = AHORA - timedelta(hours=2)
    cambio = responder(cursor, **datos, ahora=AHORA, observado_desde=inicio,
                       observado_hasta=AHORA, evidencia="Acta de campo", inicio_confirmado=True)
    assert cambio["impacto_id"] == fila["impacto_id"]
    responder(cursor, aviso, "desvia", "turno siguiente", ahora=AHORA + timedelta(minutes=20))
    cursor.execute("SELECT * FROM impactos WHERE alerta_id=%s", (aviso,))
    impacto, = cursor.fetchall()
    assert impacto["desde"] == impacto["observado_desde"] == inicio
    assert impacto["hasta"] == impacto["observado_hasta"] == AHORA
    assert impacto["tramo_confirmado"] and impacto["inicio_confirmado"]
    assert impacto["detalle"]["evidencia"] == "Acta de campo"
    assert impacto["verificado_por"] == "guardia"
    responder(cursor, **datos, ahora=AHORA, hora_desconocida=True)
    cursor.execute("SELECT observado_desde, inicio_confirmado FROM impactos WHERE alerta_id=%s", (aviso,))
    assert cursor.fetchone() == {"observado_desde": None, "inicio_confirmado": False}
    cursor.execute("SELECT count(*) AS n FROM historial_respuesta_alerta WHERE alerta_id=%s", (aviso,))
    assert cursor.fetchone()["n"] == 4


@pytest.mark.parametrize("opciones", [
    {"tramo_id": -10},
    {"observado_desde": AHORA + timedelta(hours=2)},
    {"observado_desde": AHORA, "observado_hasta": AHORA - timedelta(hours=2)},
    {"observado_desde": AHORA, "hora_desconocida": True},
    {"inicio_confirmado": True},
    {"fenomeno": "nieve"},
])
def test_valida_intervalo_y_pertenencia_antes_de_escribir(cursor, opciones):
    from psycopg.errors import InvalidParameterValue
    aviso = _alerta_de_prueba(cursor)
    with pytest.raises(InvalidParameterValue), cursor.connection.transaction():
        responder(cursor, aviso, "demora", "turno A", "restriccion", ahora=AHORA, **opciones)
    cursor.execute("SELECT * FROM alerta_respuestas WHERE alerta_id=%s", (aviso,))
    assert cursor.fetchone() is None
    cursor.execute("SELECT * FROM impactos WHERE alerta_id=%s", (aviso,))
    assert cursor.fetchone() is None
