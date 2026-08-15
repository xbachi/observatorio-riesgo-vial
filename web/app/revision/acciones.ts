"use server";

import { revalidatePath } from "next/cache";
import { guardarVeredictoEnDb } from "@/lib/consultas";

export type Veredicto = "correcto" | "incorrecto" | "no_es_vial";

const VEREDICTOS: Veredicto[] = ["correcto", "incorrecto", "no_es_vial"];

/**
 * Guarda el veredicto humano de un evento. Si es `incorrecto` o `no_es_vial`
 * el evento además pasa a estado `desmentido`.
 */
export async function guardarVeredicto(
  eventoId: number,
  veredicto: Veredicto,
  notas: string,
) {
  if (!Number.isInteger(eventoId) || eventoId <= 0) {
    throw new Error("Id de evento inválido");
  }
  if (!VEREDICTOS.includes(veredicto)) {
    throw new Error("Veredicto inválido");
  }

  const limpias = notas.trim();
  await guardarVeredictoEnDb(eventoId, veredicto, limpias === "" ? null : limpias);
  revalidatePath("/revision");
}
