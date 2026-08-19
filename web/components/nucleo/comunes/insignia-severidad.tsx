import { Badge } from '@/components/ui/badge';
import type { Severidad } from '@/data';
import { cn } from '@/lib/utils';

type ClaveSeveridad = Severidad | 'desconocida';

const ETIQUETAS: Record<ClaveSeveridad, string> = {
  baja: 'Baja',
  media: 'Media',
  alta: 'Alta',
  critica: 'Crítica',
  desconocida: 'Sin severidad',
};

/** Fondo/texto por severidad. Clases literales (no interpoladas) para que Tailwind las detecte. */
const CLASES_FONDO: Record<ClaveSeveridad, string> = {
  baja: 'bg-(--sev-baja) text-(--sev-baja-texto)',
  media: 'bg-(--sev-media) text-(--sev-media-texto)',
  alta: 'bg-(--sev-alta) text-(--sev-alta-texto)',
  critica: 'bg-(--sev-critica) text-(--sev-critica-texto)',
  desconocida: 'bg-(--sev-desconocida) text-(--sev-desconocida-texto)',
};

/** Forma por severidad: además del color, cada nivel tiene una silueta propia. `tamano` en px (default: el histórico de cada forma). */
export function FormaSeveridad({ severidad, tamano }: { severidad: ClaveSeveridad; tamano?: number }) {
  switch (severidad) {
    case 'baja':
      return (
        <svg viewBox="0 0 12 12" width={tamano ?? 8} height={tamano ?? 8} aria-hidden="true">
          <circle cx="6" cy="6" r="5" fill="currentColor" />
        </svg>
      );
    case 'media':
      return (
        <svg viewBox="0 0 12 12" width={tamano ?? 9} height={tamano ?? 9} aria-hidden="true">
          <polygon points="6,1 11,10 1,10" fill="currentColor" />
        </svg>
      );
    case 'alta':
      return (
        <svg viewBox="0 0 12 12" width={tamano ?? 9} height={tamano ?? 9} aria-hidden="true">
          <polygon points="6,1 11,6 6,11 1,6" fill="currentColor" />
        </svg>
      );
    case 'critica':
      return (
        <svg viewBox="0 0 12 12" width={tamano ?? 8} height={tamano ?? 8} aria-hidden="true">
          <rect x="1.5" y="1.5" width="9" height="9" fill="currentColor" />
        </svg>
      );
    default:
      return (
        <svg viewBox="0 0 12 12" width={tamano ?? 8} height={tamano ?? 8} aria-hidden="true">
          <circle cx="6" cy="6" r="4.6" fill="none" stroke="currentColor" strokeWidth="1.5" strokeDasharray="2 1.5" />
        </svg>
      );
  }
}

/** Color de texto por severidad (para `GlifoSeveridad`, que pinta con `currentColor` y no lleva fondo). */
const CLASES_COLOR: Record<ClaveSeveridad, string> = {
  baja: 'text-(--sev-baja)',
  media: 'text-(--sev-media)',
  alta: 'text-(--sev-alta)',
  critica: 'text-(--sev-critica)',
  desconocida: 'text-(--sev-desconocida)',
};

interface GlifoSeveridadProps {
  severidad: Severidad | null;
  tamano?: number;
  className?: string;
}

/** La misma silueta de `InsigniaSeveridad`, sin badge ni fondo: para filas densas (lista de eventos). */
export function GlifoSeveridad({ severidad, tamano = 8, className }: GlifoSeveridadProps) {
  const clave: ClaveSeveridad = severidad ?? 'desconocida';
  const etiqueta = ETIQUETAS[clave];
  return (
    <span
      role="img"
      aria-label={etiqueta}
      title={etiqueta}
      className={cn('inline-flex shrink-0 items-center justify-center', CLASES_COLOR[clave], className)}
    >
      <FormaSeveridad severidad={clave} tamano={tamano} />
    </span>
  );
}

interface InsigniaSeveridadProps {
  severidad: Severidad | null;
  compacta?: boolean;
  className?: string;
}

/** Badge de severidad: forma + color + texto (nunca color solo). */
export function InsigniaSeveridad({ severidad, compacta = false, className }: InsigniaSeveridadProps) {
  const clave: ClaveSeveridad = severidad ?? 'desconocida';
  const etiqueta = ETIQUETAS[clave];
  return (
    <Badge
      variant="outline"
      title={compacta ? etiqueta : undefined}
      className={cn('gap-1 border-transparent', CLASES_FONDO[clave], className)}
    >
      <FormaSeveridad severidad={clave} />
      {compacta ? <span className="sr-only">{etiqueta}</span> : <span>{etiqueta}</span>}
    </Badge>
  );
}
