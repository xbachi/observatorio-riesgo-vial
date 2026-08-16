"""`event_revisiones`: que sabia el sistema de un evento en cada instante.

Contra Postgres de verdad, porque lo que se prueba ES el trigger y las
restricciones de la migracion 053. Todo corre dentro del fixture `cursor`, que
hace rollback: no queda una sola fila escrita.

EL TRUCO DEL TIEMPO. `now()` en Postgres es el inicio de la TRANSACCION y no
avanza dentro de ella, asi que no se puede "esperar" para que se abra una
revision nueva. El tiempo se simula al reves: se corre hacia ATRAS el
`conocido_desde` de la revision abierta, que deja al evento en el mismo estado
en que estaria si el cambio llegara horas despues. Es la unica forma de probar
la secuencia completa sin commitear.
"""

from __future__ import annotations

from datetime import timedelta

import psycopg
import pytest

from core.revisiones import (
    como_se_veia,
    estado_del_sistema,
    historial,
    marcar_contexto,
    verificar_continuidad,
)


# --------------------------------------------------------------------------
# ayudas
# --------------------------------------------------------------------------


def _crear_evento(cur, **campos) -> int:
    base = {
        "tipo": "corte_parcial",
        "ruta": "RN9",
        "km_desde": 100,
        "km_hasta": 110,
        "severidad": "media",
        "confianza": 0.70,
        "cantidad_fuentes": 1,
    }
    base.update(campos)
    columnas = ", ".join(base)
    marcadores = ", ".join(
        f"%({c})s::{ 'tipo_evento' if c == 'tipo' else 'severidad' if c == 'severidad' else 'text' }"
        if c in ("tipo", "severidad")
        else f"%({c})s"
        for c in base
    )
    cur.execute(
        f"INSERT INTO events ({columnas}) VALUES ({marcadores}) RETURNING id", base
    )
    return cur.fetchone()["id"]


def _envejecer(cur, event_id: int, horas: float) -> None:
    """Corre hacia atras la revision abierta, para simular que paso el tiempo."""
    cur.execute(
        """
        UPDATE event_revisiones
           SET conocido_desde = conocido_desde - make_interval(secs => %s)
         WHERE event_id = %s AND conocido_hasta IS NULL
        """,
        (horas * 3600, event_id),
    )


def _revisiones(cur, event_id: int) -> list[dict]:
    """De la mas vieja a la mas nueva (al reves que `historial`)."""
    return list(reversed(historial(cur, event_id)))


# --------------------------------------------------------------------------
# alta
# --------------------------------------------------------------------------


def test_un_evento_nuevo_abre_su_historia(cursor):
    event_id = _crear_evento(cursor)
    filas = _revisiones(cursor, event_id)
    assert len(filas) == 1
    assert filas[0]["motivo"] == "alta"
    assert filas[0]["conocido_hasta"] is None
    assert filas[0]["campos_cambiados"] == []
    assert filas[0]["severidad"] == "media"


def test_los_cambios_de_una_misma_transaccion_colapsan(cursor):
    """`consolidar_observacion` inserta el evento y enseguida lo recalcula. Los
    estados intermedios de una transaccion no existieron para nadie: una sola
    revision, y no dos con duracion cero (que ademas violarian el CHECK)."""
    event_id = _crear_evento(cursor)
    cursor.execute(
        "UPDATE events SET severidad = 'alta', confianza = 0.85 WHERE id = %s",
        (event_id,),
    )
    cursor.execute(
        "UPDATE events SET cantidad_fuentes = 3 WHERE id = %s", (event_id,)
    )
    filas = _revisiones(cursor, event_id)
    assert len(filas) == 1
    # Sigue siendo un alta: el evento nacio con estos valores para el mundo.
    assert filas[0]["motivo"] == "alta"
    assert filas[0]["severidad"] == "alta"
    assert filas[0]["cantidad_fuentes"] == 3


# --------------------------------------------------------------------------
# cambio significativo
# --------------------------------------------------------------------------


def test_cambiar_la_severidad_abre_una_revision_y_cierra_la_anterior(cursor):
    """La prueba central: el evento entra parcial y despues pasa a total. Las
    dos versiones quedan, con ventanas de validez contiguas."""
    event_id = _crear_evento(cursor, tipo="corte_parcial", severidad="media")
    _envejecer(cursor, event_id, horas=3)

    cursor.execute(
        "UPDATE events SET tipo = 'corte_total', severidad = 'alta' WHERE id = %s",
        (event_id,),
    )

    vieja, nueva = _revisiones(cursor, event_id)
    assert vieja["severidad"] == "media" and vieja["tipo"] == "corte_parcial"
    assert nueva["severidad"] == "alta" and nueva["tipo"] == "corte_total"
    assert vieja["conocido_hasta"] == nueva["conocido_desde"]  # sin hueco
    assert nueva["conocido_hasta"] is None
    assert nueva["motivo"] == "cambio"
    assert set(nueva["campos_cambiados"]) == {"tipo", "severidad"}


