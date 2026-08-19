import { PantallaDetalleFuente } from '@/components/nucleo/fuentes/pantalla-detalle-fuente';

export default async function PaginaDetalleFuente({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <PantallaDetalleFuente id={Number(id)} />;
}
