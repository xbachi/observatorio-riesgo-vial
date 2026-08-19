import type { CorridaIngesta, IncidenteDrift } from '@/data';
import { etiqueta, formatearFechaHora, formatearHora, formatearNumero, truncar } from '@/lib/formato';
import { cn } from '@/lib/utils';

import { TituloBloque } from './titulo-bloque';

interface ErroresParserProps {
  corridas: readonly CorridaIngesta[];
  erroresParser24h: number;
  /** incidentes de drift sin resolver, agrupados por FORMA del payload */
  fallosParseo: readonly IncidenteDrift[];
}

/** Tarjeta "Errores · 24 h": el conteo del DLQ de parseo + la lista de corridas fallidas/parciales que lo explican. */
export function ErroresParser({ corridas, erroresParser24h, fallosParseo }: ErroresParserProps) {
  const fallidas = [...corridas].filter((c) => c.estado === 'error' || c.estado === 'parcial').sort((a, b) => b.iniciada_en.localeCompare(a.iniciada_en));

  return (
    <div className="card-app flex flex-col gap-2 p-4">
      <TituloBloque>Errores · 24 h</TituloBloque>
      <p className="text-[12px] text-muted-foreground">
        <span className={cn('dato-mono font-semibold', erroresParser24h > 0 ? 'text-(--salud-atencion)' : 'text-foreground')}>
          {formatearNumero(erroresParser24h)}
        </span>{' '}
        errores de parser (DLQ)
      </p>
      {fallosParseo.length > 0 && (
        <ul className="flex flex-col gap-1.5 border-b border-border pb-2">
          {fallosParseo.map((f) => (
            <li key={f.fingerprint_forma + f.version_parser} className="flex flex-col gap-0.5 text-[12px]">
              <span className="flex flex-wrap items-center gap-2">
                <span className="dato-mono rounded border border-border px-1 text-[10px] text-(--salud-atencion)">
                  forma {f.fingerprint_forma.slice(0, 8)}
                </span>
                <span className="dato-mono text-muted-foreground">parser v{f.version_parser}</span>
                <span className="dato-mono">
                  {formatearNumero(f.documentos)} doc · {formatearNumero(f.intentos)} intentos
                </span>
              </span>
              <span className="dato-mono text-[11px] text-muted-foreground">
                {formatearFechaHora(f.desde)} → {formatearFechaHora(f.hasta)}
              </span>
            </li>
          ))}
        </ul>
      )}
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
