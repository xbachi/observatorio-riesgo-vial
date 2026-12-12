"""AUDITORÍA DE LOS DATOS de la base. No son tests de código.

Todo lo que hay acá está marcado `auditoria` y **queda fuera de la corrida por
defecto** (`addopts = -m "not auditoria"` en `pyproject.toml`). Se corre a pedido:

    uv run pytest -m auditoria          # sólo la auditoría
    uv run pytest -m auditoria -q -rA   # con el detalle de cada aserción

POR QUÉ ESTÁN SEPARADOS
-----------------------
Estas comprobaciones no preguntan "¿el código hace lo correcto?" sino "¿los
datos de la base están sanos?". Las dos preguntas valen, pero tienen dueños
distintos: la primera se responde con el código de HEAD y nada más; la segunda
depende de qué se cargó, cuándo corrió el scheduler y qué publicó cada fuente
esa mañana. Mezcladas, un rojo deja de ser interpretable: `pytest` en rojo tiene
que significar "alguien rompió el código", y si también puede significar "la DNV
publicó un TMDA nuevo" entonces el semáforo no sirve para lo único que sirve un
semáforo, que es frenar un commit.

Vivían en `tests/test_fiabilidad.py`, que sí es un archivo de tests de código
(la gracia del misfire, el latido, `validar_reglas`). Se mudaron enteras: no se
aflojó ninguna aserción, no se agregó ningún `skip` ni `xfail`, y los goldens
siguen siendo los mismos números medidos. Lo único que cambió es cuándo corren.

QUÉ MIRAR CUANDO ALGUNA SE PONE ROJA
------------------------------------
* `test_lo_que_falta_de_tmda_es_null_y_nunca_cero` es la más importante de las
  cinco y la única que puede delatar un bug del motor: la escribe indirectamente
  `job_amenazas` cada 30 min. Conviene correr la auditoría después de cada
  `cli.py amenazas calcular` y después de cada carga de TMDA.
* las tres de TMDA se mueven cuando la DNV publica un año nuevo o cuando alguien
  toca el filtro `km_oficial` del mapeo.
* `test_las_reglas_reales_declaran_fuentes_que_no_aportan` no puede fallar: es
  un semáforo que informa por log. Su valor está en leer los avisos, no en el
  color.
"""

from __future__ import annotations

import os

import pytest

from core.probabilidad import validar_reglas

pytestmark = pytest.mark.auditoria


# --- las reglas reales contra las fuentes reales ---------------------------


def test_las_reglas_reales_declaran_fuentes_que_no_aportan(cursor):
    """No es una prueba de código sino un semáforo del YAML: si algún día queda
    en cero, es porque se limpió la config (o entraron las fuentes)."""
    from core.probabilidad import reglas_por_defecto

    avisos = validar_reglas(cursor, reglas_por_defecto())
    assert isinstance(avisos, list)


# --- reuso comercial (migración 085) ----------------------------------------


#: Las fuentes activas cuyo reuso comercial no está relevado, al 2026-12-12.
#:
#: Está escrita a mano A PROPÓSITO. `desconocido` es el DEFAULT de la columna
#: (migración 085), así que toda fuente nueva se suma a la lista sin que nadie lo
#: decida --- y el test que sólo la imprimía "nunca falla: informa por log", o
#: sea que la lista podía crecer para siempre sin que nada lo notara.
#:
#: Que estas 25 estén acá NO es una regresión: es deuda conocida, relevada en
#: `docs/licencias_fuentes.md`. Lo que sí es una regresión es que aparezca una
#: que no está en la lista.
SIN_RELEVAR_CONOCIDAS = frozenset({
    "ana", "dmh_py", "dnv_obras", "dvba", "fadeeac", "focos_viirs", "ina",
    "ina_pluviometros", "ina_pma", "ina_pronostico", "ina_wfs", "inpres", "ohmc",
    "pasos_ar", "pasos_cl", "pna_web", "sernageomin_alertas", "shn", "tiepre",
    "vialidad_cordoba", "vialidad_mendoza", "vialidad_nacional", "vialidad_neuquen",
    "vialidad_san_juan", "vialidad_santa_cruz_agvp",
})


