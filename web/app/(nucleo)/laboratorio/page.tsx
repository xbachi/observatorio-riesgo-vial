"use client";

import {
  AlertTriangle,
  CloudRain,
  Database,
  Flag,
  Map,
  Radio,
  Scissors,
  ShieldAlert,
} from "lucide-react";

import { AcordeonLiquido } from "@/components/ui/acordeon-liquido";
import { useAvisos } from "@/components/ui/avisos";
import { BotonMultiEstado } from "@/components/ui/boton-multiestado";
import { DropdownMorfante } from "@/components/ui/dropdown-morfante";
import { TabsExpandibles, type ItemTab } from "@/components/ui/tabs-expandibles";

const TABS: ItemTab[] = [
  { titulo: "Mapa", Icono: Map },
  { titulo: "Fuentes", Icono: Database },
  { titulo: "Amenazas", Icono: ShieldAlert },
  { tipo: "separador" },
  { titulo: "Alertas", Icono: Radio },
  { titulo: "Fronteras", Icono: Flag },
];

const ITEMS = [
  {
    id: "clima",
    titulo: "Clima",
    Icono: CloudRain,
    contenido:
      "Grilla nacional de 0,35° sobre la red vial más las estaciones de tiepre. La predicción y la observación conviven en la misma tabla.",
  },
  {
    id: "cortes",
    titulo: "Cortes",
    Icono: Scissors,
    contenido:
      "Cortes y restricciones reportados por vialidades nacionales y provinciales, consolidados por dedup en un solo evento por hecho.",
  },
  {
    id: "fronteras",
    titulo: "Fronteras",
    Icono: Flag,
    contenido:
      "Pasos internacionales: estado, demora y modalidad del cruce. Un paso fluvial no matchea contra red vial y eso queda declarado.",
  },
  {
    id: "alertas",
    titulo: "Alertas",
    Icono: AlertTriangle,
    contenido:
      "Una alerta es un cambio de estado de una amenaza, no una amenaza alta. Una ausencia de alerta no autoriza el despacho.",
  },
  {
    id: "fuentes",
    titulo: "Fuentes",
    Icono: Database,
    contenido:
      "Qué devuelve cada fuente: calidad, latencia, errores y costo, con el cortacircuito por datos y el DLQ de parseo.",
  },
];

const FILAS = [
  { id: "1", avatar: "RN", nombre: "RN9 km 240 · corte por anegamiento" },
  { id: "2", avatar: "RP", nombre: "RP2 km 88 · calzada reducida" },
  { id: "3", avatar: "PH", nombre: "Paso Pino Hachado · cierre por nieve" },
];

const AVISOS_DEMO = [
  {
    estado: "CRITICAL",
    titulo: "RN7 km 1.140 cerrada",
    detalle: "Cierre confirmado por Vialidad Nacional · nieve en Uspallata",
  },
  {
    estado: "WARNING",
    titulo: "Amenaza sube a 0,71 en RN40 km 2.320",
    detalle: "Corroboran dos roles distintos (clima + vialidad)",
  },
  {
    estado: "WATCH",
    titulo: "Paso Cristo Redentor con demora",
    detalle: "Reportado por Chile; sin confirmar del lado argentino",
  },
];

function Disparadores() {
  const { avisar } = useAvisos();
  return (
    <div className="flex flex-wrap items-center justify-center gap-2">
      {AVISOS_DEMO.map((a) => (
        <button
          key={a.titulo}
          type="button"
          onClick={() => avisar(a)}
          className="rounded-full border border-border bg-card px-3 py-1.5 text-xs font-medium text-foreground hover:bg-accent"
        >
          {a.estado}
        </button>
      ))}
    </div>
  );
}

function esperar(ms: number) {
  return new Promise((r) => setTimeout(r, ms));
}

export default function LaboratorioPage() {
  return (
    <div className="flex min-h-full min-w-0 flex-col items-center gap-10 bg-background px-3 py-8 text-foreground [&>section]:max-w-full">
      <h1 className="text-xl font-semibold">Laboratorio</h1>
      <section className="flex flex-col items-center gap-3">
        <h2 className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
          Tabs expandibles
        </h2>
        <TabsExpandibles tabs={TABS} />
      </section>

      <section className="flex w-full max-w-[480px] flex-col items-center gap-3">
        <h2 className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
          Acordeón líquido
        </h2>
        <AcordeonLiquido items={ITEMS} />
      </section>

      <section className="flex flex-col items-center gap-3">
        <h2 className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
          Dropdown morfante
        </h2>
        <DropdownMorfante
          resumen={{
            avatares: ["RN", "RP", "PH"],
            titulo: "3 alertas",
            subtitulo: "esperan respuesta",
          }}
          titulo="Alertas pendientes"
          filas={FILAS}
        />
      </section>

      <section className="flex flex-col items-center gap-3">
        <h2 className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
          Avisos de alerta nueva
        </h2>
        <Disparadores />
      </section>

      <section className="flex flex-col items-center gap-3">
        <h2 className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
          Botones multi-estado
        </h2>
        <div className="flex flex-wrap items-center justify-center gap-3">
          <BotonMultiEstado
            etiqueta="Marcar despachado"
            onAccion={() => esperar(1200)}
          />
          <BotonMultiEstado
            etiqueta="Reintentar fuente"
            onAccion={async () => {
              await esperar(1000);
              throw new Error("falla simulada");
            }}
          />
        </div>
      </section>
    </div>
  );
}
