import { idPositivo } from "@/lib/nucleo/normalizar";
import { NextResponse } from "next/server";
import { obtenerDetalleEvento } from "@/lib/nucleo/consultas-nucleo";

export const dynamic = "force-dynamic";

export async function GET(
  _: unknown,
  { params }: { params: Promise<{ id: string }> },
) {
  try {
    const { id } = await params;
    const idNum = idPositivo(id);

    if (idNum === null) {
      return NextResponse.json({ error: "El identificador debe ser un entero positivo." }, { status: 400 });
    }

    const resultado = await obtenerDetalleEvento(idNum);
    if (!resultado) {
      return NextResponse.json({ error: "no encontrado" }, { status: 404 });
    }

    return NextResponse.json(resultado);
  } catch {
    return NextResponse.json({ error: "No se pudo consultar la ficha del parte." }, { status: 503 });
  }
}
