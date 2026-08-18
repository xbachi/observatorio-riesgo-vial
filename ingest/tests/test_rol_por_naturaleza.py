"""El rol de un evento sale de su ventana, no de una constante.

QUÉ PROTEGE ESTE ARCHIVO
========================
`aporte_evento` fijaba `rol = "reporte"` para TODO evento, con un comentario que
describía exactamente por qué eso hacía daño: *"un evento es siempre un REPORTE:
alguien en el terreno afirma que esta pasando. Es el rol que puede corroborar un
pronostico meteorologico"*.

Pero un aviso del SMN (`smn_cap`, `smn_acp`) o del SHN **es un pronóstico**, y el
propio evento lo dice en `naturaleza_ventana`. Tratarlo como reporte inventaba
corroboración entre roles, que es:

  * **el único camino donde corroborar SUBE la probabilidad** (el factor de
    corroboración entre roles independientes), y
  * la exigencia que deja pasar un WATCH a alerta (`alertas.pasa_exigencias`).

Medido antes de arreglarlo (2026-08-17):

  * **28.098 filas** de `amenaza_evidencia` con `rol='reporte'` —el 41,9 % del
    total— salían de eventos `pronosticada`, sobre 18.140 amenazas.
  * **53 amenazas vigentes cruzaban un umbral de estado** con el arreglo: 44
    WATCH→INFO, 5 CRITICAL→WARNING, 4 WARNING→WATCH. Ninguna subía.
  * **2 alertas WATCH** (RP165S y RP133) no se habrían emitido, y otras 10 de
    WARNING para arriba se emitían igual pero con el cuerpo diciendo
    *"corroborada (pronostico, reporte)"*, o sea afirmándole al que decide que dos
    miradas independientes confirmaban la nevada cuando era el mismo aviso del
    SMN contado dos veces.
  * La PRIMERA señal alta que el motor produjo por cálculo propio —0,960 sobre
    RP190— estaba marcada `corroborada_por_rol_independiente` con sus dos roles
    siendo pronósticos de nieve: Open-Meteo y el aviso CAP del SMN. Nadie había
    mirado la ruta. Con el arreglo baja a 0,800 y deja de ser CRITICAL.

Los tests de acá abajo son sobre `ROL_POR_NATURALEZA` y sobre `aporte_evento`
directo: puros, sin base, para que la propiedad quede fijada aunque la tabla
`events` esté vacía.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from core.probabilidad import (
    ROL_POR_NATURALEZA,
    ROLES,
    aporte_evento,
    factor_corroboracion,
    reglas_por_defecto,
)

AHORA = datetime(2026, 8, 17, 12, 0, tzinfo=timezone.utc)
DESDE = AHORA
HASTA = AHORA + timedelta(hours=24)


@pytest.fixture(scope="module")
def cfg():
    return reglas_por_defecto()


def _evento(naturaleza: str | None, **extra) -> dict:
    base = {
        "id": 1,
        "tipo": "nieve_hielo",
        "severidad": "alta",
        "confianza": 0.8,
        "ruta": "RN9",
        "naturaleza_ventana": naturaleza,
        "ocurrido_desde": AHORA + timedelta(hours=3),
        "ocurrido_hasta": AHORA + timedelta(hours=9),
        "ultima_actualizacion": AHORA - timedelta(minutes=10),
        "fuentes": ["smn_cap"],
    }
    base.update(extra)
    return base


# ---------------------------------------------------------------------------
# La tabla
# ---------------------------------------------------------------------------


def test_los_roles_de_la_tabla_son_del_vocabulario_cerrado():
    """Un typo acá saldría como un rol que ningún otro módulo entiende."""
    for naturaleza, rol in ROL_POR_NATURALEZA.items():
        assert rol is None or rol in ROLES, f"{naturaleza!r} -> {rol!r}"


def test_la_tabla_cubre_las_cuatro_naturalezas_del_enum():
    """El enum `naturaleza_ventana` (migración 022) tiene cuatro valores. Si
    alguien agrega uno y no lo mapea, cae al `None` del `.get` — que es la falla
    segura, pero conviene que este test lo delate en vez de que pase callado."""
    assert set(ROL_POR_NATURALEZA) == {
        "observada", "pronosticada", "anunciada", "desconocida",
    }


# ---------------------------------------------------------------------------
# El comportamiento, sobre `aporte_evento`
# ---------------------------------------------------------------------------


def test_un_aviso_pronosticado_aporta_como_pronostico_y_no_como_reporte(cfg):
    """EL CASO QUE MOTIVÓ TODO. Un aviso de nieve del SMN es un pronóstico.

    Si esto vuelve a `reporte`, ese aviso corrobora al pronóstico de Open-Meteo
    como si fuera un segundo ojo, y la probabilidad sube por una corroboración
    que no existe.
    """
    ap = aporte_evento(_evento("pronosticada"), DESDE, HASTA, cfg, AHORA, "RN9")
    assert ap is not None
    assert ap.rol == "pronostico"


def test_un_hecho_observado_sigue_siendo_un_reporte(cfg):
    """El par del anterior, y hace falta: un arreglo que mandara TODO a
    `pronostico` destruiría la corroboración legítima —la que sí distingue un
    modelo de alguien que está mirando la ruta— y bajaría probabilidades que
    están bien puestas."""
    ap = aporte_evento(_evento("observada"), DESDE, HASTA, cfg, AHORA, "RN9")
    assert ap is not None
    assert ap.rol == "reporte"


def test_una_ventana_desconocida_no_corrobora_ni_es_corroborada(cfg):
    """`desconocida` va a `None`, no a `reporte`.

    Son partes de vialidades con el campo sin setear en la extracción: reportes
    reales con un dato vacío. Dejarlos como `reporte` pleno es el mismo error que
    el de los pronósticos, en versión chica — "no sabemos cuándo pasa esto"
    tratado como "sabemos que está pasando". Con `None` el aporte sigue sumando
    al máximo del fenómeno pero no cuenta para `roles`.
    """
    ap = aporte_evento(_evento("desconocida"), DESDE, HASTA, cfg, AHORA, "RN9")
    assert ap is not None
    assert ap.rol is None
    assert ap.valor > 0, "sin rol NO significa sin aporte: sigue pesando"


def test_un_evento_sin_naturaleza_declarada_tampoco_corrobora(cfg):
    """La ausencia del campo se trata igual que `desconocida`: es la falla
    segura. Un evento que no dice cuándo pasa no puede ser el segundo ojo de
    nadie."""
    ap = aporte_evento(_evento(None), DESDE, HASTA, cfg, AHORA, "RN9")
    assert ap is not None
    assert ap.rol is None


def test_un_cierre_anunciado_no_es_un_reporte_de_campo(cfg):
    """`anunciada` tampoco es "alguien en el terreno afirma que está pasando":
    todavía no pasó. Dejarlo en `reporte` conservaría el mismo error."""
    ap = aporte_evento(
        _evento("anunciada", tipo="corte_total", fuentes=["vialidad_nacional"]),
        DESDE, HASTA, cfg, AHORA, "RN9",
    )
    assert ap is not None
    assert ap.rol != "reporte"
    assert ap.rol == ROL_POR_NATURALEZA["anunciada"]


def test_dos_pronosticos_del_mismo_fenomeno_no_se_corroboran_entre_si(cfg):
    """La propiedad de fondo, y la razón por la que NO hizo falta un rol nuevo.

    `roles` es un `set`, así que dos señales `pronostico` colapsan en una sola y
    el factor de corroboración entre roles independientes no se aplica. Es
    exactamente lo que faltaba para el aviso del SMN: antes entraba como
    `reporte` y armaba el par `{pronostico, reporte}` con el pronóstico de
    Open-Meteo del mismo fenómeno.
    """
    aviso_smn = aporte_evento(_evento("pronosticada"), DESDE, HASTA, cfg, AHORA, "RN9")
    assert aviso_smn is not None
    roles = {aviso_smn.rol, "pronostico"}  # el otro es `clima_nieve`
    assert roles == {"pronostico"}, (
        "el aviso del SMN y el pronóstico de Open-Meteo tienen que colapsar en un "
        "solo rol: son dos pronósticos del mismo fenómeno, no dos miradas"
    )


# ---------------------------------------------------------------------------
# La contracara: derivar el rol abre un camino nuevo, y hay que cerrarlo
# ---------------------------------------------------------------------------


def test_bloqueo_con_dos_roles_no_cobra_bono_de_corroboracion(cfg):
    """`bloqueo` no está en `fenomenos_corroborables` y ahora PUEDE tener dos roles.

    Antes de `ROL_POR_NATURALEZA` un evento siempre era `reporte`, así que
    `bloqueo` y `conflicto` no podían juntar dos roles y la lista
    `fenomenos_corroborables` alcanzaba con gatear la PENALIDAD. Al derivar el
    rol de `naturaleza_ventana`, un corte en curso (`observada` -> `reporte`) y
    un corte anunciado (`anunciada` -> `pronostico`) sobre el mismo tramo dan
    `{reporte, pronostico}`, y el bono no estaba gateado: el grupo se llevaba
    x1,20 rotulado `corroborada_por_rol_independiente` por dos partes de la
    misma vialidad sobre la misma obra.

    El YAML dice por qué eso no es corroboración: *"`bloqueo` y `conflicto` no
    figuran porque no tienen rol `pronostico`: son siempre reportes y no hay
    nada que respaldar"*.
    """
    factor, motivo, corroborable = factor_corroboracion(
        "bloqueo", ["pronostico", "reporte"], [], cfg
    )
    assert corroborable is False
    assert factor == 1.0, "un fenómeno sin canal corroborador no puede cobrar bono"
    assert motivo != "corroborada_por_rol_independiente"
    assert motivo == "roles_multiples_sin_canal_corroborador"


def test_el_motivo_no_dice_rol_unico_cuando_hay_dos(cfg):
    """Gatear el bono no puede degradar a `rol_unico`: la composición se publica
    y ahí `rol_unico` sería falso."""
    _, motivo, _ = factor_corroboracion("conflicto", ["pronostico", "reporte"], [], cfg)
    assert motivo != "rol_unico"


def test_el_bono_sigue_valiendo_donde_si_hay_canal(cfg):
    """La otra mitad: gatear no puede apagar la corroboración de verdad."""
    factor, motivo, corroborable = factor_corroboracion(
        "nieve", ["pronostico", "reporte"], [], cfg
    )
    assert corroborable is True
    assert factor > 1.0
    assert motivo == "corroborada_por_rol_independiente"


# ---------------------------------------------------------------------------
# El respaldo público de la señal del SMN
# ---------------------------------------------------------------------------


def _evento_smn(fuente, tipo="nieve_hielo", severidad="alta"):
    return _evento("pronosticada", tipo=tipo, severidad=severidad, fuentes=[fuente])


def test_un_aviso_del_smn_por_el_canal_publico_recibe_el_mismo_trato(cfg):
    """Si la credencial se corta, el aviso sigue llegando por `smn_cap` — y hasta
    que se cableó el respaldo entraba como un `evento_*` cualquiera, con el peso
    genérico del tipo en vez del peso por NIVEL del SMN.

    O sea: el corte no borraba la fuente, le bajaba el volumen en silencio.
    """
    por_portal = aporte_evento(_evento_smn("smn_alertas"), DESDE, HASTA, cfg, AHORA, "RN9")
    por_publico = aporte_evento(_evento_smn("smn_cap"), DESDE, HASTA, cfg, AHORA, "RN9")
    assert por_portal is not None and por_publico is not None
    assert por_publico.senal == "alerta_smn" == por_portal.senal
    assert por_publico.valor == por_portal.valor
    assert por_publico.fenomeno == por_portal.fenomeno


def test_los_dos_canales_del_mismo_aviso_no_inflan_ni_corroboran(cfg):
    """La contracara, y es la que hace seguro tener los dos prendidos a la vez.

    Dentro de un fenómeno el motor toma el MÁXIMO (`base = max(ap.valor ...)`,
    no suma) y `roles` es un `set`, así que dos aportes `pronostico` colapsan en
    uno solo y no hay bono de corroboración. Sin esas dos propiedades, tener
    respaldo sería contar el mismo aviso del SMN dos veces — el bug que cerró
    `e315ac6`.
    """
    a = aporte_evento(_evento_smn("smn_alertas"), DESDE, HASTA, cfg, AHORA, "RN9")
    b = aporte_evento(_evento_smn("smn_cap"), DESDE, HASTA, cfg, AHORA, "RN9")
    assert a.rol == b.rol == "pronostico"
    assert len({a.rol, b.rol}) == 1, "dos pronósticos tienen que colapsar en un rol"
    factor, _motivo, _corr = factor_corroboracion(a.fenomeno, sorted({a.rol, b.rol}), [a, b], cfg)
    assert factor == 1.0, "el mismo aviso por dos canales no puede cobrar corroboración"


def test_una_fuente_que_no_es_del_smn_no_entra_por_el_respaldo(cfg):
    """El respaldo nombra una clave concreta, no 'cualquier cosa parecida'."""
    otro = aporte_evento(_evento_smn("vialidad_nacional"), DESDE, HASTA, cfg, AHORA, "RN9")
    assert otro is not None
    assert otro.senal != "alerta_smn"


def test_sin_respaldo_configurado_el_comportamiento_es_el_de_antes(cfg):
    """Quitar la línea del YAML tiene que devolver exactamente la conducta vieja:
    el respaldo es aditivo, no un cambio de semántica."""
    import copy

    sin = copy.deepcopy(cfg)
    sin["alertas_smn"].pop("fuente_respaldo", None)
    ap = aporte_evento(_evento_smn("smn_cap"), DESDE, HASTA, sin, AHORA, "RN9")
    assert ap is not None
    assert ap.senal != "alerta_smn"
