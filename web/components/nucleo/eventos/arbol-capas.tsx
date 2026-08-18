'use client';

import { ChevronDown } from 'lucide-react';

import { Checkbox } from '@/components/ui/checkbox';
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible';
import { Label } from '@/components/ui/label';
import type { CapaConceptual, CapasVisibles, CategoriaAmenaza, Subcategoria } from '@/data';
import { CAPAS_CONCEPTUALES, CATEGORIAS_AMENAZA, ETIQUETA_CATEGORIA, ETIQUETA_SUBCATEGORIA, SUBCATEGORIAS_POR_CATEGORIA } from '@/data';
import { cn } from '@/lib/utils';

const ETIQUETA_CAPA: Record<CapaConceptual, string> = {
  eventos: 'Eventos',
  observaciones: 'Observaciones',
  predicciones: 'Predicciones',
  crudos: 'Datos crudos',
};

// Clases literales por capa (no interpoladas) para que Tailwind las detecte.
const COLOR_CAPA: Record<CapaConceptual, string> = {
  eventos: 'bg-(--capa-evento)',
  observaciones: 'bg-(--capa-observacion)',
  predicciones: 'bg-(--capa-prediccion)',
  crudos: 'bg-(--capa-crudo)',
};

interface ArbolCapasProps {
  visibles: CapasVisibles;
  onCambiar: (visibles: CapasVisibles) => void;
  conteos: Partial<Record<Subcategoria, number>>;
  className?: string;
}

function estadoCategoria(categoria: CategoriaAmenaza, subVisibles: ReadonlySet<Subcategoria>): 'todas' | 'ninguna' | 'algunas' {
  const subs = SUBCATEGORIAS_POR_CATEGORIA[categoria];
  const visiblesCount = subs.filter((s) => subVisibles.has(s)).length;
  if (visiblesCount === 0) return 'ninguna';
  if (visiblesCount === subs.length) return 'todas';
  return 'algunas';
}

/** Panel flotante y colapsable: 4 capas conceptuales + árbol categoría → subcategoría. */
export function ArbolCapas({ visibles, onCambiar, conteos, className }: ArbolCapasProps) {
  function alternarCapaConceptual(capa: CapaConceptual) {
    onCambiar({ ...visibles, conceptuales: { ...visibles.conceptuales, [capa]: !visibles.conceptuales[capa] } });
  }

  function alternarCategoria(categoria: CategoriaAmenaza) {
    const subs = SUBCATEGORIAS_POR_CATEGORIA[categoria];
    const todasVisibles = estadoCategoria(categoria, visibles.subcategorias) === 'todas';
    const siguiente = new Set(visibles.subcategorias);
    for (const s of subs) {
      if (todasVisibles) siguiente.delete(s);
      else siguiente.add(s);
    }
    onCambiar({ ...visibles, subcategorias: siguiente });
  }

  function alternarSubcategoria(sub: Subcategoria) {
    const siguiente = new Set(visibles.subcategorias);
    if (siguiente.has(sub)) siguiente.delete(sub);
    else siguiente.add(sub);
    onCambiar({ ...visibles, subcategorias: siguiente });
  }

  return (
    <Collapsible defaultOpen className={cn('w-64 rounded-lg border border-border bg-card/95 text-xs shadow-sm backdrop-blur-sm', className)}>
      <CollapsibleTrigger className="group flex w-full items-center justify-between px-3 py-2 font-medium text-foreground">
        Capas
        <ChevronDown className="size-3.5 transition-transform group-data-[panel-open]:rotate-180" aria-hidden="true" />
      </CollapsibleTrigger>
      <CollapsibleContent className="flex max-h-[70dvh] flex-col gap-2 overflow-y-auto border-t border-border px-3 py-2">
        <div className="flex flex-col gap-1.5">
          {CAPAS_CONCEPTUALES.map((capa) => (
            <Label key={capa} className="flex items-center gap-2 font-normal">
              <Checkbox checked={visibles.conceptuales[capa]} onCheckedChange={() => alternarCapaConceptual(capa)} />
              <span className={cn('size-2.5 shrink-0 rounded-sm', COLOR_CAPA[capa])} aria-hidden="true" />
              {ETIQUETA_CAPA[capa]}
            </Label>
          ))}
          <p className="pl-6 text-[0.65rem] text-muted-foreground">Predicciones = amenazas del motor (inferencia propia)</p>
        </div>

        <div className="flex flex-col gap-1 border-t border-border pt-2">
          {CATEGORIAS_AMENAZA.map((categoria) => {
            const estado = estadoCategoria(categoria, visibles.subcategorias);
            return (
              <Collapsible key={categoria}>
                <div className="flex items-center gap-2">
                  <Checkbox checked={estado === 'todas'} indeterminate={estado === 'algunas'} onCheckedChange={() => alternarCategoria(categoria)} />
                  <CollapsibleTrigger className="group flex flex-1 items-center justify-between font-medium text-foreground">
                    {ETIQUETA_CATEGORIA[categoria]}
                    <ChevronDown className="size-3 transition-transform group-data-[panel-open]:rotate-180" aria-hidden="true" />
                  </CollapsibleTrigger>
                </div>
                <CollapsibleContent className="flex flex-col gap-1 py-1 pl-7">
                  {SUBCATEGORIAS_POR_CATEGORIA[categoria].map((sub) => (
                    <Label key={sub} className="flex items-center justify-between gap-2 font-normal text-muted-foreground">
                      <span className="flex items-center gap-2">
                        <Checkbox checked={visibles.subcategorias.has(sub)} onCheckedChange={() => alternarSubcategoria(sub)} />
                        {ETIQUETA_SUBCATEGORIA[sub]}
                      </span>
                      <span className="dato-mono">{conteos[sub] ?? 0}</span>
                    </Label>
                  ))}
                </CollapsibleContent>
              </Collapsible>
            );
          })}
        </div>
      </CollapsibleContent>
    </Collapsible>
  );
}
