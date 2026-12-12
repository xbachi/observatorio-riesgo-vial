"""Fuente `fwi`: indice de peligro de incendio (FWI) por estacion y dia.

Capa `Hosted/indices_kriging/FeatureServer/0` del portal ArcGIS del Ministerio
de Seguridad. Es el rol `pronostico` del fenomeno `fuego`: dice que tan
propicias estan las condiciones para que el fuego arranque y se propague, no
que haya fuego.

**Contesta SIN TOKEN.** Se usa `ClienteSiname` igual que las demas fuentes del
portal —para no tener dos clientes HTTP para el mismo host— pero por el camino
anonimo (`get_sin_token`), y se verifica en cada corrida: si algun dia el
portal empieza a exigir credencial, la fuente lo dice en la nota de la corrida
en vez de fallar sin explicacion. Ver FUENTE.md.

---------------------------------------------------------------------------
Tres cosas que parecen detalles y no lo son
---------------------------------------------------------------------------
1. **La capa publica DOS escalas en las mismas columnas, y no significan lo
   mismo.** El campo `function` dice cual: no es una variante de calibracion,
   es QUE FUNCION lee los cuatro `umbral_*`.

   * `fun1` (78 estaciones, 76 cuartetos distintos) clasifica el **FWI**
     contra cuatro cortes propios de cada estacion.
   * `fun2` (13 estaciones patagonicas, **un solo cuarteto** [0, 30, 74, 83]
     para todas) clasifica el **FFMC**: `umbral_2 = 74` y `umbral_3 = 83` son
     cortes de FFMC, `umbral_1 = 30` es un corte de VIENTO en km/h y
     `umbral_0 = 0` no se usa.

   La clase NO se recalcula ni en una ni en la otra: la define el organismo y
   se guarda tal cual en `indice_publicado`. Lo que si se hace es traducir la
   escala patagonica a la comun en `indice_de_peligro`, que es la columna que
   el motor indexa contra `peso_por_clase` — y una tabla de pesos solo puede
   hablar de una escala. La traduccion sale de la frecuencia de cada clase en
   el archivo del propio organismo, no de un numero elegido a ojo. Toda la
   medicion esta en `db/migrations/058_escala_indice_fuego.sql`.

2. **No se pide `objectid`, `ref` ni `id`.** Son identificadores internos que
   el servicio renumera al recargar la capa. Si entraran al crudo, el
   `contenido_hash` cambiaria en cada recarga aunque el dato fuera identico y
   `raw_documents` se llenaria de copias. La identidad estable es
   (`codigo` OMM, `fecha`, `fecha_calculo`).

3. **La ventana no se configura.** La capa publica siempre las mismas 360 filas
   (90 estaciones x 4 dias) y no pagina. No hay ventana que elegir ni offset
   que recorrer, asi que no hay YAML de fuente: los unicos numeros ajustables
   (radio estacion->tramo y peso por clase) son del MOTOR y viven en
   `config/reglas_probabilidad.yaml`.
"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timezone
from typing import Iterable

from core.modelos import Observacion
from core.runner import SQL_CAPTURADO_EN, DocumentoCrudo, FuenteBase
from sources.siname.cliente import ClienteSiname, ErrorSiname

log = logging.getLogger(__name__)

URL_CAPA = (
    "https://gis.minseg.gob.ar/server/rest/services/Hosted/"
    "indices_kriging/FeatureServer/0"
)

# Valor de `indices_peligro_fuego.fuente`: que SERIE es, no que fuente de
# `sources` la escribio (mismo criterio que `weather_samples.fuente`).
FUENTE_SERIE = "snmf-indices-kriging"

# Lo que se pide y nada mas. Ver el punto 2 del docstring.
CAMPOS = (
    "codigo,estacion,nombre,region,cod_prov,tipo,lati,lon,"
    "fecha,fecha_,fecha_calculo,kriggin_date,fuente,dato_oficial,"
    "indice_de_peligro,function,umbral_0,umbral_1,umbral_2,umbral_3,"
    "fwi,ffmc,dmc,dc,isi,bui,"
    "temperatura,humedad,viento,precipitacion,llovio_si_no"
)

# Horizonte declarado por el servicio en `kriggin_date`.
HORIZONTES = {
    "Oficial": 0,
    "pronostico+1": 1,
    "pronostico+2": 2,
    "pronostico+3": 3,
}

# La capa publica 90 estaciones x 4 dias. No es un tope: es el tamanio
# conocido, y sirve para avisar si el servicio cambia de forma.
FILAS_ESPERADAS = 360


class ErrorFwi(RuntimeError):
    """El servicio del indice contesto algo que no se puede usar."""


def _epoch_ms_a_utc(valor) -> datetime | None:
    if not isinstance(valor, (int, float)):
        return None
    try:
        return datetime.fromtimestamp(valor / 1000, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        log.warning("fwi: fecha ilegible %r", valor)
        return None


def _num(valor) -> float | None:
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    return float(valor)


def _si_no(valor) -> bool | None:
    """`Si`/`No` del servicio. Cualquier otra cosa es ausencia de dato."""
    texto = (valor or "").strip().lower()
    if texto in ("si", "sí"):
        return True
    if texto == "no":
        return False
    return None


# Que significa cada `function` del servicio. Ver el punto 1 del docstring y
# la migracion 058.
ESCALAS = {
    "fun1": "fwi_estacion",
    "fun2": "ffmc_patagonia",
}

# Homologacion de `ffmc_patagonia` a la escala comun (`fwi_estacion`).
#
# NO es una reclasificacion ni una escala inventada: es la traduccion de una
# escala publicada a la otra por FRECUENCIA de cada clase en el archivo del
# propio organismo (capa `indices_estaciones`, mismo periodo para las dos,
# desde el 2024-02-07):
#
#     fun1: clase >= 5 = top 12,68 %   |   fun2: clase 5 = top  0,00..73,58 %
#           clase >= 4 = top 25,57 %   |         clase 4 = top 73,58..75,24 %
#           clase >= 3 = top 48,01 %   |         clase 2 = top 75,24..88,13 %
#           clase >= 2 = top 73,09 %   |         clase 1 = top 88,13..100,00 %
#
# La clase 5 de `fun2` (top 73,58 %) es la clase >= 2 de `fun1` (top 73,09 %)
# con medio punto de diferencia. Adentro de esa banda unica hay dias que en
# `fun1` serian clase 5 y dias que serian clase 2, y `fun2` no permite
# distinguirlos. Se toma el BORDE INFERIOR de la banda, que es lo unico que se
# puede afirmar de todas sus filas; tomar el promedio le pondria a tres cuartos
# de los dias del anio la probabilidad del cuarto superior.
HOMOLOGACION = {
    "ffmc_patagonia": {1: 1, 2: 1, 3: 2, 4: 2, 5: 2},
}


def escala_de(atributos: dict) -> str | None:
    """Que significa la clase de esta fila. `None` = funcion que no estudiamos."""
    funcion = atributos.get("function")
    escala = ESCALAS.get(funcion) if funcion is not None else None
    if funcion is not None and escala is None:
        log.warning(
            "fwi: `function` desconocida %r en %s: la clase se usa a valor "
            "nominal y puede no ser comparable con la escala de fun1 "
            "(ver la vista escalas_indice_fuego)",
            funcion, atributos.get("estacion") or atributos.get("codigo"),
        )
    return escala


def homologar_clase(atributos: dict) -> int | None:
    """Clase publicada llevada a la escala comun (la de `fwi_estacion`).

    Es la columna que lee el motor, porque `peso_por_clase` solo puede hablar
    de UNA escala. Para `fwi_estacion` devuelve la clase publicada sin tocarla.
    Para una funcion desconocida tambien: no se inventa una traduccion para una
    escala que no se midio — se avisa (ver `escala_de`) y se deja el valor
    nominal, que es lo que ya hacia el sistema.
    """
    clase = atributos.get("indice_de_peligro")
    if clase is None:
        return None
    clase = int(clase)
    tabla = HOMOLOGACION.get(escala_de(atributos) or "")
    return tabla.get(clase, clase) if tabla else clase


def indice_reproducible(atributos: dict) -> bool | None:
    """¿Los umbrales publicados reproducen la clase publicada?

    La regla es `clase = 1 + #{umbral_i : fwi >= umbral_i}`, verificada sobre
    las 312 filas de `function = fun1` del 2026-08-16 con CERO discrepancias.

    **En `ffmc_patagonia` la pregunta no corresponde y devuelve `None`.** Ahi
    los cuatro `umbral_*` no son cortes de FWI (74 y 83 son cortes de FFMC, 30
    es un corte de viento), asi que aplicarles esta regla no es una
    verificacion que falla sino una pregunta mal hecha. Eso era lo que producia
    las 32 "discrepancias" de la migracion 052.

    Devuelve `None` tambien cuando no hay con que chequear (falta el FWI o
    algun umbral): `None` es "no se pudo verificar", que no es lo mismo que
    `False` ("se verifico y no cierra"). Colapsarlos escondería la diferencia
    entre un dato incompleto y un dato inconsistente.

    Una `function` que no conocemos SI se audita contra el FWI: si la regla no
    cierra queda marcada `False` y se ve, en vez de pasar en silencio.
    """
    if escala_de(atributos) == "ffmc_patagonia":
        return None
    fwi = _num(atributos.get("fwi"))
    clase = atributos.get("indice_de_peligro")
    umbrales = [_num(atributos.get(f"umbral_{i}")) for i in range(4)]
    if fwi is None or clase is None or any(u is None for u in umbrales):
        return None
    return int(clase) == 1 + sum(1 for u in umbrales if fwi >= u)


PARAMETROS = {
    "where": "1=1",
    "outFields": CAMPOS,
    "returnGeometry": "false",
    "f": "json",
    "resultRecordCount": 2000,
}


def descargar_indices(cliente: ClienteSiname | None = None) -> tuple[list[dict], bool]:
    """(filas crudas, `respondio_sin_token`).

    Se intenta SIEMPRE primero el camino anonimo, y el cliente anonimo se
    construye **sin leer las credenciales**: si esta fuente exigiera el `.env`
    del portal para arrancar, seria tan fragil como `snmf` aunque el servicio
    no lo pida. Probarlo en cada corrida es la unica forma de saber que sigue
    siendo asi; si el portal empieza a exigir token, se reintenta con
    credencial y queda anotado en la nota de la corrida.

    Ordenadas por (codigo, fecha) para que el mismo conjunto produzca siempre
    el mismo JSON y por lo tanto el mismo `contenido_hash`.
    """
    propio = cliente is None
    # Usuario y password vacios a proposito: `ClienteSiname` solo lee el `.env`
    # cuando alguno viene en `None`, y el camino anonimo no los necesita.
    anonimo = cliente or ClienteSiname(usuario="", password="")
    sin_token = True
    try:
        datos = anonimo.get_sin_token(f"{URL_CAPA}/query", dict(PARAMETROS))
        if isinstance(datos.get("error"), dict):
            codigo = datos["error"].get("code")
            raise ErrorSiname("El portal rechazó la consulta anónima", codigo=codigo,
                              clase_fallo=None if isinstance(codigo, int) else "PROVIDER")
    except ErrorSiname as exc:
        if exc.clase_fallo != "AUTH":
            raise
        log.warning("fwi: el portal ya no contesta sin token (%s): reintento con credencial", exc)
        sin_token = False
        try:
            with ClienteSiname() as autenticado:
                datos = autenticado.get(f"{URL_CAPA}/query", dict(PARAMETROS))
        except ErrorSiname as exc2:
            raise ErrorFwi(
                f"indices_kriging dejo de contestar sin token y tampoco con credencial: {exc2}"
            ) from exc2
    finally:
        if propio:
            anonimo.cerrar()

    if datos.get("exceededTransferLimit"):
        # La capa nunca paso de 360 filas. Si algun dia pagina, hay que
        # implementar el offset en vez de guardar medio dato en silencio.
        raise ErrorFwi(
            "indices_kriging devolvio exceededTransferLimit: la capa crecio y "
            "esta fuente todavia no pagina"
        )

    filas = [a for f in (datos.get("features") or []) if (a := f.get("attributes"))]
    filas.sort(key=lambda a: (str(a.get("codigo") or ""), a.get("fecha") or 0))
    return filas, sin_token


SQL_UPSERT = f"""
INSERT INTO indices_peligro_fuego (
    fuente, codigo, estacion, region, cod_prov, tipo_estacion,
    lat, lon, geom,
    fecha, valido_en, dias_antelacion, es_pronostico, origen_dato, dato_oficial,
    indice_publicado, escala, indice_de_peligro,
    funcion, umbral_0, umbral_1, umbral_2, umbral_3,
    indice_reproducible,
    fwi, ffmc, dmc, dc, isi, bui,
    temperatura_c, humedad_pct, viento_kmh, precipitacion_mm, llovio,
    calculado_en, capturado_en
) VALUES (
    %s, %s, %s, %s, %s, %s,
    %s::float8, %s::float8,
    ST_SetSRID(ST_MakePoint(%s::float8, %s::float8), 4326)::geography,
    %s::date, %s::timestamptz, %s::smallint, %s::boolean, %s, %s::boolean,
    %s::smallint, %s, %s::smallint,
    %s, %s::float8, %s::float8, %s::float8, %s::float8,
    %s::boolean,
    %s::float8, %s::float8, %s::float8, %s::float8, %s::float8, %s::float8,
    %s::float8, %s::float8, %s::float8, %s::float8, %s::boolean,
    %s::timestamptz, {SQL_CAPTURADO_EN}
)
ON CONFLICT (fuente, codigo, fecha, calculado_en) DO UPDATE SET
    estacion            = EXCLUDED.estacion,
    region              = EXCLUDED.region,
    tipo_estacion       = EXCLUDED.tipo_estacion,
    indice_publicado    = EXCLUDED.indice_publicado,
    escala              = EXCLUDED.escala,
    indice_de_peligro   = EXCLUDED.indice_de_peligro,
    indice_reproducible = EXCLUDED.indice_reproducible,
    fwi                 = EXCLUDED.fwi,
    capturado_en        = EXCLUDED.capturado_en
