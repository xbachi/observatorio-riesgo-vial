import type { LucideIcon } from 'lucide-react';

import { cn } from '@/lib/utils';

type TonoDato = 'neutro' | 'atencion' | 'error';

const CLASES_TONO: Record<TonoDato, string> = {
  neutro: 'text-foreground',
  atencion: 'text-(--salud-atencion)',
  error: 'text-(--salud-error)',
};

interface DatoMonoProps {
  etiqueta: string;
  valor: string | number;
  unidad?: string;
  icono?: LucideIcon;
  tono?: TonoDato;
  className?: string;
}

/** Tile denso para el encabezado de salud: valor grande en mono tabular + etiqueta chica. */
export function DatoMono({ etiqueta, valor, unidad, icono: Icono, tono = 'neutro', className }: DatoMonoProps) {
  return (
    <div className={cn('flex flex-col gap-0.5 rounded-lg border border-border bg-card px-3 py-2', className)}>
      <div className="flex items-center gap-1 text-[0.65rem] font-medium tracking-wide text-muted-foreground uppercase">
        {Icono && <Icono className="size-3" aria-hidden="true" />}
        <span>{etiqueta}</span>
      </div>
      <div className={cn('dato-mono flex items-baseline gap-1 text-xl font-semibold', CLASES_TONO[tono])}>
        <span>{valor}</span>
        {unidad && <span className="text-xs font-normal text-muted-foreground">{unidad}</span>}
      </div>
    </div>
  );
}
