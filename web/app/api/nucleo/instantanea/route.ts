import { NextResponse } from "next/server";
import { instantaneaInicial } from "@/lib/nucleo/consultas-nucleo";

export const dynamic = "force-dynamic";

export async function GET() {
  try {
    const resultado = await instantaneaInicial();
    return NextResponse.json(resultado);
  } catch (error) {
    const mensaje = error instanceof Error ? error.message : "error desconocido";
    return NextResponse.json({ error: mensaje }, { status: 500 });
  }
}
