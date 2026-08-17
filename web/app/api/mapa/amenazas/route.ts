import { NextResponse, type NextRequest } from "next/server";
import { TOPE_RASGOS_MAPA, geojsonAmenazas } from "@/lib/consultas";

export const dynamic = "force-dynamic";

/** `?bbox=oeste,sur,este,norte` (opcional) y `?limite=` (tope de rasgos). */
function leerBbox(
  crudo: string | null,
): [number, number, number, number] | null {
  if (!crudo) return null;
  const partes = crudo.split(",").map(Number);
  if (partes.length !== 4 || partes.some((n) => !Number.isFinite(n))) return null;
  return [partes[0], partes[1], partes[2], partes[3]];
}

export async function GET(peticion: NextRequest) {
  const params = peticion.nextUrl.searchParams;
  const limiteCrudo = Number(params.get("limite"));
  const coleccion = await geojsonAmenazas({
    bbox: leerBbox(params.get("bbox")),
    limite: Number.isFinite(limiteCrudo) && limiteCrudo > 0
      ? limiteCrudo
      : TOPE_RASGOS_MAPA,
  });
  return NextResponse.json(coleccion);
}
