import type { CorridaIngesta } from '@/data';
import { etiqueta, formatearHora, formatearNumero, truncar } from '@/lib/formato';
import { cn } from '@/lib/utils';

import { TituloBloque } from './titulo-bloque';

interface ErroresParserProps {
  corridas: readonly CorridaIngesta[];
  erroresParser24h: number;
}

/** Tarjeta "Errores · 24 h": el conteo del DLQ de parseo + la lista de corridas fallidas/parciales que lo explican. */
export function ErroresParser({ corridas, erroresParser24h }: ErroresParserProps) {
  const fallidas = [...corridas].filter((c) => c.estado === 'error' || c.estado === 'parcial').sort((a, b) => b.iniciada_en.localeCompare(a.iniciada_en));

  return (
    <div className="flex flex-col gap-2 rounded-lg border border-border bg-card p-3">
      <TituloBloque>Errores · 24 h</TituloBloque>
      <p className="text-[12px] text-muted-foreground">
        <span className={cn('dato-mono font-semibold', erroresParser24h > 0 ? 'text-(--salud-atencion)' : 'text-foreground')}>
          {formatearNumero(erroresParser24h)}
        </span>{' '}
        errores de parser (DLQ)
      </p>
      {fallidas.length === 0 ? (
        <p className="text-[12px] text-muted-foreground">Sin errores en 24 h.</p>
      ) : (
        <ul className="flex flex-col gap-1.5">
          {fallidas.map((c) => (
            <li key={c.id} className="flex flex-wrap items-center gap-2 text-[12px]">
              <span className="dato-mono text-muted-foreground">{formatearHora(c.iniciada_en)}</span>
              {c.clase_fallo && (
                <span className="dato-mono rounded border border-border px-1 text-[10px] text-(--salud-error)">{etiqueta(c.clase_fallo)}</span>
              )}
              <span className="dato-mono truncate text-muted-foreground" title={c.error_mensaje ?? undefined}>
                {truncar(c.error_mensaje, 60)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
