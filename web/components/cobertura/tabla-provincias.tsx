'use client';

import { AlertCircle } from 'lucide-react';
import type { CoberturaPorProvincia } from '@/lib/consultas';
import { formatearNumero, formatearPorcentaje } from '@/lib/formato';

export function TablaProvincias({
  sinProvincia,
  conProvincia,
  total,
}: {
  sinProvincia: CoberturaPorProvincia | undefined;
  conProvincia: CoberturaPorProvincia[];
  total: number;
}) {
  return (
    <div className="card-app space-y-4 p-4">
      <div className="flex flex-col gap-1">
        <h2 className="text-sm font-semibold text-foreground">Cobertura por provincia</h2>
        <p className="text-[11px] text-muted-foreground">
          Provincia de la red vial cargada, no del evento.
        </p>
      </div>

      {sinProvincia && (
        <div className="flex items-start gap-3 rounded-[var(--radio-control)] border border-[var(--sev-media)] bg-[color-mix(in_srgb,var(--sev-media)_8%,var(--card))] p-3">
          <AlertCircle className="size-4 mt-0.5 flex-shrink-0 text-[var(--sev-media)]" />
          <p className="text-[11px] text-foreground">
            <strong>{formatearNumero(sinProvincia.tramos)}</strong> tramos ({formatearPorcentaje((sinProvincia.tramos / total) * 100)}) sin provincia cargada. No se filtran: ese vacío es un hueco de datos.
          </p>
        </div>
      )}

      {conProvincia.length === 0 ? (
        <div className="rounded-[var(--radio-card)] border border-border bg-muted p-4 text-[11px] text-muted-foreground">
          Ningún tramo tiene provincia cargada.
        </div>
      ) : (
        <div role="region" aria-label="Cobertura por provincia" tabIndex={0} className="overflow-x-auto">
          <table className="w-full text-[11px]">
            <thead>
              <tr className="border-b border-border">
                <th className="px-2 py-2 text-left font-medium text-muted-foreground">Provincia</th>
                <th className="px-2 py-2 text-right font-medium text-muted-foreground">Tramos</th>
                <th className="px-2 py-2 text-right font-medium text-muted-foreground">Geom</th>
                <th className="px-2 py-2 text-right font-medium text-muted-foreground">Mojones</th>
                <th className="px-2 py-2 text-right font-medium text-muted-foreground">Clima</th>
                <th className="px-2 py-2 text-right font-medium text-muted-foreground">Señal</th>
                <th className="px-2 py-2 text-right font-medium text-muted-foreground">Capas</th>
              </tr>
            </thead>
            <tbody>
              {conProvincia.map((p) => (
                <tr key={p.provincia} className="border-b border-border hover:bg-accent">
                  <td className="px-2 py-2 font-medium text-foreground">{p.provincia}</td>
                  <td className="px-2 py-2 text-right text-foreground tabular-nums">
                    {formatearNumero(p.tramos)}
                  </td>
                  <CeldaPorcentaje cubiertos={p.con_geom} total={p.tramos} />
                  <CeldaPorcentaje cubiertos={p.con_mojones} total={p.tramos} />
                  <CeldaPorcentaje cubiertos={p.con_clima} total={p.tramos} />
                  <CeldaPorcentaje cubiertos={p.con_senal} total={p.tramos} />
                  <td className="px-2 py-2 text-right font-semibold text-foreground tabular-nums">
                    {p.capas_promedio.toFixed(2)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function CeldaPorcentaje({ cubiertos, total }: { cubiertos: number; total: number }) {
  const porcentaje = total > 0 ? (cubiertos / total) * 100 : 0;
  return (
    <td
      className={
        cubiertos === 0
          ? 'px-2 py-2 text-right text-[var(--sev-media)] tabular-nums'
          : 'px-2 py-2 text-right text-foreground tabular-nums'
      }
      title={`${cubiertos} de ${total}`}
    >
      {formatearNumero(porcentaje, 0)} %
    </td>
  );
}
