import { NextResponse, type NextRequest } from "next/server";
import { crearCargaManual } from "@/lib/nucleo/consultas-nucleo";
import { EntradaInvalida, leerCarga } from "@/lib/nucleo/validar-carga";

export const dynamic = "force-dynamic";

export async function POST(peticion: NextRequest) {
  try {
    const carga = leerCarga(await peticion.json());
    const resultado = await crearCargaManual(carga);
    return NextResponse.json(resultado);
  } catch (error) {
    if (error instanceof SyntaxError) {
      return NextResponse.json({ error: "No se pudo leer la carga." }, { status: 400 });
    }
    if (error instanceof EntradaInvalida) {
      return NextResponse.json({ error: error.message }, { status: 400 });
    }
    if ((error as { code?: string })?.code === "23505") {
      return NextResponse.json({ error: "Este parte ya se registró. Revisá la carga anterior." }, { status: 409 });
    }
    console.error("Error al registrar carga manual", (error as { code?: string })?.code);
    return NextResponse.json({ error: "No se pudo confirmar el registro. Revisá Partes antes de reintentar." }, { status: 500 });
  }
}
