import { NextResponse, type NextRequest } from "next/server";
import { sql } from "@/lib/db";

export const dynamic = "force-dynamic";

function idValido(crudo: string): number | null {
  const id = Number(crudo);
  return Number.isInteger(id) && id > 0 ? id : null;
}

/** El GeoJSON de una capa. Se pide sólo cuando hay que dibujarla. */
export async function GET(
  _peticion: NextRequest,
  { params }: { params: Promise<{ id: string }> },
) {
  try {
    const id = idValido((await params).id);
    if (id === null) return NextResponse.json({ error: "id inválido" }, { status: 400 });

    const filas = await sql<{ nombre: string; indice_color: number; geojson: unknown }[]>`
      SELECT nombre, indice_color, geojson FROM capas_usuario WHERE id = ${id}
    `;
    if (filas.length === 0) {
      return NextResponse.json({ error: "no existe esa capa" }, { status: 404 });
    }
    return NextResponse.json(filas[0]);
  } catch (error) {
    const mensaje = error instanceof Error ? error.message : "error desconocido";
    return NextResponse.json({ error: mensaje }, { status: 500 });
  }
}

/**
 * Cambia lo editable de una capa: hoy, si está visible.
 *
 * La visibilidad se persiste a propósito. Si alguien apaga una capa y al día
 * siguiente la encuentra prendida, el panel le está mintiendo sobre lo que
 * eligió.
 */
export async function PATCH(
  peticion: NextRequest,
  { params }: { params: Promise<{ id: string }> },
) {
  try {
    const id = idValido((await params).id);
    if (id === null) return NextResponse.json({ error: "id inválido" }, { status: 400 });

    const cuerpo = await peticion.json().catch(() => null);
    const visible = cuerpo?.visible;
    if (typeof visible !== "boolean") {
      return NextResponse.json({ error: "`visible` tiene que ser booleano" }, { status: 400 });
    }

    const filas = await sql<{ id: number; visible: boolean }[]>`
      UPDATE capas_usuario SET visible = ${visible} WHERE id = ${id}
      RETURNING id, visible
    `;
    if (filas.length === 0) {
      return NextResponse.json({ error: "no existe esa capa" }, { status: 404 });
    }
    return NextResponse.json(filas[0]);
  } catch (error) {
    const mensaje = error instanceof Error ? error.message : "error desconocido";
    return NextResponse.json({ error: mensaje }, { status: 500 });
  }
}

/**
 * Borra una capa, de verdad.
 *
 * Es el único DELETE del proyecto y está bien que lo sea: `capas_usuario` no es
 * evidencia de ningún hecho reportado —no produce observaciones ni eventos— y
 * el borrado es la funcionalidad que se pidió, no un efecto colateral. Un
 * borrado lógico dejaría el archivo ocupando espacio para siempre sin que nadie
 * pueda verlo.
 */
export async function DELETE(
  _peticion: NextRequest,
  { params }: { params: Promise<{ id: string }> },
) {
  try {
    const id = idValido((await params).id);
    if (id === null) return NextResponse.json({ error: "id inválido" }, { status: 400 });

    const filas = await sql<{ id: number; nombre: string }[]>`
      DELETE FROM capas_usuario WHERE id = ${id} RETURNING id, nombre
    `;
    if (filas.length === 0) {
      return NextResponse.json({ error: "no existe esa capa" }, { status: 404 });
    }
    return NextResponse.json({ borrada: filas[0] });
  } catch (error) {
    const mensaje = error instanceof Error ? error.message : "error desconocido";
    return NextResponse.json({ error: mensaje }, { status: 500 });
  }
}
