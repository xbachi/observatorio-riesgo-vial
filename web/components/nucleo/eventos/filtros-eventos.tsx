'use client';

import type { RefObject } from 'react';
import { ChevronDown, ClipboardList, Eye, Search, X } from 'lucide-react';

import { GlifoSeveridad, SimboloSituacion } from '@/components/nucleo/comunes';
import { Button } from '@/components/ui/button';
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible';
import { Input } from '@/components/ui/input';
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import type { FiltrosEventos as FiltrosEventosValor, Severidad, Situacion } from '@/data';
import { SEVERIDADES, SITUACIONES } from '@/data';

const ETIQUETA_SITUACION: Record<Situacion, string> = {
  ACTIVO: 'Activo',
  PRONOSTICADO: 'Pronosticado',
  SIN_CONFIRMAR: 'Sin confirmar',
  EN_CONFLICTO: 'En conflicto',
  VENCIDO: 'Vencido',
  REVOCADO: 'Revocado',
};

const ETIQUETA_SEVERIDAD: Record<Severidad, string> = {
  baja: 'Baja',
  media: 'Media',
  alta: 'Alta',
  critica: 'Crítica',
};

const CLASE_CHIP_ICONO = 'h-7 w-7 min-w-7 rounded-md border border-transparent p-0 data-pressed:border-(--mapa-seleccion) data-pressed:bg-accent';
const CLASE_CHIP_TEXTO = 'h-7 gap-1 rounded-md border border-transparent px-2.5 text-[11px] data-pressed:border-(--mapa-seleccion) data-pressed:bg-accent';

interface FiltrosEventosProps {
  filtros: FiltrosEventosValor;
  onCambiar: (filtros: FiltrosEventosValor) => void;
  total: number;
  visibles: number;
  soloEnVista: boolean;
  onSoloEnVista: (valor: boolean) => void;
  refTexto: RefObject<HTMLInputElement | null>;
}

/** Filtros de la lista/mapa de eventos: búsqueda siempre visible + panel colapsable (situación, severidad, vista/pendientes) + limpiar. */
export function FiltrosEventos({ filtros, onCambiar, total, visibles, soloEnVista, onSoloEnVista, refTexto }: FiltrosEventosProps) {
  const hayFiltrosActivos =
    (filtros.situaciones?.length ?? 0) > 0 || (filtros.severidades?.length ?? 0) > 0 || !!filtros.soloPendientes || !!filtros.texto?.trim();

  const chipsVista = [soloEnVista ? 'vista' : null, filtros.soloPendientes ? 'pendientes' : null].filter((v): v is string => v !== null);

  function alternarVista(valores: string[]) {
    onSoloEnVista(valores.includes('vista'));
    onCambiar({ ...filtros, soloPendientes: valores.includes('pendientes') || undefined });
  }

  return (
    <div className="flex flex-col gap-2 border-b border-border p-2.5 text-sm">
      <div className="relative flex items-center">
        <Search className="pointer-events-none absolute left-2 size-3.5 text-muted-foreground" aria-hidden="true" />
        <Input
          ref={refTexto}
          value={filtros.texto ?? ''}
          onChange={(e) => onCambiar({ ...filtros, texto: e.target.value || undefined })}
          placeholder="ruta, localidad, id… (/)"
          aria-label="Buscar eventos"
          className="h-8 pr-12 pl-7 text-[13px]"
        />
        <span className="dato-mono pointer-events-none absolute right-2 text-[11px] text-muted-foreground">
          {visibles}/{total}
        </span>
      </div>

      <Collapsible defaultOpen>
        <CollapsibleTrigger className="group flex h-7 items-center gap-1.5 text-[11px] font-medium tracking-[0.04em] text-muted-foreground uppercase">
          Filtros
          <ChevronDown className="size-3.5 transition-transform group-data-[panel-open]:rotate-180" aria-hidden="true" />
          {hayFiltrosActivos && <span className="size-1.5 rounded-full bg-(--mapa-seleccion)" aria-hidden="true" />}
        </CollapsibleTrigger>
        <CollapsibleContent className="flex flex-col gap-2.5 pt-1.5">
          <ToggleGroup
            multiple
            value={filtros.situaciones ?? []}
            onValueChange={(v) => onCambiar({ ...filtros, situaciones: v.length > 0 ? (v as Situacion[]) : undefined })}
            className="flex flex-wrap gap-1"
          >
            {SITUACIONES.map((s) => (
              <Tooltip key={s}>
                <TooltipTrigger render={<ToggleGroupItem value={s} aria-label={ETIQUETA_SITUACION[s]} className={CLASE_CHIP_ICONO} />}>
                  <SimboloSituacion situacion={s} severidad="media" tamano={16} />
                  <span className="sr-only">{ETIQUETA_SITUACION[s]}</span>
                </TooltipTrigger>
                <TooltipContent>{ETIQUETA_SITUACION[s]}</TooltipContent>
              </Tooltip>
            ))}
          </ToggleGroup>

          <ToggleGroup
            multiple
            value={filtros.severidades ?? []}
            onValueChange={(v) => onCambiar({ ...filtros, severidades: v.length > 0 ? (v as Severidad[]) : undefined })}
            className="flex gap-1"
          >
            {SEVERIDADES.map((sv) => (
              <Tooltip key={sv}>
                <TooltipTrigger render={<ToggleGroupItem value={sv} aria-label={ETIQUETA_SEVERIDAD[sv]} className={CLASE_CHIP_ICONO} />}>
                  <GlifoSeveridad severidad={sv} tamano={12} />
                  <span className="sr-only">{ETIQUETA_SEVERIDAD[sv]}</span>
                </TooltipTrigger>
                <TooltipContent>{ETIQUETA_SEVERIDAD[sv]}</TooltipContent>
              </Tooltip>
            ))}
          </ToggleGroup>

          <ToggleGroup multiple value={chipsVista} onValueChange={alternarVista} className="flex gap-1">
            <ToggleGroupItem value="vista" aria-label="Sólo en vista" className={CLASE_CHIP_TEXTO}>
              <Eye className="size-3" aria-hidden="true" />
              En vista
            </ToggleGroupItem>
            <ToggleGroupItem value="pendientes" aria-label="Pendientes de validar" className={CLASE_CHIP_TEXTO}>
              <ClipboardList className="size-3" aria-hidden="true" />
              Pendientes
            </ToggleGroupItem>
          </ToggleGroup>
        </CollapsibleContent>
      </Collapsible>

      <Button variant="ghost" size="sm" onClick={() => onCambiar({})} disabled={!hayFiltrosActivos} className="h-7 w-fit gap-1">
        <X className="size-3.5" aria-hidden="true" />
        Limpiar
      </Button>
    </div>
  );
}
