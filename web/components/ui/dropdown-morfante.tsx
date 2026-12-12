"use client";

import * as React from "react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { ChevronDown } from "lucide-react";

import { cn } from "@/lib/utils";

export type FilaDropdown = { id: string; avatar: string; nombre: string };

export type ResumenDropdown = {
  avatares: string[];
  titulo: string;
  subtitulo: string;
};

function Avatar({ texto, className }: { texto: string; className?: string }) {
  return (
    <span
      className={cn(
        "flex size-7 items-center justify-center rounded-full bg-neutral-700 text-[11px] font-semibold text-white ring-2 ring-neutral-900",
        className,
      )}
    >
      {texto}
    </span>
  );
}

export function DropdownMorfante({
  resumen,
  titulo,
  filas,
  onAprobar,
  onRechazar,
  className,
}: {
  resumen: ResumenDropdown;
  titulo: string;
  filas: FilaDropdown[];
  onAprobar?: (id: string) => void;
  onRechazar?: (id: string) => void;
  className?: string;
}) {
  const [abierto, setAbierto] = React.useState(false);
  const contenedor = React.useRef<HTMLDivElement>(null);
  const sinMovimiento = useReducedMotion();

  const transicion = sinMovimiento
    ? { duration: 0 }
    : { type: "spring" as const, bounce: 0.15, duration: 0.5 };

  React.useEffect(() => {
    if (!abierto) return;
    function afuera(e: PointerEvent) {
      if (!contenedor.current?.contains(e.target as Node)) setAbierto(false);
    }
    function escape(e: KeyboardEvent) {
      if (e.key === "Escape") setAbierto(false);
    }
    document.addEventListener("pointerdown", afuera);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", afuera);
      document.removeEventListener("keydown", escape);
    };
  }, [abierto]);

  return (
    <div ref={contenedor} className={cn("w-full max-w-[480px]", className)}>
      {/*
        El radio va por `style` y no por clase: motion interpola el número, y
        `rounded-full` → `rounded-2xl` daría un salto en el frame del cambio.
      */}
      <motion.div
        layout
        transition={transicion}
        style={{ borderRadius: abierto ? 24 : 999 }}
        className="overflow-hidden bg-neutral-900 text-white shadow-lg"
      >
        <AnimatePresence mode="popLayout" initial={false}>
          {abierto ? (
            <motion.div
              key="panel"
              layout
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={transicion}
              role="region"
              aria-label={titulo}
              className="p-4"
            >
              <div className="flex items-center justify-between pb-3">
                <span className="text-sm font-semibold">{titulo}</span>
                <button
                  type="button"
                  onClick={() => setAbierto(false)}
                  aria-expanded={true}
                  aria-label="Contraer"
                  className="rounded-full p-1 text-neutral-400 hover:bg-neutral-800 hover:text-white"
                >
                  <motion.span
                    animate={{ rotate: 180 }}
                    transition={transicion}
                    className="block"
                  >
                    <ChevronDown size={18} />
                  </motion.span>
                </button>
              </div>

              <ul className="flex flex-col gap-1">
                {filas.map((f) => (
                  <li
                    key={f.id}
                    className="flex flex-wrap items-center gap-2 rounded-xl px-2 py-2 hover:bg-neutral-800"
                  >
                    <Avatar texto={f.avatar} className="ring-neutral-900" />
                    <span className="min-w-24 flex-1 text-sm">{f.nombre}</span>
                    <button
                      type="button"
                      onClick={() => onAprobar?.(f.id)}
                      className="rounded-lg bg-white px-3 py-1 text-xs font-medium text-neutral-900 hover:bg-neutral-200"
                    >
                      Aprobar
                    </button>
                    <button
                      type="button"
                      onClick={() => onRechazar?.(f.id)}
                      className="rounded-lg bg-neutral-800 px-3 py-1 text-xs font-medium text-neutral-300 hover:bg-neutral-700"
                    >
                      Descartar
                    </button>
                  </li>
                ))}
              </ul>
            </motion.div>
          ) : (
            <motion.button
              key="compacto"
              layout
              type="button"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={transicion}
              onClick={() => setAbierto(true)}
              aria-expanded={false}
              className="flex w-full items-center gap-3 py-2 pr-3 pl-5 text-left"
            >
              <span className="flex -space-x-2">
                {resumen.avatares.map((a, i) => (
                  <Avatar key={`${a}-${i}`} texto={a} />
                ))}
              </span>
              <span className="flex-1 truncate text-sm">
                <span className="font-medium">{resumen.titulo}</span>{" "}
                <span className="text-neutral-400">{resumen.subtitulo}</span>
              </span>
              <span className="text-neutral-500">
                <ChevronDown size={18} />
              </span>
            </motion.button>
          )}
        </AnimatePresence>
      </motion.div>
    </div>
  );
}
