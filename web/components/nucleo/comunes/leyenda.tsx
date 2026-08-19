'use client';

import { useState } from 'react';
import { ChevronDown } from 'lucide-react';

import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible';
import { CLAVES_GLIFO, type ClaveGlifo, ETIQUETA_CLAVE_GLIFO, svgGlifo, TOKENS_SIMBOLO_CSS } from '@/components/nucleo/mapa/simbolos';
import type { CapaConceptual, Situacion } from '@/data';
import { CAPAS_CONCEPTUALES, SEVERIDADES, SITUACIONES } from '@/data';
import { cn } from '@/lib/utils';

import { InsigniaSeveridad } from './insignia-severidad';
import { SimboloSituacion } from './simbolo-situacion';

const ETIQUETAS_SITUACION: Record<Situacion, string> = {
  ACTIVO: 'Activo',
  PRONOSTICADO: 'Pronosticado',
  SIN_CONFIRMAR: 'Sin confirmar',
  EN_CONFLICTO: 'En conflicto',
  VENCIDO: 'Vencido',
  REVOCADO: 'Revocado',
};

// `predicciones`/`crudos` (plural, como en `CapasVisibles`) → texto singular para la leyenda.
const ETIQUETAS_CAPA: Record<CapaConceptual, string> = {
  eventos: 'Eventos',
  observaciones: 'Observaciones',
  predicciones: 'Predicciones (amenazas del motor)',
  crudos: 'Datos crudos',
};

// Clases literales por capa (no interpoladas) para que Tailwind las detecte.
const COLOR_POR_CAPA: Record<CapaConceptual, string> = {
  eventos: 'bg-(--capa-evento)',
  observaciones: 'bg-(--capa-observacion)',
  predicciones: 'bg-(--capa-prediccion)',
  crudos: 'bg-(--capa-crudo)',
};

const CLAVE_SESSION_STORAGE = 'nucleo.leyenda.abierta';

function leerAbierta(): boolean {
  if (typeof window === 'undefined') return true;
  const crudo = window.sessionStorage.getItem(CLAVE_SESSION_STORAGE);
  return crudo === null ? true : crudo === '1';
}

/**
 * Mismo dibujo que el mapa: glifo calado en blanco (`TOKENS_SIMBOLO_CSS.halo`,
 * el mismo `colorGlifo` que recibe `registrarSimbolos`) sobre una ficha de
 * color, no una aproximación en `currentColor` sobre fondo plano.
 */
function ChipGlifo({ clave }: { clave: ClaveGlifo }) {
  const svg = svgGlifo(clave, TOKENS_SIMBOLO_CSS.halo, 14);
  return (
    <span
      aria-hidden="true"
      className="inline-flex size-[18px] shrink-0 items-center justify-center rounded-full bg-(--capa-evento)"
      dangerouslySetInnerHTML={{ __html: svg }}
    />
  );
}

/** Leyenda compacta y colapsable: situaciones, severidades y capas conceptuales. Abierto/cerrado persiste en `sessionStorage`. */
export function Leyenda({ className }: { className?: string }) {
  const [abierta, setAbierta] = useState(leerAbierta);

  function cambiarAbierta(valor: boolean) {
    setAbierta(valor);
    if (typeof window !== 'undefined') window.sessionStorage.setItem(CLAVE_SESSION_STORAGE, valor ? '1' : '0');
  }

  return (
    <Collapsible open={abierta} onOpenChange={cambiarAbierta} className={cn('rounded-lg border border-border bg-card text-xs', className)}>
      <CollapsibleTrigger className="group flex w-full items-center justify-between px-3 py-2 font-medium text-foreground">
        Leyenda
        <ChevronDown className="size-3.5 transition-transform group-data-[panel-open]:rotate-180" aria-hidden="true" />
      </CollapsibleTrigger>
      <CollapsibleContent className="flex flex-col gap-2 border-t border-border px-3 py-2">
        <div className="flex flex-wrap gap-x-3 gap-y-1.5">
          {SITUACIONES.map((situacion) => (
            <span key={situacion} className="inline-flex items-center gap-1 text-muted-foreground">
              <SimboloSituacion situacion={situacion} severidad="media" tamano={14} />
              {ETIQUETAS_SITUACION[situacion]}
            </span>
          ))}
        </div>
        <div className="flex flex-wrap gap-x-3 gap-y-1.5">
          {SEVERIDADES.map((severidad) => (
            <InsigniaSeveridad key={severidad} severidad={severidad} />
          ))}
        </div>
        <div className="flex flex-wrap gap-x-2.5 gap-y-1.5">
          {CLAVES_GLIFO.map((clave) => (
            <span key={clave} className="inline-flex items-center gap-1 text-muted-foreground">
              <ChipGlifo clave={clave} />
              {ETIQUETA_CLAVE_GLIFO[clave]}
            </span>
          ))}
        </div>
        <div className="flex flex-wrap gap-x-3 gap-y-1.5">
          {CAPAS_CONCEPTUALES.map((capa) => (
            <span key={capa} className="inline-flex items-center gap-1.5 text-muted-foreground">
              <span className={cn('size-2.5 rounded-sm', COLOR_POR_CAPA[capa])} aria-hidden="true" />
              {ETIQUETAS_CAPA[capa]}
            </span>
          ))}
        </div>
        <p className="text-[0.65rem] text-muted-foreground italic">El tamaño también codifica severidad.</p>
      </CollapsibleContent>
    </Collapsible>
  );
}
