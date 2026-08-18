import Link from 'next/link';
import { AlertTriangle } from 'lucide-react';

import { InsigniaSalud, MarcaTiempo } from '@/components/nucleo/comunes';
import type { FuenteNucleo } from '@/data';

interface AvisoCoberturaProps {
  /** ya filtradas por el llamador: sólo las que están en `caida|atrasada|ok_sin_dato_nuevo|sin_cerrar` */
  fuentes: FuenteNucleo[];
  expandido: boolean;
  onAlternar: () => void;
}

/** Banner de cobertura degradada: la ausencia de eventos en el mapa nunca se lee como ausencia de amenazas. */
export function AvisoCobertura({ fuentes, expandido, onAlternar }: AvisoCoberturaProps) {
  if (fuentes.length === 0) return null;

  return (
    <div role="status" aria-live="polite" className="flex items-stretch overflow-hidden border-b border-border bg-card text-xs">
      <div className="patron-rayado-error w-1.5 shrink-0" aria-hidden="true" />
      <div className="flex flex-1 flex-col gap-2 px-3 py-2">
        <button type="button" onClick={onAlternar} aria-expanded={expandido} className="flex w-full items-center gap-2 text-left">
          <AlertTriangle className="size-4 shrink-0 text-(--salud-error)" aria-hidden="true" />
          <span className="font-medium text-foreground">{fuentes.length === 1 ? '1 fuente sin datos frescos' : `${fuentes.length} fuentes sin datos frescos`}</span>
          <span className="text-muted-foreground">— el mapa puede estar incompleto: la ausencia de eventos NO significa ausencia de amenazas</span>
        </button>
        {expandido && (
          <div className="flex flex-col gap-1.5 border-t border-border pt-2">
            <div className="flex flex-wrap gap-x-4 gap-y-1.5">
              {fuentes.map((f) => (
                <span key={f.id} className="inline-flex items-center gap-1.5 text-muted-foreground">
                  <InsigniaSalud estado={f.estado_salud} compacta />
                  <span className="text-foreground">{f.nombre}</span>
                  <MarcaTiempo valor={f.ultima_corrida_ok} modo="relativo" className="dato-mono" />
                </span>
              ))}
            </div>
            <Link href="/nucleo/fuentes" className="text-muted-foreground underline-offset-2 hover:text-foreground hover:underline">
              Ver todas las fuentes →
            </Link>
          </div>
        )}
      </div>
    </div>
  );
}
