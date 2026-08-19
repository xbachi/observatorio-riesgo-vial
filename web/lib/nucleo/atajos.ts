"use client";

import { useEffect } from "react";

const ETIQUETAS_CAMPO = new Set(["INPUT", "TEXTAREA", "SELECT"]);

function elFocoEstaEnUnCampo(): boolean {
  const activo = document.activeElement;
  if (!activo) return false;
  if (activo instanceof HTMLElement && activo.isContentEditable) return true;
  return ETIQUETAS_CAMPO.has(activo.tagName);
}

function claveDelEvento(e: KeyboardEvent): string {
  // "?" es Shift+/ en la mayoría de los layouts: lo tratamos como tecla propia.
  if (e.key === "?" || (e.shiftKey && e.key === "/")) return "?";
  return e.key;
}

/**
 * Registra atajos de teclado globales (`window`). Ignora el evento si el
 * foco está en un campo editable o si hay modificadores (salvo Shift para
 * `?`). `mapa` es clave → handler; claves soportadas: letras, `/`, `?`,
 * `Escape`.
 */
export function useAtajos(mapa: Record<string, () => void>, opciones?: { activo?: boolean }): void {
  const activo = opciones?.activo ?? true;

  useEffect(() => {
    if (!activo) return;

    function onKeyDown(e: KeyboardEvent) {
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      if (elFocoEstaEnUnCampo()) return;

      const clave = claveDelEvento(e);
      const handler = mapa[clave];
      if (!handler) return;

      e.preventDefault();
      handler();
    }

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [activo, mapa]);
}
