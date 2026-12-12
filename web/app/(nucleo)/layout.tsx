import type { Metadata } from "next";
import { sql } from "@/lib/db";

import "./nucleo.css";
import "./verticales/logistica.css";
import "@/components/territorio/territorio.css";
import "@/components/seguimiento/operacion.css";

import { CascaraNucleo } from "@/components/nucleo/cascara/cascara-nucleo";
import { ProveedorNucleo } from "@/components/nucleo/cascara/proveedor-nucleo";
import { ScriptTema } from "@/components/nucleo/cascara/script-tema";
import { VigilanteAlertas } from "@/components/vigilante-alertas";

export const metadata: Metadata = {
  title: "Núcleo · Inteligencia territorial",
};

// Layout anidado dentro del route group `(nucleo)`: NO renderiza <html>/<body>
// (eso lo hace app/layout.tsx, que no se toca).
export default async function LayoutNucleo({ children }: Readonly<{ children: React.ReactNode }>) {
  // El aviso de la base de prueba acompaña al operador incluso si abre
  // directamente una ficha o un documento, sin pasar por la portada.
  const demo = process.env.OBSERVATORIO_DEMO === "1" || await sql`
    SELECT 1 FROM sources WHERE clave IN ('demo_parte', 'demo_piloto') LIMIT 1
  `.then((filas) => filas.length > 0).catch(() => false);
  const guardia = !demo && process.env.OBSERVATORIO_GUARDIA === "1";
  return (
    <>
      <ScriptTema />
      <CascaraNucleo demo={demo} guardia={guardia}>
        <VigilanteAlertas />
        <ProveedorNucleo />
        {children}
      </CascaraNucleo>
    </>
  );
}
