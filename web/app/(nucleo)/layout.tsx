import type { Metadata } from "next";

import "./nucleo.css";
import "./verticales/logistica.css";

import { CascaraNucleo } from "@/components/nucleo/cascara/cascara-nucleo";
import { ProveedorNucleo } from "@/components/nucleo/cascara/proveedor-nucleo";
import { ScriptTema } from "@/components/nucleo/cascara/script-tema";
import { VigilanteAlertas } from "@/components/vigilante-alertas";

export const metadata: Metadata = {
  title: "Núcleo · Inteligencia territorial",
};

// Layout anidado dentro del route group `(nucleo)`: NO renderiza <html>/<body>
// (eso lo hace app/layout.tsx, que no se toca).
export default function LayoutNucleo({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <>
      <ScriptTema />
      <CascaraNucleo demo={process.env.OBSERVATORIO_DEMO === "1"}>
        <VigilanteAlertas />
        <ProveedorNucleo />
        {children}
      </CascaraNucleo>
    </>
  );
}
