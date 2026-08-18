import { PantallaFicha } from '@/components/nucleo/ficha/pantalla-ficha';

export default async function PaginaFicha({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const n = Number(id);
  return <PantallaFicha id={Number.isFinite(n) ? n : -1} />;
}
