import { Separator } from '@/components/ui/separator';

interface TituloBloqueProps {
  children: React.ReactNode;
}

/** Micro-etiqueta de sección + separador (mismo patrón que `nucleo/ficha/titulo-bloque.tsx`, duplicado a propósito para no cruzar el límite de scope entre pantallas). */
export function TituloBloque({ children }: TituloBloqueProps) {
  return (
    <div className="flex flex-col gap-1.5">
      <span className="text-[11px] font-medium tracking-[0.04em] text-muted-foreground uppercase">{children}</span>
      <Separator />
    </div>
  );
}
