import { svgSimboloSituacion, TOKENS_SIMBOLO_CSS, type TokensSimbolo } from '@/components/nucleo/mapa/simbolos';
import type { Severidad, Situacion } from '@/data';
import { cn } from '@/lib/utils';

interface SimboloSituacionProps {
  situacion: Situacion;
  severidad: Severidad | null;
  tamano?: number;
  /** Por defecto lee `var(--sev-…)`: sirve tal cual dentro de un RSC. */
  tokens?: TokensSimbolo;
  className?: string;
}

/**
 * La misma forma que dibuja `svgSimboloSituacion`, inyectada en un `<span>`
 * inline. Puro (sin hooks): RSC-compatible.
 */
export function SimboloSituacion({
  situacion,
  severidad,
  tamano = 16,
  tokens = TOKENS_SIMBOLO_CSS,
  className,
}: SimboloSituacionProps) {
  const svg = svgSimboloSituacion(situacion, severidad, tokens, tamano);
  return (
    <span
      aria-hidden="true"
      className={cn('inline-flex shrink-0 items-center justify-center', className)}
      style={{ width: tamano, height: tamano }}
      dangerouslySetInnerHTML={{ __html: svg }}
    />
  );
}
