import type { Severidad, Situacion } from '@/data';
import { cn } from '@/lib/utils';

import { SimboloSituacion } from './simbolo-situacion';

type ClaveSeveridad = Severidad | 'desconocida';

const ETIQUETAS: Record<Situacion, string> = {
  ACTIVO: 'Activo',
  PRONOSTICADO: 'Pronosticado',
  SIN_CONFIRMAR: 'Sin confirmar',
  EN_CONFLICTO: 'En conflicto',
  VENCIDO: 'Vencido',
  REVOCADO: 'Revocado',
};

// Clases literales por severidad (no interpoladas) para que Tailwind las detecte.
const BORDE_POR_SEVERIDAD: Record<ClaveSeveridad, string> = {
  baja: 'border-(--sev-baja)',
  media: 'border-(--sev-media)',
  alta: 'border-(--sev-alta)',
  critica: 'border-(--sev-critica)',
  desconocida: 'border-(--sev-desconocida)',
};

const FONDO_SUAVE_POR_SEVERIDAD: Record<ClaveSeveridad, string> = {
  baja: 'bg-(--sev-baja-suave)',
  media: 'bg-(--sev-media-suave)',
  alta: 'bg-(--sev-alta-suave)',
  critica: 'bg-(--sev-critica-suave)',
  desconocida: 'bg-(--sev-desconocida-suave)',
};

function estiloPorSituacion(situacion: Situacion, clave: ClaveSeveridad): string {
  switch (situacion) {
    case 'ACTIVO':
      return cn('border', BORDE_POR_SEVERIDAD[clave], FONDO_SUAVE_POR_SEVERIDAD[clave], 'text-foreground');
    case 'PRONOSTICADO':
      return cn('border border-dashed', BORDE_POR_SEVERIDAD[clave], 'bg-card text-foreground');
    case 'SIN_CONFIRMAR':
      return cn('border', BORDE_POR_SEVERIDAD[clave], 'bg-card text-foreground');
    case 'EN_CONFLICTO':
      return cn('patron-conflicto border', BORDE_POR_SEVERIDAD[clave], 'bg-card/90 text-foreground');
    case 'VENCIDO':
      return 'border border-(--situacion-vencido) bg-card text-muted-foreground line-through';
    case 'REVOCADO':
      return 'border border-dashed border-(--situacion-revocado) bg-card text-muted-foreground';
    default: {
      const _exhaustivo: never = situacion;
      return _exhaustivo;
    }
  }
}

interface InsigniaSituacionProps {
  situacion: Situacion;
  severidad?: Severidad | null;
  compacta?: boolean;
  className?: string;
}

/** Badge de situación: forma (`SimboloSituacion`) + estilo propio + texto. */
export function InsigniaSituacion({ situacion, severidad = null, compacta = false, className }: InsigniaSituacionProps) {
  const clave: ClaveSeveridad = severidad ?? 'desconocida';
  const etiqueta = ETIQUETAS[situacion];
  return (
    <span
      role={compacta ? 'img' : undefined}
      aria-label={compacta ? etiqueta : undefined}
      title={compacta ? etiqueta : undefined}
      className={cn(
        'inline-flex w-fit items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium',
        estiloPorSituacion(situacion, clave),
        className,
      )}
    >
      <SimboloSituacion situacion={situacion} severidad={severidad} tamano={14} />
      {compacta ? <span className="sr-only">{etiqueta}</span> : <span>{etiqueta}</span>}
    </span>
  );
}
