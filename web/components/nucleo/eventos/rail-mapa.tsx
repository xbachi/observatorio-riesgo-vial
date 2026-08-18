'use client';

import { Info, Layers, SlidersHorizontal } from 'lucide-react';

import { Leyenda } from '@/components/nucleo/comunes';
import { descripcionTratamiento, type Tratamiento } from '@/components/nucleo/mapa';
import { Button } from '@/components/ui/button';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import type { CapasVisibles, Subcategoria } from '@/data';
import { cn } from '@/lib/utils';

import { ArbolCapas } from './arbol-capas';

const TRATAMIENTOS: Tratamiento[] = ['a', 'b', 'c'];

interface RailMapaProps {
  visibles: CapasVisibles;
  onCambiarVisibles: (visibles: CapasVisibles) => void;
  conteos: Partial<Record<Subcategoria, number>>;
  tratamiento: Tratamiento;
  onCambiarTratamiento: (tratamiento: Tratamiento) => void;
  className?: string;
}

/** Rail flotante con 3 popovers: capas, leyenda y tratamiento de superposición. Reemplaza los paneles fijos. */
export function RailMapa({ visibles, onCambiarVisibles, conteos, tratamiento, onCambiarTratamiento, className }: RailMapaProps) {
  return (
    <div className={cn('absolute top-2 left-2 z-20 flex flex-col gap-1 rounded-lg border border-border bg-(--popover) p-1 shadow-[var(--sombra-flotante)]', className)}>
      <Popover>
        <PopoverTrigger render={<Button variant="ghost" size="icon" aria-label="Capas del mapa" />}>
          <Layers className="size-4" aria-hidden="true" />
        </PopoverTrigger>
        <PopoverContent className="w-70 p-0" align="start" side="right">
          <ArbolCapas visibles={visibles} onCambiar={onCambiarVisibles} conteos={conteos} className="w-full rounded-none border-0 bg-transparent shadow-none backdrop-blur-none" />
        </PopoverContent>
      </Popover>

      <Popover>
        <PopoverTrigger render={<Button variant="ghost" size="icon" aria-label="Leyenda del mapa" />}>
          <Info className="size-4" aria-hidden="true" />
        </PopoverTrigger>
        <PopoverContent className="w-70 p-0" align="start" side="right">
          <Leyenda className="w-full rounded-none border-0 bg-transparent" />
        </PopoverContent>
      </Popover>

      <Popover>
        <PopoverTrigger render={<Button variant="ghost" size="icon" aria-label="Tratamiento de superposición" />}>
          <SlidersHorizontal className="size-4" aria-hidden="true" />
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
