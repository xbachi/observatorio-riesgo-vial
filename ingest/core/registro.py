"""Registro de fuentes implementadas.

Se completa a medida que se implementan las fuentes (etapas 3, 5, 6, 7, 8).
"""

from __future__ import annotations

from core.runner import FuenteBase
from sources.ana.fuente import FuenteAna
from sources.aparcaderos.fuente import FuenteAparcaderos
from sources.clima.fuente import FuenteClima
from sources.conae.fuente import FuenteConae
from sources.dmh_py.fuente import FuenteDmhPy
from sources.dnv_obras.fuente import FuenteDnvObras
from sources.dvba.fuente import FuenteDvba
from sources.fadeeac.fuente import FuenteFadeeac
from sources.fwi.fuente import FuenteFwi
from sources.ina.fuente import FuenteIna
from sources.ina.pluviometros import FuenteInaPluviometros
from sources.ina.wfs import FuenteInaWfs
from sources.calidad_aire.fuente import FuenteCalidadAire
from sources.clima_ensemble.fuente import FuenteClimaEnsemble
from sources.ina_pma.fuente import FuenteInaPma
from sources.ina_pronostico.fuente import FuenteInaPronostico
from sources.inpres.fuente import FuenteInpres
from sources.inundacion.fuente import FuenteInundacion
from sources.medios.fuente import FuenteMedios
from sources.ohmc.fuente import FuenteOhmc
from sources.orsep.fuente import FuenteOrsep
from sources.pasos.ar import FuentePasosAr
from sources.pasos.cl import FuentePasosCl
from sources.pasos.gna import FuentePasosGna
from sources.pna.fuente import FuentePna
from sources.pna_web.fuente import FuentePnaWeb
from sources.provincias.cordoba.fuente import FuenteVialidadCordoba
from sources.provincias.mendoza.fuente import FuenteVialidadMendoza
from sources.provincias.neuquen.fuente import FuenteVialidadNeuquen
from sources.provincias.san_juan.fuente import FuenteVialidadSanJuan
from sources.provincias.santa_cruz.fuente import FuenteVialidadSantaCruz
from sources.ruta0.fuente import FuenteRuta0
from sources.rutas_ra.fuente import FuenteRutasRA
from sources.sernageomin.fuente import FuenteSernageominAlertas
from sources.shn.fuente import FuenteShn
from sources.siname_eventos.fuente import FuenteSinameEventos
from sources.smn.fuente import FuenteSmnAlertas
from sources.smn_acp.fuente import FuenteSmnAcp
from sources.smn_cap.fuente import FuenteSmnCap
from sources.snmf.focos import FuenteFocosViirs
from sources.snmf.incendios import FuenteSnmf
from sources.tiepre.fuente import FuenteTiepre
from sources.tomtom.fuente import FuenteTomTom
from sources.vialidad_nacional.fuente import FuenteVialidadNacional


class FuenteNoImplementada(Exception):
    """La fuente existe en `sources` pero todavía no tiene scraper/cliente."""


