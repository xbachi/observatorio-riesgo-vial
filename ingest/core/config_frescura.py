"""¿El proceso está corriendo con la configuración que hay en disco?

EL BUG QUE ORIGINA ESTE MÓDULO (2026-08-22)
Se agregaron dos fuentes viales a `config/no_impactos.yaml` y se reconstruyó
`tramo_vigilancia`: 5.272 -> 7.072 tramos observables. Treinta y cuatro minutos
después, la tabla había vuelto **exactamente** a 5.272.

No fue un rollback ni un error: `job_impactos` corre cada 30 min dentro del
scheduler, el scheduler llevaba levantado desde el día anterior, y
`core/impactos.py:config_no_impactos()` tiene `@lru_cache`. O sea que ese
proceso leyó el YAML UNA vez, al arrancar, y no lo volvió a mirar nunca. Cada
corrida suya reescribía la tabla con la lista vieja de fuentes.

Lo grave no es el cache -- cachear config es correcto -- sino que **el proceso
viejo DESHACE el cambio en silencio**. El que editó el YAML ve el efecto, se va,
y media hora después el sistema volvió atrás sin que nada lo diga.

POR QUÉ ES UNA CLASE DE BUG Y NO UN CASO
Barrido del árbol (`grep -rn "lru_cache" core/ sources/`): **nueve** cargadores
de configuración con el mismo patrón --- `core/confianza.py`, `core/alertas.py`,
`core/impactos.py`, `core/llm.py`, `core/probabilidad.py`,
`sources/smn/umbrales.py` (x2), `sources/medios/*`, `sources/pasos/comun.py`.

El más peligroso es `core/probabilidad.py:reglas_por_defecto()` ->
`reglas_probabilidad.yaml`: son los pesos y umbrales del motor entero. Editarlo
sin reiniciar deja al scheduler infiriendo con las reglas viejas mientras un
`cli.py amenazas calcular` a mano usa las nuevas: **dos respuestas distintas de
la misma configuración**, y la que queda escrita en `amenazas` es la del
scheduler.

QUÉ HACE ESTE MÓDULO, Y QUÉ NO
NO toca los nueve cargadores ni les saca el cache. Compara el `mtime` de cada
`config/*.yaml` contra el instante en que arrancó ESTE proceso: si el archivo se
tocó después, lo que hay en memoria ya no es lo que hay en disco.

Esa elección es deliberada y tiene una ventaja que la alternativa no tiene:
**cubre también los cargadores que todavía no existen**. Un `config/*.yaml`
nuevo, o un `lru_cache` que alguien agregue el mes que viene, queda vigilado sin
que nadie se acuerde de registrarlo --- que es la falla que se está tapando.

Es un DETECTOR, no un recargador. No se recarga la config sola a propósito:
cambiar los pesos del motor a mitad de un ciclo produciría un lote de amenazas
calculado con dos reglas distintas, y eso es peor que la staleness. La acción
correcta la toma una persona, reiniciando:

    launchctl kickstart -k gui/$UID/observatorio.scheduler
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

DIR_CONFIG = Path(__file__).resolve().parent.parent / "config"

#: Margen para no gritar por un `mtime` que empata con el arranque por redondeo
#: del sistema de archivos (HFS+/APFS no siempre dan sub-segundo estable).
#: Un cambio real de config nunca cae dentro de 2 s del arranque del proceso.
TOLERANCIA_SEGUNDOS = 2.0


def configs_desactualizadas(
    arrancado_en: datetime, dir_config: Path | None = None
) -> list[tuple[Path, datetime]]:
    """Los `config/*.yaml` tocados DESPUÉS de que arrancara este proceso.

    Devuelve `[(ruta, modificado_en_utc), ...]` ordenado por el archivo más
    recientemente tocado. Lista vacía = lo que corre es lo que está en disco.

    Nunca lanza: un `stat` que falla (permisos, archivo borrado entre el glob y
    la lectura) se saltea. Este módulo existe para avisar de un problema, así
    que no puede ser él mismo un modo de falla nuevo.
    """
    if arrancado_en.tzinfo is None:
        arrancado_en = arrancado_en.replace(tzinfo=timezone.utc)

    carpeta = dir_config or DIR_CONFIG
    if not carpeta.is_dir():
        return []

    corte = arrancado_en.timestamp() + TOLERANCIA_SEGUNDOS
    desactualizadas: list[tuple[Path, datetime]] = []
    for ruta in sorted(carpeta.glob("*.yaml")):
        try:
            mtime = ruta.stat().st_mtime
        except OSError:
            continue
        if mtime > corte:
            desactualizadas.append(
                (ruta, datetime.fromtimestamp(mtime, tz=timezone.utc))
            )

    desactualizadas.sort(key=lambda par: par[1], reverse=True)
    return desactualizadas


def aviso_de_config_vieja(
    arrancado_en: datetime, dir_config: Path | None = None
) -> str | None:
    """El texto del WARNING, o `None` si no hay nada que avisar.

    Accionable a propósito: dice qué archivo, hace cuánto, y el comando exacto.
    Un aviso que no dice qué hacer se ignora a la segunda vez que aparece.
    """
    viejas = configs_desactualizadas(arrancado_en, dir_config)
    if not viejas:
        return None

    ahora = datetime.now(timezone.utc)
    detalle = ", ".join(
        f"{ruta.name} (hace {(ahora - cuando).total_seconds() / 60:.0f} min)"
        for ruta, cuando in viejas
    )
    return (
        f"{len(viejas)} archivo(s) de config cambiaron DESPUÉS de que arrancara "
        f"este proceso y NO se están usando: {detalle}. "
        "Los cargadores tienen `lru_cache`, así que este proceso sigue con la "
        "versión vieja y puede DESHACER el cambio en su próxima corrida "
        "(pasó con `no_impactos.yaml` el 2026-08-22). "
        "Reiniciá: launchctl kickstart -k gui/$UID/observatorio.scheduler"
    )
