import { NextResponse, type NextRequest } from "next/server";
import { situacionTerritorial } from "@/lib/territorio/consulta";
import { leerFiltros, FiltroInvalido } from "@/lib/territorio/filtros";

import { respuestaTerritorial } from "@/lib/territorio/respuesta";

export const dynamic = "force-dynamic";
export async function GET(req: NextRequest) {
  try {
    const datos = await situacionTerritorial(leerFiltros(req.nextUrl.searchParams));
    return await respuestaTerritorial(req, datos);
  } catch (error) {
    if (error instanceof FiltroInvalido) return NextResponse.json({ error: error.message }, { status: 400 });
    return NextResponse.json({ error: "No se pudo consultar la situación vial." }, { status: 503 });
  }
}
