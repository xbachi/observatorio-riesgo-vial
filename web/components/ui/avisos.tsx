"use client";

import * as React from "react";
import Link from "next/link";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { AlertTriangle, Info, ShieldAlert, X } from "lucide-react";

import { cn } from "@/lib/utils";
import { clasesEstadoAmenaza, etiquetaEstadoAmenaza } from "@/lib/formato";

export type Aviso = {
  id: number;
  /** `CRITICAL | WARNING | WATCH | INFO`: el mismo vocabulario que las amenazas. */
  estado: string;
  titulo: string;
  detalle?: string;
  /** ms hasta cerrarse solo. `null` = se queda hasta que lo cierren. */
  duracion?: number | null;
  /** Adónde va el operador si el aviso le pide algo. */
  href?: string;
  etiquetaEnlace?: string;
  /** Para no avisar dos veces por el mismo hecho (id de alerta, por ejemplo). */
  clave?: string;
};

type Contexto = {
  avisar: (a: Omit<Aviso, "id">) => number;
  cerrar: (id: number) => void;
};

const CTX = React.createContext<Contexto | null>(null);

/** Un aviso CRITICAL no se cierra solo: cerrarlo es una decisión del operador. */
const DURACION_DEFECTO = 6000;

/**
 * Cuántos avisos se dibujan enteros antes de colapsar el resto.
 *
 * Sin tope, la pila crece hacia arriba hasta tapar media pantalla, y a partir
 * del cuarto ya nadie los lee: son un muro. Se muestran los MÁS NUEVOS —lo que
 * acaba de pasar es lo que puede requerir algo— y los viejos se colapsan en una
 * sola fila que dice cuántos son. No se descartan: siguen abiertos y el enlace
 * lleva a la pantalla que los lista.
 */
const VISIBLES = 3;

export function ProveedorAvisos({ children }: { children: React.ReactNode }) {
  const [avisos, setAvisos] = React.useState<Aviso[]>([]);
  const proximo = React.useRef(1);

  const cerrar = React.useCallback((id: number) => {
    setAvisos((prev) => prev.filter((a) => a.id !== id));
  }, []);

  const avisar = React.useCallback((a: Omit<Aviso, "id">) => {
    const id = proximo.current++;
    setAvisos((prev) => {
      // Dos avisos por el mismo hecho es ruido: el segundo refresca al primero.
      const sinRepetido = a.clave
        ? prev.filter((p) => p.clave !== a.clave)
        : prev;
      return [...sinRepetido, { ...a, id }];
    });
    return id;
  }, []);

  const valor = React.useMemo(() => ({ avisar, cerrar }), [avisar, cerrar]);

  return (
    <CTX.Provider value={valor}>
      {children}
      <PilaAvisos avisos={avisos} cerrar={cerrar} />
    </CTX.Provider>
  );
}

export function useAvisos() {
  const ctx = React.useContext(CTX);
  if (!ctx) throw new Error("useAvisos necesita <ProveedorAvisos>");
  return ctx;
}

function icono(estado: string) {
  if (estado === "CRITICAL") return <ShieldAlert size={18} />;
  if (estado === "WARNING" || estado === "WATCH") return <AlertTriangle size={18} />;
  return <Info size={18} />;
}

