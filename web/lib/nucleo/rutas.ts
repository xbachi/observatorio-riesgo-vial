/**
 * Qué URLs pertenecen al núcleo. Módulo aparte de `url.ts` A PROPÓSITO: aquél
 * importa `useSearchParams`, y un Server Component que sólo necesitaba la lista
 * de prefijos terminaba arrastrando el hook y fallando al compilar.
 *
 * Existe porque hay decisiones que dependen de "¿esta URL es del núcleo?" y no
 * de qué pantalla es: el tema oscuro (`script-tema.tsx`) no debe aplicarse a
 * las páginas viejas. La mudanza de `/nucleo/*` a la raíz terminó: ya no queda
 * ninguna pantalla bajo ese prefijo, y este arreglo es el único lugar donde se
 * declara cuáles son las rutas del núcleo.
 */
export const PREFIJOS_NUCLEO = [
  "/", "/feed", "/resumen", "/mapa", "/eventos", "/documentos", "/fuentes", "/carga",
  "/amenazas", "/revision", "/seguimiento", "/cobertura", "/metricas", "/aparcaderos", "/laboratorio", "/raw", "/explorador-3d",
] as const;

/** ¿`pathname` cae bajo el núcleo? */
export function esRutaNucleo(pathname: string): boolean {
  return PREFIJOS_NUCLEO.some((p) => pathname === p || pathname.startsWith(p + "/") || pathname.startsWith(p + "?"));
}