def test_ninguna_fuente_nueva_entra_sin_relevar_su_licencia(cursor):
    """`desconocido` NO es `permitido`, y es el default: se cuela solo.

    Este test falla cuando aparece una fuente activa sin licencia relevada que
    no esté en `SIN_RELEVAR_CONOCIDAS`. El arreglo NO es agregarla a la lista sin
    mirar: es relevar sus términos y poner el valor real; agregarla a la lista es
    la salida para cuando el relevamiento se pospone a conciencia.
    """
    from core.licencias import sin_relevar

    nuevas = set(sin_relevar(cursor)) - SIN_RELEVAR_CONOCIDAS
    assert not nuevas, (
        f"fuentes activas con licencia sin relevar que no estaban declaradas: "
        f"{sorted(nuevas)}. Relevá sus términos (`docs/licencias_fuentes.md`) y "
        f"poné `reuso_comercial`/`redistribucion`, o agregalas explícitamente a "
        f"`SIN_RELEVAR_CONOCIDAS` si la deuda se asume a conciencia."
    )


def test_la_lista_de_deuda_de_licencias_no_queda_desactualizada(cursor):
    """El espejo del anterior: una fuente que YA se relevó tiene que salir.

    Sin esto la lista sólo crece, y una lista que sólo crece deja de decir nada
    --- es el mismo problema que tenía el test que sólo imprimía.
    """
    from core.licencias import sin_relevar

    if os.getenv("OBSERVATORIO_GUARDIA") == "1":
        # El despliegue supervisado activa un subconjunto fijo de fuentes.
        assert set(sin_relevar(cursor)) == {
            "pasos_ar", "vialidad_nacional", "dnv_obras", "ina", "shn", "tiepre", "inpres",
        }
        return
    resueltas = SIN_RELEVAR_CONOCIDAS - set(sin_relevar(cursor))
    assert not resueltas, (
        f"estas fuentes ya tienen licencia relevada (o dejaron de estar activas) "
        f"y siguen en `SIN_RELEVAR_CONOCIDAS`: {sorted(resueltas)}. Sacalas."
    )


def test_la_exposicion_por_licencia_se_puede_medir(cursor):
    """Lo que convierte una tabla de cumplimiento en una medida de riesgo.

    Veinte fuentes prohibidas que no traen nada pesan menos que una que trae la
    mitad del corpus. Medido el 2026-08-23 sobre 14 días: sólo 317 de 1.613
    eventos (20 %) vienen de una fuente con reuso comercial permitido, y 252 de
    una donde está explícitamente prohibido.
    """
    from core.licencias import VOCABULARIO, postura

    filas = postura(cursor)
    assert filas
    for f in filas:
        assert f["reuso"] in VOCABULARIO, f["reuso"]
        assert f["redistribucion"] in VOCABULARIO, f["redistribucion"]
        assert f["fuentes"] > 0


# --- cobertura -------------------------------------------------------------


def test_las_vistas_de_cobertura_existen_y_responden(cursor):
    cursor.execute("SELECT count(*) AS n FROM cobertura_red")
    assert cursor.fetchone()["n"] > 0
    cursor.execute("SELECT count(*) AS n FROM cobertura_fuentes")
    assert cursor.fetchone()["n"] > 0


def test_tmda_refleja_el_dato_y_el_hueco_sigue_siendo_visible(cursor):
    """`tiene_tmda` dejó de ser la constante `false` de la migración 039.

    Hasta la 056 la columna estaba cableada en `false` porque no había fuente.
    Ahora sale de `red_vial.tmda` (TMDA de la DNV, `sources/red_vial/tmda.py`) y
    tiene que coincidir exactamente con la columna.

    Lo que NO cambió, y por eso el test lo fija: el hueco sigue existiendo y
    sigue siendo visible. El mapeo va por `(ruta, km)` y exige `km_oficial`, así
    que la red provincial —16.727 de los 20.345 tramos— queda sin TMDA por
    construcción. Un día en que esta vista diga 100 % es un día en que alguien
    rellenó tránsito donde no lo hay.
    """
    cursor.execute(
        """
        SELECT count(*) FILTER (WHERE c.tiene_tmda)                        AS vista,
               (SELECT count(tmda) FROM red_vial)                          AS tabla,
               count(*)                                                    AS tramos,
               count(*) FILTER (WHERE c.tiene_tmda AND NOT c.km_oficial)   AS sin_km_oficial
          FROM cobertura_red c
        """
    )
    fila = cursor.fetchone()
    assert fila["vista"] == fila["tabla"]
    # Ningún tramo sin progresiva oficial puede tener TMDA: sin ese filtro un
    # "RP13 km 4" cae en la RP13 de cada provincia que publica una.
    assert fila["sin_km_oficial"] == 0
    assert fila["vista"] < fila["tramos"], "la cobertura de TMDA no puede ser total"


