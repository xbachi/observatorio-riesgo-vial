import { NextResponse, type NextRequest } from "next/server";
import { eventosComoSeVeian } from "@/lib/nucleo/consultas-nucleo";

export const dynamic = "force-dynamic";

const INICIO_HISTORIA = new Date("2026-08-15T00:00:00Z");

export async function GET(peticion: NextRequest) {
  try {
    const params = peticion.nextUrl.searchParams;
    const instanteStr = params.get("instante");

    if (!instanteStr) {
      return NextResponse.json(
        { error: "falta el parámetro instante (ISO8601)" },
        { status: 400 },
      );
    }

    let instante: Date;
    try {
      instante = new Date(instanteStr);
      if (isNaN(instante.getTime())) throw new Error();
    } catch {
      return NextResponse.json(
        { error: "instante no es válido (debe ser ISO8601)" },
        { status: 400 },
      );
    }

    if (instante < INICIO_HISTORIA) {
      return NextResponse.json({
        fuera_de_historia: true,
        mensaje: "el histórico del observatorio comienza el 2026-08-15",
        eventos: [],
      });
    }

    const eventos = await eventosComoSeVeian(instante);
    return NextResponse.json({ eventos });
  } catch (error) {
    const mensaje = error instanceof Error ? error.message : "error desconocido";
    return NextResponse.json({ error: mensaje }, { status: 500 });
  }
}
