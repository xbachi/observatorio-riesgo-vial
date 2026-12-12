import { notFound } from "next/navigation";
import { idPositivo } from "@/lib/nucleo/normalizar";
import { VisorDocumento } from '@/components/nucleo/documentos/visor-documento';

export default async function PaginaDocumento({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const n = idPositivo(id);
  if (n === null) notFound();
  return <VisorDocumento id={n} />;
}
