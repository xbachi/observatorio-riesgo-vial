'use client';

import type { RefObject } from 'react';
import { X } from 'lucide-react';

import { InsigniaSeveridad, InsigniaSituacion } from '@/components/nucleo/comunes';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Switch } from '@/components/ui/switch';
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group';
import type { FiltrosEventos as FiltrosEventosValor, Severidad, Situacion } from '@/data';
import { SEVERIDADES, SITUACIONES } from '@/data';

const ETIQUETA_SITUACION_CORTA: Record<Situacion, string> = {
  ACTIVO: 'Activo',
  PRONOSTICADO: 'Pronóstico',
  SIN_CONFIRMAR: 'Sin confirmar',
  EN_CONFLICTO: 'Conflicto',
  VENCIDO: 'Vencido',
  REVOCADO: 'Revocado',
};

interface FiltrosEventosProps {
  filtros: FiltrosEventosValor;
  onCambiar: (filtros: FiltrosEventosValor) => void;
  total: number;
  visibles: number;
  soloEnVista: boolean;
  onSoloEnVista: (valor: boolean) => void;
  refTexto: RefObject<HTMLInputElement | null>;
}

/** Filtros de la lista/mapa de eventos (situación, severidad, texto, vista, pendientes). */
export function FiltrosEventos({ filtros, onCambiar, total, visibles, soloEnVista, onSoloEnVista, refTexto }: FiltrosEventosProps) {
  const hayFiltrosActivos =
    (filtros.situaciones?.length ?? 0) > 0 || (filtros.severidades?.length ?? 0) > 0 || !!filtros.soloPendientes || !!filtros.texto?.trim();

  return (
    <div className="flex flex-col gap-3 border-b border-border p-3 text-sm">
      <div>
        <span className="mb-1.5 block text-[0.65rem] font-medium tracking-wide text-muted-foreground uppercase">Situación</span>
        <ToggleGroup
          multiple
          value={filtros.situaciones ?? []}
          onValueChange={(v) => onCambiar({ ...filtros, situaciones: v.length > 0 ? (v as Situacion[]) : undefined })}
          size="sm"
          className="flex-wrap"
        >
          {SITUACIONES.map((s) => (
            <ToggleGroupItem key={s} value={s} aria-label={ETIQUETA_SITUACION_CORTA[s]} className="gap-1">
              <InsigniaSituacion situacion={s} compacta />
              <span className="text-xs">{ETIQUETA_SITUACION_CORTA[s]}</span>
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
      </div>

      <div>
        <span className="mb-1.5 block text-[0.65rem] font-medium tracking-wide text-muted-foreground uppercase">Severidad</span>
        <ToggleGroup
          multiple
          value={filtros.severidades ?? []}
          onValueChange={(v) => onCambiar({ ...filtros, severidades: v.length > 0 ? (v as Severidad[]) : undefined })}
          size="sm"
          className="flex-wrap"
        >
          {SEVERIDADES.map((sv) => (
            <ToggleGroupItem key={sv} value={sv} className="gap-1">
              <InsigniaSeveridad severidad={sv} compacta />
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
      </div>

      <Input
        ref={refTexto}
        value={filtros.texto ?? ''}
        onChange={(e) => onCambiar({ ...filtros, texto: e.target.value || undefined })}
        placeholder="ruta, localidad, id… (/)"
        aria-label="Buscar eventos"
      />

      <div className="flex items-center justify-between gap-2">
        <Label htmlFor="filtro-solo-en-vista" className="text-xs font-normal text-muted-foreground">
          Sólo en vista
        </Label>
        <Switch id="filtro-solo-en-vista" checked={soloEnVista} onCheckedChange={onSoloEnVista} size="sm" />
      </div>

      <div className="flex items-center justify-between gap-2">
        <Label htmlFor="filtro-pendientes" className="text-xs font-normal text-muted-foreground">
          Pendientes de validar
        </Label>
        <Switch
          id="filtro-pendientes"
          checked={!!filtros.soloPendientes}
          onCheckedChange={(v) => onCambiar({ ...filtros, soloPendientes: v || undefined })}
          size="sm"
        />
      </div>

      <div className="flex items-center justify-between gap-2">
        <Button variant="ghost" size="sm" onClick={() => onCambiar({})} disabled={!hayFiltrosActivos} className="gap-1">
          <X className="size-3.5" aria-hidden="true" />
          Limpiar
        </Button>
        <span className="dato-mono text-xs text-muted-foreground">
          {visibles}/{total}
        </span>
      </div>
    </div>
  );
}
