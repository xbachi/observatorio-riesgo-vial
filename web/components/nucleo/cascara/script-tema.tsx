import { PREFIJOS_NUCLEO } from "@/lib/nucleo/rutas";

/**
 * Server Component: inyecta un <script> inline que corre ANTES del primer
 * paint para evitar el destello de tema equivocado. Sólo toca <html> si la
 * ruta actual es del núcleo, para no oscurecer las páginas viejas en una
 * navegación dura (F5) sobre esas rutas.
 *
 * Los prefijos salen de `PREFIJOS_NUCLEO` y no están escritos a mano acá: la
 * mudanza de `/nucleo/*` a la raíz se hace de a una pantalla, y una lista
 * duplicada se olvida en la mitad del camino.
 */
const PREFIJOS = JSON.stringify(PREFIJOS_NUCLEO);

const IIFE = `(function(){try{var t=localStorage.getItem('nucleo:tema');var p=location.pathname;if(${PREFIJOS}.some(function(x){return p===x||p.indexOf(x+'/')===0})&&t==='oscuro'){document.documentElement.classList.add('dark')}}catch(e){}})();`;

export function ScriptTema() {
  return <script dangerouslySetInnerHTML={{ __html: IIFE }} />;
}
