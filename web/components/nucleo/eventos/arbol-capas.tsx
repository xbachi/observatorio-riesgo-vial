'use client';

import { ChevronDown, Eye, EyeOff } from 'lucide-react';

import { Checkbox } from '@/components/ui/checkbox';
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible';
import { Label } from '@/components/ui/label';
import type { CapaConceptual, CapasVisibles, CategoriaAmenaza, Subcategoria } from '@/data';
import { CAPAS_CONCEPTUALES, CATEGORIAS_AMENAZA, ETIQUETA_CATEGORIA, ETIQUETA_SUBCATEGORIA, SUBCATEGORIAS_POR_CATEGORIA } from '@/data';
import { cn } from '@/lib/utils';

import { alternarCategoria as alternarCategoriaEn, estadoCategoria } from './visibilidad-categorias';

const ETIQUETA_CAPA: Record<CapaConceptual, string> = {
  eventos: 'Eventos',
  observaciones: 'Observaciones',
  predicciones: 'Riesgo y cierres oficiales',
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
  /** capas conceptuales que hoy no tienen NADA que dibujar: se muestran apagadas y sin control */
  capasVacias: ReadonlySet<CapaConceptual>;
  className?: string;
}

/** Panel flotante y colapsable: 4 capas conceptuales + árbol categoría → subcategoría. */
export function ArbolCapas({ visibles, onCambiar, conteos, capasVacias, className }: ArbolCapasProps) {
  function alternarCapaConceptual(capa: CapaConceptual) {
    onCambiar({ ...visibles, conceptuales: { ...visibles.conceptuales, [capa]: !visibles.conceptuales[capa] } });
  }

  function alternarCategoria(categoria: CategoriaAmenaza) {
    onCambiar(alternarCategoriaEn(visibles, categoria));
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
          {/* Una capa sin nada que dibujar se muestra apagada y SIN control, no
              con la casilla habilitada: prenderla no cambiaría nada en pantalla
              y el usuario no tendría cómo distinguir "no hay" de "está roto". */}
          {CAPAS_CONCEPTUALES.map((capa) => {
            const vacia = capasVacias.has(capa);
            return (
              <Label key={capa} className={cn('flex items-center gap-2 font-normal', vacia && 'text-muted-foreground')}>
                <Checkbox checked={!vacia && visibles.conceptuales[capa]} disabled={vacia} onCheckedChange={() => alternarCapaConceptual(capa)} />
                <span className={cn('size-2.5 shrink-0 rounded-sm', COLOR_CAPA[capa], vacia && 'opacity-40')} aria-hidden="true" />
                {ETIQUETA_CAPA[capa]}
                {vacia && <span className="ml-auto text-[0.65rem]">sin datos</span>}
              </Label>
            );
          })}
          <p className="pl-6 text-[0.65rem] text-muted-foreground">Predicciones = amenazas del motor (inferencia propia)</p>
        </div>

        <div className="flex flex-col gap-1 border-t border-border pt-2">
          {CATEGORIAS_AMENAZA.map((categoria) => {
            const estado = estadoCategoria(categoria, visibles.subcategorias);
            return (
              <Collapsible key={categoria}>
                <div className="flex items-center gap-2">
                  {/* El ojo prende/apaga la categoria ENTERA. Reemplaza al
                      checkbox que habia aca: el checkbox de la fila padre y el
                      de cada subcategoria se leian como el mismo control a dos
                      niveles, y lo que se pide de un panel de capas es ocultar
                      rapido, no seleccionar. Los tres estados siguen siendo
                      visibles: ojo lleno (todas), ojo atenuado (algunas), ojo
                      tachado (ninguna). */}
                  <button
                    type="button"
                    onClick={() => alternarCategoria(categoria)}
                    aria-pressed={estado !== 'ninguna'}
                    title={estado === 'ninguna' ? `Mostrar ${ETIQUETA_CATEGORIA[categoria]} en el mapa` : `Ocultar ${ETIQUETA_CATEGORIA[categoria]} del mapa`}
                    aria-label={estado === 'ninguna' ? `Mostrar ${ETIQUETA_CATEGORIA[categoria]} en el mapa` : `Ocultar ${ETIQUETA_CATEGORIA[categoria]} del mapa`}
                    className={cn(
                      'flex size-5 shrink-0 items-center justify-center rounded-sm transition-colors hover:bg-accent focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-ring',
                      estado === 'todas' && 'text-foreground',
                      estado === 'algunas' && 'text-muted-foreground',
                      estado === 'ninguna' && 'text-muted-foreground/60',
                    )}
                  >
                    {estado === 'ninguna'
                      ? <EyeOff className="size-3.5" aria-hidden="true" />
                      : <Eye className="size-3.5" aria-hidden="true" />}
                  </button>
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
