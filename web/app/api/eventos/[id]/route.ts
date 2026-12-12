import { idPositivo } from "@/lib/nucleo/normalizar";
import { NextResponse } from "next/server";
import {
  listarObservacionesDeEvento,
  listarRevisionesDeEvento,
  obtenerEvento,
  serviciosCercaDeEvento,
} from "@/lib/consultas";

export const dynamic = "force-dynamic";

export async function GET(
  _peticion: Request,
  { params }: { params: Promise<{ id: string }> },
) {
  const { id } = await params;
  const eventoId = idPositivo(id);

  if (eventoId === null) {
    return NextResponse.json({ error: "Id inválido" }, { status: 400 });
  }

  const evento = await obtenerEvento(eventoId);
  if (!evento) {
    return NextResponse.json({ error: "Evento no encontrado" }, { status: 404 });
  }

  // `servicios` es CONTEXTO operativo (catálogo CIPET): qué hay cerca si el
  // tramo se corta. No afecta severidad, confianza ni amenaza, y viaja vacío
  // cuando el evento no tiene geometría o no hay nada dentro del tope.
  const [observaciones, revisiones, servicios] = await Promise.all([
    listarObservacionesDeEvento(eventoId),
    listarRevisionesDeEvento(eventoId),
    serviciosCercaDeEvento(eventoId),
  ]);
  return NextResponse.json({ evento, observaciones, revisiones, servicios });
}
