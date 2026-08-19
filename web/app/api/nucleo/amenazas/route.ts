import { NextResponse, type NextRequest } from "next/server";
import { listarAmenazasNucleo } from "@/lib/nucleo/consultas-nucleo";
import type { VentanaHoras } from "@/data/tipos";

export const dynamic = "force-dynamic";

const VENTANAS_VALIDAS = [6, 12, 24, 72, 168] as const;

export async function GET(peticion: NextRequest) {
  try {
    const params = peticion.nextUrl.searchParams;
    const ventanaStr = params.get("ventana") ?? "24";
    const ventana = Number(ventanaStr);

    if (!Number.isFinite(ventana) || !VENTANAS_VALIDAS.includes(ventana as VentanaHoras)) {
      return NextResponse.json(
        { error: "ventana debe ser 6, 12, 24, 72 o 168" },
        { status: 400 },
      );
    }

    const resultado = await listarAmenazasNucleo(ventana as VentanaHoras);
    return NextResponse.json(resultado);
  } catch (error) {
    const mensaje = error instanceof Error ? error.message : "error desconocido";
    return NextResponse.json({ error: mensaje }, { status: 500 });
  }
}
