"use client";

import * as React from "react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { ChevronDown } from "lucide-react";
import type { LucideIcon } from "lucide-react";

import { cn } from "@/lib/utils";

export type ItemAcordeon = {
  id: string;
  titulo: string;
  Icono: LucideIcon;
  contenido: React.ReactNode;
};

const RADIO_ABIERTO = 20;
const RADIO_PEGADO = 0;

/**
 * El ítem abierto se "despega" de la pila: se redondea en las cuatro esquinas y
 * sus vecinos pierden la esquina que da contra él. Sin eso el morph se lee como
 * un simple `height: auto` y no como una tarjeta que sale de la columna.
 */
function radios(indice: number, abierto: number | null) {
  if (abierto === null) return null;
  if (indice === abierto) {
    return {
      borderTopLeftRadius: RADIO_ABIERTO,
      borderTopRightRadius: RADIO_ABIERTO,
      borderBottomLeftRadius: RADIO_ABIERTO,
      borderBottomRightRadius: RADIO_ABIERTO,
    };
  }
  if (indice === abierto - 1) {
    return {
      borderBottomLeftRadius: RADIO_PEGADO,
      borderBottomRightRadius: RADIO_PEGADO,
    };
  }
  if (indice === abierto + 1) {
    return {
      borderTopLeftRadius: RADIO_PEGADO,
      borderTopRightRadius: RADIO_PEGADO,
    };
  }
  return null;
}

export function AcordeonLiquido({
  items,
  abiertoInicial = null,
  className,
}: {
  items: ItemAcordeon[];
  abiertoInicial?: string | null;
  className?: string;
}) {
  const [abierto, setAbierto] = React.useState<string | null>(abiertoInicial);
  const sinMovimiento = useReducedMotion();

  const transicion = sinMovimiento
    ? { duration: 0 }
    : { type: "spring" as const, bounce: 0, duration: 0.5 };

  const indiceAbierto = abierto
    ? items.findIndex((i) => i.id === abierto)
    : null;

  return (
    <div
      className={cn(
        "w-full overflow-hidden rounded-3xl bg-neutral-950 p-1 text-white",
        className,
      )}
    >
      {items.map((item, i) => {
        const activo = item.id === abierto;
        const anima = radios(i, indiceAbierto === -1 ? null : indiceAbierto);
        return (
          <motion.div
            key={item.id}
            layout
            transition={transicion}
            animate={anima ?? {}}
            initial={false}
            className={cn(
              "overflow-hidden",
              activo ? "my-1 bg-neutral-900" : "bg-neutral-950",
            )}
            style={{ borderRadius: activo ? RADIO_ABIERTO : 12 }}
          >
            <motion.button
              layout="position"
              transition={transicion}
              type="button"
              onClick={() => setAbierto(activo ? null : item.id)}
              aria-expanded={activo}
              aria-controls={`panel-${item.id}`}
              className="flex w-full items-center gap-3 px-4 py-4 text-left"
            >
              <item.Icono size={18} className="shrink-0 text-neutral-400" />
              <span className="flex-1 text-sm font-medium">{item.titulo}</span>
              <motion.span
                animate={{ rotate: activo ? 180 : 0 }}
                transition={transicion}
                className="text-neutral-500"
              >
                <ChevronDown size={18} />
              </motion.span>
            </motion.button>

            <AnimatePresence initial={false}>
              {activo && (
                <motion.div
                  id={`panel-${item.id}`}
                  role="region"
                  key="contenido"
                  initial={{ height: 0, opacity: 0 }}
                  animate={{ height: "auto", opacity: 1 }}
                  exit={{ height: 0, opacity: 0 }}
                  transition={transicion}
                  className="overflow-hidden"
                >
                  <div className="px-4 pb-4 text-sm text-neutral-400">
                    {item.contenido}
                  </div>
                </motion.div>
              )}
            </AnimatePresence>
          </motion.div>
        );
      })}
    </div>
  );
}
