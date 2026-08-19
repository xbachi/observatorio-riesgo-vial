"use client";

import * as React from "react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { Check, Loader2, X } from "lucide-react";

import { cn } from "@/lib/utils";

export type EstadoBoton = "listo" | "cargando" | "hecho" | "error";

const ETIQUETAS: Record<EstadoBoton, string> = {
  listo: "",
  cargando: "Enviando…",
  hecho: "Listo",
  error: "Falló",
};

const CLASES: Record<EstadoBoton, string> = {
  listo: "bg-neutral-900 text-white hover:bg-neutral-800",
  cargando: "bg-neutral-700 text-white",
  hecho: "bg-emerald-600 text-white",
  error: "bg-red-600 text-white",
};

/**
 * Un botón que cambia de estado en el lugar en vez de mover el layout: el ancho
 * lo interpola `layout`, y el contenido entra y sale con `AnimatePresence`.
 * `onAccion` decide el resultado; el botón sólo lo muestra.
 */
export function BotonMultiEstado({
  etiqueta,
  onAccion,
  estadoInicial = "listo",
  msVuelta = 1800,
  className,
  clasesListo,
  etiquetaCargando,
  etiquetaHecho,
  etiquetaError,
  tamano = "md",
  deshabilitado = false,
  titulo,
}: {
  etiqueta: string;
  onAccion?: () => Promise<unknown> | unknown;
  estadoInicial?: EstadoBoton;
  /** Cuánto queda en `hecho`/`error` antes de volver a `listo`. */
  msVuelta?: number;
  className?: string;
  /** Reemplaza el look del estado `listo` (cada acción conserva su color). */
  clasesListo?: string;
  etiquetaCargando?: string;
  etiquetaHecho?: string;
  etiquetaError?: string;
  tamano?: "sm" | "md";
  deshabilitado?: boolean;
  /** Tooltip nativo: en revisión y alertas explica qué significa cada opción. */
  titulo?: string;
}) {
  const [estado, setEstado] = React.useState<EstadoBoton>(estadoInicial);
  const sinMovimiento = useReducedMotion();

  React.useEffect(() => {
    if (estado !== "hecho" && estado !== "error") return;
    const t = setTimeout(() => setEstado("listo"), msVuelta);
    return () => clearTimeout(t);
  }, [estado, msVuelta]);

  const transicion = sinMovimiento
    ? { duration: 0 }
    : { type: "spring" as const, bounce: 0, duration: 0.45 };

  async function accionar() {
    if (estado === "cargando") return;
    setEstado("cargando");
    try {
      await onAccion?.();
      setEstado("hecho");
    } catch {
      setEstado("error");
    }
  }

  const propias: Record<EstadoBoton, string | undefined> = {
    listo: etiqueta,
    cargando: etiquetaCargando,
    hecho: etiquetaHecho,
    error: etiquetaError,
  };
  const texto =
    estado === "listo" ? etiqueta : (propias[estado] ?? ETIQUETAS[estado]);

  return (
    <motion.button
      type="button"
      layout
      transition={transicion}
      onClick={accionar}
      title={titulo}
      disabled={deshabilitado || estado === "cargando"}
      aria-busy={estado === "cargando"}
      aria-live="polite"
      className={cn(
        "flex items-center gap-2 overflow-hidden rounded-full font-medium transition-colors disabled:cursor-progress disabled:opacity-60",
        tamano === "sm" ? "px-3 py-1.5 text-xs" : "px-4 py-2 text-sm",
        estado === "listo" ? (clasesListo ?? CLASES.listo) : CLASES[estado],
        className,
      )}
    >
      <AnimatePresence mode="popLayout" initial={false}>
        {estado !== "listo" ? (
          <motion.span
            key={`icono-${estado}`}
            layout
            initial={sinMovimiento ? false : { opacity: 0, scale: 0.6 }}
            animate={{ opacity: 1, scale: 1 }}
            exit={sinMovimiento ? { opacity: 0 } : { opacity: 0, scale: 0.6 }}
            transition={transicion}
            className="shrink-0"
          >
            {estado === "cargando" ? (
              <Loader2 size={16} className="animate-spin" />
            ) : estado === "hecho" ? (
              <Check size={16} />
            ) : (
              <X size={16} />
            )}
          </motion.span>
        ) : null}
      </AnimatePresence>

      <AnimatePresence mode="popLayout" initial={false}>
        <motion.span
          key={texto}
          layout
          initial={sinMovimiento ? false : { opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          exit={sinMovimiento ? { opacity: 0 } : { opacity: 0, y: -8 }}
          transition={transicion}
          className="whitespace-nowrap"
        >
          {texto}
        </motion.span>
      </AnimatePresence>
    </motion.button>
  );
}
