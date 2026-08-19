import { NextResponse } from "next/server";
import { contarAlertas, listarAlertas } from "@/lib/consultas";

export const dynamic = "force-dynamic";

/**
 * Las alertas vigentes que todavía nadie contestó, para el vigilante del
 * layout. Es de SÓLO LECTURA a propósito: un aviso no responde una alerta.
 *
 * `sin_responder` viene de `contarAlertas` y no del largo de `alertas`: el
 * tope de la lista es del transporte, no de la deuda (ver la nota de
 * `contarAlertas` sobre el contador que se topeaba en 15).
 */
const TOPE = 20;

export async function GET() {
  try {
    const [alertas, conteo] = await Promise.all([
      listarAlertas(TOPE, true),
      contarAlertas(),
    ]);
    return NextResponse.json({
      sin_responder: conteo.sin_responder,
      alertas: alertas.map((a) => ({
        id: a.id,
        estado: a.estado,
        ruta: a.ruta,
        km_desde: a.km_desde,
        km_hasta: a.km_hasta,
        provincias: a.provincias,
        fenomenos: a.fenomenos,
        emitida_en: a.emitida_en,
        corroborada: a.corroborada,
        forzada_por_cierre: a.forzada_por_cierre,
      })),
    });
  } catch (error) {
    const mensaje = error instanceof Error ? error.message : "error desconocido";
    return NextResponse.json({ error: mensaje }, { status: 500 });
  }
}
