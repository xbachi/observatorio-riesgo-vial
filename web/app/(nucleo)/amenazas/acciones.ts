"use server";

import { revalidatePath } from "next/cache";
import { responderAlertaEnDb } from "@/lib/consultas";
import { CONSECUENCIAS, type Consecuencia } from "@/app/(nucleo)/revision/consecuencias";
import { DECISIONES, type Decision } from "@/components/alertas-decisiones";

/**
 * Responder la alerta ACÁ MISMO es todo el diseño.
 *
 * El catálogo de `impactos` tiene miles de filas y cero firmadas por un humano,
 * y el backtest ya dijo que sin esas firmas sigue en "no calculable". Nadie
 * sostiene media hora diaria de revisar una cola; casi todo el mundo responde un
 * aviso que le llegó. Por eso el formulario vive pegado a la alerta y no en una
 * pantalla de revisión aparte.
 *
 * `quePaso` es opcional a propósito: la decisión se toma ahora y el resultado se
 * sabe después. Una respuesta con decisión y sin resultado es válida y útil.
 */
export async function responderAlerta(
  alertaId: number,
  decision: Decision,
  quePaso: Consecuencia | null,
  notas: string,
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

  const limpias = notas.trim();
  await responderAlertaEnDb(
    alertaId,
    decision,
    quePaso,
    limpias === "" ? null : limpias,
  );
  revalidatePath("/amenazas");
}