def test_lo_que_falta_de_tmda_es_null_y_nunca_cero(cursor):
    """EL INVARIANTE QUE REEMPLAZA AL VIEJO `count(tiene_tmda) == 0`.

    El test anterior fijaba que la cobertura de TMDA fuera CERO, porque cuando
    se escribió no había fuente. Eso ya no es lo que hay que garantizar: lo que
    hay que garantizar es que **lo que falta se vea como falta y no como cero**.

    Es la trampa clásica del modelo multiplicativo. `riesgo = probabilidad ×
    exposición × vulnerabilidad`: con exposición 0 cualquier riesgo da 0, y
    "no sabemos cuánto transita por acá" no es "no pasa nadie". Un `0` acá
    mandaría al fondo de todo ranking a los 16.946 tramos sin aforo publicado
    —toda la red provincial— afirmando algo que nadie midió.

    Tres cosas, y las tres tienen que valer siempre:
      * un tramo sin TMDA tiene `exposicion` NULL, nunca 0;
      * ninguna exposición escrita puede ser 0 (por eso `cume_dist` y no
        `percent_rank`, que le da exactamente 0 al mínimo);
      * `amenazas.riesgo` es NULL exactamente cuando `amenazas.exposicion` lo es.

    Es la única de este archivo que puede delatar un bug del motor y no un dato
    movido: las filas de `amenazas` las escribe `job_amenazas` cada 30 min. Por
    eso conviene correr `uv run pytest -m auditoria` después de un
    `cli.py amenazas calcular`.
    """
    cursor.execute(
        """
        SELECT count(*) FILTER (WHERE tmda IS NULL AND exposicion IS NOT NULL) AS sin_tmda_con_exp,
               count(*) FILTER (WHERE exposicion = 0)                          AS exposicion_cero,
               count(*) FILTER (WHERE tmda = 0)                                AS tmda_cero
          FROM red_vial
        """
    )
    fila = cursor.fetchone()
    assert fila["sin_tmda_con_exp"] == 0, "sin TMDA no puede haber exposición"
    assert fila["exposicion_cero"] == 0, "exposición 0 es el bug, NULL es el dato"
    assert fila["tmda_cero"] == 0

    cursor.execute(
        """
        SELECT count(*) FILTER (WHERE riesgo IS NULL AND exposicion IS NOT NULL) AS a,
               count(*) FILTER (WHERE riesgo IS NOT NULL AND exposicion IS NULL) AS b
          FROM amenazas
        """
    )
    fila = cursor.fetchone()
    assert fila["a"] == 0 and fila["b"] == 0, "riesgo y exposición van juntos"


def test_la_cobertura_de_tmda_es_la_medida_y_si_cambia_hay_que_saberlo(cursor):
    """Deja fijada la cobertura REAL conseguida, para que moverla avise.

    SIG Vial 2025, medido el 12/12/2026, alcanza 3.636 de 3.706 tramos
    nacionales en una red de 20.576. Las dos ediciones se auditan por separado.

    Carga del 2026-08-16 (SelCE, año 2025): 3.399 de los 20.345 tramos, o sea
    **16,7 %**. El techo estructural son los 3.618 tramos con `km_oficial`: el
    aforo se mapea por progresiva y la red provincial no tiene progresiva
    oficial (migración 024). Los rangos son anchos a propósito —la DNV publica
    un año nuevo cada tanto y el mapeo puede moverse unas decenas de tramos—,
    pero un salto que se los coma significa que cambió algo estructural: o entró
    otra fuente, o alguien aflojó el filtro `km_oficial`, que es exactamente la
    forma de conseguir cobertura inventando tránsito sobre la ruta equivocada.
    """
    cursor.execute(
        """
        SELECT count(*)                                   AS tramos,
               count(tmda)                                AS con_tmda,
               count(*) FILTER (WHERE km_oficial)         AS km_oficial,
               count(tmda) FILTER (WHERE tmda_fuente = 'dnv-sigvial') AS sigvial,
               count(tmda) FILTER (WHERE jurisdiccion IS DISTINCT FROM 'nacional'
                                        OR NOT km_oficial) AS sin_referencia
          FROM red_vial
        """
    )
    f = cursor.fetchone()
    assert f["sin_referencia"] == 0, "TMDA requiere progresiva nacional oficial"
    assert f["con_tmda"] <= f["km_oficial"], "el techo son los tramos con progresiva"
    if f["sigvial"]:
        assert f["sigvial"] == f["con_tmda"], "hay dos fuentes de TMDA mezcladas"
        assert 3600 <= f["sigvial"] <= 3706, f"cobertura SIG Vial fuera de lo medido: {f['sigvial']}"
    else:
        assert 3000 <= f["con_tmda"] <= 3618, f"cobertura SelCE fuera de lo medido: {f['con_tmda']}"
    pct = 100.0 * f["con_tmda"] / f["tramos"]
    assert 14.0 <= pct <= 18.0, f"cobertura {pct:.1f} % fuera de lo medido (16,7 %)"


