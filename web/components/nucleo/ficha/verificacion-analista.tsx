import { BadgeCheck, CircleDashed } from 'lucide-react';

import { Badge } from '@/components/ui/badge';
import type { VerificacionHumana } from '@/data';
import { etiqueta, formatearFechaHora, formatearKm } from '@/lib/formato';

import { TituloBloque } from './titulo-bloque';

interface VerificacionAnalistaProps {
  verificaciones: VerificacionHumana[];
}

/**
 * Quién firmó qué pasó (`impactos.verificado_por/verificado_en`).
 *
 * Tercera capa, y no se mezcla con las otras dos: no es lo que reportó una
 * fuente (`events`) ni lo que calculó el motor (`amenazas`), sino el registro de
 * que un humano MIRÓ y dijo qué consecuencia tuvo sobre la calzada. Es la única
 * de las tres que mira hacia atrás.
 *
 * La ausencia se DICE. Un bloque vacío se leería como "no aplica"; "sin
 * verificación humana" se lee como lo que es: nadie lo revisó todavía, y la
 * consecuencia que figura salió del pipeline.
 */
export function VerificacionAnalista({ verificaciones }: VerificacionAnalistaProps) {
  return (
    <div className="card-app flex flex-col gap-3 p-4">
      <TituloBloque>Verificado por analista</TituloBloque>
      {verificaciones.length === 0 ? (
        <p className="flex items-center gap-1.5 text-[12px] text-muted-foreground">
          <CircleDashed className="size-3.5 shrink-0" aria-hidden="true" />
          Sin verificación humana: nadie firmó qué pasó. La consecuencia catalogada salió del pipeline.
        </p>
      ) : (
        <ul className="flex flex-col gap-2">
          {verificaciones.map((v) => (
            <li key={v.id} className="flex flex-col gap-1 rounded-[var(--radio-control)] bg-muted/40 p-2.5 text-[12px]">
              <span className="flex flex-wrap items-center gap-1.5">
                <Badge variant="outline" className="gap-1">
                  <BadgeCheck className="size-3" aria-hidden="true" />
                  {etiqueta(v.consecuencia)}
                </Badge>
                <span className="text-foreground">{etiqueta(v.fenomeno)}</span>
                <span className="text-foreground">
                  {v.ruta ?? '—'} {formatearKm(v.km_desde, v.km_hasta)}
                </span>
                {v.origen !== 'corroborado' && <Badge variant="outline">{etiqueta(v.origen)}</Badge>}
              </span>
              <span className="dato-mono text-[11px] text-muted-foreground">
                {v.verificado_por} · {formatearFechaHora(v.verificado_en)}
              </span>
              {v.nota && <span className="whitespace-pre-wrap text-muted-foreground">{v.nota}</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
