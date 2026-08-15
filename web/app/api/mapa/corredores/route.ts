import { NextResponse } from "next/server";
import { geojsonCorredores } from "@/lib/consultas";

export const dynamic = "force-dynamic";

export async function GET() {
  const coleccion = await geojsonCorredores();
  return NextResponse.json(coleccion);
}