function PilaAvisos({
  avisos,
  cerrar,
}: {
  avisos: Aviso[];
  cerrar: (id: number) => void;
}) {
  const ocultos = Math.max(0, avisos.length - VISIBLES);
  const visibles = avisos.slice(ocultos);

  return (
    /*
     * Abajo a la IZQUIERDA, corrido por el ancho del rail.
     *
     * Estaba abajo a la derecha y ahí tapa el panel de detalle del mapa, que
     * ocupa toda la columna derecha: un aviso terminaba escondiendo el evento
     * que el operador estaba mirando. La izquierda está libre en las cuatro
     * pantallas del núcleo; el `calc` esquiva el rail, y el fallback `0px`
     * hace que siga funcionando en las pantallas viejas, que no lo tienen.
     */
    <div className="pointer-events-none fixed bottom-4 left-[calc(var(--carril-ancho,0px)+1rem)] z-50 flex w-[360px] max-w-[calc(100vw-2rem)] flex-col gap-2">
      <AnimatePresence initial={false} mode="popLayout">
        {ocultos > 0 && (
          /*
           * La fila colapsada LLEVA a la pantalla de alertas; no las descarta
           * en masa. Un botón de "descartar todo" acá cerraría de un clic
           * avisos `CRITICAL` que nadie leyó, y esa clase de aviso no se cierra
           * sola justamente porque cerrarla tiene que ser una decisión. Lo que
           * está tapado se atiende donde está listado, no se barre.
           */
          <motion.div
            key="colapsados"
            layout
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className="pointer-events-auto"
          >
            <Link
              href="/amenazas"
              className="flex items-center justify-between gap-2 rounded-xl border border-border bg-card/95 px-3 py-1.5 text-[11px] text-muted-foreground shadow-sm backdrop-blur-sm transition-colors hover:text-foreground"
            >
              <span>
                {ocultos} aviso{ocultos === 1 ? '' : 's'} más, sin leer
              </span>
              <span className="shrink-0 underline underline-offset-2">Verlos</span>
            </Link>
          </motion.div>
        )}
        {visibles.map((a) => (
          <Tarjeta key={a.id} aviso={a} cerrar={cerrar} />
        ))}
      </AnimatePresence>
    </div>
  );
}

function Tarjeta({
  aviso,
  cerrar,
}: {
  aviso: Aviso;
  cerrar: (id: number) => void;
}) {
  const sinMovimiento = useReducedMotion();

  const duracion =
    aviso.duracion === undefined
      ? aviso.estado === "CRITICAL"
        ? null
        : DURACION_DEFECTO
      : aviso.duracion;

  React.useEffect(() => {
    if (!duracion) return;
    const t = setTimeout(() => cerrar(aviso.id), duracion);
    return () => clearTimeout(t);
  }, [duracion, aviso.id, cerrar]);

  const transicion = sinMovimiento
    ? { duration: 0 }
    : { type: "spring" as const, bounce: 0.2, duration: 0.5 };

  return (
    <motion.div
      layout
      initial={sinMovimiento ? false : { opacity: 0, x: 32, scale: 0.96 }}
      animate={{ opacity: 1, x: 0, scale: 1 }}
      exit={sinMovimiento ? { opacity: 0 } : { opacity: 0, x: 32, scale: 0.96 }}
      transition={transicion}
      role="status"
      aria-live={aviso.estado === "CRITICAL" ? "assertive" : "polite"}
      className={cn(
        // `bg-card` y no `bg-white`: con el tema oscuro del núcleo un aviso
        // blanco quedaba como un rectángulo encendido y el texto adentro se
        // volvía ilegible.
        "pointer-events-auto flex items-start gap-3 rounded-xl border bg-card p-3 shadow-[var(--sombra-flotante,var(--tw-shadow))] shadow-lg",
        clasesEstadoAmenaza(aviso.estado),
      )}
    >
      <span className="mt-0.5 shrink-0">{icono(aviso.estado)}</span>
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium">
          {etiquetaEstadoAmenaza(aviso.estado)} · {aviso.titulo}
        </p>
        {aviso.detalle ? (
          <p className="mt-0.5 text-xs opacity-80">{aviso.detalle}</p>
        ) : null}
        {aviso.href ? (
          <Link
            href={aviso.href}
            onClick={() => cerrar(aviso.id)}
            className="mt-1 inline-block text-xs font-medium underline underline-offset-2"
          >
            {aviso.etiquetaEnlace ?? "Ver"}
          </Link>
        ) : null}
      </div>
      <button
        type="button"
        onClick={() => cerrar(aviso.id)}
        aria-label="Cerrar aviso"
        className="shrink-0 rounded p-1 opacity-60 hover:bg-muted hover:opacity-100"
      >
        <X size={14} />
      </button>
    </motion.div>
  );
}
