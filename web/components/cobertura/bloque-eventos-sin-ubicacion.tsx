'use client';

import { MapPinOff } from 'lucide-react';
import type { CoberturaEventosSinUbicacion } from '@/lib/consultas';
import { etiqueta, formatearFechaHora, formatearNumero, formatearPorcentaje } from '@/lib/formato';

export function BloqueEventosSinUbicacion({ datos }: { datos: CoberturaEventosSinUbicacion }) {
  const { activos, total, sin_ruta: sinRuta, eventos } = datos;
  const porcentaje = activos > 0 ? (total / activos) * 100 : 0;
  const recortados = total - eventos.length;

  return (
    <div className="card-app space-y-4 p-4">
      <div className="flex flex-col gap-1">
        <h2 className="flex items-center gap-2 text-sm font-semibold text-foreground">
          <MapPinOff className="size-4" />
          Eventos sin ubicación utilizable
        </h2>
        <p className="text-[11px] text-muted-foreground">
          Sin geometría ni progresiva: no entran a ningún índice ni aportan a ninguna amenaza.
        </p>
      </div>

      {total === 0 ? (
        <div className="rounded-[var(--radio-card)] border border-border bg-muted p-4 text-[11px] text-muted-foreground">
          Todos los eventos que alimentan el motor tienen geometría o progresiva.
        </div>
      ) : (
        <div className="space-y-3">
          <div className="grid gap-3 sm:grid-cols-3">
            <Metrica
              titulo="Sin ubicación"
              valor={formatearNumero(total)}
              detalle={`de ${formatearNumero(activos)} que alimentan`}
            />
            <Metrica
              titulo="Proporción"
              valor={formatearPorcentaje(porcentaje)}
              detalle="no llega a tramo"
            />
            <Metrica
              titulo="Ni siquiera ruta"
              valor={formatearNumero(sinRuta)}
              detalle="sin dónde colgar km"
            />
          </div>

          <div role="region" aria-label="Partes sin ubicación" tabIndex={0} className="overflow-x-auto">
            <table className="w-full text-[11px]">
              <thead>
                <tr className="border-b border-border">
                  <th className="px-2 py-2 text-left font-medium text-muted-foreground">Id</th>
                  <th className="px-2 py-2 text-left font-medium text-muted-foreground">Tipo</th>
                  <th className="px-2 py-2 text-left font-medium text-muted-foreground">Estado</th>
                  <th className="px-2 py-2 text-left font-medium text-muted-foreground">Ruta</th>
                  <th className="px-2 py-2 text-left font-medium text-muted-foreground">Resumen</th>
                  <th className="px-2 py-2 text-left font-medium text-muted-foreground">Actualizado</th>
                </tr>
              </thead>
              <tbody>
                {eventos.map((e) => (
                  <tr key={e.id} className="border-b border-border hover:bg-accent">
                    <td className="px-2 py-2 font-mono text-muted-foreground">#{e.id}</td>
                    <td className="px-2 py-2 font-medium text-foreground">{etiqueta(e.tipo)}</td>
                    <td className="px-2 py-2">
                      <span className="inline-block rounded px-2 py-1 text-[10px] font-medium bg-border text-foreground">
                        {etiqueta(e.estado)}
                      </span>
                    </td>
                    <td className="px-2 py-2 text-foreground">
                      {e.ruta || <span className="text-[var(--sev-media)]">sin ruta</span>}
                    </td>
                    <td className="px-2 py-2 max-w-xs text-foreground line-clamp-2">
                      {e.resumen || '—'}
                    </td>
                    <td className="px-2 py-2 text-muted-foreground whitespace-nowrap">
                      {formatearFechaHora(e.ultima_actualizacion)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {recortados > 0 && (
            <p className="text-[11px] text-muted-foreground">
              Se listan {formatearNumero(eventos.length)} más recientes; quedan {formatearNumero(recortados)} sin mostrar.
            </p>
          )}
        </div>
      )}
    </div>
  );
}

function Metrica({
  titulo,
  valor,
  detalle,
}: {
  titulo: string;
  valor: string;
  detalle: string;
}) {
  return (
    <div>
      <p className="text-[11px] text-muted-foreground">{titulo}</p>
      <p className="text-lg font-semibold text-foreground tabular-nums">{valor}</p>
      <p className="text-[10px] text-muted-foreground">{detalle}</p>
    </div>
  );
}
