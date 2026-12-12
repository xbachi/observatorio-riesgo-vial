"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import {
  BookMarked, Box, ChartNoAxesColumn, ClipboardCheck, Ellipsis, FilePlus2, FlaskConical, Info, LayoutDashboard,
  Map, NotebookText, Radar, Radio, ScanSearch, TriangleAlert, Truck, type LucideIcon,
} from "lucide-react";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { USA_MOCK } from "@/data";
import { usePendientesSinResponder } from "@/components/vigilante-alertas";
import { ConmutadorTema } from "./conmutador-tema";
import { SelectorEscenario } from "./selector-escenario";

type Destino = [href: string, etiqueta: string, icono: LucideIcon];

const PRINCIPALES: Destino[] = [
  ["/", "Situación", Radar], ["/amenazas", "Amenazas", TriangleAlert],
  ["/revision", "Revisión", ClipboardCheck], ["/feed", "Partes", NotebookText],
];
const CONSULTA: Destino[] = [
  ["/seguimiento", "Seguimiento", BookMarked], ["/mapa", "Mapa", Map], ["/fuentes", "Fuentes", Radio],
  ["/cobertura", "Cobertura", ScanSearch], ["/metricas", "Métricas", ChartNoAxesColumn],
];
const OTRAS: Destino[] = [
  ["/resumen", "Resumen", LayoutDashboard], ["/aparcaderos", "Playas", Truck],
  ["/carga", "Carga", FilePlus2], ["/explorador-3d", "Explorador 3D", Box],
  ["/laboratorio", "Laboratorio", FlaskConical],
];

function Atribuciones() {
  return (
    <Popover>
      <PopoverTrigger className="nav-licencias" aria-label="Atribuciones y licencias de los datos" title="Fuentes del mapa">
        <Info size={18} aria-hidden />
      </PopoverTrigger>
      <PopoverContent side="right" align="end" className="text-xs leading-relaxed">
        <p>Avisos y observaciones del <a href="https://www.smn.gob.ar/" className="underline">Servicio Meteorológico Nacional</a> de Argentina. Los cálculos por tramo son del Observatorio.</p>
        <p>Datos meteorológicos de <a href="https://open-meteo.com/" className="underline">Open-Meteo</a>
          {" "}(<a href="https://creativecommons.org/licenses/by/4.0/" className="underline">CC BY 4.0</a>, uso no comercial).</p>
        <p>Cartografía de referencia de <a href="https://www.naturalearthdata.com/" className="underline">Natural Earth</a>.
          Mapa de detalle © <a href="https://www.openstreetmap.org/copyright" className="underline">OpenStreetMap contributors</a>.</p>
        <p>Red y provincias según catálogos instalados de Vialidad Nacional y del Instituto Geográfico Nacional de la República Argentina.</p>
      </PopoverContent>
    </Popover>
  );
}

function Utilidades() {
  return (
    <>
      <ConmutadorTema />
      <Atribuciones />
      {USA_MOCK && (
        <Popover>
          <PopoverTrigger className="nav-licencias" aria-label="Escenarios de prueba">
            <FlaskConical size={18} aria-hidden />
          </PopoverTrigger>
          <PopoverContent side="right" align="end" className="w-auto"><SelectorEscenario /></PopoverContent>
        </Popover>
      )}
    </>
  );
}

export function RailNucleo() {
  const ruta = usePathname();
  const pendientes = usePendientesSinResponder();
  const [abierto, abrir] = useState(false);
  const actual = (href: string) => href === ruta || ruta.startsWith(href + "/") ||
    (href === "/feed" && /^\/(eventos|raw|documentos)\//.test(ruta));

  function enlace([href, etiqueta, Icono]: Destino) {
    return (
      <Link key={href} href={href === "/amenazas" && pendientes > 0 && !actual(href) ? "/amenazas?alertas=pendientes" : href} prefetch={false} aria-current={actual(href) ? "page" : undefined}
        onClick={() => abrir(false)} title={etiqueta} className="nav-destino">
        <span>
          <Icono size={20} strokeWidth={1.8} aria-hidden />
          {href === "/amenazas" && pendientes > 0 && (
            <span className="nav-pendientes" aria-label={`${pendientes} alertas por responder`}>
              {pendientes > 99 ? "99+" : pendientes}
            </span>
          )}
        </span>
        {etiqueta}
      </Link>
    );
  }

  return (
    <nav aria-label="Navegación del núcleo" className="nav-nucleo">
      <Link href="/" className="nav-marca" aria-label="Núcleo · Inicio" title="Núcleo · Inteligencia territorial">
        <svg viewBox="0 0 36 36" width="36" height="36" aria-hidden>
          <path d="M7 29V7l22 22V7" fill="none" stroke="currentColor" strokeLinejoin="round" strokeWidth="6.5" />
          <path d="m9 9 18 18" fill="none" stroke="var(--nav-fondo)" strokeWidth="1.5" strokeDasharray="4 3" />
        </svg>
      </Link>
      {PRINCIPALES.map(enlace)}
      <div className="nav-secundaria">{CONSULTA.map(enlace)}</div>
      <Popover open={abierto} onOpenChange={abrir}>
        <PopoverTrigger className="nav-destino" aria-label="Más secciones"
          data-activo={OTRAS.some(([href]) => actual(href)) ? "si" : undefined}
          data-secundario={CONSULTA.some(([href]) => actual(href)) ? "si" : undefined}>
          <Ellipsis size={20} aria-hidden />Más
        </PopoverTrigger>
        <PopoverContent align="end" side="top" className="nav-mas">
          <div className="nav-mas-consulta">{CONSULTA.map(enlace)}</div>
          {OTRAS.map(enlace)}
          <div className="nav-mas-ajustes"><Utilidades /></div>
        </PopoverContent>
      </Popover>
      <div className="nav-ajustes"><Utilidades /></div>
    </nav>
  );
}
