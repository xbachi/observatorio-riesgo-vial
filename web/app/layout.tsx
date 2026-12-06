import type { Metadata } from "next";
import "./globals.css";
import { ProveedorAvisos } from "@/components/ui/avisos";

export const metadata: Metadata = {
  title: "Observatorio de Riesgo Vial",
  description: "Dashboard interno del observatorio de riesgo vial argentino",
};

export const dynamic = "force-dynamic";

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="es" suppressHydrationWarning>
      <body className="min-h-screen bg-background text-foreground antialiased">
        {/*
          Ni <header> ni <footer>: las once pantallas viven en la cáscara del
          núcleo y navegan por su rail, y las atribuciones de Open-Meteo y
          OpenStreetMap —que CC BY 4.0 EXIGE— están al pie de ese rail. Lo
          único que sigue usando este layout pelado es /login.
        */}
        <ProveedorAvisos>
          <main>{children}</main>
        </ProveedorAvisos>
      </body>
    </html>
  );
}
