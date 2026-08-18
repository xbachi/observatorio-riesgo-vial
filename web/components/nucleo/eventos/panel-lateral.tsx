import Link from 'next/link';
import { X } from 'lucide-react';

import { InsigniaSeveridad, InsigniaSituacion, MarcaTiempo, SimboloSituacion } from '@/components/nucleo/comunes';
import { Button } from '@/components/ui/button';
import { Separator } from '@/components/ui/separator';
import type { EventoNucleo, FuenteNucleo, ObservacionNucleo } from '@/data';
import { etiqueta, formatearConfianza, formatearKm } from '@/lib/formato';

import { PanelValidacion } from './panel-validacion';

interface PanelLateralProps {
  evento: EventoNucleo | null;
  observaciones: ObservacionNucleo[];
  fuentes: FuenteNucleo[];
  onCerrar: () => void;
  onConfirmar: () => void;
  onEditar: () => void;
  onDescartar: (veredicto: 'incorrecto' | 'no_es_vial') => void;
  onCombinar: () => void;
}

/** Ficha del evento seleccionado: datos, observaciones, conflicto (si hay) y validación (si está pendiente). */
export function PanelLateral({ evento, observaciones, fuentes, onCerrar, onConfirmar, onEditar, onDescartar, onCombinar }: PanelLateralProps) {
  if (!evento) {
    return <div className="flex h-full items-center justify-center p-4 text-center text-sm text-muted-foreground">Seleccioná un evento en la lista o el mapa</div>;
  }

  const fuentePorClave = new Map(fuentes.map((f) => [f.clave, f]));

  return (
    <div className="flex h-full flex-col gap-3 overflow-y-auto p-3 text-sm">
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-2">
          <SimboloSituacion situacion={evento.situacion} severidad={evento.severidad} tamano={24} />
          <div className="flex flex-col gap-1">
            <div className="flex flex-wrap items-center gap-1.5">
              <InsigniaSituacion situacion={evento.situacion} severidad={evento.severidad} />
              <InsigniaSeveridad severidad={evento.severidad} />
            </div>
            <span className="text-xs text-muted-foreground">{etiqueta(evento.tipo)}</span>
          </div>
        </div>
        <Button variant="ghost" size="icon-sm" onClick={onCerrar} aria-label="Cerrar panel">
          <X className="size-4" aria-hidden="true" />
        </Button>
      </div>

      <dl className="dato-mono grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">
        <dt className="text-muted-foreground">Ruta</dt>
        <dd>
          {evento.ruta ?? '—'} · {formatearKm(evento.km_desde, evento.km_hasta)}
        </dd>
        <dt className="text-muted-foreground">Localidad</dt>
        <dd>{evento.localidad ?? '—'}</dd>
        <dt className="text-muted-foreground">Provincia</dt>
        <dd>{evento.provincia ?? '—'}</dd>
        <dt className="text-muted-foreground">Confianza</dt>
        <dd>{formatearConfianza(evento.confianza)}</dd>
        <dt className="text-muted-foreground">Fuentes</dt>
        <dd>{evento.cantidad_fuentes}</dd>
        <dt className="text-muted-foreground">Naturaleza</dt>
        <dd>{etiqueta(evento.naturaleza_ventana)}</dd>
        <dt className="text-muted-foreground">Ocurrido</dt>
        <dd>
          <MarcaTiempo valor={evento.ocurrido_desde} /> → <MarcaTiempo valor={evento.ocurrido_hasta} />
        </dd>
        <dt className="text-muted-foreground">Primera vez visto</dt>
        <dd>
          <MarcaTiempo valor={evento.primera_vez_visto} modo="ambos" />
        </dd>
        <dt className="text-muted-foreground">Última actualización</dt>
        <dd>
          <MarcaTiempo valor={evento.ultima_actualizacion} modo="ambos" />
        </dd>
      </dl>

      {evento.resumen && <p className="text-xs text-muted-foreground">{evento.resumen}</p>}

      <Separator />

      <div className="flex flex-col gap-1.5">
        <span className="text-[0.65rem] font-medium tracking-wide text-muted-foreground uppercase">Observaciones ({observaciones.length})</span>
        <ul className="flex flex-col gap-1">
          {observaciones.slice(0, 8).map((o) => (
            <li key={o.id} className="flex items-center justify-between gap-2 text-xs">
              <span className="truncate text-foreground">{fuentePorClave.get(o.fuente_clave)?.nombre ?? o.fuente_clave}</span>
              <MarcaTiempo valor={o.creado_en} modo="relativo" className="dato-mono shrink-0 text-muted-foreground" />
              {o.raw_document_id !== null && (
                <Link href={`/nucleo/documentos/${o.raw_document_id}`} className="shrink-0 text-muted-foreground underline-offset-2 hover:text-foreground hover:underline">
                  ver
                </Link>
              )}
            </li>
          ))}
          {observaciones.length === 0 && <li className="text-xs text-muted-foreground">Sin observaciones asociadas.</li>}
        </ul>
      </div>

      {evento.contradicciones.length > 0 && (
        <div className="patron-conflicto rounded-md border border-(--conflicto) p-2">
          <p className="mb-1.5 text-xs font-medium text-(--conflicto)">EN CONFLICTO — sin resolver</p>
          <div className="grid grid-cols-2 gap-2 text-xs">
            {evento.contradicciones.map((c, i) => (
              <div key={i} className="contents">
                <div className="rounded bg-card p-1.5">
                  <p className="font-medium text-foreground">{c.fuente}</p>
                  <p className="text-muted-foreground">{etiqueta(c.tipo)}</p>
                </div>
                <div className="rounded bg-card p-1.5">
                  <p className="font-medium text-foreground">{c.fuente_contraria}</p>
                  <p className="text-muted-foreground">{etiqueta(c.tipo_contrario)}</p>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      <Button variant="outline" size="sm" nativeButton={false} render={<Link href={`/nucleo/eventos/${evento.id}`} />}>
        Abrir ficha
      </Button>

      {evento.pendiente_validacion && <PanelValidacion evento={evento} onConfirmar={onConfirmar} onEditar={onEditar} onDescartar={onDescartar} onCombinar={onCombinar} />}
    </div>
  );
}
