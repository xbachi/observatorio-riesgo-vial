"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { cn } from "@/lib/utils";

/**
 * Nav del encabezado viejo. Quedó casi vacía: las diez pantallas del
 * observatorio se mudaron a la cáscara del núcleo y navegan por su rail, y
 * `nucleo.css` apaga este encabezado cuando alguna de ellas está montada. Lo
 * único que sigue afuera es `/laboratorio` (galería de componentes) y `/login`.
 *
 * Se borra entera —junto con el <header> y el <footer> del root layout— cuando
 * `/laboratorio` también entre al rail.
 */
const ENLACES = [
  { href: "/resumen", etiqueta: "Observatorio" },
];

export function Navegacion({ pendientes }: { pendientes: number }) {
  const ruta = usePathname();

  return (
    <nav className="flex items-center gap-1">
      {ENLACES.map((e) => {
        const activo = e.href === "/" ? ruta === "/" : ruta.startsWith(e.href);
        return (
          <Link
            key={e.href}
            href={e.href}
            className={cn(
              "rounded px-2.5 py-1 text-sm transition-colors",
              activo
                ? "bg-neutral-900 text-white"
                : "text-neutral-600 hover:bg-neutral-200 hover:text-neutral-900",
            )}
          >
            {e.etiqueta}
            {e.href === "/revision" && pendientes > 0 ? (
              <span
                className={cn(
                  "ml-1.5 rounded-full px-1.5 py-0.5 text-[10px] font-medium",
                  activo ? "bg-white/20" : "bg-violet-200 text-violet-900",
                )}
              >
                {pendientes}
              </span>
            ) : null}
          </Link>
        );
      })}
    </nav>
  );
}
