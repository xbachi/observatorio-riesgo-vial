import Link from 'next/link';
import { Zap } from 'lucide-react';

import { MarcaTiempo } from '@/components/nucleo/comunes';
import type { EventoNucleo, FuenteNucleo, ObservacionNucleo } from '@/data';
import { etiqueta } from '@/lib/formato';

interface PanelConflictoProps {
  evento: EventoNucleo;
  observaciones: ObservacionNucleo[];
  fuentes: FuenteNucleo[];
}

/** Dos fuentes en conflicto sobre el mismo hecho: dos columnas iguales, ningún valor combinado. */
export function PanelConflicto({ evento, observaciones, fuentes }: PanelConflictoProps) {
  if (evento.contradicciones.length === 0) return null;

  const fuentePorClave = new Map(fuentes.map((f) => [f.clave, f]));
  const observacionDe = (clave: string, tipo: string) => observaciones
    .filter((o) => o.fuente_clave === clave && o.tipo === tipo)
    .sort((a,b) => b.creado_en.localeCompare(a.creado_en) || b.id-a.id)[0];

  return (
    <div className="animar-aparecer flex flex-col overflow-hidden rounded-[var(--radio-card)] border-2 border-(--conflicto) bg-card shadow-[var(--sombra-card)]">
      <div className="patron-conflicto flex items-center px-4 py-2.5">
        {/* El texto va sobre un chip opaco: escrito directo sobre la trama no se lee. */}
        <span className="inline-flex items-center gap-1.5 rounded-full bg-card px-2.5 py-1 text-[12px] font-semibold text-foreground">
          <Zap className="size-4 text-(--conflicto)" aria-hidden="true" />
          En conflicto — sin resolver · {evento.contradicciones.length} {evento.contradicciones.length === 1 ? 'contradicción' : 'contradicciones'}
        </span>
      </div>

      <div className="flex flex-col gap-3 p-4">
        {evento.contradicciones.map((c, i) => {
          if (!c.fuente || !c.fuente_contraria || !c.evento_contrario) {
            return <p key={i} className="text-sm">{c.motivo || "Revisá los documentos. La discrepancia no incluye las dos versiones."}</p>;
          }
          const obsPropia = observacionDe(c.fuente,c.tipo);
          const obsContraria = c.evento_contrario === evento.id ?
            observacionDe(c.fuente_contraria,c.tipo_contrario) : null;
          const fuentePropia = fuentePorClave.get(c.fuente);
          const fuenteContraria = fuentePorClave.get(c.fuente_contraria);

          return (
            <div key={i} className="grid gap-3 sm:grid-cols-2">
              <div className="flex flex-col gap-1 rounded-[var(--radio-control)] bg-muted/50 p-3 text-[12px]">
                <span className="text-[11px] text-muted-foreground">
                  {fuentePropia?.nombre ?? c.fuente} · {etiqueta(c.categoria)}
                </span>
                <span className="text-[13px] font-medium text-foreground">{etiqueta(c.tipo)}</span>
                {obsPropia && (
                  <>
                    <p className="text-muted-foreground">{obsPropia.descripcion_original}</p>
                    <MarcaTiempo valor={obsPropia.publicado_en ?? obsPropia.creado_en} modo="ambos" className="dato-mono text-[10px] text-muted-foreground" />
                  </>
                )}
              </div>
              <div className="flex flex-col gap-1 rounded-[var(--radio-control)] bg-muted/50 p-3 text-[12px]">
                <span className="text-[11px] text-muted-foreground">
                  {fuenteContraria?.nombre ?? c.fuente_contraria} · {etiqueta(c.categoria_contraria)}
                </span>
                <span className="text-[13px] font-medium text-foreground">{etiqueta(c.tipo_contrario)}</span>
                {obsContraria && (
                  <>
                    <p className="text-muted-foreground">{obsContraria.descripcion_original}</p>
                    <MarcaTiempo valor={obsContraria.publicado_en ?? obsContraria.creado_en} modo="ambos" className="dato-mono text-[10px] text-muted-foreground" />
                  </>
                )}
                {c.evento_contrario !== evento.id && (
                  <Link href={`/eventos/${c.evento_contrario}`} className="text-[11px] text-muted-foreground underline-offset-2 hover:text-foreground hover:underline">
                    ver evento #{c.evento_contrario} →
                  </Link>
                )}
              </div>
            </div>
          );
        })}
      </div>

      <p className="px-4 pb-3 text-[11px] text-muted-foreground">
        Contrastá la hora, el tramo y la fuente de cada versión. Una revisión humana conserva la discrepancia.
      </p>
    </div>
  );
}
