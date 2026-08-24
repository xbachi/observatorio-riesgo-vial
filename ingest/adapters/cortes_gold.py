"""Entregable 2 — corpus de texto libre y set gold de cortes de ruta.

    uv run cli.py historicos corpus                      # 2a, sin LLM
    uv run cli.py historicos gold [--limite N] [--dry-run]  # 2b, con LLM

El corpus (2a) son los campos de prosa operativa tal como vinieron. El gold (2b)
es el subconjunto que menciona un corte, extraido a esquema con Sonnet.

**El gold es para EVALUAR, no para entrenar.** Una vez validado a mano se
congela y no se toca mas: contra el se mide precision y recall del extractor en
vivo. Entrenar con el destruiria esa vara.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from core.llm import ClienteLLM, ExtraccionFallida, cargar_prompt

log = logging.getLogger(__name__)

MODELO = "claude-sonnet-4-6"
DIR_DATOS = Path(__file__).resolve().parents[1] / "data"
RUTA_CORPUS = DIR_DATOS / "corpus" / "situacion_pc.jsonl"
RUTA_GOLD = DIR_DATOS / "eval" / "cortes_gold.jsonl"

# Especificacion del prompt original, con UNA modificacion: tolerancia al
# comodin del mojibake de la fuente C, donde los acentos son un `?` literal
# (`desv?o`, `INTERRUPCI?N`, `N? 9`). Ver `docs/dedupe_fuentes.md` 1.1: el texto
# libre NO se repara -- es campo abierto y repararlo agrega invencion -- se
# relaja el matcher.
#
# Medido: el tolerante capta 560 filas y el ingenuo 558. La ganancia es de solo
# 2 filas, y el motivo es que las palabras que discriminan (`cortad`, `corte`,
# `interrump`, `bloque`) NO llevan acento; la unica que lo lleva es `desvio`.
# Se deja igual porque cuesta nada y porque el dia que alguien agregue
# `circulacion` o `interrupcion` a la lista, la tolerancia ya esta puesta.
RE_VIA = re.compile(r"(?i)ruta|RN ?\d|RP ?\d|paso fronter")
RE_CORTE = re.compile(
    r"(?i)cortad|corte|intransit|interrump|clausur|bloque|desv[ií?]o"
    r"|interrupci[oó?]n|circulaci[oó?]n"
)

CAMPOS_CORPUS = ("Situacion", "Caracterizacion", "Observ", "Efdanos", "SitiosAfec", "Causa")


class CorteExtraido(BaseModel):
    menciona_corte: bool
    ruta: str | None = None
    jurisdiccion: Literal["nacional", "provincial", "paso_fronterizo", "desconocida"] = "desconocida"
    provincia: str | None = None
    referencia_km: float | None = None
    referencia_texto: str | None = None
    tipo_corte: Literal["total", "parcial", "desvio", "restriccion_pesados", "desconocido"] = "desconocido"
    causa: Literal["crecida", "nieve", "alud", "derrumbe", "anegamiento",
                   "incendio", "estructural", "otro"] | None = None
    desvio_mencionado: str | None = None
    estado_final: Literal["normalizada", "abierto", "desconocido"] = "desconocido"
    cita_literal: str = Field(max_length=600)


SQL_TEXTOS = """
SELECT o.fuente, o.source_row_id, o.texto_libre, o.provincia, o.departamento,
       o.ocurrido_desde, e.nivel1
