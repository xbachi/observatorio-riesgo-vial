import type { PrecisionHistorica as PrecisionHistoricaValor } from '@/data';
import { formatearFecha, formatearNumero, formatearPorcentaje } from '@/lib/formato';

import { TituloBloque } from './titulo-bloque';

interface PrecisionHistoricaProps {
  precision: PrecisionHistoricaValor | null;
}

/** Tarjeta "Precisión histórica (veredictos humanos)": barra apilada + leyenda con conteos y porcentajes. No inventa un score único. */
export function PrecisionHistorica({ precision }: PrecisionHistoricaProps) {
  return (
    <div className="flex flex-col gap-2 rounded-lg border border-border bg-card p-3">
      <TituloBloque>Precisión histórica (veredictos humanos)</TituloBloque>
      {!precision ? (
        <p className="text-[12px] text-muted-foreground">Sin veredictos humanos todavía.</p>
      ) : (
        (() => {
          const total = precision.correctas + precision.incorrectas + precision.no_es_vial;
          const pct = (n: number) => (total > 0 ? (n / total) * 100 : 0);
          const pctCorrectas = pct(precision.correctas);
          const pctIncorrectas = pct(precision.incorrectas);
          const pctNoEsVial = pct(precision.no_es_vial);
          const etiquetaSvg = `Correctas ${formatearPorcentaje(pctCorrectas)}, incorrectas ${formatearPorcentaje(pctIncorrectas)}, no es vial ${formatearPorcentaje(pctNoEsVial)}`;
          return (
            <div className="flex flex-col gap-2">
              <svg viewBox="0 0 100 12" preserveAspectRatio="none" className="h-3 w-full" role="img" aria-label={etiquetaSvg}>
                <rect x={0} y={0} width={100} height={12} fill="var(--muted)" />
                <rect x={0} y={0} width={pctCorrectas} height={12} fill="var(--salud-sana)" />
                <rect x={pctCorrectas} y={0} width={pctIncorrectas} height={12} fill="var(--salud-error)" />
                <rect x={pctCorrectas + pctIncorrectas} y={0} width={pctNoEsVial} height={12} fill="var(--salud-neutra)" />
              </svg>
              <dl className="dato-mono grid grid-cols-[auto_1fr] gap-x-2 gap-y-1 text-[11px]">
                <dt className="flex items-center gap-1 text-muted-foreground">
                  <span className="size-2 shrink-0 rounded-[2px] bg-(--salud-sana)" aria-hidden="true" />
                  Correctas
                </dt>
                <dd>
                  {formatearNumero(precision.correctas)} · {formatearPorcentaje(pctCorrectas)}
                </dd>
                <dt className="flex items-center gap-1 text-muted-foreground">
                  <span className="size-2 shrink-0 rounded-[2px] bg-(--salud-error)" aria-hidden="true" />
                  Incorrectas
                </dt>
                <dd>
                  {formatearNumero(precision.incorrectas)} · {formatearPorcentaje(pctIncorrectas)}
                </dd>
                <dt className="flex items-center gap-1 text-muted-foreground">
                  <span className="size-2 shrink-0 rounded-[2px] bg-(--salud-neutra)" aria-hidden="true" />
                  No es vial
                </dt>
                <dd>
                  {formatearNumero(precision.no_es_vial)} · {formatearPorcentaje(pctNoEsVial)}
                </dd>
              </dl>
              <p className="text-[11px] text-muted-foreground">desde {formatearFecha(precision.desde)}</p>
            </div>
          );
        })()
      )}
    </div>
  );
}
