import { notFound } from "next/navigation";
import { idPositivo } from "@/lib/nucleo/normalizar";
import { PantallaFicha } from '@/components/nucleo/ficha/pantalla-ficha';

import { volverAlMapa } from '@/data/seguimiento';

export default async function PaginaFicha({ params, searchParams }: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ volver?: string }>;
}) {
  const { id } = await params;
  const n = idPositivo(id);
  if (n === null) notFound();
  const { volver } = await searchParams;
  return <PantallaFicha id={n} volver={volver && volverAlMapa(volver)} />;
}
