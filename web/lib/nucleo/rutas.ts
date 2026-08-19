/**
 * Qué URLs pertenecen al núcleo. Módulo aparte de `url.ts` A PROPÓSITO: aquél
 * importa `useSearchParams`, y un Server Component que sólo necesitaba la lista
 * de prefijos terminaba arrastrando el hook y fallando al compilar.
 *
 * Existe porque hay decisiones que dependen de "¿esta URL es del núcleo?" y no
 * de qué pantalla es: el tema oscuro (`script-tema.tsx`) no debe aplicarse a
 * las páginas viejas. Las pantallas se van mudando de `/nucleo/*` a la raíz de
 * a una; mientras dure la mudanza conviven las dos formas, y este arreglo es
 * el único lugar donde eso se declara.
 */
export const PREFIJOS_NUCLEO = ["/nucleo", "/mapa", "/eventos", "/documentos", "/fuentes"] as const;

/** ¿`pathname` cae bajo el núcleo? */
export function esRutaNucleo(pathname: string): boolean {
  return PREFIJOS_NUCLEO.some((p) => pathname === p || pathname.startsWith(p + "/") || pathname.startsWith(p + "?"));
}
