import { memo } from 'react';
import { CircleDashed, MapPinOff, Users, Zap } from 'lucide-react';

import { IconoFenomeno, InsigniaSeveridad, MarcaTiempo, SimboloSituacion } from '@/components/nucleo/comunes';
import type { EventoNucleo } from '@/data';
import { formatearKm } from '@/lib/formato';
import { cn } from '@/lib/utils';

interface FilaEventoProps {
  evento: EventoNucleo;
  /** es la selección comprometida (no el resaltado de teclado) */
  seleccionado: boolean;
  /** fila tabbable dentro del roving tabindex del `listbox` */
  activo: boolean;
  onSeleccionar: (evento: EventoNucleo) => void;
  onHover: (evento: EventoNucleo | null) => void;
}

function FilaEventoBase({ evento, seleccionado, activo, onSeleccionar, onHover }: FilaEventoProps) {
  const ubicacion = evento.ruta ? `${evento.ruta} ${formatearKm(evento.km_desde, evento.km_hasta)}` : (evento.localidad ?? '—');
  const secundario = evento.ruta ? (evento.localidad ?? evento.provincia ?? '') : (evento.provincia ?? '');

  return (
    <div
      role="option"
      aria-selected={seleccionado}
      data-evento-id={evento.id}
      tabIndex={activo ? 0 : -1}
      onClick={() => onSeleccionar(evento)}
      onFocus={() => onHover(evento)}
      onBlur={() => onHover(null)}
      onMouseEnter={() => onHover(evento)}
      onMouseLeave={() => onHover(null)}
      className={cn(
        'flex h-(--densidad-fila) cursor-pointer flex-col justify-center gap-0 overflow-hidden border-l-2 border-transparent px-2 leading-tight outline-none',
        '[content-visibility:auto] [contain-intrinsic-size:auto_var(--densidad-fila)]',
        seleccionado && 'border-(--mapa-seleccion) bg-accent',
      )}
    >
      <div className="flex items-center gap-1.5 text-xs">
        <SimboloSituacion situacion={evento.situacion} severidad={evento.severidad} tamano={16} />
        <InsigniaSeveridad severidad={evento.severidad} compacta />
        <IconoFenomeno fenomeno={evento.fenomeno} categoria={evento.categoria} tamano={14} />
        <span className="dato-mono shrink-0 text-foreground">{ubicacion}</span>
        {secundario && <span className="truncate text-muted-foreground">· {secundario}</span>}
        <MarcaTiempo valor={evento.ultima_actualizacion} modo="relativo" className="dato-mono ml-auto shrink-0 text-[0.65rem] text-muted-foreground" />
        <span className="flex shrink-0 items-center gap-0.5 text-muted-foreground" title={`${evento.cantidad_fuentes} fuentes`}>
          <Users className="size-3" aria-hidden="true" />
          {evento.cantidad_fuentes}
        </span>
        {evento.contradicciones.length > 0 && <Zap className="size-3.5 shrink-0 text-(--conflicto)" aria-label="En conflicto" />}
        {evento.pendiente_validacion && <CircleDashed className="size-3.5 shrink-0 text-muted-foreground" aria-label="Pendiente de validar" />}
        {evento.geom === null && <MapPinOff className="size-3.5 shrink-0 text-muted-foreground" aria-label="Sin geolocalizar" />}
      </div>
      <p className="truncate text-[11px] text-muted-foreground">{evento.resumen}</p>
    </div>
  );
}

export const FilaEvento = memo(FilaEventoBase);
