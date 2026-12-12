'use client';

import type { CoberturaPorRuta } from '@/lib/consultas';
import { formatearNumero } from '@/lib/formato';

export function TablaRutasPeor({ rutas }: { rutas: CoberturaPorRuta[] }) {
  return (
    <div className="card-app space-y-4 p-4">
      <div className="flex flex-col gap-1">
        <h2 className="text-sm font-semibold text-foreground">Rutas peor cubiertas</h2>
        <p className="text-[11px] text-muted-foreground">
          Ordenadas por capas promedio. Solo rutas con 20+ tramos.
        </p>
      </div>

      {rutas.length === 0 ? (
        <div className="rounded-[var(--radio-card)] border border-border bg-muted p-4 text-[11px] text-muted-foreground">
          Ninguna ruta llega al piso de tramos.
        </div>
      ) : (
        <div role="region" aria-label="Rutas peor cubiertas" tabIndex={0} className="overflow-x-auto">
          <table className="w-full text-[11px]">
            <thead>
              <tr className="border-b border-border">
                <th className="px-2 py-2 text-left font-medium text-muted-foreground">Ruta</th>
                <th className="px-2 py-2 text-right font-medium text-muted-foreground">Tramos</th>
                <th className="px-2 py-2 text-right font-medium text-muted-foreground">Km</th>
                <th className="px-2 py-2 text-right font-medium text-muted-foreground">Geom</th>
                <th className="px-2 py-2 text-right font-medium text-muted-foreground">Mojones</th>
                <th className="px-2 py-2 text-right font-medium text-muted-foreground">Clima</th>
                <th className="px-2 py-2 text-right font-medium text-muted-foreground">Señal</th>
                <th className="px-2 py-2 text-right font-medium text-muted-foreground">Capas</th>
              </tr>
            </thead>
            <tbody>
              {rutas.map((r) => (
                <tr key={r.ruta} className="border-b border-border hover:bg-accent">
                  <td className="px-2 py-2 font-medium text-foreground">{r.ruta}</td>
                  <td className="px-2 py-2 text-right text-foreground tabular-nums">
                    {formatearNumero(r.tramos)}
                  </td>
                  <td className="px-2 py-2 text-right text-foreground tabular-nums">
                    {formatearNumero(r.km, 0)}
                  </td>
                  <CeldaPorcentaje cubiertos={r.con_geom} total={r.tramos} />
                  <CeldaPorcentaje cubiertos={r.con_mojones} total={r.tramos} />
                  <CeldaPorcentaje cubiertos={r.con_clima} total={r.tramos} />
                  <CeldaPorcentaje cubiertos={r.con_senal} total={r.tramos} />
                  <td className="px-2 py-2 text-right font-semibold text-foreground tabular-nums">
                    {r.capas_promedio.toFixed(2)}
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