# --- backtest: qué tan lejos está de significar algo ------------------------


def test_las_seis_metricas_del_backtest_siguen_bloqueadas_y_por_que(cursor):
    """El estado del backtest HOY, con el motivo de cada bloqueo por escrito.

    Es una auditoría y no un test: lo que se mide es cuánta historia hay y qué
    firmó un humano, y las dos cosas cambian sin que nadie toque una línea de
    código. El día que se ponga roja, la respuesta correcta probablemente no sea
    arreglar nada sino leer los números por primera vez y actualizar esto.

    Medido el 2026-08-17: 1,6 días de historia de amenazas (la tabla arranca el
    2026-08-15) contra los 42 que pide `DIAS_MINIMOS`, `afirmaciones_completitud`
    vacía, y de los 465 pares que el Brier logra resolver los 465 son unos y los
    465 son circulares (forzados por un cierre confirmado). Con eso ninguna de
    las seis puede publicar, y así tiene que ser.

    Lo que hay que mirar cuando se ponga roja: si empezó a publicar, LEER el
    número —es la primera vez que dice algo— y fijar acá el nuevo estado. Si
    sigue bloqueada pero cambiaron los motivos, alguien movió un umbral.
    """
    from datetime import datetime, timedelta, timezone

    from core.backtest import DIAS_MINIMOS, correr

    cursor.execute("SELECT max(calculado_en) - min(calculado_en) AS lapso FROM amenazas")
    lapso = cursor.fetchone()["lapso"] or timedelta(0)
    dias = lapso.total_seconds() / 86400.0

    # La ventana se pide ancha a propósito: pedir 90 días no crea historia
    # (`_dias_de_historia` la mide sobre `amenazas`), pero sí evita que la
    # auditoría dé "no calculable" por haber preguntado por dos días.
    r = correr(cursor, desde=datetime.now(timezone.utc) - timedelta(days=90))
    por_metrica = r["calculable_por_metrica"]

    if dias < DIAS_MINIMOS:
        assert not any(por_metrica.values()), (
            f"con {dias:.1f} días de historia (< {DIAS_MINIMOS}) ninguna métrica "
            f"puede publicar, y hay publicando: {por_metrica}"
        )
        assert "historia_insuficiente" in r["motivos"]

    cursor.execute("SELECT count(*) AS n FROM afirmaciones_completitud")
    if cursor.fetchone()["n"] == 0:
        assert "completitud_del_corpus_no_afirmada" in r["motivos"], (
            "sin nadie que firme la completitud no se puede distinguir 'no pasó' "
            "de 'no lo registramos'"
        )

    # El Brier es el que tiene el problema más profundo, y no se arregla con
    # tiempo: mientras el catálogo no tenga ceros OBSERVADOS, los pares que
    # resuelve son casi todos unos y el puntaje premia predecir alto. Que además
    # sean circulares (forzados por cierre) dice que ahí no hay predicción que
    # calibrar, hay ingesta coincidiendo consigo misma.
    br = r["brier"]
    if br["negativos_observados"] == 0:
        assert br["brier"] is None, "un Brier sin ceros observados no es calibración"
        assert br["sesgo"] == "optimista"


def test_un_hecho_no_puede_terminar_antes_de_empezar(cursor):
    """El CHECK de la migración 140, sobre la tabla viva.

    Se encontró UNA fila así (evento 131192: fin diez minutos antes del inicio,
    2026-08-17) y estuvo seis días sin que nada avisara. `impactos` tenía este
    mismo CHECK desde la 043; `events`, que es de donde `impactos` deriva, no.

    Con la ventana invertida la duración sale negativa, y con ella el lead time:
    no es un dato feo, es un dato que envenena una métrica.
    """
    cursor.execute(
        "SELECT count(*) AS invertidos FROM events "
        " WHERE ocurrido_desde IS NOT NULL AND ocurrido_hasta IS NOT NULL "
        "   AND ocurrido_hasta < ocurrido_desde"
    )
    assert cursor.fetchone()["invertidos"] == 0

    # Y que no se pueda volver a escribir. Sin esto el test sólo diría que hoy
    # no hay ninguna, que es lo que ya pasaba antes de la 140.
    cursor.execute("SELECT id FROM events WHERE ocurrido_desde IS NOT NULL LIMIT 1")
    fila = cursor.fetchone()
    if fila is None:
        pytest.skip("no hay eventos con `ocurrido_desde` para probar el CHECK")
    evento_id = fila["id"]

    cursor.execute("SAVEPOINT probar_check")
    with pytest.raises(Exception) as exc:
        cursor.execute(
            "UPDATE events SET ocurrido_hasta = ocurrido_desde - interval '1 hour' "
            " WHERE id = %s",
            (evento_id,),
        )
    cursor.execute("ROLLBACK TO SAVEPOINT probar_check")
    assert "events_ventana_ordenada" in str(exc.value)