FROM observaciones_historicas o
JOIN eventos_historicos e ON e.id = o.evento_historico_id
WHERE o.texto_libre <> '{}'::jsonb
ORDER BY o.fuente, length(o.source_row_id), o.source_row_id
"""


def _filas(cur):
    cur.execute(SQL_TEXTOS)
    return cur.fetchall()


def escribir_corpus(cur) -> dict:
    """2a. Un fragmento por linea. No toca el texto: ni repara ni normaliza."""
    RUTA_CORPUS.parent.mkdir(parents=True, exist_ok=True)
    conteo: dict[tuple[str, str], int] = {}
    with RUTA_CORPUS.open("w", encoding="utf-8") as fh:
        for r in _filas(cur):
            for campo in CAMPOS_CORPUS:
                texto = (r["texto_libre"] or {}).get(campo)
                if not texto:
                    continue
                fh.write(json.dumps({
                    "fuente": r["fuente"],
                    "source_row_id": r["source_row_id"],
                    "campo": campo,
                    "texto": texto,
                    "fecha": r["ocurrido_desde"].date().isoformat() if r["ocurrido_desde"] else None,
                    "provincia": r["provincia"],
                    "departamento": r["departamento"],
                    "nivel1": r["nivel1"],
                    # `?` literal por acento perdido. La fuente C lo tiene en el
                    # 32,3 % de `Efdanos`. Se marca, no se repara.
                    "mojibake": "?" in texto,
                }, ensure_ascii=False) + "\n")
                conteo[(r["fuente"], campo)] = conteo.get((r["fuente"], campo), 0) + 1
    return {"archivo": str(RUTA_CORPUS), "por_fuente_campo": conteo,
            "total": sum(conteo.values())}


def candidatos(cur, *, fuentes: tuple[str, ...] = ("A", "B")) -> list[dict]:
    """Las filas que pasan el filtro de corte.

    Por defecto SOLO A y B, que es el alcance del prompt (255 en B + ~28 en A).
    La fuente C aporta otras 284, pero **no entran al gold**: C y B comparten
    10.570 claves (`docs/dedupe_fuentes.md` 3), asi que meterlas pondria el
    MISMO hecho dos veces en un set de evaluacion y lo contaria dos veces en
    precision y recall. Se pueden pedir con `fuentes=("A","B","C")` para otra
    cosa, pero no para medir.
    """
    salida = []
    for r in _filas(cur):
        if r["fuente"] not in fuentes:
            continue
        texto = " | ".join(str(v) for v in (r["texto_libre"] or {}).values() if v)
        if RE_VIA.search(texto) and RE_CORTE.search(texto):
            salida.append({
                "fuente": r["fuente"],
                "source_row_id": r["source_row_id"],
                "fecha": r["ocurrido_desde"].date().isoformat() if r["ocurrido_desde"] else None,
                "provincia": r["provincia"],
                "nivel1": r["nivel1"],
                "texto": texto[:4000],
            })
    return salida


def _ya_extraidos() -> set[tuple[str, str]]:
    """`(fuente, source_row_id)` que ya estan en el archivo."""
    if not RUTA_GOLD.exists():
        return set()
    hechos = set()
    for linea in RUTA_GOLD.read_text(encoding="utf-8").splitlines():
        if not linea.strip():
            continue
        try:
            d = json.loads(linea)
        except json.JSONDecodeError:
            continue
        hechos.add((d.get("fuente"), d.get("source_row_id")))
    return hechos


def escribir_gold(cur, *, limite: int | None = None, dry_run: bool = False,
                  rehacer: bool = False) -> dict:
    """2b. Extraccion con Sonnet. Sin LLM no se escribe nada.

    Un archivo de gold lleno de `null` es peor que ningun archivo: parece un
    entregable y no lo es. Por eso en `dry_run` NO se escribe el .jsonl.

    **RETOMA.** Abre en modo append y saltea lo ya extraido. La primera version
    abria con `"w"`: cuando la API se quedo sin credito en la fila 92 de 280,
    volver a correrlo habria truncado el archivo y tirado a la basura las 92 que
    si habian salido -- pagadas. Un proceso que gasta plata por fila no puede
    empezar de cero cada vez que se lo llama. Con `rehacer=True` si se rehace
    todo, que es lo que hay que usar cuando cambia el prompt o el esquema.
    """
    filas = candidatos(cur)
    hechos = set() if rehacer else _ya_extraidos()
    pendientes = [f for f in filas if (f["fuente"], f["source_row_id"]) not in hechos]
    if limite:
        pendientes = pendientes[:limite]
    resumen = {"candidatos": len(filas), "ya_estaban": len(hechos),
               "pendientes": len(pendientes), "extraidos": 0, "fallidos": 0,
               "sin_corte": 0, "costo_usd": 0.0}
    if dry_run:
        resumen["dry_run"] = True
        return resumen

    llm = ClienteLLM()
    sistema = cargar_prompt("extraer_corte_historico")
    RUTA_GOLD.parent.mkdir(parents=True, exist_ok=True)
    fallidos = []
    filas = pendientes
    modo = "w" if rehacer else "a"
    with RUTA_GOLD.open(modo, encoding="utf-8") as fh:
        for i, f in enumerate(filas, 1):
            try:
                obj, _uso, costo = llm.llamar_json(
                    MODELO, sistema, f["texto"], CorteExtraido, max_tokens=1200)
            except ExtraccionFallida as exc:
                resumen["fallidos"] += 1
                fallidos.append({"source_row_id": f["source_row_id"],
                                 "fuente": f["fuente"], "error": exc.error})
                continue
            except Exception as exc:  # noqa: BLE001
                # Corte duro del proveedor (credito agotado, 429 sostenido).
                # No es un fallo de extraccion de ESTA fila: es que no se puede
                # seguir. Se frena y se deja lo hecho en el archivo, que por eso
                # se abre en append y se escribe fila por fila.
                log.error("gold: corte del proveedor en la fila %d/%d: %s",
                          i, len(filas), exc)
                resumen["interrumpido"] = str(exc)[:200]
                break
            if obj is None:
                resumen["fallidos"] += 1
                continue
            resumen["costo_usd"] += costo or 0.0
            if not obj.menciona_corte:
                # Falso positivo del regex ("corte de energia", "corte de agua").
                # Se cuenta y NO se escribe: el gold es de cortes de ruta.
                resumen["sin_corte"] += 1
                continue
            fh.write(json.dumps({
                "source_row_id": f["source_row_id"],
                "fuente": f["fuente"],
                "fecha": f["fecha"],
                **obj.model_dump(exclude={"menciona_corte"}),
            }, ensure_ascii=False) + "\n")
            fh.flush()  # fila por fila: si se corta, lo pagado queda en disco
            resumen["extraidos"] += 1
            if i % 25 == 0:
                log.info("gold: %d/%d (US$ %.3f)", i, len(filas), resumen["costo_usd"])
    resumen["fallidos_detalle"] = fallidos[:10]
    return resumen
