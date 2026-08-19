"use server";

import { revalidatePath } from "next/cache";
import { firmarConsecuenciaEnDb, guardarVeredictoEnDb } from "@/lib/consultas";
// La escala de consecuencias vive en `consecuencias.ts` y no acá: un archivo
// "use server" sólo puede exportar funciones async, así que ni el tipo ni la
// lista pueden salir de este módulo aunque sea donde se validan.
import { CONSECUENCIAS, type Consecuencia } from "./consecuencias";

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

/**
 * "¿Qué pasó en la ruta?" — la firma humana sobre un hecho ya catalogado.
 *
 * Escribe en `impactos`, NO en `events`: son cosas distintas y mezclarlas
 * rompería la métrica de anticipación (ver la migración 043). El veredicto
 * `correcto/incorrecto/no_es_vial` de arriba dice si la FUENTE acertó; éste
 * dice qué pasó en la CALZADA, que es lo único contra lo cual se pueden
 * calibrar umbrales algún día.
 *
 * Toca todas las filas del hecho (una por fenómeno y tramo) de una sola vez:
 * el humano opina sobre el hecho, no sobre cada fenómeno.
 */
export async function guardarConsecuencia(
  hechoId: number,
  consecuencia: Consecuencia,
  notas: string,
) {
  if (!Number.isInteger(hechoId) || hechoId <= 0) {
    throw new Error("Id de hecho inválido");
  }
  if (!CONSECUENCIAS.includes(consecuencia)) {
    throw new Error("Consecuencia inválida");
  }

  const limpias = notas.trim();
  await firmarConsecuenciaEnDb(hechoId, consecuencia, limpias === "" ? null : limpias);
  revalidatePath("/revision");
}
