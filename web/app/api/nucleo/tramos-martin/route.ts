import { NextResponse, type NextRequest } from "next/server";
import {
  marcarLugarMartín,
  listarLugaresMartín,
} from "@/lib/nucleo/consultas-martin";

export const dynamic = "force-dynamic";

/**
 * POST: marca un lugar sobre la ruta.
 * Cuerpo: { nombre: string, lat: number, lng: number }
 */
export async function POST(request: NextRequest) {
  try {
    const { nombre, lat, lng } = (await request.json()) as {
      nombre?: unknown;
      lat?: unknown;
      lng?: unknown;
    };

    // Validación básica
    if (typeof nombre !== "string" || !nombre.trim()) {
      return NextResponse.json(
        { error: "nombre es requerido y debe ser texto" },
        { status: 400 }
      );
    }

    if (typeof lat !== "number" || !Number.isFinite(lat)) {
      return NextResponse.json(
        { error: "lat debe ser un número válido" },
        { status: 400 }
      );
    }

    if (typeof lng !== "number" || !Number.isFinite(lng)) {
      return NextResponse.json(
        { error: "lng debe ser un número válido" },
        { status: 400 }
      );
    }

    // Snap y creación
    const resultado = await marcarLugarMartín(nombre.trim(), lat, lng);

    return NextResponse.json(resultado, { status: 201 });
  } catch (error) {
    const mensaje = error instanceof Error ? error.message : "error desconocido";
    return NextResponse.json({ error: mensaje }, { status: 500 });
  }
}

/**
 * GET: lista los lugares marcados.
 */
export async function GET() {
  try {
    const lugares = await listarLugaresMartín();
    return NextResponse.json(lugares);
  } catch (error) {
    const mensaje = error instanceof Error ? error.message : "error desconocido";
    return NextResponse.json({ error: mensaje }, { status: 500 });
  }
}