def test_como_se_veia_devuelve_la_version_de_ese_momento(cursor):
    event_id = _crear_evento(cursor, severidad="media")
    _envejecer(cursor, event_id, horas=3)
    cursor.execute(
        "UPDATE events SET severidad = 'alta' WHERE id = %s", (event_id,)
    )

    vieja, nueva = _revisiones(cursor, event_id)
    antes = vieja["conocido_desde"] + timedelta(minutes=30)

    assert como_se_veia(cursor, event_id, antes)["severidad"] == "media"
    assert como_se_veia(cursor, event_id, nueva["conocido_desde"])["severidad"] == "alta"
    # El instante del corte pertenece a la revision NUEVA: [desde, hasta).
    assert como_se_veia(cursor, event_id, vieja["conocido_hasta"])["id"] == nueva["id"]


def test_antes_de_existir_no_habia_nada_que_saber(cursor):
    event_id = _crear_evento(cursor)
    filas = _revisiones(cursor, event_id)
    antes = filas[0]["conocido_desde"] - timedelta(hours=1)
    assert como_se_veia(cursor, event_id, antes) is None


def test_el_estado_del_sistema_incluye_al_evento_vivo(cursor):
    event_id = _crear_evento(cursor)
    fila = _revisiones(cursor, event_id)[0]
    ids = {r["event_id"] for r in estado_del_sistema(cursor, fila["conocido_desde"])}
    assert event_id in ids


# --------------------------------------------------------------------------
# lo que NO genera revision
# --------------------------------------------------------------------------


def test_un_cambio_de_confianza_menor_al_delta_no_es_una_revision(cursor):
    """0,05 es el mismo `delta_minimo` que usa `amenazas`. Sin este corte, el
    recalculo de confianza de cada corrida escribiria una fila por ciclo."""
    event_id = _crear_evento(cursor, confianza=0.70)
    _envejecer(cursor, event_id, horas=3)
    cursor.execute("UPDATE events SET confianza = 0.73 WHERE id = %s", (event_id,))
    assert len(_revisiones(cursor, event_id)) == 1

    cursor.execute("UPDATE events SET confianza = 0.85 WHERE id = %s", (event_id,))
    filas = _revisiones(cursor, event_id)
    assert len(filas) == 2
    assert filas[-1]["campos_cambiados"] == ["confianza"]


def test_los_campos_de_nuestro_reloj_no_generan_revision(cursor):
    """`ultima_actualizacion` se mueve en CADA corrida que reconfirma lo mismo.
    Si contara como cambio habria una revision por ciclo: exactamente los
    millones de filas sin informacion que esta tabla existe para no tener."""
    event_id = _crear_evento(cursor)
    _envejecer(cursor, event_id, horas=3)
    cursor.execute(
        """
        UPDATE events
           SET ultima_actualizacion = now(),
               resumen = 'otra descripcion mas larga de la misma cosa',
               localidad = 'Roldan',
               corredores = ARRAY['c1']
         WHERE id = %s
        """,
        (event_id,),
    )
    assert len(_revisiones(cursor, event_id)) == 1


# --------------------------------------------------------------------------
# reproceso: la trampa
# --------------------------------------------------------------------------


def test_un_reproceso_sin_cambios_no_deja_ninguna_revision(cursor):
    """Un reproceso no es un cambio del hecho en el mundo: es que volvimos a
    leer el mismo documento. Ni siquiera late."""
    event_id = _crear_evento(cursor)
    _envejecer(cursor, event_id, horas=72)  # con latido de 24 h ya vencido

    marcar_contexto(cursor, motivo="reproceso")
    for _ in range(2):
        cursor.execute(
            "UPDATE events SET ultima_actualizacion = now() WHERE id = %s",
            (event_id,),
        )
    assert len(_revisiones(cursor, event_id)) == 1


def test_un_reproceso_que_cambia_valores_queda_marcado(cursor):
    """Nuestro conocimiento cambio (cambio el extractor), el mundo no. Se
    registra —perderlo seria peor— pero con `motivo = reproceso`, para que un
    backtest de cambios reales lo pueda filtrar."""
    event_id = _crear_evento(cursor, severidad="media")
    _envejecer(cursor, event_id, horas=3)

    marcar_contexto(cursor, motivo="reproceso")
    cursor.execute(
        "UPDATE events SET severidad = 'alta' WHERE id = %s", (event_id,)
    )
    filas = _revisiones(cursor, event_id)
    assert len(filas) == 2
    assert filas[-1]["motivo"] == "reproceso"
    assert filas[-1]["campos_cambiados"] == ["severidad"]