FUENTES: dict[str, type[FuenteBase]] = {
    "ana": FuenteAna,
    "aparcaderos": FuenteAparcaderos,
    "clima": FuenteClima,
    # Mismo proveedor y misma cuota que `clima`, otra pregunta: `clima`
    # trae UN pronostico y esta trae la DISTRIBUCION de 50. Es lo unico
    # del proyecto que convierte una probabilidad de superar un umbral en
    # una frecuencia contada en vez de un peso elegido a mano. Escribe en
    # `ensemble_clima` y todavia NO enciende ninguna senal: encenderla
    # cambia lo que dice el tablero y va con evidencia escrita, como se
    # hizo con `rio_pronostico`. Corre solo sobre las celdas que el
    # determinista marca con lluvia (82 de 2.163 el 2026-08-21): sobre la
    # grilla entera serian 77 GB/año de crudo. Ver
    # sources/clima_ensemble/FUENTE.md.
    "clima_ensemble": FuenteClimaEnsemble,
    # MEDICION: aerosoles de CAMS. Es lo unico que veria el HUMO de un
    # incendio llegar a la calzada -- el campo `visibility` del modelo
    # meteorologico ve niebla y nube, no humo. Las quemas del Delta
    # cortaron la RN168 y la RN174 por la pluma, no por el fuego. NO
    # enciende ninguna senal: los indices AQI son oficiales pero de SALUD,
    # y pasar PM2,5 a metros de visibilidad necesita un coeficiente que hoy
    # habria que elegir. Corre solo donde hay foco de calor a 50 km. Ver
    # sources/calidad_aire/FUENTE.md.
    "calidad_aire": FuenteCalidadAire,
    # MEDICION de CONDICION ANTECEDENTE, no hecho reportado: escribe en
    # `condicion_antecedente` y no genera observations ni events. Es el "factor
    # adverso" (suelo saturado) del criterio de alerta del SMN y se usa como
    # MODULADOR de las señales de lluvia y crecida, nunca como disparador.
    # Muestrea las 2.145 celdas de `celdas_clima` con GetFeatureInfo: los
    # geoservicios WMS de la CONAE tienen WCS deshabilitado y WFS sin
    # featureTypes, asi que no hay via de datos masiva. Ver sources/conae/FUENTE.md.
    "conae": FuenteConae,
    # Nivel del Paraguay y del Parana publicado por DMH Paraguay: MEDICION
    # aguas arriba, mismo rol que `ana`. Escribe en `niveles_rio` con pais =
    # 'PY' y no genera observations ni events. Ladario queda afuera (misma
    # regla que `ana:66825000` a 1 km, ver sources/dmh_py/FUENTE.md).
    "dmh_py": FuenteDmhPy,
    # Obras en ejecucion de la DNV (WFS publico del SIG Vial): el primer
    # `bloqueo` que se conoce de antemano y no cuando ya corta. La capa NO trae
    # fechas (van en NULL) y afirma que la obra esta en curso: `observada`.
    # Emite un documento de latido por corrida para que un snapshot identico
    # no deje vencer las obras por silencio. Ver sources/dnv_obras/FUENTE.md.
    "dnv_obras": FuenteDnvObras,
    "dvba": FuenteDvba,
    "fadeeac": FuenteFadeeac,
    # Rol `pronostico` del fenomeno `fuego`: el indice de peligro de incendio
    # del SNMF. Escribe en `indices_peligro_fuego`, no genera eventos, y es la
    # unica fuente del portal minseg que contesta SIN TOKEN.
    "fwi": FuenteFwi,
    "ina": FuenteIna,
    # Misma casa que `ina`, otro endpoint. En umbral oficial la capa WFS es un
    # SUBCONJUNTO de la API a5 (89 estaciones contra 96); lo que agrega son 275
    # estaciones sin umbral que triplican la cobertura vial. Las dos conviven a
    # proposito: `ina` trae el umbral, `ina_wfs` trae la densidad.
    "ina_wfs": FuenteInaWfs,
    # Tercer producto del mismo GeoServer: precipitacion MEDIDA por pluviometro
    # (horaria 39 estaciones / diaria 399). Es MEDICION y va a `weather_samples`
    # con `fuente` = ina-pluviometro (horaria, la que lee el motor como rol
    # `observacion` de `lluvia`), -3h y -diario: no genera observations ni
    # events. La vista horaria retiene 24 h y no tiene backfill.
    "ina_pluviometros": FuenteInaPluviometros,
    # MEDICION AREAL, la unica del proyecto: lamina de lluvia promediada
    # sobre una subcuenca del INA, no medida en un punto. Escribe en
    # `pma_subcuenca` y NO enciende ninguna senal (no hay umbral de lamina
    # areal publicado). La lluvia de fondo es CPC/NOAA, un producto global:
    # lo argentino es el poligono. Ver sources/ina_pma/FUENTE.md.
    "ina_pma": FuenteInaPma,
    # Pronostico OFICIAL de nivel del INA (/pub/datos/seriesProno + datosProno),
    # en las MISMAS unidades que el umbral oficial de `estaciones_hidro`: a
    # diferencia de `inundacion` (GloFAS, caudal sin umbral), esta serie se
    # compara directo contra nivel_alerta/evacuacion. Escribe en
    # `pronostico_nivel` (medicion, no hecho reportado): no genera observations
    # ni events. Alimenta la señal `rio_pronostico` del motor (hoy apagada por
    # defecto en el YAML). Ver sources/ina_pronostico/FUENTE.md.
    "ina_pronostico": FuenteInaPronostico,
    # MEDICION, no hecho reportado: ultimos sismos determinados por el INPRES,
    # via su XML propio (no el RSS que se habia supuesto, ver FUENTE.md).
    # Escribe en `sismos`, no genera observations ni events; la senal "sismo
    # cerca de un tramo" para el motor es trabajo posterior.
    "inpres": FuenteInpres,
    "inundacion": FuenteInundacion,
    "medios": FuenteMedios,
    # Reabierta 2026-08-17 (migración 090): la capa ORSEP_Presas del portal
    # SINAME SÍ trae valores operativos por presa (caudal erogado, nivel de
    # embalse, tendencia), algo que sources/orsep/FUENTE.md había concluido
    # que no existía por ningún canal HTTP público -- existe, pero por el
    # canal protegido, y con un lote entero congelado en una sola fecha
    # (>1 año de antigüedad medida el 2026-08-17): la fuente re-poll-ea a
    # diario, pero `niveles_presa` va a quedarse sin filas nuevas hasta que
    # ORSEP vuelva a tocar el lote. MEDICION pura: no genera observations ni
    # events. Ver sources/orsep/FUENTE.md.
    "orsep": FuenteOrsep,
    # MEDICION meteorologica de la red del OHMC (Cordoba): escribe en
    # `weather_samples` con fuente = 'ohmc' y no genera observations ni events.
    # Se excluyen las estaciones con owner_nombre = 'SMN' para no duplicar
    # `smn-tiepre` y regalar una corroboracion entre fuentes que no existe.
    # Nivel/caudal/embalse/napa y FWI quedan fuera de alcance (ver
    # sources/ohmc/FUENTE.md).
    "ohmc": FuenteOhmc,
    "pasos_ar": FuentePasosAr,
    "pasos_cl": FuentePasosCl,
    "pasos_gna": FuentePasosGna,
    # Alturas de rio de la Prefectura Naval, capa DSIG_Altura_Rios del portal
    # SINAME. MEDICION pura (como `ana`/`fwi`): escribe en `alturas_pna`, no
    # genera observations ni events. El umbral alerta/evacuacion viene
    # embebido por puerto y se clasifica en sources/pna/umbrales.py, no acá.
    "pna": FuentePna,
    # La MISMA altura de rio que `pna`, leida del sitio publico de Prefectura y
    # sin credencial SINAME. MEDICION pura: escribe en `alturas_pna` con
    # fuente = 'pna_web', que desde la migracion 117 es parte de la clave para
    # que las dos series convivan sin pisarse. Aporta lo que la capa SINAME no
    # da: un ano de historia por puerto (ver sources/pna_web/FUENTE.md).
    "pna_web": FuentePnaWeb,
    "ruta0": FuenteRuta0,
    "rutas_ra": FuenteRutasRA,
    # MEDICION: nivel de alerta viva de SERNAGEOMIN (Chile) sobre volcanes de
    # la RNVV, incluidos los binacionales relevantes para rutas argentinas.
    # No genera observations/events: escribe en `volcanes.nivel_alerta`.
    # Paridad con SINAME sin credencial (ver sources/sernageomin/FUENTE.md).
    "sernageomin_alertas": FuenteSernageominAlertas,
    # Unica fuente que CANCELA sus propias alertas: el CESE de CAP cierra el
    # evento en vez de dejarlo vencer por silencio (ver sources/shn/FUENTE.md).
    "shn": FuenteShn,
    # Complemento vial del mismo formulario que consume `snmf`: MISMA capa
    # (`service_acc7554b29a44efb81ebb5425155bd8f`), `nivel1 = 'Transporte' OR
    # danio_transporte IS NOT NULL` en vez de `nivel1 = 'Incendio'`, filtrada
    # ademas a `status` NO terminado -- en la practica devuelve casi siempre 0
    # filas (medido: 0 de 34 eventos de Transporte del ultimo año estaban
    # activos), y esa es la decision correcta: el valor esta en agarrar un
    # corte vial EN CURSO, no en el caudal. Genera observations/events (hecho
    # reportado); el backfill de verdad de campo hacia `impactos` vive aparte
    # en sources/siname_eventos/impactos.py y no corre con el scheduler. Ver
    # sources/siname_eventos/FUENTE.md.
    "siname_eventos": FuenteSinameEventos,
    "smn_alertas": FuenteSmnAlertas,
    # La UNICA anticipacion de 1 a 3 HORAS del observatorio: los avisos a muy
    # corto plazo del SMN (nowcasting). El resto del clima llega a 24 h.
    # Un ACP es INMUTABLE (el SMN no puede cancelarlo ni actualizarlo, Nota
    # Tecnica SMN 2022-134), asi que su identidad es su contenido y la unica
    # senal de que termino es que desaparece de la capa.
    "smn_acp": FuenteSmnAcp,
    # RESILIENCIA, no informacion nueva: feeds CAP publicos de ssl.smn.gob.ar,
    # SIN el token del portal SINAME del que cuelgan smn_alertas, smn_acp y
    # otras 5 fuentes. linaje_raiz = smn_alertas (mismo organismo, mismo
    # producto de 24 h, canal distinto). Ver sources/smn_cap/FUENTE.md.
    "smn_cap": FuenteSmnCap,
    # Fuego (ver sources/snmf/FUENTE.md): `snmf` son incendios REPORTADOS y
    # generan eventos; `focos_viirs` son MEDICIONES satelitales y solo escriben
    # en `focos_calor`.
    "focos_viirs": FuenteFocosViirs,
    "snmf": FuenteSnmf,
    "tiepre": FuenteTiepre,
    "tomtom": FuenteTomTom,
    "vialidad_nacional": FuenteVialidadNacional,
    "vialidad_cordoba": FuenteVialidadCordoba,
    # Neuquén: PDF en URL fija con sello propio y vocabulario cerrado. Es la
    # única fuente vial provincial con esas tres cosas juntas; ver su FUENTE.md.
    "vialidad_neuquen": FuenteVialidadNeuquen,
    # Santa Cruz: la única fuente vial provincial que publica la TRAZA del
    # tramo, así que su match no depende de adivinar km. Ver su FUENTE.md.
    "vialidad_santa_cruz_agvp": FuenteVialidadSantaCruz,
    # San Juan: la mas rica de todas (causa Y desvio en texto). Casi se pierde
    # por repetir sin probar un "bloquea bots" que era falso.
    "vialidad_san_juan": FuenteVialidadSanJuan,
    # Mendoza: sin URL fija (el nombre del PDF lleva la fecha y el nro de
    # actualizacion) y con vocabulario de estado en TEXTO LIBRE, medido
    # sobre 3 partes y PROVISIONAL. Ver su FUENTE.md.
    "vialidad_mendoza": FuenteVialidadMendoza,
}


def obtener_fuente(clave: str) -> type[FuenteBase]:
    clase = FUENTES.get(clave)
    if clase is None:
        raise FuenteNoImplementada(f"fuente no implementada: {clave}")
    return clase


def fuentes_implementadas() -> list[str]:
    return sorted(FUENTES)
