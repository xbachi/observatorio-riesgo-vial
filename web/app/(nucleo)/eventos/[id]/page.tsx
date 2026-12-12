import { PantallaFicha } from '@/components/nucleo/ficha/pantalla-ficha';

import { volverAlMapa } from '@/data/seguimiento';

export default async function PaginaFicha({ params, searchParams }: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ volver?: string }>;
}) {
  const { id } = await params;
  const n = Number(id);
  const { volver } = await searchParams;
  return <PantallaFicha id={Number.isSafeInteger(n) && n > 0 ? n : -1} volver={volver && volverAlMapa(volver)} />;
}
