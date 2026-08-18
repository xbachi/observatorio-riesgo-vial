import { VisorDocumento } from '@/components/nucleo/documentos/visor-documento';

export default async function PaginaDocumento({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const n = Number(id);
  return <VisorDocumento id={Number.isFinite(n) ? n : -1} />;
}