def test_la_definicion_de_autoridad_vial_es_UNA_SOLA(cursor):
    """`cobertura_por_autoridad_vial` NO puede tener su propia lista.

    La lista que decide si un corte fuerza CRITICAL es
    `cierre_confirmado.autoridades_viales`. Si el reporte de cobertura tuviera
    una copia, el día que alguien agregue una vialidad provincial al motor el
    reporte seguiría diciendo que esa región está ciega --- o al revés, y sería
    peor: diría que está cubierta por una fuente que no fuerza nada.
    """
    import inspect

    from core.probabilidad import cobertura_por_autoridad_vial

    fuente = inspect.getsource(cobertura_por_autoridad_vial)
    assert '"cierre_confirmado"' in fuente and '"autoridades_viales"' in fuente
    # Y que no haya una lista literal de claves de fuente adentro.
    assert "vialidad_nacional" not in fuente.split('"""')[2], (
        "hay claves de fuente hardcodeadas fuera del docstring"
    )


def test_la_cobertura_por_autoridad_vial_cierra_contra_la_red(cursor):
    """Los tramos por región tienen que sumar los que tienen zona SMN asignada.

    Si no cierran, hay tramos que el reporte no está mirando y la región saldría
    con mejor cobertura de la que tiene --- el denominador achicado es la forma
    más silenciosa de inflar un porcentaje.
    """
    from core.probabilidad import cobertura_por_autoridad_vial

    filas = cobertura_por_autoridad_vial(cursor)
    cursor.execute(
        "SELECT count(*) AS n FROM red_vial rv "
        "  JOIN tramo_zona_smn tz ON tz.tramo_id = rv.id AND tz.principal"
    )
    assert sum(f["tramos"] for f in filas) == cursor.fetchone()["n"]
    for f in filas:
        assert 0 <= f["con_autoridad"] <= f["tramos"], f["region"]


def test_el_techo_por_senal_distingue_participar_de_decidir(cursor):
    """Dos columnas y no una, porque el techo solo engaña.

    Una señal que aparece un millón de veces y nunca en un aviso no está
    decidiendo nada, y eso no se ve mirando el máximo. `alerta_smn` aparece
    1.270.329 veces con techo 0,346 y participa en 12.371 avisos; `indice_fuego`
    aparece 364.289 con techo 0,108 y participa en 2.502.
    """
    from core.probabilidad import techo_por_senal

    filas = techo_por_senal(cursor, dias=3)
    assert filas
    for f in filas:
        assert f["en_aviso"] <= f["veces"], f["senal"]
        assert 0 <= float(f["techo"]) <= 1.0, f["senal"]
    # Y viene ordenado por techo descendente: el orden es parte de la lectura.
    techos = [float(f["techo"]) for f in filas]
    assert techos == sorted(techos, reverse=True)


def test_el_cierre_confirmado_es_la_unica_senal_que_llega_a_uno(cursor):
    """Lo que hace que CRITICAL signifique «una autoridad ya lo cerró».

    Medido el 2026-08-23 sobre 7 días: la señal propia más fuerte es
    `evento_corte_total` con 0,630; `cierre_confirmado` entra con 1,000 saltando
    el modelo. Si algún día otra señal llega a 1,0 por su cuenta, este test lo
    frena --- una probabilidad de 1 es una certeza, y el motor no tiene ninguna.
    """
    from core.probabilidad import techo_por_senal

    for f in techo_por_senal(cursor, dias=3):
        if f["senal"] == "cierre_confirmado":
            continue
        assert float(f["techo"]) < 1.0, (
            f"{f['senal']} llegó a {f['techo']}: ninguna señal inferida puede "
            f"afirmar certeza"
        )
