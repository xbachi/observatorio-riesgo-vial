import type { EstadoSalud } from '@/data';
import { formatearNumero } from '@/lib/formato';

interface BarraLatenciaProps {
  atrasoMin: number | null;
  frecuenciaMinutos: number;
  estado: EstadoSalud;
}

/** Tope visual: a partir de 3× la frecuencia esperada la barra ya está llena. */
const TOPE_RATIO = 3;

/** Barra de latencia: SVG angosto + texto mono al lado. El color por ratio (sana ≤1×, atención ≤2×, error >2×);
 * en `pausada`/`apagada` se pinta neutro porque el atraso es una decisión, no una falla en curso. */
export function BarraLatencia({ atrasoMin, frecuenciaMinutos, estado }: BarraLatenciaProps) {
  if (atrasoMin === null || frecuenciaMinutos <= 0) {
    return (
      <span className="dato-mono text-[11px] text-muted-foreground" title="sin corridas">
        —
      </span>
    );
  }

  const ratio = atrasoMin / frecuenciaMinutos;
  const color =
    estado === 'pausada' || estado === 'apagada'
      ? 'var(--salud-neutra)'
      : ratio <= 1
        ? 'var(--salud-sana)'
        : ratio <= 2
          ? 'var(--salud-atencion)'
          : 'var(--salud-error)';
  const anchoRelleno = Math.min(ratio, TOPE_RATIO) / TOPE_RATIO;
  const texto = `${formatearNumero(atrasoMin, 0)} / ${formatearNumero(frecuenciaMinutos, 0)} min · ${formatearNumero(ratio, 1)}×`;

  return (
    <span className="inline-flex items-center gap-2">
      <svg viewBox="0 0 100 12" preserveAspectRatio="none" className="h-3 w-28 shrink-0" role="img" aria-label={texto}>
        <rect x={0} y={0} width={100} height={12} fill="var(--muted)" />
        <rect x={0} y={0} width={anchoRelleno * 100} height={12} fill={color} />
        <rect x={(1 / TOPE_RATIO) * 100} y={0} width={1} height={12} fill="var(--border)" />
        <rect x={(2 / TOPE_RATIO) * 100} y={0} width={1} height={12} fill="var(--border)" />
      </svg>
      <span className="dato-mono text-[11px] text-muted-foreground">{texto}</span>
    </span>
  );
}
