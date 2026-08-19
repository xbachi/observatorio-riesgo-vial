"use client";

import * as React from "react";

import { useAvisos } from "@/components/ui/avisos";

type AlertaPendiente = {
  id: number;
  estado: string;
  ruta: string | null;
  km_desde: number | null;
  km_hasta: number | null;
  provincias: string[] | null;
  fenomenos: string[] | null;
  emitida_en: string;
  corroborada: boolean | null;
  forzada_por_cierre: boolean | null;
};

const CADENCIA_MS = 60_000;
/** Más que esto no son avisos, es una pantalla tapada: se resume. */
const TOPE_POR_CICLO = 3;

function ubicacion(a: AlertaPendiente) {
  if (a.ruta) {
    const km =
      a.km_desde != null
        ? ` km ${Math.round(a.km_desde)}${
            a.km_hasta != null && a.km_hasta !== a.km_desde
              ? `–${Math.round(a.km_hasta)}`
              : ""
          }`
        : "";
    return `${a.ruta}${km}`;
  }
  const p = a.provincias?.[0];
  return p ? p : "sin ubicación";
}

function detalle(a: AlertaPendiente) {
  const partes: string[] = [];
  if (a.fenomenos?.length) partes.push(a.fenomenos.join(", "));
  if (a.forzada_por_cierre) partes.push("cierre confirmado");
  else if (a.corroborada) partes.push("corroborada");
  return partes.join(" · ") || undefined;
}

/**
 * Trae las alertas sin responder cada minuto y avisa por las que aparecieron
 * desde la consulta anterior.
 *
 * Dos decisiones que no son de estilo:
 * - **La primera vuelta no dispara un aviso por alerta**: al abrir el
 *   dashboard puede haber decenas de pendientes acumuladas y sesenta avisos
 *   apilados no le piden nada a nadie. Va un solo resumen con el número real
 *   (`sin_responder`, que no está topeado por el `LIMIT` de la lista).
 * - **Un aviso no reemplaza a la pantalla de alertas**: es un empujón hacia
 *   `/amenazas`. Una ausencia de aviso no autoriza el despacho, igual que una
 *   ausencia de alerta (ver `core/alertas.py`).
 */
export function VigilanteAlertas() {
  const { avisar } = useAvisos();
  const vistas = React.useRef<Set<number> | null>(null);

  React.useEffect(() => {
    let vivo = true;

    async function mirar() {
      let datos: { sin_responder: number; alertas: AlertaPendiente[] };
      try {
        const r = await fetch("/api/alertas/pendientes", { cache: "no-store" });
        if (!r.ok) return;
        datos = await r.json();
      } catch {
        // Un fallo de red no se avisa: taparía la pantalla con ruido nuestro.
        return;
      }
      if (!vivo) return;

      const alertas = datos.alertas ?? [];

      if (vistas.current === null) {
        vistas.current = new Set(alertas.map((a) => a.id));
        if (datos.sin_responder > 0) {
          avisar({
            estado: "INFO",
            clave: "backlog-alertas",
            titulo: `${datos.sin_responder} ${
              datos.sin_responder === 1 ? "alerta espera" : "alertas esperan"
            } respuesta`,
            detalle: "La respuesta es lo que deja verdad de campo.",
            href: "/amenazas",
            etiquetaEnlace: "Ir a alertas",
            duracion: null,
          });
        }
        return;
      }

      const nuevas = alertas.filter((a) => !vistas.current!.has(a.id));
      nuevas.forEach((a) => vistas.current!.add(a.id));
      if (nuevas.length === 0) return;

      if (nuevas.length > TOPE_POR_CICLO) {
        avisar({
          estado: "WARNING",
          clave: "lote-alertas",
          titulo: `${nuevas.length} alertas nuevas`,
          detalle: "Llegaron juntas; se listan en la pantalla de alertas.",
          href: "/amenazas",
          etiquetaEnlace: "Ver las alertas",
          duracion: null,
        });
        return;
      }

      for (const a of nuevas) {
        avisar({
          estado: a.estado,
          clave: `alerta-${a.id}`,
          titulo: `${ubicacion(a)} · necesita respuesta`,
          detalle: detalle(a),
          href: "/amenazas",
          etiquetaEnlace: "Responder",
          duracion: a.estado === "CRITICAL" ? null : 12_000,
        });
      }
    }

    mirar();
    const t = setInterval(mirar, CADENCIA_MS);
    return () => {
      vivo = false;
      clearInterval(t);
    };
  }, [avisar]);

  return null;
}
