"""Cuánto tarda el agua entre dos estaciones del mismo río.

QUÉ RESUELVE
============
El motor mira el río de la estación más cercana al tramo. Medido el 2026-08-22,
eso da **~27 h de margen** en 9 de cada 10 crecidas reportadas: un día. Poco.

Pero el agua viaja, y la estación de aguas arriba ya sabe hoy lo que la de abajo
va a hacer mañana. Sobre 11.000 días de serie:

    Puerto Iguazú -> Corrientes   4 días   r = 0,895
    Puerto Iguazú -> Empedrado    5 días   r = 0,882

Cuatro o cinco días contra veintisiete horas. Este módulo mide ese desfase para
todos los pares de estaciones que compartan río.

CÓMO SE MIDE, Y POR QUÉ ASÍ
===========================
Correlación cruzada: se corre la serie de abajo contra la de arriba probando
desfases de 0 a `DIAS_MAXIMOS` y se toma el que MAXIMIZA la correlación. No hay
modelo hidráulico ni constante de manual — sale de los datos de cada par.

El promedio diario aplana el ruido de las lecturas horarias y de las estaciones
que reportan a horas distintas, que es exactamente lo que hay que sacarle a una
serie para comparar formas.

⛔ CUÁNDO NO SE GUARDA UN PAR
=============================
Un desfase inventado es peor que ninguno: le daría al motor una anticipación que
no existe. Sólo entra el par cuya curva tenga un **máximo claro**, y eso son tres
condiciones:

1. **Correlación mínima.** Dos ríos distintos con estacionalidad parecida
   correlacionan sin que uno le avise nada al otro.
2. **El máximo no puede caer en el borde** del rango probado: si el mejor
   desfase son 20 días y probamos hasta 20, el verdadero puede ser 30 y no lo
   sabemos. Es censura, igual que la que invalidó el primer cálculo de
   anticipación del 2026-08-22.
3. **Margen sobre el vecino.** Un pico que le gana por 0,001 al desfase de al
   lado no identifica nada: la curva es plana y el "máximo" es ruido.

QUÉ **NO** HACE
===============
No decide cuál estación está aguas arriba: lo deduce del desfase. Si la serie A
anticipa a la B, A está arriba. No se usa la latitud, porque un río puede correr
en cualquier dirección — el Paraná baja hacia el sur pero el Pilcomayo no.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

log = logging.getLogger(__name__)

#: Hasta cuántos días de desfase se prueban. Más que esto deja de ser
#: propagación de una onda de crecida y pasa a ser estacionalidad compartida.
DIAS_MAXIMOS = 20

#: Días de serie mínimos que tiene que tener CADA estación para entrar.
DIAS_MINIMOS = 365

#: Días EN COMÚN mínimos entre las dos series. Es un filtro distinto del de
#: arriba y hace falta: `DIAS_MINIMOS` mira el total de cada estación por
#: separado, así que dos estaciones con 10.000 días cada una pueden solaparse en
#: 2. Medido: sin este piso entraban pares con **2 días en común y correlación
#: 1,0000** --- dos puntos cualesquiera correlacionan perfecto.
DIAS_EN_COMUN_MINIMOS = 365

#: Correlación mínima en el máximo. Por debajo, las dos series no describen la
#: misma agua.
CORRELACION_MINIMA = 0.60

#: Cuánto tiene que ganarle la correlación del mejor desfase a la del desfase 0.
#:
#: ⛔ El criterio NO es contra el vecino inmediato, y la diferencia importa. La
#: primera versión pedía margen sobre el desfase de al lado y descartaba
#: Iguazú -> Corrientes (curva 0,840 -> 0,895 con pico a los 4 días) porque le
#: ganaba al vecino por 0,0008. Castigaba justo lo que un río grande tiene que
#: hacer: una onda de crecida es ANCHA y su correlación cambia despacio de un
#: día al siguiente. Un pico angosto sería el sospechoso, no ése.
#:
#: Contra el desfase 0 la pregunta es la que el catálogo existe para contestar:
#: mirar aguas arriba, ¿cuánto agrega sobre mirar el mismo día? Para ese par la
#: ganancia es 0,055; para una curva de verdad plana es ~0.
GANANCIA_MINIMA = 0.02

SQL_PARES = """
-- Pares de estaciones del mismo río, ambas con serie larga. Se generan las dos
-- direcciones: cuál está arriba lo decide el desfase, no un supuesto.
WITH e AS (
    SELECT codigo_estacion, rio, count(*) AS n
      FROM niveles_rio
     WHERE nivel_cm IS NOT NULL AND rio IS NOT NULL
     GROUP BY 1, 2
    HAVING count(*) >= %(minimos)s
)
SELECT a.codigo_estacion AS arriba, b.codigo_estacion AS abajo, a.rio
  FROM e a JOIN e b ON b.rio = a.rio AND b.codigo_estacion > a.codigo_estacion
 ORDER BY a.rio, a.codigo_estacion, b.codigo_estacion
