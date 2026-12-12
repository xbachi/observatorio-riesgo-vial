import { BadgeCheck, CircleDashed } from 'lucide-react';

import { Badge } from '@/components/ui/badge';
import type { VerificacionDeHecho } from '@/data';
import { etiqueta, formatearFechaHora, formatearKm } from '@/lib/formato';

import { TituloBloque } from './titulo-bloque';

interface VerificacionAnalistaProps {
  verificaciones: VerificacionDeHecho[];
}

/** Una acción puede firmar varios fenómenos de un mismo tramo. */
export function VerificacionAnalista({ verificaciones }: VerificacionAnalistaProps) {
  return (
    <div className="card-app flex flex-col gap-3 p-4">
      <TituloBloque>Verificado por analista</TituloBloque>
      {verificaciones.length === 0 ? (
        <p className="flex items-center gap-1.5 text-[12px] text-muted-foreground">
          <CircleDashed className="size-3.5 shrink-0" aria-hidden="true" />
          Sin verificación humana. Aún no hay una firma sobre las consecuencias en la ruta.
        </p>
      ) : (
        <ul className="flex flex-col gap-2">
          {verificaciones.map((v) => (
            <li
              key={`${v.verificado_por}-${v.verificado_en}-${v.consecuencia}`}
              className="flex flex-col gap-1 rounded-[var(--radio-control)] bg-muted/40 p-2.5 text-[12px]"
            >
              <span className="flex flex-wrap items-center gap-1.5">
                <Badge variant="outline" className="gap-1">
                  <BadgeCheck className="size-3" aria-hidden="true" />
                  {etiqueta(v.consecuencia)}
                </Badge>
                <span className="text-foreground">
                  {v.tramos} {v.tramos === 1 ? 'tramo' : 'tramos'}
                </span>
                {v.rutas.length > 0 && (
                  <span className="dato-mono text-muted-foreground">{v.rutas.join(' · ')}</span>
                )}
                {v.origen !== 'corroborado' && <Badge variant="outline">{etiqueta(v.origen)}</Badge>}
              </span>
              {v.tramo_id && (
                <span className="dato-mono">
                  {v.provincia ? `${v.provincia} · ` : ''}
                  {v.km_oficial === false ? '≈ ' : ''}{formatearKm(v.km_desde, v.km_hasta)} · tramo #{v.tramo_id}
                </span>
              )}
              <span className="flex flex-wrap gap-1">
                {v.fenomenos.map((f) => (
                  <span
                    key={f}
                    className="dato-mono rounded-full bg-muted px-2 py-0.5 text-[10px] text-muted-foreground"
                  >
                    {etiqueta(f)}
                  </span>
                ))}
              </span>
              <span className="dato-mono text-[11px] text-muted-foreground">
                {v.verificado_por} · {formatearFechaHora(v.verificado_en)}
              </span>
              {v.nota && <span className="whitespace-pre-wrap [overflow-wrap:anywhere] text-muted-foreground">{v.nota}</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
