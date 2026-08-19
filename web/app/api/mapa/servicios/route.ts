import { NextResponse, type NextRequest } from "next/server";
import { TOPE_RASGOS_MAPA, geojsonServicios } from "@/lib/consultas";

export const dynamic = "force-dynamic";

const CATEGORIAS = ["hospital", "comisaria", "bomberos"] as const;

/** `?bbox=oeste,sur,este,norte` (opcional) y `?limite=` (tope de rasgos). */
function leerBbox(
  crudo: string | null,
): [number, number, number, number] | null {
  if (!crudo) return null;
  const partes = crudo.split(",").map(Number);
  if (partes.length !== 4 || partes.some((n) => !Number.isFinite(n))) return null;
  return [partes[0], partes[1], partes[2], partes[3]];
}

/**
 * Servicios de emergencia del CIPET (hospitales, comisarías, bomberos).
 *
 * Son 4.893 puntos: el tope por defecto de las otras capas (1.500) los
 * cortaría por la mitad sin que se note, así que acá el default sube a 6.000.
 * Sigue habiendo tope, y la respuesta informa `total`/`truncado`.
 *
 * `?categoria=` se valida contra la lista: el valor va a un cast a
 * `categoria_servicio` y un valor cualquiera sería un error de Postgres en vez
 * de una respuesta.
 */
export async function GET(peticion: NextRequest) {
  const params = peticion.nextUrl.searchParams;
  const categoriaCruda = params.get("categoria");
  if (categoriaCruda && !CATEGORIAS.includes(categoriaCruda as never)) {
    return NextResponse.json(
      { error: `categoria inválida: ${categoriaCruda}` },
      { status: 400 },
    );
  }
  const limiteCrudo = Number(params.get("limite"));
  const coleccion = await geojsonServicios({
    categoria: categoriaCruda,
    bbox: leerBbox(params.get("bbox")),
    limite:
      Number.isFinite(limiteCrudo) && limiteCrudo > 0
        ? limiteCrudo
        : Math.max(TOPE_RASGOS_MAPA, 6000),
  });
  return NextResponse.json(coleccion);
}
