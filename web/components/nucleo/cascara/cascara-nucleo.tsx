"use client";

import { usePathname } from "next/navigation";
import { useEffect } from "react";

import { TooltipProvider } from "@/components/ui/tooltip";
import { Anunciador } from "@/components/nucleo/cascara/anunciador";
import { RailNucleo } from "@/components/nucleo/cascara/rail-nucleo";
import { aplicarTema, leerTemaGuardado, quitarTemaDelDocumento } from "@/lib/nucleo/tema";
import { useParametroUrl } from "@/lib/nucleo/url";

export function CascaraNucleo({ children, demo, guardia }: { children: React.ReactNode; demo: boolean; guardia: boolean }) {
  const ruta = usePathname();
  const portada = ruta === "/";
  const [vertical] = useParametroUrl("vertical", null);

  useEffect(() => {
    aplicarTema(leerTemaGuardado() ?? "claro");
    // Al salir del núcleo (navegación a una página vieja sin remount del
    // layout, o desmontaje) sacamos `.dark` de <html> para que esas
    // páginas nunca queden oscuras: no leen estos tokens ni las prevén.
    return () => quitarTemaDelDocumento();
  }, []);

  return (
    <div data-nucleo data-simulacion={demo || undefined} data-vertical={vertical ?? undefined}>
      <TooltipProvider>
        {guardia && (
          <div className="flex shrink-0 items-center justify-between gap-2 border-b border-border bg-muted px-3 text-xs text-foreground">
            <p><strong>Guardia supervisada</strong> · Cobertura parcial. Verificá cada decisión con el parte oficial.</p>
            <form action="/salir" method="post">
              <button type="submit" className="min-h-10 whitespace-nowrap px-2 underline">Cerrar sesión</button>
            </form>
          </div>
        )}
        {demo && !portada && (
          <p className="shrink-0 border-b border-border bg-muted px-4 py-2 text-sm text-foreground">
            Demo con datos simulados. Usá el tablero solo para pruebas.
          </p>
        )}
        <div className="area-nucleo flex min-h-0 flex-1">
          <RailNucleo />
          {/*
            El scroll de TODAS las pantallas vive acá y no en cada página.
            Antes era `overflow-hidden` y cada `page.tsx` tenía que acordarse
            de poner su propio `h-full overflow-y-auto`: se acordaban dos
            (`resumen`, `cobertura`) y las otras siete quedaban con el
            contenido cortado sin ninguna barra —`/metricas` entre ellas—.
            Una pantalla que nace rota por olvidarse una clase es un defecto
            de la cáscara, no de la pantalla.

            Las que ocupan exactamente el alto (`/mapa`, con su raíz en
            `h-full`) no generan overflow, así que no les aparece barra: el
            `auto` sólo se nota cuando hay algo que scrollear.
          */}
          {/* Contener también los rótulos absolutos para lector de pantalla.
              Si toman el body como referencia, generan otra página en blanco. */}
          <div className="relative min-h-0 min-w-0 flex-1 overflow-y-auto"
            tabIndex={ruta === "/cobertura" ? 0 : -1}>{children}</div>
        </div>
        <Anunciador />
      </TooltipProvider>
    </div>
  );
}
