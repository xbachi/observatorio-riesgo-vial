import { NextResponse, type NextRequest } from "next/server";
import { esVentanaValida } from "@/lib/formato";
import { idPositivo, rutaCanonica } from "@/lib/nucleo/normalizar";
import { calculosDeParte } from "@/lib/nucleo/consultas-nucleo";
import { sql } from "@/lib/db";

export const dynamic = "force-dynamic";

export async function GET(req: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  const evento = idPositivo((await params).id);
  const p = req.nextUrl.searchParams;
  const pagina = idPositivo(p.get("pagina") ?? "1");
  const ruta = p.get("ruta")?.trim() || null;
  const ventana = p.has("ventana") ? idPositivo(p.get("ventana") ?? "") : null;
  const vigentes = p.get("vigentes") ?? "0";
  if (!evento || !pagina || pagina > 1_000_000 || (ruta && (ruta.length > 80 || /\p{Cc}/u.test(ruta))) ||
      (p.has("ventana") && (!ventana || !esVentanaValida(ventana))) || !["1", "0"].includes(vigentes)) {
    return NextResponse.json({ error: "Revisá la página, la ruta y el horizonte." }, { status: 400 });
  }
  try {
    const [existe] = await sql`SELECT 1 FROM events WHERE id=${evento}`;
    if (!existe) return NextResponse.json({ error: "El parte no existe." }, { status: 404 });
    const datos = await calculosDeParte(evento, pagina, ruta && rutaCanonica(ruta), ventana, vigentes === "1");
    return NextResponse.json(datos, { headers: { "Cache-Control": "private, no-store" } });
  } catch {
    return NextResponse.json({ error: "No se pudieron consultar los cálculos del parte." }, { status: 503 });
  }
}
