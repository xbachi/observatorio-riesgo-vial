"use server";

import { errorDeRegistro } from "@/data/seguimiento";
import { revalidatePath } from "next/cache";
import { responderAlertaEnDb, type ObservacionDeAlerta } from "@/lib/consultas";
import { CONSECUENCIAS, type Consecuencia } from "@/app/(nucleo)/revision/consecuencias";
import { DECISIONES, type Decision } from "@/components/alertas-decisiones";

/** La decisión se puede registrar antes de conocer la consecuencia. */
export async function responderAlerta(
  alertaId: number,
  decision: Decision,
  quePaso: Consecuencia | null,
  notas: string,
  responsable: string,
  observacion: ObservacionDeAlerta,
  version: number | null,
) {
  if (!Number.isSafeInteger(alertaId) || alertaId <= 0 ||
      (version !== null && (!Number.isSafeInteger(version) || version < 1)) ||
      !DECISIONES.includes(decision) || (quePaso !== null && !CONSECUENCIAS.includes(quePaso)) ||
      !observacion || typeof observacion !== "object" || typeof responsable !== "string" ||
      !responsable.trim() || responsable.length > 160 || typeof notas !== "string" || notas.length > 4000) {
    return { error: "Verificá la decisión, el responsable y la extensión de las notas." };
  }
  if (observacion.evidencia != null && typeof observacion.evidencia !== "string" ||
      observacion.tramo_id != null && !Number.isSafeInteger(observacion.tramo_id) ||
      observacion.inicio_confirmado != null && typeof observacion.inicio_confirmado !== "boolean" ||
      observacion.hora_desconocida != null && typeof observacion.hora_desconocida !== "boolean" ||
      (observacion.inicio_confirmado && !observacion.desde) ||
      (observacion.hasta && !observacion.desde)) {
    return { error: "Comprobá los datos de la observación." };
  }
  try {
    await responderAlertaEnDb(alertaId, decision, quePaso, notas.trim() || null,
      responsable.trim(), observacion, version);
  } catch (error) {
    return { error: errorDeRegistro(error) };
  }
  revalidatePath("/amenazas");
  revalidatePath("/");
  revalidatePath("/revision");
  revalidatePath("/metricas");
  return { error: null };
}
