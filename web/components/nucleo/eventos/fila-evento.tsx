import { memo } from 'react';
import { CircleDashed, MapPinOff, Users, Zap } from 'lucide-react';

import { GlifoSeveridad, IconoFenomeno, MarcaTiempo, SimboloSituacion } from '@/components/nucleo/comunes';
import type { EventoNucleo, Severidad } from '@/data';
import { formatearKm } from '@/lib/formato';
import { cn } from '@/lib/utils';

type ClaveSeveridad = Severidad | 'desconocida';

// Clases literales (no interpoladas) para que Tailwind las detecte.
const BARRA_POR_SEVERIDAD: Record<ClaveSeveridad, string> = {
  baja: 'bg-(--sev-baja)',
  media: 'bg-(--sev-media)',
  alta: 'bg-(--sev-alta)',
  critica: 'bg-(--sev-critica)',
  desconocida: 'bg-(--sev-desconocida)',
};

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
  const clave: ClaveSeveridad = evento.severidad ?? 'desconocida';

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
        'flex h-(--densidad-fila) cursor-pointer flex-col justify-center gap-0.5 overflow-hidden border-l-2 border-transparent px-2 leading-tight outline-none',
        '[content-visibility:auto] [contain-intrinsic-size:auto_var(--densidad-fila)]',
        'hover:bg-accent/60 focus-visible:bg-accent/60',
        seleccionado && 'border-(--mapa-seleccion) bg-accent',
      )}
    >
      <div className="flex items-center gap-1.5 text-xs">
        <span className={cn('h-3.5 w-[3px] shrink-0 rounded-full', BARRA_POR_SEVERIDAD[clave])} aria-hidden="true" />
        <GlifoSeveridad severidad={evento.severidad} tamano={8} />
        <SimboloSituacion situacion={evento.situacion} severidad={evento.severidad} tamano={16} />
        <IconoFenomeno fenomeno={evento.fenomeno} categoria={evento.categoria} tamano={14} />
        <span className="dato-mono shrink-0 text-[13px] font-medium text-foreground">{ubicacion}</span>
        <MarcaTiempo valor={evento.ultima_actualizacion} modo="relativo" className="dato-mono ml-auto shrink-0 text-[11px] text-muted-foreground" />
        <span className="flex shrink-0 items-center gap-0.5 text-muted-foreground" title={`${evento.cantidad_fuentes} fuentes`}>
          <Users className="size-3" aria-hidden="true" />
          {evento.cantidad_fuentes}
        </span>
        {evento.contradicciones.length > 0 && <Zap className="size-[13px] shrink-0 text-(--conflicto)" aria-label="En conflicto" />}
        {evento.pendiente_validacion && <CircleDashed className="size-[13px] shrink-0 text-muted-foreground" aria-label="Pendiente de validar" />}
        {evento.geom === null && <MapPinOff className="size-[13px] shrink-0 text-muted-foreground" aria-label="Sin geolocalizar" />}
      </div>
      <p className="truncate text-[11px] text-muted-foreground">
        {secundario ? `${secundario} — ` : ''}
        {evento.resumen}
      </p>
    </div>
  );
}

export const FilaEvento = memo(FilaEventoBase);
