"use client";

import { useSyncExternalStore } from "react";

export type Tema = "claro" | "oscuro";

export const CLAVE_TEMA = "nucleo:tema";

const EVENTO_TEMA = "nucleo:tema";

/** Tema guardado por el usuario, o `null` si nunca lo eligió. */
export function leerTemaGuardado(): Tema | null {
  if (typeof window === "undefined") return null;
  try {
    const valor = window.localStorage.getItem(CLAVE_TEMA);
    return valor === "claro" || valor === "oscuro" ? valor : null;
  } catch {
    return null;
  }
}

/** Aplica el tema al documento, lo persiste y avisa a quien esté escuchando. */
export function aplicarTema(tema: Tema): void {
  if (typeof document === "undefined") return;
  document.documentElement.classList.toggle("dark", tema === "oscuro");
  try {
    window.localStorage.setItem(CLAVE_TEMA, tema);
  } catch {
    // localStorage puede fallar (modo privado, cuota); el tema igual se aplicó.
  }
  window.dispatchEvent(new CustomEvent(EVENTO_TEMA));
}

/** Saca `.dark` del documento sin tocar localStorage (para no oscurecer páginas viejas). */
export function quitarTemaDelDocumento(): void {
  if (typeof document === "undefined") return;
  document.documentElement.classList.remove("dark");
}

function leerTemaActual(): Tema {
  return document.documentElement.classList.contains("dark") ? "oscuro" : "claro";
}

function suscribirTema(cb: () => void): () => void {
  window.addEventListener(EVENTO_TEMA, cb);
  return () => {
    window.removeEventListener(EVENTO_TEMA, cb);
  };
}

function snapshotServidor(): Tema {
  return "claro";
}

/** Tema activo + setter, sincronizado con `.dark` en `<html>` y con otras pestañas/eventos. */
export function useTema(): [Tema, (t: Tema) => void] {
  const tema = useSyncExternalStore(suscribirTema, leerTemaActual, snapshotServidor);
  return [tema, aplicarTema];
}