RETURNING (xmax = 0) AS insertada
"""


class FuenteFwi(FuenteBase):
    """Un `DocumentoCrudo` por corrida; sin observaciones, solo la tabla propia."""

    requiere_mediciones = True
    clave = "fwi"
    # La capa es nacional y devuelve las 90 estaciones de una: iterar corredores
    # solo repetiria la misma descarga.
    itera_corredores = False

    def __init__(self) -> None:
        self._filas = 0
        self._sin_token: bool | None = None
        self._no_reproducibles = 0
        self._homologadas = 0
        self._escala_desconocida = 0

    # ---------------------------------------------------------------- descarga

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        if corredor:
            log.info("fwi: la capa es nacional, se ignora --corredor %s", corredor)

        filas, sin_token = descargar_indices()
        self._filas = len(filas)
        self._sin_token = sin_token
        self._no_reproducibles = sum(1 for a in filas if indice_reproducible(a) is False)
        # Cuantas filas viajan en una escala que hubo que traducir, y cuantas
        # en una escala que todavia no estudiamos. La segunda tiene que doler:
        # es exactamente el agujero por el que entro `fun2`.
        self._homologadas = sum(
            1 for a in filas
            if a.get("indice_de_peligro") is not None
            and homologar_clase(a) != int(a["indice_de_peligro"])
        )
        self._escala_desconocida = sum(1 for a in filas if escala_de(a) is None)
        if self._escala_desconocida:
            log.warning(
                "fwi: %d filas con una `function` que no sabemos leer: su clase "
                "entra a valor nominal y puede no ser comparable. Mirar la vista "
                "escalas_indice_fuego antes de creerle",
                self._escala_desconocida,
            )

        if len(filas) != FILAS_ESPERADAS:
            # No es un error: la red del SNMF puede cambiar de tamanio. Pero un
            # cambio silencioso en la cantidad de estaciones mueve la cobertura
            # del pronostico de fuego sin que nadie se entere.
            log.warning(
                "fwi: %d filas (se esperaban %d = 90 estaciones x 4 dias)",
                len(filas), FILAS_ESPERADAS,
            )
        log.info(
            "fwi: %d filas, %s token, %d homologadas a la escala comun, "
            "%d con clase no reproducible por sus umbrales",
            len(filas), "SIN" if sin_token else "CON",
            self._homologadas, self._no_reproducibles,
        )

        # Ni la hora de la corrida ni `sin_token` entran al contenido: si
        # entraran, el hash cambiaria en cada corrida aunque el dato fuera
        # identico. Van a `metadatos`, que no se hashea.
        yield DocumentoCrudo(
            url=f"{URL_CAPA}/query",
            contenido_texto=json.dumps(filas, ensure_ascii=False, sort_keys=True),
            content_type="application/json",
            metadatos={
                "filas": len(filas),
                "respondio_sin_token": sin_token,
                "clases_no_reproducibles": self._no_reproducibles,
                "clases_homologadas": self._homologadas,
                "escala_desconocida": self._escala_desconocida,
            },
        )

    # -------------------------------------------------------------- extraccion

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        """Nunca devuelve observaciones.

        Un indice de peligro es una CONDICION, no un hecho que alguien reporto
        sobre la calzada. Meterlo en `events` inflaria la tasa base y
        destruiria la metrica de anticipacion.
        """
        return []

    # ----------------------------------------------------------- persistencia

    @staticmethod
    def filas(doc: DocumentoCrudo) -> list[tuple]:
        crudas = json.loads(doc.contenido_texto or "[]")
        salida: list[tuple] = []
        vistas: set[tuple] = set()
        for a in crudas:
            codigo = a.get("codigo")
            clase = a.get("indice_de_peligro")
            fecha = _epoch_ms_a_utc(a.get("fecha"))
            valido = _epoch_ms_a_utc(a.get("fecha_")) or fecha
            lat, lon = _num(a.get("lati")), _num(a.get("lon"))
            if codigo is None or clase is None or fecha is None or lat is None or lon is None:
                log.warning("fwi: fila incompleta, se saltea: %r", a)
                continue
            horizonte = HORIZONTES.get(a.get("kriggin_date"))
            if horizonte is None:
                # Un horizonte que no conocemos no se adivina: si el servicio
                # agrega `pronostico+4`, que se vea en el log y no que entre
                # como si fuera el dia de hoy.
                log.warning(
                    "fwi: horizonte desconocido %r en %s, se saltea",
                    a.get("kriggin_date"), codigo,
                )
                continue
            calculado = _epoch_ms_a_utc(a.get("fecha_calculo"))
            # `fecha` viene a las 12:00 UTC como marca de dia: el dia es el suyo
            # en UTC, no una conversion a hora local (que lo correria un dia).
            dia: date = fecha.date()

            # Dos INSERT con la misma clave en la MISMA transaccion rompen el
            # ON CONFLICT ("cannot affect row a second time"). Se queda el
            # primero (mismo cuidado que en `focos_viirs` y `tiepre`).
            clave = (str(codigo), dia, calculado)
            if clave in vistas:
                continue
            vistas.add(clave)

            salida.append((
                FUENTE_SERIE, str(codigo),
                a.get("estacion") or a.get("nombre") or str(codigo),
                a.get("region"), a.get("cod_prov"), a.get("tipo"),
                lat, lon, lon, lat,
                dia, valido, horizonte, horizonte > 0,
                a.get("fuente"), _si_no(a.get("dato_oficial")),
                # Publicado tal cual | que escala es | clase en la escala comun
                # (la que lee el motor). Ver el punto 1 del docstring.
                int(clase), escala_de(a), homologar_clase(a),
                a.get("function"),
                _num(a.get("umbral_0")), _num(a.get("umbral_1")),
                _num(a.get("umbral_2")), _num(a.get("umbral_3")),
                indice_reproducible(a),
                _num(a.get("fwi")), _num(a.get("ffmc")), _num(a.get("dmc")),
                _num(a.get("dc")), _num(a.get("isi")), _num(a.get("bui")),
                _num(a.get("temperatura")), _num(a.get("humedad")),
                _num(a.get("viento")), _num(a.get("precipitacion")),
                _si_no(a.get("llovio_si_no")),
                calculado,
            ))
        return salida

    def persistir_extra(self, cur, doc: DocumentoCrudo) -> dict | None:
        filas = self.filas(doc)
        if not filas:
            return {"encontrados": 0, "nuevos": 0}

        if cur is None:  # dry-run: no se escribe nada
            self._imprimir_dry_run(doc, filas)
            return {"encontrados": len(filas), "nuevos": 0}

        insertadas = 0
        for fila in filas:
            cur.execute(SQL_UPSERT, fila)
            if cur.fetchone()["insertada"]:
                insertadas += 1
        log.info("fwi: %d filas, %d nuevas", len(filas), insertadas)
        return {"encontrados": len(filas), "nuevos": insertadas}

    def nota(self) -> str | None:
        if not self._filas:
            return None
        acceso = (
            "sin token (anonimo)" if self._sin_token
            else "CON TOKEN: el portal dejo de contestar anonimo"
        )
        aviso = (
            f", OJO {self._escala_desconocida} en una escala que no sabemos leer"
            if self._escala_desconocida else ""
        )
        return (
            f"{self._filas} filas (90 estaciones x hoy + 3 dias), {acceso}, "
            f"{self._homologadas} homologadas de ffmc_patagonia a la escala comun, "
            f"{self._no_reproducibles} con clase que sus propios umbrales no "
            f"reproducen{aviso}"
        )

    # ------------------------------------------------------------------ dry-run

    @staticmethod
    def _imprimir_dry_run(doc: DocumentoCrudo, filas: list[tuple]) -> None:
        meta = doc.metadatos or {}
        print(
            f"\n[dry-run] indices_peligro_fuego filas={len(filas)} "
            f"sin_token={meta.get('respondio_sin_token')} "
            f"homologadas={meta.get('clases_homologadas')} "
            f"escala_desconocida={meta.get('escala_desconocida')} "
            f"no_reproducibles={meta.get('clases_no_reproducibles')}"
        )
        cabecera = ("estacion", "escala", "fecha", "horiz", "publicada",
                    "comun", "fwi", "ffmc", "repro")
        print("  " + " ".join(str(c).ljust(14) for c in cabecera))
        # Primero las clases mas altas EN LA ESCALA COMUN: son las que el motor
        # va a mirar. Se imprimen las dos clases y las dos variables (FWI y
        # FFMC) porque son escalas distintas y hay que poder verlas juntas.
        for fila in sorted(filas, key=lambda f: (-(f[18] or 0), f[10]))[:10]:
            columnas = (fila[2], fila[17], fila[10], fila[12], fila[16],
                        fila[18], fila[25], fila[26], fila[24])
            print("  " + " ".join(str(c)[:14].ljust(14) for c in columnas))
        if len(filas) > 10:
            print(f"  ... {len(filas) - 10} filas mas (no se escriben en dry-run)")


__all__ = [
    "CAMPOS",
    "ESCALAS",
    "FUENTE_SERIE",
    "HOMOLOGACION",
    "HORIZONTES",
    "URL_CAPA",
    "ErrorFwi",
    "FuenteFwi",
    "descargar_indices",
    "escala_de",
    "homologar_clase",
    "indice_reproducible",
]
