"""Afirmar (y corregir) que el catalogo de `impactos` esta completo para un periodo.

QUE PROBLEMA RESUELVE ESTE MODULO, Y QUE NO RESUELVE
======================================================
`afirmaciones_completitud` (migracion 061) nace vacia a proposito: nadie puede
inferir de los datos que el catalogo de verdad de campo esta completo, y el
backtest (`core/backtest.py:completitud_afirmada`, `core/backtest.py:71-86`) lo
bloquea con `completitud_del_corpus_no_afirmada` mientras no haya una fila
HUMANA que cubra ENTERA la ventana pedida. Hasta esta migracion, los unicos
`INSERT` de todo el repositorio estaban en los tests.

Este modulo NO decide si el catalogo esta completo. Eso lo decide una persona
mirando los datos por fuera del sistema (partes de prensa, llamados, lo que
haga falta) y lo que este modulo hace es dejar esa decision escrita de forma
que `completitud_afirmada` la pueda leer, y que quede auditable si despues
resulta que la persona se equivoco.

`completitud_afirmada` NO se toca ni se reimplementa aca: este modulo solo
escribe filas para que ESA funcion (la unica fuente de verdad sobre que
desbloquea al backtest) las lea.

EL ALCANCE ES GEOGRAFICO, NO POR FENOMENO
==========================================
La columna `alcance` (migracion 061) admite `'global'`, `'corredor:<clave>'` o
`'tramo:<id>'`. Es lo unico que la tabla admite acotar. Un operador que revise
"cortes de ruta" pero no sepa nada de pasos fronterizos NO tiene forma de
expresar esa frontera aca: no hay alcance por TIPO DE HECHO, solo por
geografia. Si el catalogo no esta completo para un tipo de fenomeno, la unica
afirmacion honesta es `completo=False` (o no afirmar nada), nunca inventar un
alcance que la tabla no ofrece.

Y TODAVIA MAS IMPORTANTE: `completitud_afirmada` (`backtest.py:556-567`) hoy
SOLO lee filas con `alcance = 'global'`, hardcodeado. Una afirmacion con
`alcance='corredor:c1'` es una fila legitima y auditable, pero **no desbloquea
ningun backtest todavia** porque nadie la consume asi. `afirmar()` deja pasar
alcances no-globales (la tabla los admite y puede haber un consumidor futuro),
pero devuelve `consumida_hoy=False` para que quien firme sepa que, con el
codigo de hoy, esa fila no mueve una sola metrica.

LA REVOCACION: SE AGREGA UNA FILA NUEVA, NUNCA SE BORRA NI SE PISA LA VIEJA
=============================================================================
Una afirmacion firmada que resulto falsa no se puede borrar sin dejar rastro:
`backtest_corridas` ya pudo haber guardado corridas con `calculable=true` que
dependian de ella (`backtest.py:84-86`, "la serie de intentos fallidos es lo
que despues muestra a partir de que semana los numeros empezaron a
significar algo" — lo mismo vale para los que SI calcularon apoyados en una
firma que despues se cae).

Se evaluaron tres formas, mirando como el proyecto resolvio el mismo problema
en otro lado:

  * "Se marca revocada" (un booleano/columna que UPDATE-ea la fila vieja) —
    descartado. Es exactamente lo que la migracion 053 evito para `events`:
    mutar en el lugar borra la respuesta a "que decia el sistema en el momento
    T". Si `corregir()` hiciera UPDATE, una corrida de backtest ya guardada en
    `backtest_corridas` que se apoyo en la version anterior quedaria
    describiendo una fila que ya no dice lo que decia cuando se uso.

  * "Se versiona" (una columna de numero de version) — descartado. No hay
    precedente de eso en el proyecto (ni `event_revisiones` ni
    `alertas.expira_en` usan un contador), y agregaria una nocion nueva
    (que numero le toca a la proxima) sin resolver nada que el orden temporal
    ya resuelve.

  * "Se deja y se agrega otra" — la eleccion. Es el patron de
    `event_revisiones` (nunca se pisa una revision vieja, la vigente es la mas
    reciente que aplica en el instante consultado) y de `alertas.expira_en`
    ("expirar NO es borrar ni ocultar... la fila queda, el historico sigue
    accesible", `070_alertas_expira_en.sql:45-49`). Y ademas es GRATIS aca:
    `completitud_afirmada` ya hace
        `ORDER BY afirmado_en DESC LIMIT 1`
    sobre las filas `alcance='global'` que CUBREN la ventana pedida. Una fila
    nueva con `afirmado_en` mas reciente que cubra AL MENOS la misma ventana
    gana automaticamente sobre la vieja, sin que `completitud_afirmada` tenga
    que saber que existe el concepto "correccion". Por eso `corregir()` exige
    que la ventana nueva sea un SUPERCONJUNTO de la que se esta corrigiendo:
    si la achicara, cualquier corrida de backtest que pida una ventana dentro
    de la vieja pero fuera de la nueva seguiria leyendo la afirmacion
    equivocada, y la "revocacion" habria sido una revocacion a medias sin que
    nadie lo notara.

No se agrego ninguna columna ni migracion para esto: no hace falta un FK
"corrige a" para que el mecanismo funcione (el orden temporal + la cobertura
ya alcanzan), y agregar una columna solo para que la referencia sea
estructurada en vez de texto se evaluo y se descarto — a diferencia de
`amenaza_evidencia.calibracion` o `amenazas.composicion` (061), que necesitan
CHECK porque el CODIGO los cuenta y agrupa, nada en el pipeline lee ni agrupa
por que una afirmacion corrige a otra: es informacion para una persona
auditando a mano, y la migracion 061 ya dejo `nota` como texto libre
justamente para eso ("Como lo verifico. Es lo que hace auditable la
afirmacion."). `corregir()` sigue esa convencion: escribe en `nota` una
referencia legible (`Corrige afirmacion #<id> ...`) y no inventa una columna
que nadie mas necesita.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

# Mismo vocabulario que el comentario de la migracion 061
# (`afirmaciones_completitud.alcance`): 'global' | 'corredor:<clave>' |
# 'tramo:<id>'. No hay alcance por tipo de fenomeno — ver docstring del modulo.
ALCANCE_GLOBAL = "global"
_RE_ALCANCE_CORREDOR = re.compile(r"^corredor:([a-z0-9_]+)$")
_RE_ALCANCE_TRAMO = re.compile(r"^tramo:(\d+)$")

# Mismo vocabulario que el CHECK `afirmaciones_firmante_humano` de la
# migracion 061 (`db/migrations/061_procedencia_y_completitud.sql:173-176`).
# Se repite aca SOLO para poder devolver un error legible desde Python antes
# de golpear la base; el CHECK de la base es la unica fuente de verdad y sigue
# vigente pase lo que pase con esta lista (si divergen, la base gana y
# `test_completitud.py` lo comprueba insertando directo).
_FIRMANTES_PROHIBIDOS = {
    "sistema", "automatico", "automático", "motor", "backtest",
    "cron", "scheduler", "n/a", "na", "-", "null", "none",
}


class CompletitudError(ValueError):
    """Un pedido de afirmar/corregir completitud que no se puede hacer tal cual.

    Subclase de `ValueError` (no una excepcion nueva sin relacion) para que
    `except ValueError` siga capturandola en cualquier lugar del proyecto que
    ya maneje los errores de validacion asi (ver `core/alertas.responder`).
    """


def _validar_firmante(afirmado_por: str) -> str:
    limpio = (afirmado_por or "").strip()
    if not limpio:
        raise CompletitudError(
            "afirmado_por no puede estar vacio: sin nombre no hay asercion, "
            "hay un valor por defecto disfrazado (mismo motivo que el CHECK "
            "`afirmaciones_firmante_no_vacio` de la migracion 061)"
        )
    if limpio.lower() in _FIRMANTES_PROHIBIDOS:
        raise CompletitudError(
            f"'{afirmado_por}' es un firmante generico prohibido: el sistema "
            "no puede afirmar su propia completitud (CHECK "
            "`afirmaciones_firmante_humano`, migracion 061). Poné el nombre de "
            "la persona que salio a verificar."
        )
    return limpio


def _validar_ventana(desde: datetime, hasta: datetime) -> None:
    if hasta <= desde:
        raise CompletitudError(
            f"la ventana esta vacia o invertida: desde={desde.isoformat()} "
            f"hasta={hasta.isoformat()} (CHECK `afirmaciones_ventana_ordenada`)"
        )


def _validar_metodo(metodo: str | None) -> str:
    # La migracion 061 deja `metodo` NULLABLE, pero es la unica columna que
    # dice COMO se verifico -- sin ella la fila es "alguien tipeo que si" y
    # el comentario de la propia migracion la llama "lo que hace auditable la
    # afirmacion". Se exige aca (en el codigo que la escribe), no en la base,
    # para no romper compatibilidad con filas viejas o con inserts directos
    # que la migracion ya permite.
    limpio = (metodo or "").strip()
    if not limpio:
        raise CompletitudError(
            "metodo no puede estar vacio: decí CÓMO se verificó (partes de "
            "prensa cruzados a mano, llamado a la concesionaria, recorrido "
            "propio...). Sin eso la afirmación no es auditable, solo es una "
            "firma."
        )
    return limpio


def validar_alcance(cur, alcance: str) -> None:
    """Valida el FORMATO y, si aplica, la EXISTENCIA del alcance.

    No hay alcance por tipo de fenomeno (ver docstring del modulo): solo
    `global`, `corredor:<clave>` (contra la tabla `corredores`) o
    `tramo:<id>` (contra `red_vial`). Tira `CompletitudError` con un mensaje
    que explica la limitacion en vez de la que Postgres tiraria por su cuenta
    (la tabla no tiene CHECK sobre el CONTENIDO de `alcance`, solo el tipo).
    """
    if alcance == ALCANCE_GLOBAL:
        return
    m = _RE_ALCANCE_CORREDOR.match(alcance)
    if m:
        cur.execute("SELECT 1 FROM corredores WHERE id = %s", (m.group(1),))
        if cur.fetchone() is None:
            raise CompletitudError(
                f"no existe el corredor '{m.group(1)}' en `corredores` "
                "(cli.py corredores sync lo carga desde corredores.yaml)"
            )
        return
    m = _RE_ALCANCE_TRAMO.match(alcance)
    if m:
        cur.execute("SELECT 1 FROM red_vial WHERE id = %s", (int(m.group(1)),))
        if cur.fetchone() is None:
            raise CompletitudError(f"no existe el tramo {m.group(1)} en `red_vial`")
        return
    raise CompletitudError(
        f"alcance invalido: {alcance!r}. Tiene que ser 'global', "
        "'corredor:<clave>' o 'tramo:<id>' -- ese es TODO el vocabulario que "
        "la tabla admite (migracion 061). No hay alcance por tipo de "
        "fenomeno: si solo revisaste cortes de ruta y no pasos fronterizos, "
        "no hay forma de acotar eso aca. Afirmá completo=False, o restringí "
        "el alcance geografico a donde de verdad miraste y dejá el resto "
        "escrito en --nota."
    )


def afirmar(
    cur,
    *,
    desde: datetime,
    hasta: datetime,
    completo: bool,
    afirmado_por: str,
    metodo: str,
    alcance: str = ALCANCE_GLOBAL,
    nota: str | None = None,
) -> dict:
    """Inserta UNA fila en `afirmaciones_completitud`. Nunca actualiza ninguna.

    Todos los parametros que definen QUE se esta afirmando son keyword-only y
    sin default salvo `alcance` (que default a `global`, el unico alcance que
    `completitud_afirmada` consume hoy): la firma de esta funcion Python puede
    tener defaults razonables porque llamarla ya es una decision deliberada de
    quien escribe el codigo, pero el subcomando de CLI que la envuelve NO debe
    poner ningun default en `--desde`/`--hasta`/`--completo`/`--afirmado-por`
    (ver el patch de `cli.py`): ahi la firma tiene que ser un acto explicito
    cada vez.

    Devuelve la fila insertada más `consumida_hoy`: si `alcance != 'global'`,
    la fila es legitima pero `completitud_afirmada` no la va a leer con el
    codigo de hoy (esa funcion filtra `WHERE alcance = 'global'` a fuego), asi
    que se avisa en el resultado en vez de fallar en silencio.

    IMPORTANTE sobre `afirmado_en`: se fija EXPLICITAMENTE con el reloj de
    Python (`datetime.now`) en vez de dejarselo al default `now()` de la
    columna. Dentro de UNA misma transaccion Postgres, `now()` queda
    congelado en el instante en que la transaccion arranco (es
    `transaction_timestamp()`, no `clock_timestamp()`), asi que dos INSERT en
    la misma transaccion -- por ejemplo, `corregir()` armando la fila nueva
    en el mismo `cur` con el que se leyo la original -- recibirian el MISMO
    `afirmado_en`. Y todo el mecanismo de "gana la mas reciente que cubre la
    ventana" (`completitud_afirmada`, `backtest.py:556-567`, y `esta_vigente`
    aca) depende de que "mas reciente" sea real y no un empate que Postgres
    resuelve en un orden arbitrario. Con el reloj de Python cada llamada a
    `afirmar()` -- incluida la que hace `corregir()` -- saca un timestamp
    estrictamente posterior a cualquier llamada anterior, este o no en la
    misma transaccion.
    """
    afirmado_por = _validar_firmante(afirmado_por)
    metodo = _validar_metodo(metodo)
    _validar_ventana(desde, hasta)
    validar_alcance(cur, alcance)
    afirmado_en = datetime.now(timezone.utc)

    cur.execute(
        """
        INSERT INTO afirmaciones_completitud
            (desde, hasta, alcance, completo, afirmado_por, afirmado_en, metodo, nota)
        VALUES (%(desde)s, %(hasta)s, %(alcance)s, %(completo)s,
                %(afirmado_por)s, %(afirmado_en)s, %(metodo)s, %(nota)s)
        RETURNING id, desde, hasta, alcance, completo, afirmado_por,
                  afirmado_en, metodo, nota
        """,
        {
            "desde": desde,
            "hasta": hasta,
            "alcance": alcance,
            "afirmado_en": afirmado_en,
            "completo": completo,
            "afirmado_por": afirmado_por,
            "metodo": metodo,
            "nota": nota,
        },
    )
    fila = dict(cur.fetchone())
    fila["consumida_hoy"] = alcance == ALCANCE_GLOBAL
    return fila


def obtener(cur, id_: int) -> dict | None:
    """Una afirmacion por id, tal cual quedo escrita (nunca se modifica)."""
    cur.execute(
        """
        SELECT id, desde, hasta, alcance, completo, afirmado_por, afirmado_en,
               metodo, nota
          FROM afirmaciones_completitud WHERE id = %s
        """,
        (id_,),
    )
    fila = cur.fetchone()
    return dict(fila) if fila else None


def listar(
    cur,
    *,
    alcance: str | None = None,
    limite: int = 50,
) -> list[dict]:
    """Todas las afirmaciones, de la mas nueva a la mas vieja. Append-only:
    esto incluye las que ya fueron corregidas por otra fila mas nueva -- son
    historia legitima y nunca se borran (mismo criterio que `alertas listar
    --incluir-expiradas` o `event_revisiones`)."""
    if alcance is not None:
        cur.execute(
            """
            SELECT id, desde, hasta, alcance, completo, afirmado_por,
                   afirmado_en, metodo, nota
              FROM afirmaciones_completitud
             WHERE alcance = %s
             ORDER BY afirmado_en DESC LIMIT %s
            """,
            (alcance, limite),
        )
    else:
        cur.execute(
            """
            SELECT id, desde, hasta, alcance, completo, afirmado_por,
                   afirmado_en, metodo, nota
              FROM afirmaciones_completitud
             ORDER BY afirmado_en DESC LIMIT %s
            """,
            (limite,),
        )
    return [dict(f) for f in cur.fetchall()]


def esta_vigente(cur, fila: dict) -> bool | None:
    """¿Esta fila es, HOY, la que `completitud_afirmada` devolveria para su
    propia ventana? `None` si no se puede saber.

    Llama a `core.backtest.completitud_afirmada` en vez de reimplementar su
    logica de cobertura + recencia -- es la unica fuente de verdad sobre que
    desbloquea al backtest y este modulo no puede tener una segunda version
    que se le desalinee.

    Solo tiene sentido para `alcance='global'`: es el UNICO alcance que esa
    funcion lee hoy (ver docstring del modulo). Para `corredor:*` o
    `tramo:*` no hay ningun consumidor que resuelva "esta fila gana", asi
    que inventar una respuesta seria peor que decir `None`.

    La comparacion es por `afirmado_en` exacto (no hay `id` en lo que
    devuelve `completitud_afirmada`): dos filas de una misma corrida
    difieren en microsegundos, así que alcanza en la práctica.
    """
    if fila["alcance"] != ALCANCE_GLOBAL:
        return None
    from core.backtest import completitud_afirmada

    actual = completitud_afirmada(cur, fila["desde"], fila["hasta"])
    return bool(actual["afirmada"] and actual["afirmado_en"] == fila["afirmado_en"])


def corregir(
    cur,
    *,
    corrige_id: int,
    completo: bool,
    afirmado_por: str,
    metodo: str,
    nota: str,
    desde: datetime | None = None,
    hasta: datetime | None = None,
    alcance: str | None = None,
) -> dict:
    """Revoca o corrige la afirmacion `corrige_id` agregando OTRA fila.

    Nunca hace UPDATE ni DELETE sobre la fila vieja (ver docstring del
    modulo: es el mismo criterio que `event_revisiones` y
    `alertas.expira_en`). La fila nueva hereda ventana y alcance de la
    original salvo que se pidan explicitamente otros, y **no se permite
    achicar la ventana**: `desde` tiene que ser <= la original y `hasta` >=
    la original, o la correccion seria parcial y la afirmacion equivocada
    seguiria ganando para la parte de la ventana que la correccion dejo
    afuera.

    `nota` es OBLIGATORIA aca (a diferencia de `afirmar`, donde es opcional):
    una correccion sin motivo escrito no es distinguible de un capricho, y es
    exactamente el caso en el que mas hace falta poder auditar despues por
    que se revoco algo de lo que otras corridas de backtest ya dependian.
    """
    original = obtener(cur, corrige_id)
    if original is None:
        raise CompletitudError(f"no existe la afirmacion #{corrige_id}")

    desde = desde if desde is not None else original["desde"]
    hasta = hasta if hasta is not None else original["hasta"]
    alcance = alcance if alcance is not None else original["alcance"]

    if desde > original["desde"] or hasta < original["hasta"]:
        raise CompletitudError(
            f"la correccion tiene que cubrir AL MENOS la ventana de la "
            f"afirmacion #{corrige_id} "
            f"({original['desde'].isoformat()} .. {original['hasta'].isoformat()}); "
            f"pediste {desde.isoformat()} .. {hasta.isoformat()}, que es mas "
            "chica. Con una ventana mas chica la afirmacion vieja sigue "
            "ganando para la parte que la correccion no cubre, y la "
            "revocacion queda a medias sin que nadie lo note."
        )

    motivo = (nota or "").strip()
    if not motivo:
        raise CompletitudError(
            "una correccion sin --nota no deja rastro de POR QUE se revoca; "
            "escribi que se encontro"
        )

    nota_final = (
        f"Corrige afirmacion #{corrige_id} "
        f"({original['afirmado_por']}, {original['afirmado_en'].isoformat()}, "
        f"completo={original['completo']}): {motivo}"
    )

    return afirmar(
        cur,
        desde=desde,
        hasta=hasta,
        alcance=alcance,
        completo=completo,
        afirmado_por=afirmado_por,
        metodo=metodo,
        nota=nota_final,
    )
