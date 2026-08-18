/**
 * Server Component: inyecta un <script> inline que corre ANTES del primer
 * paint para evitar el destello de tema equivocado. Sólo toca <html> si la
 * ruta actual es del núcleo (`/nucleo/**`), para no oscurecer las páginas
 * viejas en una navegación dura (F5) sobre esas rutas.
 */
const IIFE = `(function(){try{var t=localStorage.getItem('nucleo:tema');if(t!=='claro'&&t!=='oscuro'){t=matchMedia('(prefers-color-scheme: dark)').matches?'oscuro':'claro'}if(location.pathname.startsWith('/nucleo')&&t==='oscuro'){document.documentElement.classList.add('dark')}}catch(e){}})();`;

export function ScriptTema() {
  return <script dangerouslySetInnerHTML={{ __html: IIFE }} />;
}
