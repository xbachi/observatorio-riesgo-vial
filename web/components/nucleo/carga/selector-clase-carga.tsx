'use client';

import type { ComponentType } from 'react';
import { BadgeCheck, CircleHelp, Clock, Eye } from 'lucide-react';

import { InsigniaSituacion } from '@/components/nucleo/comunes';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import type { ClaseCarga, Situacion } from '@/data';
import { CLASES_CARGA } from '@/data';
import { cn } from '@/lib/utils';

interface InfoClase {
  titulo: string;
  ayuda: string;
  icono: ComponentType<{ className?: string; 'aria-hidden'?: boolean }>;
  situacion: Situacion | null;
}

const INFO_CLASE: Record<ClaseCarga, InfoClase> = {
  observacion: { titulo: 'Observación', ayuda: 'no crea evento; suma evidencia', icono: Eye, situacion: null },
  evento_confirmado: { titulo: 'Evento confirmado', ayuda: 'crea un evento ACTIVO ya validado', icono: BadgeCheck, situacion: 'ACTIVO' },
  prediccion: { titulo: 'Predicción', ayuda: 'ventana futura: PRONOSTICADO', icono: Clock, situacion: 'PRONOSTICADO' },
  reporte_sin_verificar: { titulo: 'Reporte sin verificar', ayuda: 'crea un evento SIN CONFIRMAR, pendiente de validar', icono: CircleHelp, situacion: 'SIN_CONFIRMAR' },
};

interface SelectorClaseCargaProps {
  value: ClaseCarga | null;
  onChange: (clase: ClaseCarga) => void;
  error?: string;
}

/** Las 4 tarjetas seleccionables de clase de carga: observación / evento confirmado / predicción / reporte sin verificar. */
export function SelectorClaseCarga({ value, onChange, error }: SelectorClaseCargaProps) {
  return (
    <div className="flex flex-col gap-1.5">
      <RadioGroup
        value={value ?? ''}
        onValueChange={(v) => onChange(v as ClaseCarga)}
        aria-invalid={!!error}
        aria-describedby={error ? 'carga-clase-error' : undefined}
        className="grid grid-cols-2 gap-2 md:grid-cols-4"
      >
        {CLASES_CARGA.map((clase) => {
          const info = INFO_CLASE[clase];
          const Icono = info.icono;
          const seleccionado = value === clase;
          return (
            <label
              key={clase}
              htmlFor={`carga-clase-${clase}`}
              className={cn(
                'flex cursor-pointer flex-col gap-2 rounded-lg border border-border bg-card p-3 text-left transition-colors hover:border-ring',
                seleccionado && 'border-primary bg-primary/5',
              )}
            >
              <div className="flex items-center justify-between gap-2">
                <Icono className="size-4 text-muted-foreground" aria-hidden={true} />
                <RadioGroupItem value={clase} id={`carga-clase-${clase}`} />
              </div>
              <span className="text-[13px] font-medium text-foreground">{info.titulo}</span>
              <span className="text-[11px] text-muted-foreground">{info.ayuda}</span>
              {info.situacion ? (
                <InsigniaSituacion situacion={info.situacion} />
              ) : (
                <span className="inline-flex w-fit items-center gap-1 rounded-full border border-border bg-muted px-2 py-0.5 text-xs font-medium text-muted-foreground">Sin evento</span>
              )}
            </label>
          );
        })}
      </RadioGroup>
      {error && (
        <p id="carga-clase-error" className="text-[11px] text-destructive">
          {error}
        </p>
      )}
    </div>
  );
}
