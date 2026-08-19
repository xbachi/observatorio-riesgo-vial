import type { Metadata } from "next";
import "./globals.css";
import { Navegacion } from "@/components/navegacion";
import { ProveedorAvisos } from "@/components/ui/avisos";
import { VigilanteAlertas } from "@/components/vigilante-alertas";
import { contarPendientesRevision } from "@/lib/consultas";

export const metadata: Metadata = {
  title: "Observatorio de Riesgo Vial",
  description: "Dashboard interno del observatorio de riesgo vial argentino",
};

export const dynamic = "force-dynamic";

export default async function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  // El badge cuenta lo ABIERTO, no el total: 680 de los 978 «pendientes» del
  // 2026-08-19 eran eventos ya vencidos, y un badge que pide atención sobre
  // hechos cerrados se deja de mirar. El total se dice en `/revision`.
  let pendientes = 0;
  try {
    pendientes = (await contarPendientesRevision()).abiertos;
  } catch {
    // Si la base no está disponible el layout igual se renderiza.
    pendientes = 0;
  }

  return (
    <html lang="es" suppressHydrationWarning>
      <body className="min-h-screen bg-neutral-50 text-neutral-900 antialiased">
        <header className="sticky top-0 z-40 border-b border-neutral-200 bg-white">
          <div className="flex items-center gap-4 px-4 py-2">
            <span className="text-sm font-semibold tracking-tight">
              Observatorio de Riesgo Vial
            </span>
            <Navegacion pendientes={pendientes} />
          </div>
        </header>
        {/*
          Los avisos viven en el layout y no en una pantalla: una alerta que
          pide respuesta tiene que encontrar al operador donde esté. El
          vigilante sólo LEE (`/api/alertas/pendientes`); responder sigue
          siendo un acto explícito en `/amenazas`.
        */}
        <ProveedorAvisos>
          <VigilanteAlertas />
          <main className="px-4 py-4">{children}</main>
        </ProveedorAvisos>
        {/*
          Atribución. No es decorativa: el plan gratuito de Open-Meteo sirve los
          datos bajo CC BY 4.0, que EXIGE atribución, y toda la rama
          meteorológica del motor de probabilidad se apoya en esa fuente (ver
          ingest/sources/clima/FUENTE.md). Va en el layout para que aparezca en
          todas las pantallas, no sólo en la que se acuerde de ponerla.
        */}
        <footer className="border-t border-neutral-200 px-4 py-3 text-xs text-neutral-500">
          Datos meteorológicos:{" "}
          <a
            href="https://open-meteo.com/"
            target="_blank"
            rel="noreferrer noopener"
            className="underline underline-offset-2 hover:text-neutral-900"
          >
            Open-Meteo
          </a>{" "}
          (
          <a
            href="https://creativecommons.org/licenses/by/4.0/"
            target="_blank"
            rel="noreferrer noopener"
            className="underline underline-offset-2 hover:text-neutral-900"
          >
            CC BY 4.0
          </a>
          , uso no comercial) · Mapa base:{" "}
          <a
            href="https://www.openstreetmap.org/copyright"
            target="_blank"
            rel="noreferrer noopener"
            className="underline underline-offset-2 hover:text-neutral-900"
          >
            © OpenStreetMap contributors
          </a>
        </footer>
      </body>
    </html>
  );
}
