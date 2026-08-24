"""Carga histórica de nivel de río del INA (`niveles_rio`, `carga = 'historico'`).

Ver FUENTE.md para el contrato de la API y el presupuesto medido. Este módulo
es el hermano de `sources/reanalisis/carga.py`: mismo tipo de backfill manual,
misma marca anti-fuga, mismo criterio de presupuestar ANTES de bajar nada.

QUÉ HACE Y PARA QUÉ
===================
Reconstruye hacia atrás la serie de nivel de las estaciones argentinas que
tienen umbral oficial, para poder contestar una pregunta que el observatorio
hoy no puede contestar de ninguna manera:

    ¿cada cuánto el río supera, en ESTE punto, el nivel de alerta oficial?

Eso es una TASA BASE de inundación por punto de la red. Sin ella, "el Paraná
está a 4,80 m" no se puede convertir en una probabilidad: no se sabe si eso
pasa dos veces por siglo o dos veces por año.

POR QUÉ NO ES UNA `FuenteBase`
==============================
Igual que `reanalisis`: las fuentes del runner corren cada N minutos y traen la
novedad; esto trae el pasado, que no cambia. Es un backfill manual y por lo
mismo NO guarda `raw_documents`: la respuesta es determinista y reproducible con
un GET, guardarla duplicaría el costo en disco.

LA MARCA ANTI-FUGA
==================
`carga = 'historico'` -> `es_historico` (columna GENERADA) y
`emitido_en = now()`, o sea la hora de la CARGA, no la de la medición. Un
backtest honesto filtra `emitido_en <= momento de la decisión` y con eso estas
filas desaparecen solas de toda decisión anterior a hoy. Un `CHECK` de la
migración 047 impide que alguien afloje la convención: una fila histórica no
puede declarar que estuvo disponible dentro de los 7 días de haber sido medida.

Y no es una precaución de manual. La API lo muestra: la serie de San Fernando de
2015 viene con `timeupdate = 2022-11-14`. Lo que bajamos hoy es la serie
VALIDADA a posteriori, no lo que estaba en el cable en 2015. Sumado a que el
`nivel_alerta` contra el que la comparamos es el vigente HOY, cualquier medida
de anticipación calculada sobre estas filas sería falsa hacia arriba.

LA DECISIÓN QUE ACOTA EL DISCO: EL PICO DIARIO
==============================================
Por defecto NO se guarda la serie nativa completa sino UNA observación por
estación y por día: la de mayor nivel de ese día (hora local, ART).

  * No es un promedio ni un resumen inventado: cada fila guardada es una
    lectura REAL, con su instante real. La serie guardada es una subsecuencia
    de la serie original.
  * Para la pregunta que motiva la carga —¿cuántos días cruzó el umbral?— el
    pico diario es exacto: un día cruzó el umbral si y sólo si su máximo lo
    cruzó. Ninguna excedencia se pierde.
  * Lo que sí se pierde es la forma intradiaria de la onda (cuántas horas estuvo
    arriba, con qué pendiente subió). Para eso está la serie en vivo, que se
    guarda a resolución nativa de acá en adelante, y `--nativa` para rescatar
    una estación puntual.
  * Cuesta menos de la mitad del disco. Sobre las 92 estaciones y la ventana
    cargada (1996-2026): 1.619.148 filas nativas contra 741.724 picos diarios,
    o sea 2,2 veces menos. Sobre el rango completo del catalogo (1884-2026),
    2.745.889 contra 1.845.054: 1,5 veces menos, porque las series viejas ya
    son de una lectura diaria y ahi no hay nada que decimar.
"""

from __future__ import annotations

import csv
import io
import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

from .catalogo import URL_BASE, ErrorIna
from .fuente import (
    FORMATO,
    LIMITE_FILAS,
    REINTENTOS,
    TIMEOUT_S,
    _momento,
    nivel_plausible,
    prefijo_codigo,
)

log = logging.getLogger(__name__)

TZ_ART = ZoneInfo("America/Argentina/Buenos_Aires")

