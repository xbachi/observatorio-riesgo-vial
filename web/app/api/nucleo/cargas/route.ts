import { NextResponse, type NextRequest } from "next/server";
import { crearCargaManual } from "@/lib/nucleo/consultas-nucleo";
import type { CargaManual } from "@/data/tipos-front";

export const dynamic = "force-dynamic";

export async function POST(peticion: NextRequest) {
  try {
    const carga = (await peticion.json()) as CargaManual;
    const resultado = await crearCargaManual(carga);
    return NextResponse.json(resultado);
  } catch (error) {
    const mensaje = error instanceof Error ? error.message : "error desconocido";
    return NextResponse.json({ error: mensaje }, { status: 500 });
  }
}
