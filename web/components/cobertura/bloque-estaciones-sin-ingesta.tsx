'use client';

import type { EstacionSinIngesta } from '@/lib/consultas';
import { formatearNumero } from '@/lib/formato';

/**
 * El hueco declarado: estaciones que sabemos dónde están y dónde publican, y de
 * las que no leemos nada.
 *
 * Las abstenciones (`activa = false`, con motivo) se muestran aparte del hueco
 * a propósito. Ver la nota de `estacionesSinIngesta` en `lib/consultas.ts`.
 */
export function BloqueEstacionesSinIngesta({ filas }: { filas: EstacionSinIngesta[] }) {
  const hueco = filas.reduce((acc, f) => acc + f.sin_ingesta, 0);
  const abstenidas = filas.reduce((acc, f) => acc + f.abstenidas, 0);

  return (
    <div className="card-app space-y-4 p-4">
      <div className="flex flex-col gap-1">
        <h2 className="text-sm font-semibold text-foreground">
          Estaciones conocidas sin ingesta
        </h2>
        <p className="text-[11px] text-muted-foreground">
          Sabemos dónde están y dónde publican; no leemos nada de ellas. Cada una se
          vuelve fuente el día que se le verifique el endpoint, como se hizo con{' '}
          <code className="font-mono text-[10px]">pna_web</code> y{' '}
          <code className="font-mono text-[10px]">dmh_py</code>.
        </p>
      </div>

      {filas.length === 0 ? (
        <div className="rounded-[var(--radio-card)] border border-border bg-muted p-4 text-[11px] text-muted-foreground">
          No hay estaciones catalogadas sin ingesta.
        </div>
      ) : (
        <>
          <div className="flex flex-wrap items-baseline gap-x-6 gap-y-1">
            <div className="flex items-baseline gap-2">
              <span className="text-[22px] font-semibold tabular-nums text-foreground">
                {formatearNumero(hueco)}
              </span>
              <span className="text-[11px] text-muted-foreground">sin ingesta</span>
            </div>
            {abstenidas > 0 && (
              <div className="flex items-baseline gap-2">
                <span className="text-[13px] font-medium tabular-nums text-muted-foreground">
                  {formatearNumero(abstenidas)}
                </span>
                <span className="text-[11px] text-muted-foreground">
                  abstención declarada, con motivo — no es hueco
                </span>
              </div>
            )}
          </div>

          <div role="region" aria-label="Estaciones sin ingesta" tabIndex={0} className="overflow-x-auto">
            <table className="w-full text-[11px]">
              <thead>
                <tr className="border-b border-border">
                  <th className="px-2 py-2 text-left font-medium text-muted-foreground">
                    Operador
                  </th>
                  <th className="px-2 py-2 text-right font-medium text-muted-foreground">
                    Sin ingesta
                  </th>
                  <th className="px-2 py-2 text-right font-medium text-muted-foreground">
                    Abstenidas
                  </th>
                  <th className="px-2 py-2 text-left font-medium text-muted-foreground">
                    Dónde publica
                  </th>
                </tr>
              </thead>
              <tbody>
                {filas.map((f) => (
                  <tr key={f.operador} className="border-b border-border hover:bg-accent">
                    <td className="px-2 py-2 font-medium text-foreground">
                      {f.operador}
                      {f.ejemplo && (
                        <span className="ml-2 text-muted-foreground">p. ej. {f.ejemplo}</span>
                      )}
                    </td>
                    <td className="px-2 py-2 text-right tabular-nums text-foreground">
                      {f.sin_ingesta > 0 ? formatearNumero(f.sin_ingesta) : '—'}
                    </td>
                    <td className="px-2 py-2 text-right tabular-nums text-muted-foreground">
                      {f.abstenidas > 0 ? formatearNumero(f.abstenidas) : '—'}
                    </td>
                    <td className="max-w-[280px] truncate px-2 py-2 text-muted-foreground">
                      {f.donde_publica ?? '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}
