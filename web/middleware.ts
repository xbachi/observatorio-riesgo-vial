import { NextResponse, type NextRequest } from "next/server";
import { COOKIE_AUTH, obtenerPassword, tokenEsperado } from "@/lib/auth";

let avisoImpreso = false;

export async function middleware(peticion: NextRequest) {
  const password = obtenerPassword();

  if (!password) {
    if (!avisoImpreso) {
      avisoImpreso = true;
      console.warn(
        "[observatorio] DASHBOARD_PASSWORD no está definida: el dashboard queda SIN protección.",
      );
    }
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
