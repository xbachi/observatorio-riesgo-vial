'use client';

import { CircleCheck, Filter, LoaderCircle, Unplug } from 'lucide-react';

import { Button } from '@/components/ui/button';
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

export function EstadoVacio({
  variante,
  fuentesConProblema = 0,
  ultimaActualizacion = null,
  onLimpiarFiltros,
  className,
}: EstadoVacioProps) {
  return (
    <div role="status" className={cn('flex flex-col items-center gap-2 px-6 py-10 text-center', className)}>
      {variante === 'sin-eventos' && (
        <>
          <CircleCheck className="size-8 text-(--salud-sana)" aria-hidden="true" />
          <p className="text-sm font-medium text-foreground">Sin eventos activos</p>
          <p className="text-xs text-muted-foreground">
            Fuentes al día · <MarcaTiempo valor={ultimaActualizacion} modo="relativo" />
          </p>
        </>
      )}
      {variante === 'sin-datos' && (
        <>
          <Unplug className="size-8 text-(--salud-error)" aria-hidden="true" />
          <p className="text-sm font-medium text-foreground">Sin datos suficientes</p>
          <p className="max-w-sm text-xs text-muted-foreground">
            {fuentesConProblema} fuentes sin datos frescos — esto NO significa que no haya amenazas
          </p>
        </>
      )}
      {variante === 'sin-resultados' && (
        <>
          <Filter className="size-8 text-muted-foreground" aria-hidden="true" />
          <p className="text-sm font-medium text-foreground">Sin resultados</p>
          <p className="max-w-sm text-xs text-muted-foreground">Ningún elemento coincide con los filtros aplicados.</p>
          {onLimpiarFiltros && (
            <Button variant="outline" size="sm" onClick={onLimpiarFiltros}>
              Limpiar filtros
            </Button>
          )}
        </>
      )}
      {variante === 'cargando' && (
        <>
          <LoaderCircle className="size-8 animate-spin text-muted-foreground" aria-hidden="true" />
          <p className="text-sm font-medium text-foreground">Cargando fixtures…</p>
        </>
      )}
    </div>
  );
}
