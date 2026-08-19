/**
 * Estado en la URL del núcleo (`escenario`, `seleccionado`, `tratamiento`,
 * `dev`, `vertical`, …). Funciones puras + un hook; el archivo no lleva
 * `"use client"` porque nada corre a nivel de módulo — es seguro
 * importarlo desde un Server Component (sólo el hook exige contexto de
 * cliente al invocarse, y sólo si quien lo llama ya es un Client
 * Component).
 */
import { useSearchParams } from "next/navigation";
import { useCallback } from "react";

/** Lee un parámetro de la URL actual (o de `origen`, para tests/SSR). */
export function leerParametro(nombre: string, porDefecto: string, origen?: string): string {
  if (typeof window === "undefined" && origen === undefined) return porDefecto;
  const params = new URLSearchParams(origen ?? window.location.search);
  return params.get(nombre) ?? porDefecto;
}

/**
 * Escribe/borra parámetros en la URL actual sin recargar la página
 * (`history.replaceState`), conservando los demás. `null` borra la clave.
 */
export function escribirParametros(cambios: Record<string, string | null>): void {
  if (typeof window === "undefined") return;
  const url = new URL(window.location.href);
  for (const [clave, valor] of Object.entries(cambios)) {
    if (valor === null) {
      url.searchParams.delete(clave);
    } else {
      url.searchParams.set(clave, valor);
    }
  }
  // `null` a propósito: si se pasa `window.history.state` (que trae las marcas
  // internas de Next, `__NA`/`_N`), el router lo toma como una llamada propia y
  // NO sincroniza `useSearchParams`. Con `null`, Next copia su estado interno
  // y además propaga la URL nueva a los hooks.
  window.history.replaceState(null, "", url);
}

/** Lee y escribe un único parámetro de la URL, reactivo a la navegación. */
export function useParametroUrl(nombre: string, porDefecto: string): [string, (valor: string | null) => void];
export function useParametroUrl(nombre: string, porDefecto: null): [string | null, (valor: string | null) => void];
export function useParametroUrl(nombre: string, porDefecto: string | null): [string | null, (valor: string | null) => void] {
  const params = useSearchParams();
  const valor = params.get(nombre) ?? porDefecto;
  const setValor = useCallback(
    (nuevo: string | null) => {
      escribirParametros({ [nombre]: nuevo });
    },
    [nombre],
  );
  return [valor, setValor];
}
