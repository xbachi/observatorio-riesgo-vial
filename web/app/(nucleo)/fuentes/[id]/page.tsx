import { notFound } from "next/navigation";
import { idPositivo } from "@/lib/nucleo/normalizar";
import { PantallaDetalleFuente } from '@/components/nucleo/fuentes/pantalla-detalle-fuente';

export default async function PaginaDetalleFuente({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const n = idPositivo(id);
  if (n === null) notFound();
  return <PantallaDetalleFuente id={n} />;
}
