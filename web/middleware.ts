import { NextResponse, type NextRequest } from "next/server";
import { COOKIE_AUTH, exigirPassword, tokenEsperado } from "@/lib/auth";

// Se resuelve UNA sola vez, al cargar el módulo — no en cada request, y no en
// un hook de arranque aparte: si falta DASHBOARD_PASSWORD sin
// OBSERVATORIO_SIN_AUTH=1 explícita, `exigirPassword()` tira acá mismo y el
// proceso no llega a servir nada. Antes: `console.warn` una sola vez
// (`avisoImpreso`) + `NextResponse.next()` — se entraba sin autenticar,
// `/api/*` incluido, y estaba verificado en runtime.
const PASSWORD_REQUERIDA = exigirPassword();

export async function middleware(peticion: NextRequest) {
  if (PASSWORD_REQUERIDA === null) {
    // Sólo se llega acá con OBSERVATORIO_SIN_AUTH=1: decisión explícita, no
    // una variable olvidada.
    return NextResponse.next();
  }

  const esperado = await tokenEsperado();
  const cookie = peticion.cookies.get(COOKIE_AUTH)?.value;
  if (cookie && esperado && cookie === esperado) {
    return NextResponse.next();
  }

  const destino = new URL("/login", peticion.url);
  destino.searchParams.set("volver", peticion.nextUrl.pathname);
  return NextResponse.redirect(destino);
}

export const config = {
  // Se excluyen /login, los assets de Next y el favicon.
  matcher: ["/((?!login|_next/static|_next/image|favicon.ico).*)"],
};