# El mismo número que el CHECK `niveles_rio_historico_sin_fuga` de la migración
# 047. Una fila histórica no puede declarar que estuvo disponible dentro de los
# 7 días de haber sido medida, así que la carga no puede llegar más acá que
# hoy - 7 días. No es una limitación: esa última semana la trae la fuente en
# vivo, con su `emitido_en` de verdad.
LAG_HISTORICO = timedelta(days=7)

# La serie más vieja del catálogo arranca en 1884 (Rosario, río Paraná).
PRIMER_DIA = date(1880, 1, 1)

# De a cuántos años se pide cada tramo. La API devolvió 127.579 filas (16,8 MB)
# en una sola respuesta sin quejarse, así que el corte no es del servidor: es
# para no tener 20 años de una estación de 15 minutos en memoria de una sola vez
# y para que un timeout no tire toda la estación.
ANIOS_POR_PEDIDO = 5

# Con qué se presupuesta el disco ANTES de bajar, que es la única defensa contra
# llenar el disco de la máquina. Medido con
# `pg_total_relation_size('niveles_rio') / count(*)` sobre las 714.950 filas ya
# cargadas, con los cinco índices: **276 bytes**. Se redondea a 340 (un 23 % de
# más) porque el presupuesto tiene que ser una cota SUPERIOR: errar por exceso
# hace que alguien cargue de menos, errar por defecto le llena el disco.
BYTES_POR_FILA = 340


# ---------------------------------------------------------------- presupuesto


@dataclass
class Presupuesto:
    estaciones: int = 0
    filas_nativas: int = 0
    filas: int = 0
    bytes_estimados: int = 0
    pedidos: int = 0

    def imprimir(self, prefijo: str = "") -> None:
        print(
            f"{prefijo}{self.estaciones} estaciones, {self.pedidos} pedidos, "
            f"{self.filas:,} filas (~{self.bytes_estimados / 1e6:.0f} MB en disco)"
            + (f"; a resolución nativa serían {self.filas_nativas:,}"
               if self.filas_nativas != self.filas else "")
        )


def _a_fecha(valor) -> date | None:
    if valor is None:
        return None
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    momento = _momento(str(valor))
    return momento.date() if momento else None


