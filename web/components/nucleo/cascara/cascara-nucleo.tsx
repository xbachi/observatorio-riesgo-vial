"use client";

import { useEffect } from "react";

import { TooltipProvider } from "@/components/ui/tooltip";
import { Anunciador } from "@/components/nucleo/cascara/anunciador";
import { EncabezadoNucleo } from "@/components/nucleo/cascara/encabezado-nucleo";
import { aplicarTema, leerTemaGuardado, quitarTemaDelDocumento, temaDelSistema } from "@/lib/nucleo/tema";
import { useParametroUrl } from "@/lib/nucleo/url";

export function CascaraNucleo({ children }: { children: React.ReactNode }) {
  const [vertical] = useParametroUrl("vertical", null);

  useEffect(() => {
    aplicarTema(leerTemaGuardado() ?? temaDelSistema());
    // Al salir del núcleo (navegación a una página vieja sin remount del
    // layout, o desmontaje) sacamos `.dark` de <html> para que esas
    // páginas nunca queden oscuras: no leen estos tokens ni las prevén.
    return () => quitarTemaDelDocumento();
  }, []);

  return (
    <div data-nucleo data-vertical={vertical ?? undefined}>
      <TooltipProvider>
        <EncabezadoNucleo />
        <div className="flex-1 min-h-0">{children}</div>
        <Anunciador />
      </TooltipProvider>
    </div>
  );
}
