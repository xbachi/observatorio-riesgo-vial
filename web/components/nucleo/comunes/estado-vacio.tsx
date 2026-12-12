'use client';

import Link from 'next/link';
import { CircleCheck, Filter, Unplug } from 'lucide-react';

import { Button, buttonVariants } from '@/components/ui/button';
import { cn } from '@/lib/utils';

import { MarcaTiempo } from './marca-tiempo';

type VarianteEstadoVacio = 'sin-eventos' | 'sin-datos' | 'sin-resultados' | 'cargando';

interface EstadoVacioProps {
  variante: VarianteEstadoVacio;
  fuentesConProblema?: number;
  ultimaActualizacion?: string | null;
  onLimpiarFiltros?: () => void;
  className?: string;
}

/** Fila de skeleton: misma silueta que `FilaEvento`, sin datos reales. */
function FilaSkeleton() {
  return (
    <div className="flex h-11 flex-col justify-center gap-1.5 px-2">
      <div className="flex items-center gap-1.5">
        <div className="size-4 shrink-0 animate-pulse rounded-full bg-muted" />
        <div className="size-2 shrink-0 animate-pulse rounded-sm bg-muted" />
        <div className="h-3 w-40 animate-pulse rounded bg-muted" />
        <div className="ml-auto h-2.5 w-8 shrink-0 animate-pulse rounded bg-muted" />
      </div>
      <div className="h-2.5 w-56 animate-pulse rounded bg-muted" />
    </div>
  );
}

export function EstadoVacio({ variante, fuentesConProblema = 0, ultimaActualizacion = null, onLimpiarFiltros, className }: EstadoVacioProps) {
  if (variante === 'cargando') {
    return (
      <div role="status" aria-label="Cargando eventos" className={cn('flex flex-col', className)}>
        {Array.from({ length: 6 }, (_, i) => (
          <FilaSkeleton key={i} />
        ))}
      </div>
    );
  }

  return (
    <div role="status" className={cn('flex flex-col items-center gap-2 px-6 py-10 text-center', className)}>
      {variante === 'sin-eventos' && (
        <>
          <CircleCheck className="size-8 text-(--salud-sana)" aria-hidden="true" />
          <p className="text-sm font-medium text-foreground">No hay eventos activos ahora mismo.</p>
          <p className="text-xs text-muted-foreground">
            Fuentes al día (<MarcaTiempo valor={ultimaActualizacion} modo="relativo" />).
          </p>
        </>
      )}
      {variante === 'sin-datos' && (
        <>
          <Unplug className="size-8 text-(--salud-error)" aria-hidden="true" />
          <p className="text-sm font-medium text-foreground">No hay datos suficientes para mostrar eventos.</p>
          <p className="max-w-sm text-xs text-muted-foreground">
            {fuentesConProblema} fuentes están sin datos frescos: que el mapa esté vacío no significa que no pase nada.
          </p>
          <Link className={buttonVariants({ variant: 'outline', size: 'sm' })} href="/fuentes">
            Ver fuentes →
          </Link>
        </>
      )}
      {variante === 'sin-resultados' && (
        <>
          <Filter className="size-8 text-muted-foreground" aria-hidden="true" />
          <p className="text-sm font-medium text-foreground">Ningún evento coincide con los filtros.</p>
          {onLimpiarFiltros && (
            <Button variant="outline" size="sm" onClick={onLimpiarFiltros}>
              Quitar filtros
            </Button>
          )}
        </>
      )}
    </div>
  );
}
