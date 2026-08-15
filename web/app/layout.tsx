import type { Metadata } from "next";
import "./globals.css";
import { Navegacion } from "@/components/navegacion";
import { contarPendientesRevision } from "@/lib/consultas";

export const metadata: Metadata = {
  title: "Observatorio de Riesgo Vial",
  description: "Dashboard interno del observatorio de riesgo vial argentino",
};

export const dynamic = "force-dynamic";

export default async function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  let pendientes = 0;
  try {
    pendientes = await contarPendientesRevision();
  } catch {
    // Si la base no está disponible el layout igual se renderiza.
    pendientes = 0;
  }

  return (
    <html lang="es">
      <body className="min-h-screen bg-neutral-50 text-neutral-900 antialiased">
        <header className="sticky top-0 z-40 border-b border-neutral-200 bg-white">
          <div className="flex items-center gap-4 px-4 py-2">
            <span className="text-sm font-semibold tracking-tight">
              Observatorio de Riesgo Vial
            </span>
            <Navegacion pendientes={pendientes} />
          </div>
        </header>
        <main className="px-4 py-4">{children}</main>
      </body>
    </html>
  );
}
