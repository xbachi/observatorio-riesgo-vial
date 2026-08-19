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

const CLAUSULA = 'Que no haya eventos en el mapa no significa que no haya riesgo: puede ser que estas fuentes todavía no lo hayan reportado.';

/** Banner de cobertura degradada: una línea siempre visible + detalle opcional. */
export function AvisoCobertura({ fuentes, expandido, onAlternar }: AvisoCoberturaProps) {
  if (fuentes.length === 0) return null;

  return (
    <div
      role="status"
      aria-live="polite"
      className="animar-desplegar flex shrink-0 flex-col overflow-hidden rounded-(--radio-card) border-l-4 border-l-(--salud-error) bg-(--salud-error-suave) text-[12px] shadow-(--sombra-card)"
    >
      <div className="flex h-8 items-center gap-2 px-2.5">
        <AlertTriangle className="size-3.5 shrink-0 text-(--salud-error)" aria-hidden="true" />
        <button
          type="button"
          onClick={onAlternar}
          aria-expanded={expandido}
          title={CLAUSULA}
          className="flex-1 truncate text-left"
        >
          <strong className="font-medium text-foreground">
            {fuentes.length === 1 ? '1 fuente sin datos frescos' : `${fuentes.length} fuentes sin datos frescos`}
          </strong>{' '}
          <span className="text-muted-foreground">— puede faltar información en el mapa</span>
        </button>
        <Link href="/nucleo/fuentes" className="shrink-0 text-[12px] text-muted-foreground hover:text-foreground hover:underline">
          Ver fuentes →
        </Link>
      </div>

      {expandido && (
        <div className="animar-desplegar flex flex-col gap-1.5 border-t border-border px-2.5 py-2">
          <p className="text-muted-foreground">{CLAUSULA}</p>
          <div className="flex flex-wrap gap-x-4 gap-y-1.5">
            {fuentes.map((f) => (
              <span key={f.id} className="inline-flex items-center gap-1.5 text-muted-foreground">
                <InsigniaSalud estado={f.estado_salud} compacta />
                <span className="text-foreground">{f.nombre}</span>
                <MarcaTiempo valor={f.ultima_corrida_ok} modo="relativo" className="dato-mono" />
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
