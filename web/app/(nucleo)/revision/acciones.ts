"use server";

import { revalidatePath } from "next/cache";
import { errorDeRegistro } from "@/data/seguimiento";
import { firmarConsecuenciaEnDb } from "@/lib/consultas";
import { confirmarEvento, descartarEvento } from "@/lib/nucleo/consultas-nucleo";
import { CONSECUENCIAS, type Consecuencia } from "./consecuencias";

export type Veredicto = "correcto" | "incorrecto" | "no_es_vial" | "reabrir";
const VEREDICTOS: Veredicto[] = ["correcto", "incorrecto", "no_es_vial", "reabrir"];

function valido(id: number, version: string, actor: string, nota: string) {
  return Number.isSafeInteger(id) && id > 0 && typeof version === "string" && /^[a-f0-9]{32}$/.test(version) &&
    typeof actor === "string" && !!actor.trim() && actor.length <= 160 &&
    typeof nota === "string" && !!nota.trim() && nota.length <= 4000;
}

function refrescar(id: number) {
  for (const ruta of ["/", "/revision", "/metricas", "/amenazas", "/seguimiento", `/eventos/${id}`]) {
    revalidatePath(ruta);
  }
}

export async function guardarVeredicto(
  eventoId: number, version: string, veredicto: Veredicto, actor: string, nota: string,
) {
  if (!valido(eventoId,version,actor,nota) || !VEREDICTOS.includes(veredicto)) {
    return { error: "Completá la revisión con tu nombre o turno y el motivo." };
  }
  const turno = { actor: actor.trim(), version };
  try {
    if (veredicto === "correcto" || veredicto === "reabrir") {
      await confirmarEvento(eventoId,nota.trim(),veredicto === "reabrir",turno);
    } else {
      await descartarEvento(eventoId,veredicto,nota.trim(),turno);
    }
  } catch (error) {
    return { error: errorDeRegistro(error), obsoleto: (error as {code?: string})?.code === "P0152" };
  }
  refrescar(eventoId);
  return { error: null };
}

export async function guardarConsecuencia(
  hechoId: number, tramoId: number, version: string, consecuencia: Consecuencia, actor: string, nota: string,
) {
  if (!valido(hechoId,version,actor,nota) || !Number.isSafeInteger(tramoId) || tramoId<=0 ||
      !CONSECUENCIAS.includes(consecuencia)) {
    return { error: "Verificá el tramo, la consecuencia y la fuente de la observación." };
  }
  try {
    await firmarConsecuenciaEnDb(hechoId,tramoId,version,consecuencia,actor.trim(),nota.trim());
  } catch (error) {
    return { error: errorDeRegistro(error), obsoleto: (error as {code?: string})?.code === "P0152" };
  }
  refrescar(hechoId);
  return { error: null };
}
