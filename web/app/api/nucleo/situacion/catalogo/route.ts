import { NextResponse } from "next/server";
import { catalogoTerritorial } from "@/lib/territorio/consulta";

export const dynamic = "force-dynamic";
export async function GET() {
  try {
    return NextResponse.json(await catalogoTerritorial(), { headers: { "Cache-Control": "private, max-age=300" } });
  } catch {
    return NextResponse.json({ error: "No se pudieron leer las provincias y zonas." }, { status: 503 });
  }
}
