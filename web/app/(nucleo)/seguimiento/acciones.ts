"use server";

import { revalidatePath } from "next/cache";
import { sql } from "@/lib/db";
import { claveValida, errorDeRegistro, type Actualizacion } from "@/data/seguimiento";

export async function guardarSeguimiento(a: Actualizacion) {
  const valido = (v: number | null) => v === null || (Number.isSafeInteger(v) && v > 0);
  if (typeof a?.clave !== "string" || !claveValida(a.clave) || typeof a.abierto !== "boolean" ||
      !valido(a.amenaza) || !valido(a.anterior) || typeof a.responsable !== "string" ||
      !a.responsable.trim() || a.responsable.length > 160 || typeof a.nota !== "string" ||
      !a.nota.trim() || a.nota.length > 4000) {
    return { error: "Completá el responsable y el motivo del seguimiento." };
  }
  if (a.revisar !== null && (typeof a.revisar !== "string" || !a.revisar.endsWith("-03:00") ||
      !Number.isFinite(Date.parse(a.revisar)) || Date.parse(a.revisar) <= Date.now())) {
    return { error: "La próxima revisión debe estar en el futuro. Usá la hora de Argentina." };
  }
  try {
    await sql`SELECT registrar_seguimiento(${a.clave},${a.amenaza},${a.anterior},${a.abierto},
                    ${a.responsable.trim()},${a.nota.trim()},${a.revisar})`;
  } catch (error) {
    return { error: errorDeRegistro(error) };
  }
  revalidatePath("/seguimiento");
  revalidatePath("/");
  return { error: null };
}
