import "server-only";
import { createHash } from "node:crypto";
import { gzip } from "node:zlib";
import { promisify } from "node:util";
import type { DatosDeCapa, Situacion } from "@/data/territorio";

const comprimir = promisify(gzip);
// Next elimina Content-Encoding de las respuestas de las Route Handlers.
// Ofrecer el archivo gzip sólo al visor que pide ese formato explícitamente.
// Los demás clientes conservan el contrato JSON incluso si su transporte
// admite compresión HTTP.
function admiteGzip(req: Request) {
  return req.headers.get("accept")?.split(",").some((x) => x.trim().toLowerCase() === "application/gzip");
}

/** El corte siempre se confirma en el servidor. La huella abarca todas las
 * filas tras aplicar permisos, geografía, fecha y límites. No se guarda ningún
 * documento en una caché HTTP y cada sesión sólo reutiliza sus propias filas. */
export async function respuestaTerritorial(req: Request, datos: Situacion | DatosDeCapa) {
  const headers = new Headers({
    "Content-Type": "application/json; charset=utf-8",
    "Cache-Control": "private, no-store",
    Vary: "Accept, X-Version-Capa",
  });
  let cuerpo: string;
  if ("capa" in datos) {
    const { datos: filas, ...meta } = datos;
    const elementos = JSON.stringify(filas);
    const version = createHash("sha256").update(elementos).digest("hex");
    headers.set("X-Version-Capa", version);
    if (req.headers.get("X-Version-Capa") === version) {
      return Response.json({ ...meta, sin_cambios: true }, { headers });
    }
    // Serializar una sola vez. La red nacional puede incluir 25.000 trazas.
    cuerpo = JSON.stringify(meta).slice(0, -1) + ',"datos":' + elementos + "}";
  } else {
    cuerpo = JSON.stringify(datos);
  }
  if (cuerpo.length > 16384 && admiteGzip(req)) {
    const bytes = await comprimir(cuerpo, { level: 4 });
    headers.set("Content-Type", "application/gzip");
    return new Response(new Uint8Array(bytes), { headers });
  }
  return new Response(cuerpo, { headers });
}
