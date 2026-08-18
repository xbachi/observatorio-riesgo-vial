import type { LucideIcon } from 'lucide-react';

import { cn } from '@/lib/utils';

type TonoDato = 'neutro' | 'atencion' | 'error';

const CLASES_TONO: Record<TonoDato, string> = {
  neutro: 'text-foreground',
  atencion: 'text-(--salud-atencion)',
  error: 'text-(--salud-error)',
};

type VarianteDato = 'tarjeta' | 'linea';

interface DatoMonoProps {
  etiqueta: string;
  valor: string | number;
  unidad?: string;
  icono?: LucideIcon;
  tono?: TonoDato;
  /** `tarjeta` (default): tile con borde propio. `linea`: fila inline para tiras densas (encabezado de salud). */
  variante?: VarianteDato;
  className?: string;
}

/** Dato denso: valor en mono tabular + etiqueta chica. `variante="tarjeta"` es un tile con borde; `"linea"` es inline. */
export function DatoMono({ etiqueta, valor, unidad, icono: Icono, tono = 'neutro', variante = 'tarjeta', className }: DatoMonoProps) {
  if (variante === 'linea') {
    return (
      <div className={cn('flex items-center gap-1.5', className)}>
        {Icono && <Icono className={cn('size-3.5', CLASES_TONO[tono])} aria-hidden="true" />}
        <span className={cn('dato-mono text-sm font-semibold', CLASES_TONO[tono])}>
          {valor}
          {unidad && <span className="ml-0.5 text-xs font-normal text-muted-foreground">{unidad}</span>}
        </span>
        <span className="text-[11px] font-medium tracking-[0.04em] text-muted-foreground uppercase">{etiqueta}</span>
      </div>
    );
  }

  return (
    <div className={cn('flex flex-col gap-0.5 rounded-lg border border-border bg-card px-3 py-2', className)}>
      <div className="flex items-center gap-1 text-[11px] font-medium tracking-[0.04em] text-muted-foreground uppercase">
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
