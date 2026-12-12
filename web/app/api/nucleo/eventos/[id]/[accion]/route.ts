import { idPositivo } from "@/lib/nucleo/normalizar";
import { NextResponse, type NextRequest } from "next/server";
import {
  confirmarEvento,
  descartarEvento,
  editarEvento,
  combinarEventos,
} from "@/lib/nucleo/consultas-nucleo";
import { EntradaInvalida } from "@/lib/nucleo/validar-carga";
import { errorDeRegistro } from "@/data/seguimiento";
import type { CambiosEdicion, FirmaEdicion } from "@/data/tipos-front";

export const dynamic = "force-dynamic";

export async function POST(
  peticion: NextRequest,
  { params }: { params: Promise<{ id: string; accion: string }> },
) {
  try {
    const { id, accion } = await params;
    const idNum = idPositivo(id);

    if (idNum === null) {
      return NextResponse.json({ error: "El identificador debe ser un entero positivo." }, { status: 400 });
    }

    const cuerpo = await peticion.json().catch(() => null);
    if (!cuerpo || typeof cuerpo !== "object" || Array.isArray(cuerpo)) {
      throw new EntradaInvalida("Revisá los datos enviados.");
    }
    if (cuerpo.nota != null && (typeof cuerpo.nota !== "string" || cuerpo.nota.length > 4000)) {
      throw new EntradaInvalida("La nota admite hasta 4000 caracteres.");
    }
    // El panel firma las correcciones y comprueba la versión observada. Los
    // clientes previos que no envían firma conservan su autor «dashboard».
    const firma: FirmaEdicion | undefined = cuerpo.firma;
    if (process.env.OBSERVATORIO_GUARDIA === "1" &&
        (accion === "editar" || accion === "combinar") && !firma) {
      throw new EntradaInvalida("Indicá el responsable y revisá la versión del parte.");
    }
    const versionValida = (valor: unknown) => typeof valor === "string" && /^[a-f0-9]{32}$/.test(valor);
    if (firma !== undefined && (!firma || typeof firma.actor !== "string" || !firma.actor.trim() ||
        firma.actor.length > 160 || !versionValida(firma.version) ||
        (accion === "combinar" && !versionValida(firma.versionDestino)))) {
      throw new EntradaInvalida("Indicá el responsable y revisá la versión del parte.");
    }

    switch (accion) {
      case "reabrir":
      case "confirmar": {
        const nota = cuerpo.nota ?? null;
        const resultado = await confirmarEvento(idNum, nota, accion === "reabrir", firma);
        return NextResponse.json(resultado);
      }

      case "editar": {
        const cambios = cuerpo.cambios as CambiosEdicion;
        if (!cambios || typeof cambios !== "object" || Array.isArray(cambios)) {
          throw new EntradaInvalida("Indicá los cambios del parte.");
        }
        const resultado = await editarEvento(idNum, cambios, firma);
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
          firma,
        );
        return NextResponse.json(resultado);
      }

      case "combinar": {
        const idDestino = Number(cuerpo.idDestino);
        if (!Number.isSafeInteger(idDestino) || idDestino < 1) {
          return NextResponse.json(
            { error: "idDestino debe ser un número" },
            { status: 400 },
          );
        }
        const resultado = await combinarEventos(idNum, idDestino, firma);
        return NextResponse.json(resultado);
      }

      default:
        return NextResponse.json({ error: "acción desconocida" }, { status: 400 });
    }
  } catch (error) {
    if (error instanceof EntradaInvalida) {
      return NextResponse.json({ error: error.message }, { status: 400 });
    }
    const codigo = (error as { code?: string })?.code;
    const status = codigo === "P0152" ? 409 : codigo?.startsWith("22") ? 400 : 500;
    if (status === 500) console.error("No se pudo registrar la intervención", codigo);
    return NextResponse.json({ error: errorDeRegistro(error) }, { status });
  }
}