def test_la_revision_anota_que_corrida_la_provoco(cursor):
    """`ejecutar_fuente` marca el `run_id` antes de consolidar. Sin eso no se
    puede volver de una revision a la corrida (y de ahi al documento crudo)
    que la origino."""
    cursor.execute(
        "INSERT INTO ingestion_runs (source_id, dry_run) "
        "SELECT id, true FROM sources ORDER BY id LIMIT 1 RETURNING id"
    )
    run_id = cursor.fetchone()["id"]

    event_id = _crear_evento(cursor, severidad="media")
    _envejecer(cursor, event_id, horas=3)
    marcar_contexto(cursor, run_id=run_id)
    cursor.execute("UPDATE events SET severidad = 'alta' WHERE id = %s", (event_id,))

    assert _revisiones(cursor, event_id)[-1]["ingestion_run_id"] == run_id


def test_el_contexto_es_local_a_la_transaccion(cursor):
    """La conexion se reusa entre documentos: si la marca de `reproceso` no
    muriera con la transaccion contaminaria las corridas siguientes."""
    cursor.execute("SELECT current_setting('observatorio.revision_motivo', true) AS v")
    assert not cursor.fetchone()["v"]
    marcar_contexto(cursor, motivo="reproceso")
    cursor.execute("SELECT current_setting('observatorio.revision_motivo', true) AS v")
    assert cursor.fetchone()["v"] == "reproceso"


# --------------------------------------------------------------------------
# latido
# --------------------------------------------------------------------------


def test_el_latido_deja_constancia_de_que_seguia_igual(cursor):
    """Igual que en `amenazas`: sin latido, el silencio es ambiguo entre "no
    cambio" y "nadie lo volvio a mirar"."""
    event_id = _crear_evento(cursor)
    _envejecer(cursor, event_id, horas=25)
    cursor.execute(
        "UPDATE events SET ultima_actualizacion = now() WHERE id = %s", (event_id,)
    )
    filas = _revisiones(cursor, event_id)
    assert len(filas) == 2
    assert filas[-1]["motivo"] == "latido"
    assert filas[-1]["campos_cambiados"] == []
    assert filas[0]["conocido_hasta"] == filas[1]["conocido_desde"]


def test_antes_del_latido_no_se_escribe_nada(cursor):
    event_id = _crear_evento(cursor)
    _envejecer(cursor, event_id, horas=23)
    cursor.execute(
        "UPDATE events SET ultima_actualizacion = now() WHERE id = %s", (event_id,)
    )
    assert len(_revisiones(cursor, event_id)) == 1


# --------------------------------------------------------------------------
# la invariante, garantizada por la base y no por el codigo
# --------------------------------------------------------------------------


def test_la_base_rechaza_dos_revisiones_solapadas(cursor):
    event_id = _crear_evento(cursor)
    with pytest.raises(psycopg.errors.ExclusionViolation):
        cursor.execute(
            """
            INSERT INTO event_revisiones (
                event_id, conocido_desde, motivo, tipo, estado,
                naturaleza_ventana, confianza, cantidad_fuentes,
                primera_vez_visto, ultima_actualizacion)
            VALUES (%s, now() + interval '1 hour', 'cambio', 'corte_total',
                    'activo', 'desconocida', 0.5, 1, now(), now())
            """,
            (event_id,),
        )


def test_la_base_rechaza_una_ventana_al_reves(cursor):
    event_id = _crear_evento(cursor)
    with pytest.raises(psycopg.errors.CheckViolation):
        cursor.execute(
            """
            UPDATE event_revisiones
               SET conocido_hasta = conocido_desde - interval '1 hour'
             WHERE event_id = %s
            """,
            (event_id,),
        )


def test_ninguna_cadena_tiene_huecos_ni_solapes(cursor):
    """Sobre TODOS los eventos de la base, no sobre los del test."""
    assert verificar_continuidad(cursor) == []


def test_todo_evento_tiene_al_menos_una_revision(cursor):
    cursor.execute(
        """
        SELECT count(*) AS n FROM events e
         WHERE NOT EXISTS (
            SELECT 1 FROM event_revisiones r WHERE r.event_id = e.id)
        """
    )
    assert cursor.fetchone()["n"] == 0
