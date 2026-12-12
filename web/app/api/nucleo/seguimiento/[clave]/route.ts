import { NextResponse, type NextRequest } from "next/server";
import { claveValida } from "@/data/seguimiento";
import { leerHistorial } from "@/lib/seguimiento";

export const dynamic = "force-dynamic";
export async function GET(req: NextRequest, { params }: { params: Promise<{ clave: string }> }) {
  const { clave } = await params;
  const valor = req.nextUrl.searchParams.get("antes");
  const antes = valor == null ? null : Number(valor);
  if (!claveValida(clave) || (antes !== null && (!Number.isSafeInteger(antes) || antes < 1))) {
    return NextResponse.json({ error: "Referencia inválida." }, { status: 400 });
  }
  try {
    return NextResponse.json(await leerHistorial(clave, antes), {
      headers: { "Cache-Control": "private, no-store" },
    });
  } catch {
    return NextResponse.json({ error: "No se pudo consultar el historial." }, { status: 503 });
  }
}
