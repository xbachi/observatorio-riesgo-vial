'use client';

import { ChevronDown, Eye, EyeOff, Filter, MapPinOff } from 'lucide-react';

import { GlifoSeveridad, IconoFenomeno } from '@/components/nucleo/comunes';
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible';
import type { CategoriaAmenaza, EventoNucleo, Severidad } from '@/data';
import { ETIQUETA_CATEGORIA } from '@/data';
import { cn } from '@/lib/utils';

import { FilaEvento } from './fila-evento';
import type { EstadoVisibilidad } from './visibilidad-categorias';

/** Clave de un bloque de la lista: una categoría de amenaza, o el cajón aparte de eventos sin geometría. */
export type ClaveBloque = CategoriaAmenaza | 'sin_geolocalizar';

/** Orden de los bloques: alfabético por el rótulo en castellano (memoria espacial fija), "Sin geolocalizar" siempre al final. */
export const ORDEN_BLOQUES_CATEGORIA: CategoriaAmenaza[] = ['ambiental', 'geologia', 'hidrologia', 'incendios', 'infraestructura', 'meteorologia', 'seguridad', 'sin_clasificar', 'transporte'];

const ORDEN_SEVERIDAD: Severidad[] = ['critica', 'alta', 'media', 'baja'];

// Clases literales por categoría (no interpoladas) para que Tailwind las detecte.
const BORDE_POR_CATEGORIA: Record<CategoriaAmenaza, string> = {
  meteorologia: 'border-(--cat-meteorologia)',
  hidrologia: 'border-(--cat-hidrologia)',
  incendios: 'border-(--cat-incendios)',
  transporte: 'border-(--cat-transporte)',
  infraestructura: 'border-(--cat-infraestructura)',
  seguridad: 'border-(--cat-seguridad)',
  geologia: 'border-(--cat-geologia)',
  ambiental: 'border-(--cat-ambiental)',
  sin_clasificar: 'border-(--cat-sin_clasificar)',
};

const FONDO_SUAVE_POR_CATEGORIA: Record<CategoriaAmenaza, string> = {
  meteorologia: 'bg-(--cat-meteorologia-suave)',
  hidrologia: 'bg-(--cat-hidrologia-suave)',
  incendios: 'bg-(--cat-incendios-suave)',
  transporte: 'bg-(--cat-transporte-suave)',
  infraestructura: 'bg-(--cat-infraestructura-suave)',
  seguridad: 'bg-(--cat-seguridad-suave)',
  geologia: 'bg-(--cat-geologia-suave)',
  ambiental: 'bg-(--cat-ambiental-suave)',
  sin_clasificar: 'bg-(--cat-sin_clasificar-suave)',
};

function resumenPorSeveridad(eventos: readonly EventoNucleo[]): Array<{ severidad: Severidad; cantidad: number }> {
  const conteos = new Map<Severidad, number>();
  for (const e of eventos) {
    if (!e.severidad) continue;
    conteos.set(e.severidad, (conteos.get(e.severidad) ?? 0) + 1);
  }
  return ORDEN_SEVERIDAD.filter((s) => (conteos.get(s) ?? 0) > 0).map((severidad) => ({ severidad, cantidad: conteos.get(severidad)! }));
}

interface BloqueEventosProps {
  clave: ClaveBloque;
  eventos: EventoNucleo[];
  /** total sin filtrar de la misma categoría, para mostrar "visibles/total" cuando hay filtros activos */
  total: number;
  colapsado: boolean;
  onCambiarColapsado: (colapsado: boolean) => void;
  /** ausente para "Sin geolocalizar": no hay `filtros.categorias` que le corresponda */
  onFiltroRapido?: () => void;
  /** ausente para "Sin geolocalizar": sin geometría no hay nada que prender ni apagar en el mapa */
  estadoVisibilidad?: EstadoVisibilidad;
  onAlternarVisibilidad?: () => void;
  seleccionadoId: number | null;
  /** id de la fila que debe recibir `tabIndex=0` (roving tabindex global, entre bloques) */
  indiceActivoId: number | null;
  onSeleccionar: (evento: EventoNucleo) => void;
  onHover: (evento: EventoNucleo | null) => void;
}

