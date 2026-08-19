import Link from 'next/link';

import { MarcaTiempo } from '@/components/nucleo/comunes';
import type { ObservacionNucleo } from '@/data';
import { etiqueta, formatearKm } from '@/lib/formato';

import { TituloBloque } from './titulo-bloque';

interface ObservacionesHoyProps {
  observaciones: readonly ObservacionNucleo[];
}

function ubicacion(o: ObservacionNucleo): string {
  if (o.ruta) return `${o.ruta} · ${formatearKm(o.km_desde, o.km_hasta)}`;
  return o.localidad ?? '—';
}

/** Tarjeta "Observaciones de hoy": lo que esta fuente aportó hoy, con salida a su evento y a su documento crudo. */
export function ObservacionesHoy({ observaciones }: ObservacionesHoyProps) {
  return (
    <div className="card-app flex flex-col gap-2 p-4">
      <TituloBloque>Observaciones de hoy ({observaciones.length})</TituloBloque>
      {observaciones.length === 0 ? (
        <p className="text-[12px] text-muted-foreground">Ninguna observación hoy.</p>
      ) : (
        <ul className="flex flex-col gap-1">
          {observaciones.map((o) => (
            <li key={o.id} className="flex flex-wrap items-center gap-1.5 rounded-[var(--radio-control)] p-1.5 text-[12px] transition-colors hover:bg-muted/50">
              <span className="font-medium text-foreground">{etiqueta(o.tipo)}</span>
              <span className="text-muted-foreground">{ubicacion(o)}</span>
              <MarcaTiempo valor={o.creado_en} modo="relativo" className="text-muted-foreground" />
              {o.event_id !== null && (
                <Link href={`/nucleo/eventos/${o.event_id}`} className="text-(--mapa-seleccion) hover:underline">
                  evento →
                </Link>
              )}
              {o.raw_document_id !== null && (
                <Link href={`/nucleo/documentos/${o.raw_document_id}`} className="text-(--mapa-seleccion) hover:underline">
                  crudo →
                </Link>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
