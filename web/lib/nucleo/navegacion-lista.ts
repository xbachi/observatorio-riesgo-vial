"use client";

import type { KeyboardEvent } from "react";

const PASO_PAGINA = 10;

export interface OpcionesNavegacionLista {
  cantidad: number;
  indiceActivo: number;
  onCambiar: (indice: number) => void;
  onActivar: (indice: number) => void;
  onEscape?: () => void;
}

function acotar(indice: number, cantidad: number): number {
  if (cantidad <= 0) return 0;
  return Math.min(Math.max(indice, 0), cantidad - 1);
}

/**
 * Roving tabindex para un `role="listbox"`: ↑/↓ mueve el activo, Home/End
 * va a los extremos, PageUp/PageDown salta de a `PASO_PAGINA`, Enter
 * activa la opción actual y Escape llama a `onEscape`.
 */
export function useNavegacionLista({
  cantidad,
  indiceActivo,
  onCambiar,
  onActivar,
  onEscape,
}: OpcionesNavegacionLista): { onKeyDown: (e: KeyboardEvent) => void } {
  function onKeyDown(e: KeyboardEvent) {
    if (cantidad <= 0) return;

    switch (e.key) {
      case "ArrowDown":
        e.preventDefault();
        onCambiar(acotar(indiceActivo + 1, cantidad));
        return;
      case "ArrowUp":
        e.preventDefault();
        onCambiar(acotar(indiceActivo - 1, cantidad));
        return;
      case "Home":
        e.preventDefault();
        onCambiar(0);
        return;
      case "End":
        e.preventDefault();
        onCambiar(cantidad - 1);
        return;
      case "PageDown":
        e.preventDefault();
        onCambiar(acotar(indiceActivo + PASO_PAGINA, cantidad));
        return;
      case "PageUp":
        e.preventDefault();
        onCambiar(acotar(indiceActivo - PASO_PAGINA, cantidad));
        return;
      case "Enter":
        e.preventDefault();
        onActivar(indiceActivo);
        return;
      case "Escape":
        if (onEscape) {
          e.preventDefault();
          onEscape();
        }
        return;
      default:
        return;
    }
  }

  return { onKeyDown };
}
