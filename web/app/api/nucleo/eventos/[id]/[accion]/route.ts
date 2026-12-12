import { NextResponse, type NextRequest } from "next/server";
import {
  confirmarEvento,
  descartarEvento,
  editarEvento,
  combinarEventos,
} from "@/lib/nucleo/consultas-nucleo";
import type { CambiosEdicion } from "@/data/tipos-front";

export const dynamic = "force-dynamic";

export async function POST(
  peticion: NextRequest,
  { params }: { params: Promise<{ id: string; accion: string }> },
) {
  try {
    const { id, accion } = await params;
    const idNum = Number(id);

    if (!Number.isFinite(idNum)) {
      return NextResponse.json({ error: "id debe ser un número" }, { status: 400 });
    }

    const cuerpo = await peticion.json();

    switch (accion) {
      case "reabrir":
      case "confirmar": {
        const nota = cuerpo.nota ?? null;
        const resultado = await confirmarEvento(idNum, nota, accion === "reabrir");
        return NextResponse.json(resultado);
      }

      case "editar": {
        const cambios = cuerpo.cambios as CambiosEdicion;
        const resultado = await editarEvento(idNum, cambios);
        return NextResponse.json(resultado);
      }

      case "descartar": {
        const veredicto = cuerpo.veredicto as string;
        if (!["incorrecto", "no_es_vial"].includes(veredicto)) {
          return NextResponse.json(
            { error: "veredicto debe ser 'incorrecto' o 'no_es_vial'" },
            { status: 400 },
          );
        }
        const nota = cuerpo.nota ?? null;
        const resultado = await descartarEvento(
          idNum,
          veredicto as "incorrecto" | "no_es_vial",
          nota,
        );
        return NextResponse.json(resultado);
      }

      case "combinar": {
        const idDestino = Number(cuerpo.idDestino);
        if (!Number.isFinite(idDestino)) {
          return NextResponse.json(
            { error: "idDestino debe ser un número" },
            { status: 400 },
          );
        }
        const resultado = await combinarEventos(idNum, idDestino);
        return NextResponse.json(resultado);
      }

      default:
        return NextResponse.json({ error: "acción desconocida" }, { status: 400 });
    }
  } catch (error) {
    const mensaje = error instanceof Error ? error.message : "error desconocido";
    return NextResponse.json({ error: mensaje }, { status: 500 });
  }
}
