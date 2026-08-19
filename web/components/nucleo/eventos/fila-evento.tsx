import { memo } from 'react';
import { CircleDashed, Users, Zap } from 'lucide-react';

import { GlifoSeveridad, MarcaTiempo, SimboloSituacion } from '@/components/nucleo/comunes';
import type { EventoNucleo, Severidad } from '@/data';
import { ETIQUETA_SEVERIDAD, ETIQUETA_SITUACION } from '@/data';
import { etiqueta, formatearKm } from '@/lib/formato';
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

const TEXTO_POR_SEVERIDAD: Record<ClaveSeveridad, string> = {
  baja: 'text-(--sev-baja)',
  media: 'text-(--sev-media)',
  alta: 'text-(--sev-alta)',
  critica: 'text-(--sev-critica)',
  desconocida: 'text-muted-foreground',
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
  const ubicacion = evento.ruta ? `${evento.ruta} ${formatearKm(evento.km_desde, evento.km_hasta)}` : (evento.localidad ?? evento.provincia ?? '—');
  // `otro` no dice nada como título: repetirlo en cada fila del bloque tapa el dato útil.
  const generico = evento.tipo === 'otro';
  const titulo = generico ? ubicacion : etiqueta(evento.tipo);
  const detalle = generico ? (evento.ruta ? (evento.localidad ?? evento.provincia) : null) : ubicacion;
  const clave: ClaveSeveridad = evento.severidad ?? 'desconocida';

  return (
    <div
      role="option"
      aria-selected={seleccionado}
      data-evento-id={evento.id}
      tabIndex={activo ? 0 : -1}
      title={evento.resumen || undefined}
      onClick={() => onSeleccionar(evento)}
      onFocus={() => onHover(evento)}
      onBlur={() => onHover(null)}
      onMouseEnter={() => onHover(evento)}
      onMouseLeave={() => onHover(null)}
      className={cn(
        'transicion-rapida flex min-h-(--densidad-fila) cursor-pointer flex-col justify-center gap-0.5 overflow-hidden border-l-[3px] border-transparent py-1.5 pr-2 pl-3 leading-tight outline-none',
        '[content-visibility:auto] [contain-intrinsic-size:auto_var(--densidad-fila)]',
        'hover:bg-accent/60 focus-visible:bg-accent/60',
        seleccionado && 'border-(--mapa-seleccion) bg-accent',
      )}
    >
      <div className="flex min-w-0 items-center gap-1.5">
        <span className={cn('h-4 w-[3px] shrink-0 rounded-full', BARRA_POR_SEVERIDAD[clave])} aria-hidden="true" />
        <SimboloSituacion situacion={evento.situacion} severidad={evento.severidad} tamano={16} />
        <span className={cn('truncate text-[13px] font-semibold text-foreground', generico && 'dato-mono')}>{titulo}</span>
        {detalle && (
          <>
            <span className="shrink-0 text-muted-foreground/50" aria-hidden="true">
              —
            </span>
            <span className="dato-mono truncate text-[12px] text-muted-foreground">{detalle}</span>
          </>
        )}
        <MarcaTiempo valor={evento.ultima_actualizacion} modo="relativo" className="dato-mono ml-auto shrink-0 text-[11px] text-muted-foreground" />
      </div>
      <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px]">
        <span className="inline-flex items-center gap-1 text-muted-foreground">
          <SimboloSituacion situacion={evento.situacion} severidad={evento.severidad} tamano={12} />
          {ETIQUETA_SITUACION[evento.situacion]}
        </span>
        <span className={cn('inline-flex items-center gap-1', TEXTO_POR_SEVERIDAD[clave])}>
          <GlifoSeveridad severidad={evento.severidad} tamano={8} />
          {evento.severidad ? ETIQUETA_SEVERIDAD[evento.severidad] : 'Sin severidad'}
        </span>
        <span className="inline-flex items-center gap-0.5 text-muted-foreground" aria-label={`${evento.cantidad_fuentes} fuentes`}>
          <Users className="size-3" aria-hidden="true" />
          {evento.cantidad_fuentes}
        </span>
        {evento.contradicciones.length > 0 && (
          <span className="inline-flex items-center gap-0.5 text-(--conflicto)">
            <Zap className="size-3" aria-hidden="true" />
            Conflicto
          </span>
        )}
        {evento.pendiente_validacion && (
          <span className="inline-flex items-center gap-0.5 text-muted-foreground">
            <CircleDashed className="size-3" aria-hidden="true" />
            Pendiente
          </span>
        )}
      </div>
    </div>
  );
}

export const FilaEvento = memo(FilaEventoBase);
