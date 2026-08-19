"use client";

import { useEffect } from "react";

import { TooltipProvider } from "@/components/ui/tooltip";
import { Anunciador } from "@/components/nucleo/cascara/anunciador";
import { RailNucleo } from "@/components/nucleo/cascara/rail-nucleo";
import { aplicarTema, leerTemaGuardado, quitarTemaDelDocumento } from "@/lib/nucleo/tema";
import { useParametroUrl } from "@/lib/nucleo/url";

export function CascaraNucleo({ children }: { children: React.ReactNode }) {
  const [vertical] = useParametroUrl("vertical", null);

  useEffect(() => {
    aplicarTema(leerTemaGuardado() ?? "claro");
    // Al salir del núcleo (navegación a una página vieja sin remount del
    // layout, o desmontaje) sacamos `.dark` de <html> para que esas
    // páginas nunca queden oscuras: no leen estos tokens ni las prevén.
    return () => quitarTemaDelDocumento();
  }, []);

  return (
    <div data-nucleo data-vertical={vertical ?? undefined}>
      <TooltipProvider>
        <div className="flex min-h-0 flex-1">
          <RailNucleo />
          <div className="min-h-0 flex-1 overflow-hidden">{children}</div>
        </div>
        <Anunciador />
      </TooltipProvider>
    </div>
  );
}
