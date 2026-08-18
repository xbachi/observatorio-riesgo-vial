import { Separator } from '@/components/ui/separator';

interface TituloBloqueProps {
  children: React.ReactNode;
}

/** Micro-etiqueta de sección + separador — copia local de `ficha/titulo-bloque.tsx` (misma
 * pieza visual, duplicada a propósito para no cruzar la carpeta `ficha/**` fuera de alcance). */
export function TituloBloque({ children }: TituloBloqueProps) {
  return (
    <div className="flex flex-col gap-1.5">
      <span className="text-[11px] font-medium tracking-[0.04em] text-muted-foreground uppercase">{children}</span>
      <Separator />
    </div>
  );
}
