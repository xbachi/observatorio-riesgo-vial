"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { cn } from "@/lib/utils";
import { ConmutadorTema } from "@/components/nucleo/cascara/conmutador-tema";
import { SelectorEscenario } from "@/components/nucleo/cascara/selector-escenario";

const ENLACES_NUCLEO = [
  { href: "/nucleo", etiqueta: "Mapa" },
  { href: "/nucleo/fuentes", etiqueta: "Fuentes" },
  { href: "/nucleo/carga", etiqueta: "Carga" },
];

export function EncabezadoNucleo() {
  const ruta = usePathname();

  return (
    <header className="flex h-11 shrink-0 items-center gap-4 border-b border-border bg-card px-3">
      <div className="flex items-baseline gap-2">
        <span className="text-sm font-semibold tracking-tight text-foreground">Núcleo</span>
        <span className="hidden text-xs text-muted-foreground sm:inline">Inteligencia territorial</span>
      </div>

      <nav className="flex h-full items-center gap-1">
        {ENLACES_NUCLEO.map((enlace) => {
          const activo = enlace.href === "/nucleo" ? ruta === "/nucleo" : ruta.startsWith(enlace.href);
          return (
            <Link
              key={enlace.href}
              href={enlace.href}
              aria-current={activo ? "page" : undefined}
              className={cn(
                "flex h-full items-center border-b-2 px-2 text-sm transition-colors",
                activo
                  ? "border-(--mapa-seleccion) font-medium text-foreground"
                  : "border-transparent text-muted-foreground hover:bg-muted hover:text-foreground",
              )}
            >
              {enlace.etiqueta}
            </Link>
          );
        })}
      </nav>

      <div className="ml-auto flex items-center gap-2">
        <SelectorEscenario />
        <ConmutadorTema />
        <Link
          href="/"
          className="text-xs text-muted-foreground underline-offset-2 hover:text-foreground hover:underline"
        >
          ← Observatorio
        </Link>
      </div>
    </header>
  );
}