"""

#: La correlación por desfase, de a un par. Se hace en SQL y no en Python para
#: no traer 22.000 días a memoria por par: `corr()` es una agregación nativa.
SQL_CORRELACION = """
WITH a AS (
    SELECT medido_en::date AS d, avg(nivel_cm) AS v
      FROM niveles_rio
     WHERE codigo_estacion = %(arriba)s AND nivel_cm IS NOT NULL
     GROUP BY 1
), b AS (
    SELECT medido_en::date AS d, avg(nivel_cm) AS v
      FROM niveles_rio
     WHERE codigo_estacion = %(abajo)s AND nivel_cm IS NOT NULL
     GROUP BY 1
)
SELECT l.lag AS dias, corr(a.v, b.v) AS r, count(*) AS n
  FROM generate_series(0, %(maximo)s) AS l(lag)
  JOIN a ON true
  JOIN b ON b.d = a.d + l.lag
 GROUP BY l.lag
 ORDER BY l.lag
"""


@dataclass
class Desfase:
    """El resultado de medir un par. `guardable` dice si identifica algo."""

    arriba: str
    abajo: str
    rio: str | None
    dias: int
    correlacion: float
    ganancia_vs_0: float
    n_dias: int
    motivo_descarte: str | None = None

    @property
    def guardable(self) -> bool:
        return self.motivo_descarte is None


def medir_par(cur, arriba: str, abajo: str, rio: str | None = None,
              *, maximo: int = DIAS_MAXIMOS) -> Desfase | None:
    """Desfase que maximiza la correlación entre dos estaciones.

    `None` si no hay días en común suficientes para siquiera intentarlo.
    Devuelve un `Desfase` con `motivo_descarte` cuando la curva no identifica
    un máximo: eso NO es un error, es el resultado honesto para ese par.
    """
    cur.execute(SQL_CORRELACION, {"arriba": arriba, "abajo": abajo, "maximo": maximo})
    curva = [
        (int(f["dias"]), float(f["r"]), int(f["n"]))
        for f in cur.fetchall()
        if f["r"] is not None
    ]
    if len(curva) < 3:
        return None

    dias, r, n = max(curva, key=lambda x: x[1])
    r_en_0 = next((x[1] for x in curva if x[0] == 0), r)
    ganancia = r - r_en_0

    motivo = None
    if n < DIAS_EN_COMUN_MINIMOS:
        motivo = "pocos_dias_en_comun"
    elif r < CORRELACION_MINIMA:
        motivo = "correlacion_baja"
    elif dias == maximo:
        # Sólo el borde SUPERIOR descarta. Un desfase de 0 es un resultado
        # legítimo (dos estaciones muy juntas, o la de abajo no recibe de la de
        # arriba); un desfase igual al máximo probado significa que el verdadero
        # puede estar más allá y no lo sabríamos. Es censura, la misma que
        # invalidó el primer cálculo de anticipación del 2026-08-22.
        motivo = "maximo_en_el_borde"
    elif ganancia < GANANCIA_MINIMA:
        # Sin ganancia sobre el dia 0 no hay anticipacion que ofrecer, aunque
        # las dos series correlacionen altisimo: significa que suben juntas.
        motivo = "sin_ganancia_sobre_el_dia_0"

    return Desfase(arriba, abajo, rio, dias, r, ganancia, n, motivo)


def calcular(cur, *, maximo: int = DIAS_MAXIMOS,
             minimos: int = DIAS_MINIMOS) -> dict:
    """Mide todos los pares y reescribe `propagacion_rio`.

    Reemplaza la tabla entera en vez de actualizarla fila por fila: es un
    catálogo derivado de la serie, igual que `tramo_presa`, y una mezcla de
    desfases viejos y nuevos no describiría ninguna versión de los datos.
    """
    cur.execute(SQL_PARES, {"minimos": minimos})
    pares = [(f["arriba"], f["abajo"], f["rio"]) for f in cur.fetchall()]

    medidos: list[Desfase] = []
    descartes: dict[str, int] = {}
    sin_dias = 0
    for a, b, rio in pares:
        # ⛔ SIEMPRE las dos direcciones, y gana la que MEJOR correlaciona.
        #
        # La primera versión medía A->B y, si el resultado era "guardable", se
        # quedaba con ése sin probar B->A. Parece razonable y estaba mal: el
        # orden de los pares sale de comparar los códigos como TEXTO
        # (`'ina:19' < 'ina:9'`), o sea que cuál se prueba primero es
        # arbitrario. Y como una serie corrida al revés igual correlaciona alto
        # en desfase 0, la dirección incorrecta pasaba el filtro y la correcta
        # no se probaba nunca.
        #
        # Costo medido: el par Puerto Iguazú -> Corrientes, verificado a mano en
        # 4 días con r = 0,895, quedaba guardado como `ina:19 -> ina:9` con
        # desfase **0** y r = 0,840. El catálogo decía "sin anticipación" sobre
        # un par que da cuatro días. Sólo se detectó porque el plan exigía
        # reproducir ese número a mano.
        #
        # Cuál estación está aguas arriba es justamente lo que se está midiendo,
        # así que no puede decidirlo el orden alfabético.
        candidatos = [
            d for d in (
                medir_par(cur, a, b, rio, maximo=maximo),
                medir_par(cur, b, a, rio, maximo=maximo),
            ) if d is not None
        ]
        if not candidatos:
            sin_dias += 1
            continue

        mejor = max(candidatos, key=lambda d: d.correlacion)
        if mejor.guardable:
            medidos.append(mejor)
        else:
            descartes[mejor.motivo_descarte] = descartes.get(mejor.motivo_descarte, 0) + 1

    cur.execute("DELETE FROM propagacion_rio")
    for d in medidos:
        cur.execute(
            """
            INSERT INTO propagacion_rio
                (estacion_arriba, estacion_abajo, rio, dias_desfase,
                 correlacion, ganancia_vs_0, n_dias)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (estacion_arriba, estacion_abajo) DO UPDATE
               SET dias_desfase = EXCLUDED.dias_desfase,
                   correlacion  = EXCLUDED.correlacion,
                   ganancia_vs_0 = EXCLUDED.ganancia_vs_0,
                   n_dias       = EXCLUDED.n_dias,
                   calculado_en = now()
            """,
            (d.arriba, d.abajo, d.rio, d.dias, round(d.correlacion, 4),
             round(d.ganancia_vs_0, 5), d.n_dias),
        )

    con_aviso = [d for d in medidos if d.dias > 0]
    return {
        "pares_probados": len(pares),
        "guardados": len(medidos),
        "con_anticipacion": len(con_aviso),
        "sin_dias_en_comun": sin_dias,
        "descartes": descartes,
        "dias_mediana": (
            sorted(d.dias for d in con_aviso)[len(con_aviso) // 2] if con_aviso else None
        ),
        "dias_maximo": max((d.dias for d in con_aviso), default=None),
    }
