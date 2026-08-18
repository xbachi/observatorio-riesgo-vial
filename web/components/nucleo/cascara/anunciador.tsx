"use client";

import { useSyncExternalStore } from "react";

/**
 * Store mínimo a nivel de módulo para anuncios `aria-live`, fuera de React.
 * Dos regiones que se alternan por `version`: si se anuncia el MISMO texto
 * dos veces seguidas, cambiar de nodo evita que el lector de pantalla se
 * lo trague por "no cambió el contenido".
 */
interface EstadoAnunciador {
  mensaje: string;
  version: number;
}

let estado: EstadoAnunciador = { mensaje: "", version: 0 };
const listeners = new Set<() => void>();

/** Anuncia `mensaje` por la región `aria-live="polite"` del núcleo. */
export function anunciar(mensaje: string): void {
  estado = { mensaje, version: estado.version + 1 };
  for (const cb of listeners) cb();
}

function suscribir(cb: () => void): () => void {
  listeners.add(cb);
  return () => listeners.delete(cb);
}

function snapshot(): EstadoAnunciador {
  return estado;
}

// Referencia estable: React exige que `getServerSnapshot` devuelva siempre el
// mismo objeto o entra en bucle de re-render durante la hidratación.
const ESTADO_INICIAL: EstadoAnunciador = { mensaje: "", version: 0 };

function snapshotServidor(): EstadoAnunciador {
  return ESTADO_INICIAL;
}

/** Región `aria-live` global del núcleo. Se monta una sola vez en `CascaraNucleo`. */
export function Anunciador() {
  const { mensaje, version } = useSyncExternalStore(suscribir, snapshot, snapshotServidor);
  const enRegionA = version % 2 === 0;

  return (
    <>
      <div aria-live="polite" aria-atomic="true" className="sr-only">
        {enRegionA ? mensaje : ""}
      </div>
      <div aria-live="polite" aria-atomic="true" className="sr-only">
        {enRegionA ? "" : mensaje}
      </div>
    </>
  );
}
