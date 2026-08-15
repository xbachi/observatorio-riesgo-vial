import { NextResponse } from "next/server";
import { geojsonEventos } from "@/lib/consultas";

export const dynamic = "force-dynamic";

export async function GET() {
  const coleccion = await geojsonEventos();
  return NextResponse.json(coleccion);
}
