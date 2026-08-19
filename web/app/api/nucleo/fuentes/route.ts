import { NextResponse } from "next/server";
import { listarFuentesNucleo } from "@/lib/nucleo/consultas-nucleo";

export const dynamic = "force-dynamic";

export async function GET() {
  try {
    const resultado = await listarFuentesNucleo();
    return NextResponse.json(resultado);
  } catch (error) {
    const mensaje = error instanceof Error ? error.message : "error desconocido";
    return NextResponse.json({ error: mensaje }, { status: 500 });
  }
}