/** Un grupo colapsable de eventos por categoría (o "Sin geolocalizar"): cabecera con resumen de severidad + filas. */
export function BloqueEventos({
  clave,
  eventos,
  total,
  colapsado,
  onCambiarColapsado,
  onFiltroRapido,
  estadoVisibilidad,
  onAlternarVisibilidad,
  seleccionadoId,
  indiceActivoId,
  onSeleccionar,
  onHover,
}: BloqueEventosProps) {
  const esSinGeolocalizar = clave === 'sin_geolocalizar';
  const titulo = esSinGeolocalizar ? 'Sin geolocalizar' : ETIQUETA_CATEGORIA[clave];
  const resumen = resumenPorSeveridad(eventos);
  const conteoTexto = eventos.length !== total ? `${eventos.length}/${total}` : `${eventos.length}`;

  return (
    // `shrink-0`: dentro del `flex-col` de la lista, `overflow-hidden` (necesario para recortar las esquinas
    // redondeadas contra la cabecera de color y las filas) anula el tamaño mínimo automático del bloque como
    // ítem flex (la spec lo fija en 0 si `overflow` no es `visible`), así que sin esto flexbox comprime los
    // ocho bloques para que "entren" en el alto visible en vez de dejar que el listado overflowee y scrollee.
    <div data-bloque={clave} className="shrink-0 overflow-hidden rounded-(--radio-control) border border-border">
      <Collapsible open={!colapsado} onOpenChange={(abierto) => onCambiarColapsado(!abierto)}>
        <div
          className={cn(
            'group flex h-9 items-center border-l-4',
            esSinGeolocalizar ? 'border-(--sev-desconocida) bg-(--sev-desconocida-suave)' : cn(BORDE_POR_CATEGORIA[clave], FONDO_SUAVE_POR_CATEGORIA[clave]),
          )}
        >
          <CollapsibleTrigger className="group flex min-w-0 flex-1 items-center gap-1.5 px-2 text-left">
            {esSinGeolocalizar ? (
              <MapPinOff className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
            ) : (
              <IconoFenomeno fenomeno={null} categoria={clave} tamano={16} />
            )}
            <span className={cn('min-w-0 truncate text-[13px] font-semibold', esSinGeolocalizar ? 'text-muted-foreground' : 'text-foreground')}>{titulo}</span>
            {resumen.length > 0 && (
              <span className="flex shrink-0 items-center gap-1.5">
                {resumen.map(({ severidad, cantidad }) => (
                  <span key={severidad} className="inline-flex items-center gap-0.5">
                    <GlifoSeveridad severidad={severidad} tamano={8} />
                    <span className="dato-mono text-[10px] text-muted-foreground">{cantidad}</span>
                  </span>
                ))}
              </span>
            )}
            <span className="dato-mono ml-auto shrink-0 text-[12px] text-muted-foreground">{conteoTexto}</span>
            <ChevronDown
              className="size-3.5 shrink-0 text-muted-foreground transition-transform duration-(--tiempo) ease-(--curva) group-data-[panel-open]:rotate-180"
              aria-hidden="true"
            />
          </CollapsibleTrigger>
          {/* El ojo NO se esconde detrás del hover como el filtro de al lado:
              ocultar una categoría del mapa es la acción que se busca cuando el
              mapa está tapado, y un control que sólo aparece al pasar por
              encima no se encuentra justo cuando hace falta. Además el estado
              apagado tiene que verse SIN interactuar, o la lista muestra ocho
              eventos que el mapa no está dibujando y nada lo explica. */}
          {onAlternarVisibilidad && estadoVisibilidad && (
            <button
              type="button"
              onClick={onAlternarVisibilidad}
              aria-pressed={estadoVisibilidad !== 'ninguna'}
              aria-label={estadoVisibilidad === 'ninguna' ? `Mostrar ${titulo} en el mapa` : `Ocultar ${titulo} del mapa`}
              title={estadoVisibilidad === 'ninguna' ? `Mostrar ${titulo} en el mapa` : `Ocultar ${titulo} del mapa`}
              className={cn(
                'mr-1 flex size-6 shrink-0 items-center justify-center rounded transition-colors duration-(--tiempo) hover:bg-muted hover:text-foreground',
                estadoVisibilidad === 'todas' && 'text-muted-foreground',
                estadoVisibilidad === 'algunas' && 'text-muted-foreground/70',
                estadoVisibilidad === 'ninguna' && 'text-foreground',
              )}
            >
              {estadoVisibilidad === 'ninguna'
                ? <EyeOff className="size-3.5" aria-hidden="true" />
                : <Eye className="size-3.5" aria-hidden="true" />}
            </button>
          )}
          {onFiltroRapido && (
            <button
              type="button"
              onClick={onFiltroRapido}
              aria-label={`Ver sólo ${titulo}`}
              title={`Ver sólo ${titulo}`}
              className="mr-2 flex size-6 shrink-0 items-center justify-center rounded text-muted-foreground opacity-0 transition-opacity duration-(--tiempo) hover:bg-muted hover:text-foreground focus-visible:opacity-100 group-hover:opacity-100 group-focus-within:opacity-100"
            >
              <Filter className="size-3.5" aria-hidden="true" />
            </button>
          )}
        </div>
        <CollapsibleContent className="flex flex-col divide-y divide-border">
          {eventos.map((evento) => (
            <FilaEvento
              key={evento.id}
              evento={evento}
              seleccionado={evento.id === seleccionadoId}
              activo={evento.id === indiceActivoId}
              onSeleccionar={onSeleccionar}
              onHover={onHover}
            />
          ))}
        </CollapsibleContent>
      </Collapsible>
    </div>
  );
}
