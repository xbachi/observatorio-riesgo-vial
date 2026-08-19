"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { cn } from "@/lib/utils";

const ENLACES = [
  { href: "/resumen", etiqueta: "Resumen" },
  { href: "/", etiqueta: "Feed" },
  // `/mapa` ES el dashboard nuevo: el mapa viejo (`MapaCliente`) se retiró y su
  // ruta quedó para la pantalla del núcleo, que tiene su propio rail para el
  // resto de las pantallas. Antes había DOS entradas apuntando acá —"Mapa" y
  // "Núcleo"— y como esta lista se keyea por `href`, React tiraba
  // "two children with the same key" en cada render.
  { href: "/mapa", etiqueta: "Mapa" },
  // Separada del feed a propósito: son inferencias nuestras, no hechos
  // reportados. Ver la nota de la migración 030 y `app/amenazas/page.tsx`.
  { href: "/amenazas", etiqueta: "Amenazas" },
  { href: "/aparcaderos", etiqueta: "Playas" },
  { href: "/fuentes", etiqueta: "Fuentes" },
  { href: "/revision", etiqueta: "Revisión" },
  { href: "/metricas", etiqueta: "Métricas" },
  // La otra mitad del objetivo: qué datos FALTAN. "Métricas" mide lo que
  // entró; "Cobertura" mide sobre qué parte de la red no sabemos nada.
  { href: "/cobertura", etiqueta: "Cobertura" },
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
