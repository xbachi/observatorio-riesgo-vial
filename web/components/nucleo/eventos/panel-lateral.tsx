import Link from 'next/link';
import { X } from 'lucide-react';

import { InsigniaSeveridad, InsigniaSituacion, MarcaTiempo, SimboloSituacion } from '@/components/nucleo/comunes';
import { Button, buttonVariants } from '@/components/ui/button';
import { Separator } from '@/components/ui/separator';
import type { EventoNucleo, FuenteNucleo, NaturalezaVentana, ObservacionNucleo } from '@/data';
import { etiqueta, formatearConfianza, formatearKm } from '@/lib/formato';

import { PanelValidacion } from './panel-validacion';

/** `glosaNaturaleza` (lib/formato) explica en una oración larga; acá el `dd` es corto: mapa local propio de esta ficha. */
const ETIQUETA_TIPO_VENTANA: Record<NaturalezaVentana, string> = {
  observada: 'hecho observado',
  anunciada: 'anunciado por la fuente',
  pronosticada: 'pronóstico',
  desconocida: 'sin especificar',
};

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

function TituloBloque({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1.5">
      <span className="text-[11px] font-medium tracking-[0.04em] text-muted-foreground uppercase">{children}</span>
      <Separator />
    </div>
  );
}

/** Ficha del evento seleccionado: datos, observaciones, conflicto (si hay) y validación (si está pendiente). */
export function PanelLateral({ evento, observaciones, fuentes, onCerrar, onConfirmar, onEditar, onDescartar, onCombinar }: PanelLateralProps) {
  if (!evento) {
    return (
      <div className="animar-panel flex h-full flex-col items-center justify-center gap-1 p-4 text-center">
        <p className="text-sm text-muted-foreground">Seleccioná un evento en la lista o el mapa</p>
        <p className="text-[11px] text-muted-foreground">↑↓ para recorrer, Enter para seleccionar</p>
      </div>
    );
  }

  const fuentePorClave = new Map(fuentes.map((f) => [f.clave, f]));
  const ubicacion = evento.ruta ? `${evento.ruta} ${formatearKm(evento.km_desde, evento.km_hasta)}` : (evento.localidad ?? evento.provincia ?? '—');
  const pctConfianza = Math.round(Math.max(0, Math.min(1, evento.confianza)) * 100);

  return (
    <div className="animar-panel flex h-full flex-col gap-3 overflow-y-auto p-3 text-sm">
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-2">
          <SimboloSituacion situacion={evento.situacion} severidad={evento.severidad} tamano={28} />
          <div className="flex flex-col gap-1">
            <div className="flex flex-wrap items-center gap-1.5">
              <InsigniaSituacion situacion={evento.situacion} severidad={evento.severidad} />
              <InsigniaSeveridad severidad={evento.severidad} />
            </div>
            <span className="text-[15px] font-semibold text-foreground">
              {etiqueta(evento.tipo)} en {ubicacion}
            </span>
          </div>
        </div>
        <Button variant="ghost" size="icon" onClick={onCerrar} aria-label="Cerrar panel">
          <X className="size-4" aria-hidden="true" />
        </Button>
      </div>

      {evento.resumen && (
        <div className="flex flex-col gap-2">
          <TituloBloque>Qué se sabe</TituloBloque>
          <p className="text-sm leading-snug break-words text-foreground">{evento.resumen}</p>
        </div>
      )}

      <div className="flex flex-col gap-2">
        <TituloBloque>Datos clave</TituloBloque>
        <dl className="dato-mono grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-[12px]">
          <dt className="text-muted-foreground">Ruta</dt>
          <dd>
            {evento.ruta ?? '—'} · {formatearKm(evento.km_desde, evento.km_hasta)}
          </dd>
          <dt className="text-muted-foreground">Localidad</dt>
          <dd>{evento.localidad ?? '—'}</dd>
          <dt className="text-muted-foreground">Provincia</dt>
          <dd>{evento.provincia ?? '—'}</dd>
          <dt className="text-muted-foreground">Confianza {formatearConfianza(evento.confianza)}</dt>
          <dd>
            {evento.confianza != null && <span className="block h-1.5 w-16 rounded-full bg-muted">
              <span className="block h-full rounded-full bg-(--mapa-seleccion)" style={{ width: `${pctConfianza}%` }} />
            </span>}
          </dd>
          <dt className="text-muted-foreground">Fuentes</dt>
          <dd>{evento.cantidad_fuentes}</dd>
          <dt className="text-muted-foreground">Tipo de ventana</dt>
          <dd>{ETIQUETA_TIPO_VENTANA[evento.naturaleza_ventana]}</dd>
          <dt className="text-muted-foreground">Cuándo ocurre</dt>
          <dd>
            <MarcaTiempo valor={evento.ocurrido_desde} /> → <MarcaTiempo valor={evento.ocurrido_hasta} />
          </dd>
          <dt className="text-muted-foreground">Lo vimos por primera vez</dt>
          <dd>
            <MarcaTiempo valor={evento.primera_vez_visto} modo="ambos" />
          </dd>
          <dt className="text-muted-foreground">Última actualización</dt>
          <dd>
            <MarcaTiempo valor={evento.ultima_actualizacion} modo="ambos" />
          </dd>
        </dl>
      </div>

      <div className="flex flex-col gap-2">
        <TituloBloque>Observaciones ({observaciones.length})</TituloBloque>
        <ul className="flex flex-col gap-1">
          {observaciones.slice(0, 8).map((o) => (
            <li key={o.id} className="flex items-center justify-between gap-2 text-xs">
              <span className="truncate font-medium text-foreground">{fuentePorClave.get(o.fuente_clave)?.nombre ?? o.fuente_clave}</span>
              <MarcaTiempo valor={o.creado_en} modo="relativo" className="dato-mono shrink-0 text-muted-foreground" />
              {o.raw_document_id !== null && (
                <Link href={`/documentos/${o.raw_document_id}`} className="shrink-0 text-muted-foreground underline-offset-2 hover:text-foreground hover:underline">
                  ver
                </Link>
              )}
            </li>
          ))}
          {observaciones.length === 0 && <li className="text-xs text-muted-foreground">Sin observaciones asociadas.</li>}
        </ul>
      </div>

      {evento.contradicciones.length > 0 && (
        <div className="flex flex-col gap-2">
          <div className="flex flex-col gap-1.5">
            <span className="text-[11px] font-medium tracking-[0.04em] text-(--conflicto) uppercase">En conflicto — sin resolver</span>
            <Separator />
          </div>
          <div className="patron-conflicto rounded-md border border-(--conflicto) p-2">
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
        </div>
      )}

      <Link className={buttonVariants({ variant: 'outline', size: 'sm' })} href={`/eventos/${evento.id}`}>
        Abrir ficha
      </Link>

      {evento.pendiente_validacion && <PanelValidacion evento={evento} onConfirmar={onConfirmar} onEditar={onEditar} onDescartar={onDescartar} onCombinar={onCombinar} />}
    </div>
  );
}
