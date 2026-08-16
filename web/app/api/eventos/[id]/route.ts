import { NextResponse } from "next/server";
import {
  listarObservacionesDeEvento,
  listarRevisionesDeEvento,
  obtenerEvento,
} from "@/lib/consultas";

export const dynamic = "force-dynamic";

export async function GET(
  _peticion: Request,
  { params }: { params: Promise<{ id: string }> },
) {
  const { id } = await params;
  const eventoId = Number(id);

  if (!Number.isInteger(eventoId) || eventoId <= 0) {
    return NextResponse.json({ error: "Id inválido" }, { status: 400 });
  }

  const evento = await obtenerEvento(eventoId);
  if (!evento) {
    return NextResponse.json({ error: "Evento no encontrado" }, { status: 404 });
  }

  const [observaciones, revisiones] = await Promise.all([
    listarObservacionesDeEvento(eventoId),
    listarRevisionesDeEvento(eventoId),
  ]);
  return NextResponse.json({ evento, observaciones, revisiones });
}
