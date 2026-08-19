import type { CorridaIngesta } from '@/data';
import { etiqueta, formatearHora, formatearNumero, truncar } from '@/lib/formato';
import { cn } from '@/lib/utils';

import { TituloBloque } from './titulo-bloque';

interface HistorialCorridasProps {
  corridas: readonly CorridaIngesta[];
  ahora: string;
  frecuenciaMinutos: number;
}

/** Color+forma del cuadradito: `ok` con `items_nuevos > 0` es la única celda "sana" de verdad; `ok` sin dato nuevo comparte
 * color pero se distingue con opacidad + borde — es el mismo caso `OK · sin dato nuevo` de la tabla, a nivel de una corrida. */
function claseCuadrado(c: CorridaIngesta): string {
  if (c.estado === null) return 'border border-dashed border-(--salud-atencion) bg-transparent';
  if (c.estado === 'error') return 'bg-(--salud-error)';
  if (c.estado === 'parcial') return 'bg-(--salud-atencion)';
  return c.items_nuevos !== null && c.items_nuevos > 0 ? 'bg-(--salud-sana)' : 'border border-(--salud-sana) bg-(--salud-sana) opacity-40';
}

function tituloCuadrado(c: CorridaIngesta): string {
  const partes = [
    formatearHora(c.iniciada_en),
    c.estado ? etiqueta(c.estado) : 'sin cerrar',
    c.items_nuevos !== null ? `${formatearNumero(c.items_nuevos)} nuevos` : null,
    c.clase_fallo ? etiqueta(c.clase_fallo) : null,
    c.duracion_ms !== null ? `${formatearNumero(c.duracion_ms)} ms` : null,
  ];
  return partes.filter((p): p is string => p !== null).join(' · ');
}

/** Tarjeta "Corridas · últimas 24 h": tira de cuadraditos (uno por corrida, orden cronológico) + leyenda + mini-tabla de las últimas 8. */
export function HistorialCorridas({ corridas, ahora, frecuenciaMinutos }: HistorialCorridasProps) {
  const desde = new Date(new Date(ahora).getTime() - 24 * 3_600_000).toISOString();
  const ultimas24h = corridas.filter((c) => c.iniciada_en >= desde);
  const ordenAsc = [...ultimas24h].sort((a, b) => a.iniciada_en.localeCompare(b.iniciada_en));
  const ultimas8 = [...ultimas24h].sort((a, b) => b.iniciada_en.localeCompare(a.iniciada_en)).slice(0, 8);

  return (
    <div className="card-app flex flex-col gap-3 p-4">
      <TituloBloque>Corridas · últimas 24 h</TituloBloque>

      {ordenAsc.length === 0 ? (
        <p className="text-[12px] text-muted-foreground">
          Sin corridas en las últimas 24 h{frecuenciaMinutos <= 0 ? ' (fuente sin programación)' : ''}.
        </p>
      ) : (
        <>
          <div className="flex flex-wrap gap-1" role="img" aria-label={`${ordenAsc.length} corridas en las últimas 24 h`}>
            {ordenAsc.map((c) => (
              <span key={c.id} title={tituloCuadrado(c)} className={cn('size-3 shrink-0 rounded-[2px]', claseCuadrado(c))} />
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-3 text-[11px] text-muted-foreground">
            <span className="inline-flex items-center gap-1">
              <span className="size-2.5 rounded-[2px] bg-(--salud-sana)" aria-hidden="true" />
              OK con dato nuevo
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="size-2.5 rounded-[2px] border border-(--salud-sana) bg-(--salud-sana) opacity-40" aria-hidden="true" />
              OK sin dato nuevo
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="size-2.5 rounded-[2px] bg-(--salud-atencion)" aria-hidden="true" />
              Parcial
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="size-2.5 rounded-[2px] bg-(--salud-error)" aria-hidden="true" />
              Error
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="size-2.5 rounded-[2px] border border-dashed border-(--salud-atencion)" aria-hidden="true" />
              Sin cerrar
            </span>
          </div>

          <table className="dato-mono w-full text-[11px]">
            <thead>
              <tr className="text-left text-muted-foreground">
                <th scope="col" className="py-1 pr-2 font-medium">
                  Hora
                </th>
                <th scope="col" className="py-1 pr-2 font-medium">
                  Estado
                </th>
                <th scope="col" className="py-1 pr-2 font-medium">
                  Nuevos/encontrados
                </th>
                <th scope="col" className="py-1 pr-2 font-medium">
                  Duración
                </th>
                <th scope="col" className="py-1 font-medium">
                  Fallo
                </th>
              </tr>
            </thead>
            <tbody>
              {ultimas8.map((c) => (
                <tr key={c.id} className="border-t border-border/60 transition-colors hover:bg-muted/40">
                  <td className="py-1 pr-2">{formatearHora(c.iniciada_en)}</td>
                  <td className="py-1 pr-2">{c.estado ? etiqueta(c.estado) : 'sin cerrar'}</td>
                  <td className="py-1 pr-2">
                    {c.items_nuevos ?? '—'}/{c.items_encontrados ?? '—'}
                  </td>
                  <td className="py-1 pr-2">{c.duracion_ms !== null ? `${formatearNumero(c.duracion_ms)} ms` : '—'}</td>
                  <td className="max-w-40 truncate py-1" title={c.error_mensaje ?? undefined}>
                    {c.clase_fallo ? etiqueta(c.clase_fallo) : c.error_mensaje ? truncar(c.error_mensaje, 30) : '—'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </div>
  );
}
