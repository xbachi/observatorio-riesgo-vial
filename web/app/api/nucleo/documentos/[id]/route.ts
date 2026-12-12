import { idPositivo } from "@/lib/nucleo/normalizar";
import { NextResponse } from "next/server";
import { obtenerDetalleDocumento } from "@/lib/nucleo/consultas-nucleo";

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

    const resultado = await obtenerDetalleDocumento(idNum);
    if (!resultado) {
      return NextResponse.json({ error: "no encontrado" }, { status: 404 });
    }

    return NextResponse.json(resultado);
  } catch (error) {
    const mensaje = error instanceof Error ? error.message : "error desconocido";
    return NextResponse.json({ error: mensaje }, { status: 500 });
  }
}
