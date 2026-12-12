import Link from 'next/link';
import type { LucideIcon } from 'lucide-react';
import { AlertOctagon, AlertTriangle, Eye, Info } from 'lucide-react';

import { Badge } from '@/components/ui/badge';
import type { AmenazaNucleo, EstadoAmenaza } from '@/data';
import { etiquetaEstadoAmenaza, formatearKm, formatearProbabilidadAmenaza, formatearVentana } from '@/lib/formato';
import { cn } from '@/lib/utils';

import { TituloBloque } from './titulo-bloque';

const ICONO_POR_ESTADO: Record<EstadoAmenaza, LucideIcon> = {
  INFO: Info,
  WATCH: Eye,
  WARNING: AlertTriangle,
  CRITICAL: AlertOctagon,
};

// Clases literales por estado (no interpoladas) para que Tailwind las detecte.
const CLASES_POR_ESTADO: Record<EstadoAmenaza, string> = {
  INFO: 'bg-(--amenaza-info) text-(--sev-baja-texto)',
  WATCH: 'bg-(--amenaza-watch) text-(--sev-media-texto)',
  WARNING: 'bg-(--amenaza-warning) text-(--sev-alta-texto)',
  CRITICAL: 'bg-(--amenaza-critical) text-(--sev-critica-texto)',
};

interface AmenazasRelacionadasProps {
  amenazas: AmenazaNucleo[];
}

/** Amenazas del motor de predicción que citan este evento como evidencia — capa de inferencia propia, no un hecho. */
export function AmenazasRelacionadas({ amenazas }: AmenazasRelacionadasProps) {
  return (
    <div className="card-app flex flex-col gap-3 p-4">
      <TituloBloque>Cálculos vinculados al parte</TituloBloque>
      {amenazas.length === 0 ? (
        <p className="text-[12px] text-muted-foreground">Ninguna amenaza referencia este evento.</p>
      ) : (
        <ul className="flex flex-col gap-2">
          {amenazas.map((a) => {
            const Icono = ICONO_POR_ESTADO[a.estado];
            return (
              <li key={a.id} className="flex flex-wrap items-center gap-1.5 rounded-[var(--radio-control)] bg-muted/40 p-2.5 text-[12px] transition-colors hover:bg-muted">
                <Badge variant="outline" className={cn('gap-1 border-transparent', CLASES_POR_ESTADO[a.estado])}>
                  <Icono className="size-3" aria-hidden="true" />
                  {a.forzada_por_cierre ? "Parte oficial" : etiquetaEstadoAmenaza(a.estado)}
                </Badge>
                <span className="dato-mono text-muted-foreground">{formatearVentana(a.ventana_horas)}</span>
                {!a.forzada_por_cierre && <span className="dato-mono text-muted-foreground">
                  Estimación {formatearProbabilidadAmenaza(a.probabilidad)}</span>}
                <span className="text-foreground">
                  {a.ruta ?? '—'} {formatearKm(a.km_desde, a.km_hasta)}
                </span>
                <Badge variant="outline">{a.vigencia === "vigente" ? "Vigente" :
                  a.vigencia ? `Histórico · ${a.vigencia.replaceAll("_"," ")}` : "Vigencia desconocida"}</Badge>
                <Link prefetch={false} href={`/amenazas/${a.id}`} className="op-link">Ver cálculo</Link>
                {a.cobertura_degradada === true && <Badge variant="outline">cobertura degradada</Badge>}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
