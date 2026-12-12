import { sesionValida } from "@/lib/sesion.mjs";
import { NextResponse, type NextRequest } from "next/server";
import { COOKIE_AUTH, exigirPassword, origenDashboard } from "@/lib/auth";

// Se resuelve UNA sola vez, al cargar el módulo — no en cada request, y no en
// un hook de arranque aparte: si falta DASHBOARD_PASSWORD sin
// OBSERVATORIO_SIN_AUTH=1 explícita, `exigirPassword()` tira acá mismo y el
// proceso no llega a servir nada. Antes: `console.warn` una sola vez
// (`avisoImpreso`) + `NextResponse.next()` — se entraba sin autenticar,
// `/api/*` incluido, y estaba verificado en runtime.
const PASSWORD_REQUERIDA = exigirPassword();
const ORIGEN_PUBLICO = origenDashboard();

export async function middleware(peticion: NextRequest) {
  if (PASSWORD_REQUERIDA === null) {
    // Sólo se llega acá con OBSERVATORIO_SIN_AUTH=1: decisión explícita, no
    // una variable olvidada.
    return NextResponse.next();
  }

  const cookie = peticion.cookies.get(COOKIE_AUTH)?.value;
  if (await sesionValida(cookie, PASSWORD_REQUERIDA)) {
    if (ORIGEN_PUBLICO && !["GET", "HEAD", "OPTIONS"].includes(peticion.method)
        && peticion.headers.get("origin") !== ORIGEN_PUBLICO) {
      return NextResponse.json({ error: "Abrí el tablero desde su enlace de guardia." }, { status: 403 });
    }
    return NextResponse.next();
  }

  // Una escritura desde un formulario abierto no se reenvía al login.
  if (peticion.nextUrl.pathname.startsWith("/api/") || peticion.method === "POST") {
    return NextResponse.json({ error: "La sesión venció. Volvé a ingresar en otra pestaña y reintentá." },
      { status: 401, headers: { "Cache-Control": "no-store" } });
  }

  // Next puede usar el puerto interno de escucha en peticion.url detrás de un proxy.
  const destino = new URL("/login", ORIGEN_PUBLICO ?? peticion.url);
  // Los filtros y el caso seleccionado forman parte del enlace compartido.
  destino.searchParams.set("volver", peticion.nextUrl.pathname + peticion.nextUrl.search);
  return NextResponse.redirect(destino);
}

export const config = {
  // Se excluyen /login, los assets de Next, el favicon y los assets de Cesium.
  //
  // `/cesium/` es la distribución de Cesium que `scripts/copiar-cesium-assets.mjs`
  // deja en /public: Workers, Assets y ThirdParty, todo vendor, sin un solo
  // dato nuestro. Tiene que quedar afuera del gate porque Cesium los carga con
  // `import()` DESDE ADENTRO de un worker, y ahí el navegador no manda la
  // cookie de sesión: el middleware redirige a /login, el worker recibe HTML
  // donde esperaba un módulo y el visor muere con "Failed to fetch dynamically
  // imported module: /cesium/Workers/createPolylineGeometry.js". No alcanza con
  // estar logueado — la cookie no viaja en esa petición.
  matcher: ["/((?!login|_next/static|_next/image|favicon.ico|cesium/).*)"],
};
