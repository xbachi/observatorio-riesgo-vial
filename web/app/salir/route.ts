import { NextResponse, type NextRequest } from "next/server";
import { COOKIE_AUTH, opcionesCookie, origenDashboard } from "@/lib/auth";

export async function POST(request: NextRequest) {
  const salida = NextResponse.redirect(new URL("/login", origenDashboard() ?? request.url), 303);
  salida.cookies.set(COOKIE_AUTH, "", { ...opcionesCookie(), maxAge: 0 });
  salida.headers.set("Cache-Control", "no-store");
  salida.headers.set("Clear-Site-Data", '"cache"');
  return salida;
}
