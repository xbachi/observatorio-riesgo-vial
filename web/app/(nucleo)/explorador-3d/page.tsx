import type { Metadata } from "next";
import { Explorador3D } from "@/components/nucleo/explorer3d";

export const metadata: Metadata = {
  title: "Explorador 3D",
  description:
    "Visor 3D para archivos geoespaciales y capas hidrológicas. Complementa el mapa 2D operativo, no lo reemplaza.",
};

export default function PaginaExplorador3D() {
  return <><h1 className="sr-only">Explorador 3D</h1><Explorador3D /></>;
}
