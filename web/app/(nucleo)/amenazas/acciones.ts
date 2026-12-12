"use server";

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
  responsable = "dashboard",
  observacion: ObservacionDeAlerta = {},
) {
  if (!Number.isInteger(alertaId) || alertaId <= 0) {
    throw new Error("Id de alerta inválido");
  }
  if (!DECISIONES.includes(decision)) {
    throw new Error("Decisión inválida");
  }
  if (quePaso !== null && !CONSECUENCIAS.includes(quePaso)) {
    throw new Error("Consecuencia inválida");
  }

  if (!responsable.trim() || responsable.length > 160 || notas.length > 4000) {
    throw new Error("Revisá el responsable y la extensión de las notas");
  }
  const limpias = notas.trim();
  await responderAlertaEnDb(
    alertaId,
    decision,
    quePaso,
    limpias === "" ? null : limpias,
    responsable.trim(),
    observacion,
  );
  revalidatePath("/amenazas");
  revalidatePath("/");
  revalidatePath("/revision");
  revalidatePath("/metricas");
}
