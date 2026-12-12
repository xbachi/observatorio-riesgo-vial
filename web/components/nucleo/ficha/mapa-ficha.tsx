'use client';

import { MapPinOff } from 'lucide-react';

import { MapaNucleo } from '@/components/nucleo/mapa';
import { aColeccionAmenazas, aColeccionCrudos, aColeccionEventos, aColeccionObservaciones, SUBCATEGORIAS } from '@/data';
import type { AmenazaNucleo, CapasVisibles, DocumentoCrudo, EventoNucleo, ObservacionNucleo } from '@/data';
import { useTema } from '@/lib/nucleo/tema';

const VISIBLES: CapasVisibles = {
  conceptuales: { eventos: true, observaciones: true, predicciones: true, crudos: false },
  subcategorias: new Set(SUBCATEGORIAS),
};

interface MapaFichaProps {
  evento: EventoNucleo;
  observaciones: ObservacionNucleo[];
  documentos: DocumentoCrudo[];
  amenazas: AmenazaNucleo[];
}

/** Mapa acotado a un único evento: su geometría, la de sus observaciones y las amenazas que lo referencian. */
export function MapaFicha({ evento, observaciones, documentos, amenazas }: MapaFichaProps) {
  const [tema] = useTema();

  if (evento.geom === null) {
    return (
      <div className="flex h-72 flex-col items-center justify-center gap-2 rounded-[var(--radio-card)] bg-muted/40 p-4 text-center shadow-[var(--sombra-card)]">
        <MapPinOff className="size-6 text-muted-foreground" aria-hidden="true" />
        <p className="max-w-sm text-[13px] text-muted-foreground">Sin geolocalizar — la fuente no dio coordenadas ni ruta+km utilizables</p>
        {(evento.ruta || evento.localidad) && <p className="dato-mono text-[11px] text-muted-foreground">{evento.ruta ?? evento.localidad}</p>}
      </div>
    );
  }

  const colecciones = {
    eventos: aColeccionEventos([evento]),
    observaciones: aColeccionObservaciones(observaciones.filter((o) => o.geom !== null)),
    amenazas: aColeccionAmenazas(amenazas),
    crudos: aColeccionCrudos(documentos, observaciones),
  };

  return (
    <div className="animar-aparecer flex flex-col gap-1.5">
      <div className="card-app relative h-72 overflow-hidden p-0">
        <MapaNucleo
          colecciones={colecciones}
          visibles={VISIBLES}
          seleccionado={{ capa: 'evento', id: evento.id }}
          onSeleccionar={() => {}}
          encuadreInicial={evento.caja}
          tema={tema}
          interactivo
          alternativa="La ubicación informada y los documentos siguen disponibles en esta ficha."
          ariaLabel={`Mapa del evento #${evento.id}`}
          className="absolute inset-0"
        />
      </div>
      <dl className="dato-mono flex flex-wrap gap-x-4 gap-y-0.5 text-[11px] text-muted-foreground">
        <div className="flex items-center gap-1">
          <dt>Geometría</dt>
          <dd>
            {evento.geom.type}
            {evento.geom_derivada ? ' · geometría derivada de ruta+km' : ''}
          </dd>
        </div>
        {amenazas.length > 0 && <span>Tramos de los cálculos vigentes de esta página</span>}
        {evento.caja && (
          <div className="flex items-center gap-1">
            <dt>Caja</dt>
            <dd>[{evento.caja.map((n) => n.toFixed(2)).join(', ')}]</dd>
          </div>
        )}
      </dl>
    </div>
  );
}
