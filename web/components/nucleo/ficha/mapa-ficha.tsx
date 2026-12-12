'use client';

import { MapPinOff } from 'lucide-react';

import { MapaNucleo, type IdSeleccion } from '@/components/nucleo/mapa';
import { cajaDeGeometrias } from '@/components/nucleo/mapa/encuadre';
import { formatearKm } from '@/lib/formato';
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

  const referencia = !evento.geom ? evento.referencia_en_red : null;
  const geometria = evento.geom ?? referencia?.geom;
  const caja = evento.caja ?? referencia?.caja ?? cajaDeGeometrias(
    [evento.geom, ...observaciones.map(o => o.geom), ...amenazas.map(a => a.geom)],
  );
  const ubicadas = observaciones.filter(o => o.geom);
  const conTraza = amenazas.filter(a => a.geom);
  const tramos = new Set(conTraza.map(a => a.tramo_id)).size;
  if (!geometria && !ubicadas.length && !tramos) {
    return (
      <div className="flex h-72 flex-col items-center justify-center gap-2 rounded-[var(--radio-card)] bg-muted/40 p-4 text-center shadow-[var(--sombra-card)]">
        <MapPinOff className="size-6 text-muted-foreground" aria-hidden="true" />
        <p className="max-w-sm text-[13px] text-muted-foreground">Sin ubicación disponible para dibujar el parte en el mapa.</p>
        {(evento.ruta || evento.localidad) && <p className="dato-mono text-[11px] text-muted-foreground">{[evento.ruta,
          evento.km_desde != null ? formatearKm(evento.km_desde, evento.km_hasta) : null,
          evento.localidad, evento.provincia].filter(Boolean).join(' · ')}</p>}
      </div>
    );
  }

  const colecciones = {
    // La referencia sólo existe al dibujar. La edición y la evidencia
    // conservan el evento original sin geometría.
    eventos: aColeccionEventos([referencia ? { ...evento, geom: referencia.geom, severidad: null } : evento]),
    observaciones: aColeccionObservaciones(ubicadas),
    amenazas: aColeccionAmenazas(conTraza),
    crudos: aColeccionCrudos(documentos, observaciones),
  };

  function consultar(seleccion: IdSeleccion | null) {
    if (!seleccion) return;
    if (seleccion.capa === 'observacion') {
      window.location.hash = `observacion-${seleccion.id}`;
      return;
    }
    const destino = seleccion.capa === 'amenaza' ? `calculo-${seleccion.id}` : 'evidencia';
    document.getElementById(destino)?.focus();
  }

  return (
    <div className="animar-aparecer flex flex-col gap-1.5">
      <div className="card-app relative h-72 overflow-hidden p-0">
        <MapaNucleo
          key={`${evento.id}-${caja?.join(',')}`}
          colecciones={colecciones}
          visibles={VISIBLES}
          seleccionado={evento.geom ? { capa: 'evento', id: evento.id } : null}
          onSeleccionar={consultar}
          encuadreInicial={caja}
          tema={tema}
          interactivo
          alternativa="La ubicación informada y los documentos siguen disponibles en esta ficha."
          ariaLabel={evento.geom ? `Mapa del evento #${evento.id}` : `Mapa de referencia del parte #${evento.id}`}
          className="absolute inset-0"
        />
      </div>
      {!evento.geom && <p className="text-xs text-muted-foreground">
        {referencia ? 'Ubicación aproximada por ruta y kilómetro oficial. La línea indica el tramo de referencia.'
          : 'El parte carece de coordenadas propias. Se muestran las ubicaciones de la evidencia disponible.'}
      </p>}
      <dl className="dato-mono flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-muted-foreground">
        <div className="flex flex-wrap gap-1">
          <dt>Ubicación del parte</dt>
          <dd>{referencia
            ? `${evento.ruta} · ${formatearKm(evento.km_desde, evento.km_hasta)} · ${referencia.tramos} ${referencia.tramos === 1 ? 'tramo' : 'tramos'}`
            : evento.geom_derivada ? 'Derivada de ruta y kilómetro' : evento.geom
              ? ({Point:'Punto',LineString:'Línea',MultiLineString:'Líneas',Polygon:'Área',MultiPolygon:'Áreas'}[evento.geom.type] ?? evento.geom.type)
              : 'Sin geometría propia'}</dd>
        </div>
        {tramos > 0 && <div className="flex flex-wrap gap-1">
          <dt>Tramos de los cálculos vigentes de esta página</dt><dd>{tramos}</dd>
        </div>}
        {caja && (
          <div className="flex flex-wrap gap-1">
            <dt>Límites</dt>
            <dd>[{caja.map((n) => n.toFixed(2)).join(', ')}]</dd>
          </div>
        )}
      </dl>
    </div>
  );
}
