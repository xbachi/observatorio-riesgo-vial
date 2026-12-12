"use client";

import { consultarTablero } from "@/lib/nucleo/consulta-tablero";
import * as React from "react";

import { useAvisos } from "@/components/ui/avisos";

type AlertaPendiente = {
  id: number;
  ventana_horas: number;
  vigencia: string;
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

/**
 * Qué merece INTERRUMPIR.
 *
 * No todo lo que el motor emite pide atención ahora mismo. Hoy hay 85
 * `CRITICAL`, 70 `WATCH` y 14 `WARNING`: avisar por las tres cosas convierte
 * el aviso en ruido, y un aviso que se ignora por costumbre es peor que no
 * tenerlo, porque el día que importe también se va a ignorar.
 *
 * `WATCH` es el nivel de "mirá esto", no el de "hacé algo": suma al contador
 * del rail y no salta. `WARNING` y `CRITICAL` sí saltan.
 *
 * OJO con la asimetría: filtrar lo que INTERRUMPE no puede convertirse en
 * esconder lo que existe. Todo lo que no salta sigue contado en el rail y
 * listado en `/amenazas`. Una ausencia de aviso no autoriza el despacho.
 */
const ESTADOS_QUE_INTERRUMPEN = new Set(["CRITICAL", "WARNING"]);

// --------------------------------------------------------------------------
// Contador de pendientes, para el rail
// --------------------------------------------------------------------------
// El backlog ("93 alertas esperan respuesta") era un aviso con `duracion:
// null`, o sea un cartel permanente tapando la esquina en las once pantallas.
// Es un ESTADO, no un cambio, y los estados van en el cromo: ahora es una
// insignia en el rail. Los avisos quedan para lo que cambió.
let pendientes = 0;
const escuchas = new Set<() => void>();

function publicarPendientes(n: number) {
  if (n === pendientes) return;
  pendientes = n;
  for (const cb of escuchas) cb();
}

/** Alertas sin responder, para la insignia del rail. */
export function usePendientesSinResponder(): number {
  return React.useSyncExternalStore(
    (cb) => {
      escuchas.add(cb);
      return () => escuchas.delete(cb);
    },
    () => pendientes,
    () => 0,
  );
}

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
  const partes = [`${a.ventana_horas} h`];
  if (a.vigencia === "parcial") partes.push("vigencia parcial");
  if (a.fenomenos?.length) partes.push(a.fenomenos.join(", "));
  if (a.forzada_por_cierre) partes.push("cierre confirmado");
  else if (a.corroborada) partes.push("corroborada");
  return partes.join(" · ") || undefined;
}

/**
 * Trae las alertas sin responder cada minuto y avisa por las que aparecieron
 * desde la consulta anterior.
 *
 * Tres decisiones que no son de estilo:
 * - **La primera vuelta no avisa nada**: lo acumulado no es una novedad para
 *   quien recién abre el dashboard. El número real (`sin_responder`, que no
 *   está topeado por el `LIMIT` de la lista) va a la insignia del rail.
 * - **Sólo interrumpe lo que está en `ESTADOS_QUE_INTERRUMPEN`.** El resto se
 *   cuenta, no salta.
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
        const r = await consultarTablero("/api/alertas/pendientes", { cache: "no-store" });
        if (!r.ok) return;
        datos = await r.json();
      } catch {
        // Un fallo de red no se avisa: taparía la pantalla con ruido nuestro.
        return;
      }
      if (!vivo) return;

      const alertas = datos.alertas ?? [];

      publicarPendientes(datos.sin_responder);

      // Primera vuelta: se anotan las que ya estaban SIN avisar por ninguna.
      // Al abrir el dashboard puede haber decenas acumuladas; ninguna de ellas
      // es una novedad para quien recién llega. El número vive en el rail.
      if (vistas.current === null) {
        vistas.current = new Set(alertas.map((a) => a.id));
        return;
      }

      const nuevas = alertas
        .filter((a) => !vistas.current!.has(a.id))
        .filter((a) => ESTADOS_QUE_INTERRUMPEN.has(a.estado));
      // Se anotan TODAS las nuevas, interrumpan o no: si no, una `WATCH` que
      // sube a `CRITICAL` sin cambiar de id no volvería a contarse como nueva.
      alertas.forEach((a) => vistas.current!.add(a.id));
      if (nuevas.length === 0) return;

      if (nuevas.length > TOPE_POR_CICLO) {
        avisar({
          estado: "WARNING",
          clave: "lote-alertas",
          titulo: `${nuevas.length} alertas nuevas`,
          detalle: "Llegaron juntas; se listan en la pantalla de alertas.",
          href: "/amenazas?alertas=pendientes",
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
          href: `/amenazas?ventana=${a.ventana_horas}&aviso=${a.id}`,
          etiquetaEnlace: "Responder",
          duracion: a.estado === "CRITICAL" ? null : 12_000,
        });
      }
    }

    mirar();
    const t = setInterval(mirar, CADENCIA_MS);
    window.addEventListener("respuesta-alerta", mirar);
    return () => {
      vivo = false;
      clearInterval(t);
      window.removeEventListener("respuesta-alerta", mirar);
    };
  }, [avisar]);

  return null;
}
