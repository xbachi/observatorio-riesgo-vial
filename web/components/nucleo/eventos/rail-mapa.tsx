'use client';

import { Info, Layers, SlidersHorizontal } from 'lucide-react';

import { Leyenda } from '@/components/nucleo/comunes';
import { descripcionTratamiento, type Tratamiento } from '@/components/nucleo/mapa';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import type { CapasVisibles, Subcategoria, CapaConceptual } from '@/data';
import { cn } from '@/lib/utils';

import { ArbolCapas } from './arbol-capas';

const TRATAMIENTOS: Tratamiento[] = ['a', 'b', 'c'];

const CLASE_BOTON_RAIL =
  'flex h-12 w-14 flex-col items-center justify-center gap-0.5 rounded-md text-[9px] font-medium text-muted-foreground hover:bg-muted hover:text-foreground';

interface RailMapaProps {
  visibles: CapasVisibles;
  onCambiarVisibles: (visibles: CapasVisibles) => void;
  conteos: Partial<Record<Subcategoria, number>>;
  capasVacias: ReadonlySet<CapaConceptual>;
  tratamiento: Tratamiento;
  onCambiarTratamiento: (tratamiento: Tratamiento) => void;
  className?: string;
}

/** Rail flotante con 3 popovers: capas, leyenda y tratamiento de superposición. Reemplaza los paneles fijos. */
export function RailMapa({ visibles, onCambiarVisibles, conteos, capasVacias, tratamiento, onCambiarTratamiento, className }: RailMapaProps) {
  return (
    <div className={cn('absolute top-2 left-2 z-20 flex flex-col gap-1 rounded-(--radio-control) border border-border bg-(--popover) p-1 shadow-[var(--sombra-flotante)]', className)}>
      <Popover>
        <PopoverTrigger render={<button type="button" aria-label="Capas del mapa" title="Capas del mapa" className={CLASE_BOTON_RAIL} />}>
          <Layers className="size-4" aria-hidden="true" />
          Capas
        </PopoverTrigger>
        <PopoverContent className="w-70 p-0" align="start" side="right">
          <ArbolCapas visibles={visibles} onCambiar={onCambiarVisibles} conteos={conteos} capasVacias={capasVacias} className="w-full rounded-none border-0 bg-transparent shadow-none backdrop-blur-none" />
        </PopoverContent>
      </Popover>

      <Popover>
        <PopoverTrigger render={<button type="button" aria-label="Leyenda del mapa" title="Leyenda del mapa" className={CLASE_BOTON_RAIL} />}>
          <Info className="size-4" aria-hidden="true" />
          Leyenda
        </PopoverTrigger>
        <PopoverContent className="w-70 p-0" align="start" side="right">
          <Leyenda className="w-full rounded-none border-0 bg-transparent" />
        </PopoverContent>
      </Popover>

      <Popover>
        <PopoverTrigger render={<button type="button" aria-label="Tratamiento de superposición" title="Tratamiento de superposición" className={CLASE_BOTON_RAIL} />}>
          <SlidersHorizontal className="size-4" aria-hidden="true" />
          Estilo
        </PopoverTrigger>
        <PopoverContent className="w-70" align="start" side="right">
          <p className="text-[11px] font-medium tracking-[0.04em] text-muted-foreground uppercase">Tratamiento de superposición</p>
          <RadioGroup
            value={tratamiento}
            onValueChange={(v) => onCambiarTratamiento(v as Tratamiento)}
            className="gap-1"
          >
            {TRATAMIENTOS.map((t) => {
              const d = descripcionTratamiento[t];
              return (
                <label key={t} className="flex cursor-pointer items-start gap-2 rounded-md p-1.5 text-xs hover:bg-muted">
                  <RadioGroupItem value={t} className="mt-0.5" />
                  <span className="flex flex-col gap-0.5">
                    <span className="font-medium text-foreground">{d.titulo}</span>
                    <span className="text-muted-foreground">{d.resumen}</span>
                    <span className="text-(--salud-sana)">+ {d.pro}</span>
                    <span className="text-(--salud-atencion)">− {d.contra}</span>
                  </span>
                </label>
              );
            })}
          </RadioGroup>
        </PopoverContent>
      </Popover>
    </div>
  );
}
