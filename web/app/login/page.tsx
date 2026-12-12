import { emitirSesion } from "@/lib/sesion.mjs";
import { redirect } from "next/navigation";
import { cookies } from "next/headers";
import { buttonVariants } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  COOKIE_AUTH,
  destinoInterno,
  obtenerPassword,
  opcionesCookie,
} from "@/lib/auth";

export const dynamic = "force-dynamic";

export default async function PaginaLogin({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const volverCrudo = params.volver;
  const volver =
    (Array.isArray(volverCrudo) ? volverCrudo[0] : volverCrudo) ?? "/";
  // `destinoInterno` y no `startsWith("/")`: ver la nota en `lib/auth.ts`.
  const destino = destinoInterno(volver);
  const huboError = params.error === "1";

  async function ingresar(datos: FormData) {
    "use server";
    const password = obtenerPassword();
    const ingresada = String(datos.get("password") ?? "");
    // El campo oculto llega del cliente: se vuelve a validar acá, no se
    // confía en que lo haya escrito el render de arriba.
    const rutaDestino = destinoInterno(String(datos.get("volver") ?? "/"));

    if (!password) redirect(rutaDestino);

    if (ingresada !== password) {
      redirect(`/login?error=1&volver=${encodeURIComponent(rutaDestino)}`);
    }

    const almacen = await cookies();
    almacen.set(COOKIE_AUTH, await emitirSesion(password), opcionesCookie());
    redirect(rutaDestino);
  }

  return (
    <div className="px-4 pt-[min(12dvh,6rem)] pb-4">
      <div className="mx-auto max-w-sm rounded-md border border-border bg-card p-5">
        <h1 className="text-base font-semibold tracking-tight">
          Observatorio de Riesgo Vial
        </h1>
        <p className="mt-1 text-xs text-muted-foreground">
          Ingresá la contraseña de guardia. La sesión dura 12 horas.
        </p>
        <form action={ingresar} className="mt-4 space-y-3">
          <input type="hidden" name="volver" value={destino} />
          <Input
            type="password"
            name="password"
            aria-label="Contraseña"
            autoComplete="current-password"
            placeholder="Contraseña"
            autoFocus
            required
          />
          {huboError ? (
            <p role="alert" className="text-xs text-destructive">Contraseña incorrecta.</p>
          ) : null}
          <button type="submit" className={buttonVariants({ className: "w-full" })}>
            Ingresar
          </button>
        </form>
      </div>
    </div>
  );
}
