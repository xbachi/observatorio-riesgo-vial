'use client';

import { useEffect, useState, type RefObject } from 'react';
import { ChevronDown } from 'lucide-react';

import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible';
import type { EventoNucleo } from '@/data';
import { useNavegacionLista } from '@/lib/nucleo/navegacion-lista';

import { FilaEvento } from './fila-evento';

interface ListaEventosProps {
  eventos: EventoNucleo[];
  seleccionadoId: number | null;
  onSeleccionar: (evento: EventoNucleo) => void;
  onHover: (evento: EventoNucleo | null) => void;
  refLista: RefObject<HTMLDivElement | null>;
  /** eventos sin `geom`: se listan aparte, no dependen de "sólo en vista" */
  sinGeom: EventoNucleo[];
}

/** Lista principal (roving tabindex por flechas) + sección colapsable de eventos sin geolocalizar. */
export function ListaEventos({ eventos, seleccionadoId, onSeleccionar, onHover, refLista, sinGeom }: ListaEventosProps) {
  const [indiceActivo, setIndiceActivo] = useState(0);

  // La selección puede venir del mapa: sigue la fila activa del roving tabindex.
  useEffect(() => {
    if (seleccionadoId === null) return;
    const i = eventos.findIndex((e) => e.id === seleccionadoId);
    if (i >= 0) setIndiceActivo(i);
  }, [seleccionadoId, eventos]);

  // El filtro puede achicar la lista por debajo del índice activo.
  useEffect(() => {
    if (eventos.length > 0 && indiceActivo >= eventos.length) setIndiceActivo(eventos.length - 1);
  }, [eventos.length, indiceActivo]);

  // Sólo mueve el foco del DOM si ya había foco dentro de la lista (navegación por teclado en curso).
  useEffect(() => {
    const contenedor = refLista.current;
    if (!contenedor || !contenedor.contains(document.activeElement)) return;
    const id = eventos[indiceActivo]?.id;
    if (id === undefined) return;
    contenedor.querySelector<HTMLElement>(`[data-evento-id="${id}"]`)?.focus();
  }, [indiceActivo, eventos, refLista]);

  const { onKeyDown } = useNavegacionLista({
    cantidad: eventos.length,
    indiceActivo,
    onCambiar: setIndiceActivo,
    onActivar: (i) => {
      const evento = eventos[i];
      if (evento) onSeleccionar(evento);
    },
  });

  return (
    <div ref={refLista} role="listbox" aria-label="Eventos" onKeyDown={onKeyDown} className="flex flex-col overflow-y-auto">
      {eventos.map((evento, i) => (
        <FilaEvento
          key={evento.id}
          evento={evento}
          seleccionado={evento.id === seleccionadoId}
          activo={i === indiceActivo}
          onSeleccionar={onSeleccionar}
          onHover={onHover}
        />
      ))}

      {sinGeom.length > 0 && (
        <Collapsible className="mt-1 border-t border-border">
          <CollapsibleTrigger className="group flex w-full items-center justify-between bg-muted/30 px-2 py-2 text-[11px] font-medium tracking-[0.04em] text-muted-foreground uppercase">
            Sin geolocalizar ({sinGeom.length})
            <ChevronDown className="size-3.5 transition-transform group-data-[panel-open]:rotate-180" aria-hidden="true" />
          </CollapsibleTrigger>
          <CollapsibleContent className="flex flex-col">
            {sinGeom.map((evento) => (
              <FilaEvento key={evento.id} evento={evento} seleccionado={evento.id === seleccionadoId} activo onSeleccionar={onSeleccionar} onHover={onHover} />
            ))}
          </CollapsibleContent>
        </Collapsible>
      )}
    </div>
  );
}