def presupuestar(
    estaciones: list[dict], desde: date, hasta: date, diaria: bool = True
) -> Presupuesto:
    """Cuenta filas y disco ANTES de bajar nada, con el rango declarado del catálogo.

    Es una estimación, no una promesa: prorratea `registros_declarados` sobre la
    parte del rango declarado que cae dentro de la ventana pedida, y —cuando la
    carga es de picos diarios— la topa en un registro por día. El catálogo puede
    mentir; lo que no puede es mentir por un orden de magnitud, que es la escala
    a la que sirve este número.
    """
    p = Presupuesto(estaciones=len(estaciones))
    for est in estaciones:
        registros = int(est.get("registros_declarados") or 0)
        r0 = _a_fecha(est.get("rango_desde"))
        r1 = _a_fecha(est.get("rango_hasta"))
        if not registros or not r0 or not r1 or r1 <= r0:
            continue
        a, b = max(r0, desde), min(r1, hasta)
        if b < a:
            continue
        dias_ventana = (b - a).days + 1
        dias_serie = (r1 - r0).days + 1
        nativas = registros * dias_ventana / dias_serie
        p.filas_nativas += int(nativas)
        p.filas += int(min(nativas, dias_ventana) if diaria else nativas)
        p.pedidos += max(1, -(-(b.year - a.year + 1) // ANIOS_POR_PEDIDO))
    p.bytes_estimados = p.filas * BYTES_POR_FILA
    return p


# ------------------------------------------------------------------- catálogo


SQL_ESTACIONES = """
SELECT codigo, serie_id, nombre, rio, nivel_alerta_cm,
       ST_Y(geom::geometry) AS lat, ST_X(geom::geometry) AS lon,
       rango_desde, rango_hasta, registros_declarados, dist_ruta_km
FROM estaciones_hidro
WHERE operador = 'ina' AND activa AND serie_id IS NOT NULL
  AND nivel_alerta_cm IS NOT NULL
-- Las que más rinden primero: la más cerca de una ruta es la que mejor
-- convierte un nivel de río en una consecuencia vial, así que `--estaciones N`
-- se queda con esas.
ORDER BY dist_ruta_km NULLS LAST, codigo
"""


def estaciones_objetivo(cur, limite: int | None = None, solo: list[str] | None = None) -> list[dict]:
    cur.execute(SQL_ESTACIONES)
    filas = [dict(f) for f in cur.fetchall()]
    if solo:
        pedidos = {str(c) for c in solo}
        filas = [f for f in filas if str(f["codigo"]) in pedidos]
    if limite is not None:
        filas = filas[:limite]
    return filas


SQL_PRIMERA_VIVA = """
SELECT min(medido_en) AS m FROM niveles_rio
WHERE pais = 'AR' AND NOT es_historico
"""


def primera_observacion_viva(cur) -> datetime | None:
    cur.execute(SQL_PRIMERA_VIVA)
    fila = cur.fetchone()
    return fila["m"] if fila else None


# -------------------------------------------------------------------- descarga


def pedir_serie(serie_id: int, desde: date, hasta: date) -> str:
    """Baja UNA serie en un rango. Devuelve el CSV crudo."""
    parametros = {
        "timestart": desde.isoformat(),
        "timeend": hasta.isoformat(),
        "format": FORMATO,
        "limit": str(LIMITE_FILAS),
    }
    ruta = f"{URL_BASE}/obs/puntual/series/{serie_id}/observaciones"
    ultimo: Exception | None = None
    for intento in range(REINTENTOS + 1):
        try:
            with httpx.Client(timeout=TIMEOUT_S) as cliente:
                respuesta = cliente.get(ruta, params=parametros)
            if respuesta.status_code >= 500:
                # Ver `sources/ina/fuente.py`: un 5xx es PROVIDER, no UNKNOWN.
                ultimo = ErrorIna(
                    f"INA respondió {respuesta.status_code} en serie {serie_id}",
                    clase_fallo="PROVIDER",
                )
                continue
            if respuesta.status_code >= 400:
                raise ErrorIna(
                    f"INA respondió {respuesta.status_code} en serie {serie_id}: "
                    f"{(respuesta.text or '')[:200]}"
                )
            return respuesta.text
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            ultimo = exc
            log.warning("INA sin respuesta en serie %s (intento %d): %s",
                        serie_id, intento + 1, exc)
    # Ver la nota de `wfs.py`: la causa viaja como `__cause__`, no como texto.
    raise ErrorIna(
        f"INA falló en la serie {serie_id}: {ultimo}"
    ) from (ultimo if isinstance(ultimo, BaseException) else None)


def tramos(desde: date, hasta: date, anios: int = ANIOS_POR_PEDIDO) -> list[tuple[date, date]]:
    """Parte la ventana en tramos de N años, alineados al año calendario."""
    salida: list[tuple[date, date]] = []
    inicio = desde
    while inicio <= hasta:
        fin_anio = date(min(inicio.year + anios - 1, 9998), 12, 31)
        fin = min(fin_anio, hasta)
        salida.append((inicio, fin))
        inicio = fin + timedelta(days=1)
    return salida


# ------------------------------------------------------------------- decimado


def picos_diarios(crudo: str, acumulador: dict[date, tuple[datetime, float]]) -> int:
    """Pliega un CSV sobre el acumulador `día ART -> (instante, nivel_m) máximo`.

    Devuelve cuántas observaciones nativas se leyeron. El acumulador se comparte
    entre los tramos de una misma estación, así que un día partido por el borde
    de dos pedidos no genera dos filas.

    El filtro de banda importa MÁS acá que en la fuente en vivo, porque el
    acumulador se queda con el MÁXIMO del día: un solo centinela de 1e12 se
    lleva puesto el pico de ese día y, si nadie lo mira, entra a la tasa base
    como la crecida más grande de la historia de la estación.
    """
    leidas = 0
    for fila in csv.DictReader(io.StringIO(crudo)):
        momento = _momento(fila.get("timestart", ""))
        crudo_valor = (fila.get("valor") or "").strip()
        if momento is None or not crudo_valor:
            continue
        try:
            valor = float(crudo_valor)
        except ValueError:
            continue
        if not nivel_plausible(valor):
            log.warning("ina histórico: valor fuera de banda descartado (%s en %s)",
                        valor, fila.get("timestart"))
            continue
        leidas += 1
        dia = momento.astimezone(TZ_ART).date()
        actual = acumulador.get(dia)
        if actual is None or valor > actual[1]:
            acumulador[dia] = (momento, valor)
    return leidas


def todas(crudo: str, acumulador: dict[datetime, float]) -> int:
    """Variante `--nativa`: guarda todas las lecturas, sin decimar."""
    leidas = 0
    for fila in csv.DictReader(io.StringIO(crudo)):
        momento = _momento(fila.get("timestart", ""))
        crudo_valor = (fila.get("valor") or "").strip()
        if momento is None or not crudo_valor:
            continue
        try:
            valor = float(crudo_valor)
        except ValueError:
            continue
        if not nivel_plausible(valor):
            log.warning("ina histórico: valor fuera de banda descartado (%s en %s)",
                        valor, fila.get("timestart"))
            continue
        acumulador[momento] = valor
        leidas += 1
    return leidas


# ---------------------------------------------------------------- persistencia


# `emitido_en = now()` (hora de la CARGA, no de la medición) y
# `carga = 'historico'`. El `WHERE niveles_rio.es_historico` del DO UPDATE es lo
# que impide que un backfill pise una fila que llegó en vivo: donde hay
# observación propia, ésa es la buena. Mismo criterio que `reanalisis`.
#
# `unnest` de dos arrays en vez de N ejecuciones: una estación son hasta ~11.000
# filas y hacerlas de a una tardaría minutos por estación.
SQL_UPSERT = """
INSERT INTO niveles_rio (
    codigo_estacion, nombre_estacion, rio, pais,
    nivel_cm, medido_en, capturado_en, emitido_en, carga, geom
)
SELECT %(codigo)s, %(nombre)s, %(rio)s, 'AR',
       v.nivel, v.momento, now(), now(), 'historico',
       CASE WHEN %(lat)s::float8 IS NULL OR %(lon)s::float8 IS NULL THEN NULL
            ELSE ST_SetSRID(ST_MakePoint(%(lon)s::float8, %(lat)s::float8), 4326)::geography
       END
FROM unnest(%(niveles)s::numeric[], %(momentos)s::timestamptz[]) AS v(nivel, momento)
ON CONFLICT (codigo_estacion, medido_en) DO UPDATE SET
    nivel_cm     = EXCLUDED.nivel_cm,
    capturado_en = now()
WHERE niveles_rio.es_historico
RETURNING (xmax = 0) AS insertada
"""


@dataclass
class Resultado:
    presupuesto: Presupuesto = field(default_factory=Presupuesto)
    estaciones: list[dict] = field(default_factory=list)
    estaciones_ok: int = 0
    estaciones_con_error: int = 0
    observaciones_leidas: int = 0
    filas_escritas: int = 0
    filas_nuevas: int = 0
    detalle: list[dict] = field(default_factory=list)


class SolapeConVivo(RuntimeError):
    """La ventana pedida pisa lo que ya medimos en vivo."""


def cargar(
    cur,
    desde: date,
    hasta: date,
    limite: int | None = None,
    solo: list[str] | None = None,
    nativa: bool = False,
    dry_run: bool = False,
    permitir_solape: bool = False,
    hoy: date | None = None,
    con=None,
) -> Resultado:
    """Baja y escribe la serie histórica. Ver el docstring del módulo.

    `con` es opcional: si viene, se commitea DESPUÉS DE CADA ESTACIÓN. Sin él
    todo queda en la transacción del llamador, que es lo que quieren los tests.
    """
    hoy = hoy or datetime.now(timezone.utc).date()
    tope = hoy - LAG_HISTORICO

    if desde < PRIMER_DIA:
        raise ValueError(f"--desde no puede ser anterior a {PRIMER_DIA.isoformat()}")
    if hasta < desde:
        raise ValueError("--hasta es anterior a --desde")
    if hasta > tope:
        raise ValueError(
            f"--hasta no puede pasar de {tope.isoformat()} (hoy - {LAG_HISTORICO.days} días): "
            "una fila histórica no puede declarar que estuvo disponible dentro de los "
            f"{LAG_HISTORICO.days} días de medida (CHECK niveles_rio_historico_sin_fuga). "
            "Esa última semana la trae la fuente en vivo."
        )

    estaciones = estaciones_objetivo(cur, limite=limite, solo=solo)
    res = Resultado(estaciones=estaciones)
    res.presupuesto = presupuestar(estaciones, desde, hasta, diaria=not nativa)
    if not estaciones:
        return res

    if not permitir_solape:
        primera = primera_observacion_viva(cur)
        if primera is not None and hasta >= primera.date():
            raise SolapeConVivo(
                f"la ventana pisa lo que ya medimos en vivo (primera observación propia: "
                f"{primera.date().isoformat()}). Usá --hasta "
                f"{(primera.date() - timedelta(days=1)).isoformat()} o --permitir-solape."
            )

    if dry_run:
        return res

    for est in estaciones:
        serie_id = int(est["serie_id"])
        r0 = _a_fecha(est.get("rango_desde")) or desde
        r1 = _a_fecha(est.get("rango_hasta")) or hasta
        a, b = max(r0, desde), min(r1, hasta)
        if b < a:
            continue

        acum_dia: dict[date, tuple[datetime, float]] = {}
        acum_nat: dict[datetime, float] = {}
        leidas = 0
        try:
            for t0, t1 in tramos(a, b):
                crudo = pedir_serie(serie_id, t0, t1)
                leidas += (todas(crudo, acum_nat) if nativa
                           else picos_diarios(crudo, acum_dia))
        except ErrorIna as exc:
            # Una estación caída no tira la carga entera; queda contada.
            res.estaciones_con_error += 1
            log.warning("ina histórico: estación %s falló: %s", est["codigo"], exc)
            continue

        if nativa:
            pares = sorted(acum_nat.items())
        else:
            pares = sorted((m, v) for m, v in acum_dia.values())
        if not pares:
            res.estaciones_ok += 1
            continue

        momentos = [m for m, _ in pares]
        niveles = [round(v * 100.0, 2) for _, v in pares]
        cur.execute(
            SQL_UPSERT,
            {
                "codigo": prefijo_codigo(str(est["codigo"])),
                "nombre": est.get("nombre"),
                "rio": est.get("rio"),
                "lat": est.get("lat"),
                "lon": est.get("lon"),
                "niveles": niveles,
                "momentos": momentos,
            },
        )
        nuevas = sum(1 for f in cur.fetchall() if f["insertada"])

        # Commit por estación, no uno solo al final. La carga completa tarda
        # ~25 min y son cientos de miles de filas: con una sola transacción, un
        # timeout en la estación 90 tira las 89 anteriores y deja el WAL crecido
        # para nada. Cada estación es una unidad natural de trabajo —se baja
        # entera o no se baja— así que cortar ahí no deja nada a medias.
        if con is not None:
            con.commit()

        res.estaciones_ok += 1
        res.observaciones_leidas += leidas
        res.filas_escritas += len(pares)
        res.filas_nuevas += nuevas
        res.detalle.append(
            {
                "codigo": est["codigo"],
                "nombre": est.get("nombre"),
                "leidas": leidas,
                "escritas": len(pares),
                "nuevas": nuevas,
            }
        )
        log.info(
            "ina histórico %s (%s): %d observaciones -> %d filas (%d nuevas)",
            est["codigo"], est.get("nombre"), leidas, len(pares), nuevas,
        )

    return res
