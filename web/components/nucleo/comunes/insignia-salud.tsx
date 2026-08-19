import { CircleCheck, CircleX, Clock, LoaderCircle, Pause, Power, RefreshCwOff } from 'lucide-react';

import type { EstadoSalud } from '@/data';
import { cn } from '@/lib/utils';

const ETIQUETAS: Record<EstadoSalud, string> = {
  sana: 'Sana',
  ok_sin_dato_nuevo: 'OK · sin dato nuevo',
  atrasada: 'Atrasada',
  caida: 'Caída',
  sin_cerrar: 'Corrida sin cerrar',
  pausada: 'Pausada',
  apagada: 'Apagada',
};

/**
 * Chip forma+ícono por estado. Sólo hay 4 tokens de salud
 * (`--salud-{sana,atencion,error,neutra}`): dentro de un mismo color, la
 * forma y el ícono son los que distinguen (p. ej. `ok_sin_dato_nuevo` —
 * rombo— de `atrasada` —triángulo—, ambos ámbar).
 */
function ChipSalud({ estado }: { estado: EstadoSalud }) {
  switch (estado) {
    case 'sana':
      return (
        <span className="inline-flex size-4 shrink-0 items-center justify-center rounded-full bg-(--salud-sana)">
          <CircleCheck className="size-3 text-(--mapa-halo)" aria-hidden="true" />
        </span>
      );
    case 'ok_sin_dato_nuevo':
      return (
        <span
          className="inline-flex size-4 shrink-0 rotate-45 items-center justify-center rounded-[3px]"
          style={{ backgroundColor: 'color-mix(in srgb, var(--salud-atencion) 18%, transparent)' }}
        >
          <RefreshCwOff className="size-3 -rotate-45 text-(--salud-atencion)" aria-hidden="true" />
        </span>
      );
    case 'atrasada':
      return (
        <span className="inline-flex size-4 shrink-0 items-center justify-center bg-(--salud-atencion) [clip-path:polygon(50%_0%,0%_100%,100%_100%)]">
          <Clock className="mt-1 size-2.5 text-(--mapa-halo)" aria-hidden="true" />
        </span>
      );
    case 'caida':
      return (
        <span className="inline-flex size-4 shrink-0 items-center justify-center rounded-[3px] bg-(--salud-error)">
          <CircleX className="size-3 text-(--mapa-halo)" aria-hidden="true" />
        </span>
      );
    case 'sin_cerrar':
      return (
        <span className="inline-flex size-4 shrink-0 items-center justify-center rounded-full ring-1 ring-(--salud-atencion)">
          <LoaderCircle className="size-3 animate-spin text-(--salud-atencion)" aria-hidden="true" />
        </span>
      );
    case 'pausada':
      return (
        <span className="inline-flex size-4 shrink-0 items-center justify-center rounded-full bg-(--salud-neutra)">
          <Pause className="size-3 text-(--mapa-halo)" aria-hidden="true" />
        </span>
      );
    case 'apagada':
      return (
        <span className="inline-flex size-4 shrink-0 items-center justify-center rounded-full bg-(--salud-neutra)">
          <Power className="size-3 text-(--mapa-halo)" aria-hidden="true" />
        </span>
      );
    default: {
      const _exhaustivo: never = estado;
      return _exhaustivo;
    }
  }
}

interface InsigniaSaludProps {
  estado: EstadoSalud;
  detalle?: string;
  compacta?: boolean;
  className?: string;
}

export function InsigniaSalud({ estado, detalle, compacta = false, className }: InsigniaSaludProps) {
  const etiqueta = ETIQUETAS[estado];
  if (compacta) {
    return (
      <span role="img" aria-label={etiqueta} title={etiqueta} className={cn('inline-flex items-center', className)}>
        <ChipSalud estado={estado} />
      </span>
    );
  }
  return (
    <span className={cn('inline-flex items-center gap-1.5 rounded-full bg-muted/60 py-1 pr-2.5 pl-1 text-sm', className)}>
      <ChipSalud estado={estado} />
      <span className={cn('font-medium text-foreground', estado === 'apagada' && 'line-through')}>{etiqueta}</span>
      {detalle && <span className="text-muted-foreground">{detalle}</span>}
    </span>
  );
}
