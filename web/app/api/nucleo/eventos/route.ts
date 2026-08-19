import { NextResponse, type NextRequest } from "next/server";
import { listarEventosNucleo } from "@/lib/nucleo/consultas-nucleo";
import {
  CATEGORIAS_AMENAZA,
  SITUACIONES,
  SUBCATEGORIAS,
  type FiltrosEventos,
} from "@/data/tipos-front";
import { SEVERIDADES } from "@/data/tipos";

export const dynamic = "force-dynamic";

/**
 * Lista separada por comas, quedándose SÓLO con los valores del vocabulario.
 * Un valor inventado se descarta en silencio en vez de tumbar la consulta: un
 * filtro de más en la URL no es motivo para no mostrar nada, y filtrar por él
 * tal cual llegó sería pasarle texto arbitrario al `= ANY` del SQL.
 */
function lista<T extends string>(
  crudo: string | null,
  permitidos: readonly T[],
): T[] | undefined {
  if (!crudo) return undefined;
  const validos = crudo.split(",").filter((v): v is T => (permitidos as readonly string[]).includes(v));
  return validos.length > 0 ? validos : undefined;
}

export async function GET(peticion: NextRequest) {
  try {
    const params = peticion.nextUrl.searchParams;

    // `idsVisibles` NO viaja por HTTP: es el recorte "sólo lo que está en el
    // mapa", que depende del viewport y lo aplica el cliente sobre la
    // instantánea que ya tiene.
    const filtros: FiltrosEventos = {
      situaciones: lista(params.get("situaciones"), SITUACIONES),
      severidades: lista(params.get("severidades"), SEVERIDADES),
      categorias: lista(params.get("categorias"), CATEGORIAS_AMENAZA),
      subcategorias: lista(params.get("subcategorias"), SUBCATEGORIAS),
      soloPendientes: ["1", "true"].includes(params.get("soloPendientes") ?? ""),
      texto: params.get("texto") ?? undefined,
    };

    return NextResponse.json(await listarEventosNucleo(filtros));
  } catch (error) {
    const mensaje = error instanceof Error ? error.message : "error desconocido";
    return NextResponse.json({ error: mensaje }, { status: 500 });
  }
}
