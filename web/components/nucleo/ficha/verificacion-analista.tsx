import { BadgeCheck, CircleDashed } from 'lucide-react';

import { Badge } from '@/components/ui/badge';
import type { VerificacionDeHecho } from '@/data';
import { etiqueta, formatearFechaHora } from '@/lib/formato';

import { TituloBloque } from './titulo-bloque';

interface VerificacionAnalistaProps {
  verificaciones: VerificacionDeHecho[];
}

/**
 * Quién firmó qué pasó (`impactos.verificado_por/verificado_en`).
 *
 * Tercera capa, y no se mezcla con las otras dos: no es lo que reportó una
 * fuente (`events`) ni lo que calculó el motor (`amenazas`), sino el registro de
 * que un humano MIRÓ y dijo qué consecuencia tuvo sobre la calzada. Es la única
 * de las tres que mira hacia atrás.
 *
 * Una entrada = UNA FIRMA, con el alcance al lado (cuántos tramos, qué
 * fenómenos). El veredicto es sobre el hecho y toca todas sus filas de
 * `impactos` de un solo UPDATE: el evento 131279 tiene 135, todas con el mismo
 * firmante y el mismo instante. Listarlas de a una no agrega información,
 * repite la misma afirmación hasta enterrarla.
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
              {v.nota && <span className="whitespace-pre-wrap text-muted-foreground">{v.nota}</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
