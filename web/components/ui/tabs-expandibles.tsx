"use client";

import * as React from "react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import type { LucideIcon } from "lucide-react";

import { cn } from "@/lib/utils";

export type Tab = { titulo: string; Icono: LucideIcon };
export type Separador = { tipo: "separador" };
export type ItemTab = Tab | Separador;

function esSeparador(item: ItemTab): item is Separador {
  return "tipo" in item && item.tipo === "separador";
}

const VARIANTES_BOTON = {
  inicial: { gap: 0, paddingLeft: ".5rem", paddingRight: ".5rem" },
  animado: (seleccionado: boolean) => ({
    gap: seleccionado ? ".5rem" : 0,
    paddingLeft: seleccionado ? "1rem" : ".5rem",
    paddingRight: seleccionado ? "1rem" : ".5rem",
  }),
};

const VARIANTES_TEXTO = {
  inicial: { width: 0, opacity: 0 },
  animado: { width: "auto", opacity: 1 },
  saliendo: { width: 0, opacity: 0 },
};

export function TabsExpandibles({
  tabs,
  className,
  colorActivo = "text-violet-600",
  onChange,
}: {
  tabs: ItemTab[];
  className?: string;
  colorActivo?: string;
  onChange?: (indice: number | null) => void;
}) {
  const [seleccionado, setSeleccionado] = React.useState<number | null>(null);
  const contenedor = React.useRef<HTMLDivElement>(null);
  const sinMovimiento = useReducedMotion();

  const transicion = sinMovimiento
    ? { duration: 0 }
    : { type: "spring" as const, bounce: 0, duration: 0.6, delay: 0.1 };

  // No hay `usehooks-ts` en el proyecto: clic afuera a mano.
  React.useEffect(() => {
    function afuera(e: PointerEvent) {
      if (!contenedor.current?.contains(e.target as Node)) {
        setSeleccionado(null);
        onChange?.(null);
      }
    }
    document.addEventListener("pointerdown", afuera);
    return () => document.removeEventListener("pointerdown", afuera);
  }, [onChange]);

  function seleccionar(i: number) {
    setSeleccionado(i);
    onChange?.(i);
  }

  return (
    <div
      ref={contenedor}
      className={cn(
        "flex flex-wrap items-center gap-2 rounded-2xl border border-border bg-background p-1 shadow-sm",
        className,
      )}
    >
      {tabs.map((item, i) => {
        if (esSeparador(item)) {
          return (
            <div
              key={`sep-${i}`}
              aria-hidden="true"
              className="mx-1 h-[24px] w-[1.2px] bg-border"
            />
          );
        }

        const activo = seleccionado === i;
        return (
          <motion.button
            key={item.titulo}
            type="button"
            variants={VARIANTES_BOTON}
            initial={false}
            animate="animado"
            custom={activo}
            transition={transicion}
            onClick={() => seleccionar(i)}
            aria-label={item.titulo}
            aria-pressed={activo}
            className={cn(
              "relative flex items-center rounded-xl px-4 py-2 text-sm font-medium transition-colors duration-300",
              activo
                ? cn("bg-muted", colorActivo)
                : "text-muted-foreground hover:bg-muted hover:text-foreground",
            )}
          >
            <item.Icono size={20} />
            <AnimatePresence initial={false}>
              {activo && (
                <motion.span
                  variants={VARIANTES_TEXTO}
                  initial="inicial"
                  animate="animado"
                  exit="saliendo"
                  transition={transicion}
                  className="overflow-hidden"
                >
                  {item.titulo}
                </motion.span>
              )}
            </AnimatePresence>
          </motion.button>
        );
      })}
    </div>
  );
}
