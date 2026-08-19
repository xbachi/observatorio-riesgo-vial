'use client';

import type { FilaCoberturaFenomenoRol } from '@/lib/consultas';
import { etiquetaGrupo, etiquetaRol, FUENTE_POR_SENAL } from '@/lib/amenazas';
import { formatearNumero } from '@/lib/formato';

export function BloqueFenomenoRol({ filas }: { filas: FilaCoberturaFenomenoRol[] }) {
  if (filas.length === 0) {
    return (
      <div className="card-app p-4">
        <h2 className="mb-2 text-sm font-semibold text-foreground">Fenómeno × Rol</h2>
        <div className="rounded-[var(--radio-card)] border border-border bg-muted p-4 text-[11px] text-muted-foreground">
          Sin datos de fenómeno × rol.
        </div>
      </div>
    );
  }

  return (
    <div className="card-app space-y-4 p-4">
      <div className="flex flex-col gap-1">
        <h2 className="text-sm font-semibold text-foreground">Fenómeno × Rol</h2>
        <p className="text-[11px] text-muted-foreground leading-relaxed">
          Conteo de amenazas por fenómeno y rol.{' '}
          <code className="font-mono text-[10px]">sin_rol</code> (frecuencia histórica de crecida,
          focos tipo antorcha) — <strong>no es pronóstico, ni observación, ni reporte</strong> —
          queda afuera.
        </p>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-[11px]">
          <thead>
            <tr className="border-b border-border">
              <th className="px-2 py-2 text-left font-medium text-muted-foreground">Fenómeno</th>
              <th className="px-2 py-2 text-left font-medium text-muted-foreground">Rol</th>
              <th className="px-2 py-2 text-right font-medium text-muted-foreground">Filas</th>
              <th className="px-2 py-2 text-right font-medium text-muted-foreground">Amenazas</th>
            </tr>
          </thead>
          <tbody>
            {filas.map((f) => (
              <tr key={`${f.fenomeno}-${f.rol}`} className="border-b border-border hover:bg-accent">
                <td className="px-2 py-2 font-medium text-foreground">{f.fenomeno}</td>
                <td className="px-2 py-2 text-foreground">{f.rol}</td>
                <td className="px-2 py-2 text-right text-foreground tabular-nums">
                  {formatearNumero(f.filas)}
                </td>
                <td className="px-2 py-2 text-right text-foreground tabular-nums">
                  {formatearNumero(f.amenazas)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
