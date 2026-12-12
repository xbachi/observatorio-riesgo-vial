import { NextResponse, type NextRequest } from "next/server";
import { CAPAS, type Capa } from "@/data/territorio";
import { leerCapa } from "@/lib/territorio/capas";
import { leerFiltros, FiltroInvalido } from "@/lib/territorio/filtros";

import { respuestaTerritorial } from "@/lib/territorio/respuesta";

export const dynamic = "force-dynamic";
export async function GET(req: NextRequest, { params }: { params: Promise<{ capa: string }> }) {
  const { capa } = await params;
  if (!CAPAS.includes(capa as Capa)) return NextResponse.json({ error: "Capa desconocida." }, { status: 404 });
  try {
    const p = req.nextUrl.searchParams;
    const corte = p.get("corte");
    if (corte !== null && (!/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)$/.test(corte)
      || !Number.isFinite(Date.parse(corte)) || Math.abs(Date.parse(corte) - Date.now()) > 60 * 60 * 1000)) {
      throw new FiltroInvalido("Actualizá el mapa antes de consultar la capa.");
    }
    const datos = await leerCapa(capa as Capa, leerFiltros(p), corte);
    return await respuestaTerritorial(req, datos);
  } catch (error) {
    if (error instanceof FiltroInvalido) return NextResponse.json({ error: error.message }, { status: 400 });
    return NextResponse.json({ error: "No se pudo consultar la capa." }, { status: 503 });
  }
}
