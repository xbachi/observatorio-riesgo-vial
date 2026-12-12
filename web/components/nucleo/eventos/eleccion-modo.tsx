'use client';

import { Activity, ArrowRight, Radar } from 'lucide-react';

import { cn } from '@/lib/utils';

/**
 * Qué mira el mapa: hechos reportados o inferencia propia.
 *
 * NO es un filtro más. Es la separación que el resto del sistema mantiene en
 * la base (`observations`/`events` contra `amenazas`) y que la pantalla venía
 * borrando: las dos capas se dibujaban encima del mismo mapa, con el mismo
 * peso visual, y un tramo pintado por el motor se leía igual que un corte que
 * Vialidad publicó. Son afirmaciones de distinta naturaleza —una la firma un
 * organismo, la otra la firmamos nosotros— y no comparten superficie.
 */
export type ModoMapa = 'activos' | 'predicciones';

export function esModoValido(v: string | null): v is ModoMapa {
  return v === 'activos' || v === 'predicciones';
}

interface EleccionModoProps {
  activos: number;
  predicciones: number;
  cierres: number;
  cargando: boolean;
  onElegir: (modo: ModoMapa) => void;
}

/** Pantalla de entrada de `/mapa`: dos tarjetas, una decisión. */
export function EleccionModo({ activos, predicciones, cierres, cargando, onElegir }: EleccionModoProps) {
  return (
    <div className="animar-aparecer flex min-h-full flex-col items-center justify-center gap-6 p-6">
      <div className="flex flex-col items-center gap-1 text-center">
        <h1 className="text-xl font-semibold tracking-tight text-foreground">Mapa</h1>
        <p className="max-w-[52ch] text-xs text-muted-foreground">
          Elegí los partes de las fuentes o la evaluación por tramo para las próximas 24 horas.
        </p>
      </div>

      <div className="animar-escalonado grid w-full max-w-[820px] gap-4 sm:grid-cols-2">
        <TarjetaModo
          modo="activos"
          icono={<Activity className="size-5" aria-hidden="true" />}
          titulo="Partes vigentes"
          bajada="Hechos reportados"
          detalle="Incluye hechos en curso, anuncios programados y reportes pendientes de revisión."
          conteo={activos}
          unidad={activos === 1 ? 'parte en seguimiento' : 'partes en seguimiento'}
          color="var(--capa-evento)"
          cargando={cargando}
          onElegir={onElegir}
        />
        <TarjetaModo
          modo="predicciones"
          icono={<Radar className="size-5" aria-hidden="true" />}
          titulo="Riesgo por tramo"
          bajada="Próximas 24 h"
          detalle="La banda continua indica una estimación del motor. El trazo punteado indica un cierre publicado por una autoridad."
          conteo={predicciones}
          unidad={`${predicciones === 1 ? 'estimación' : 'estimaciones'} sobre nivel informativo · ${cargando ? '—' : cierres} ${cierres === 1 ? 'cierre oficial' : 'cierres oficiales'}`}
          color="var(--capa-prediccion)"
          cargando={cargando}
          onElegir={onElegir}
        />
      </div>
    </div>
  );
}

interface TarjetaModoProps {
  modo: ModoMapa;
  icono: React.ReactNode;
  titulo: string;
  bajada: string;
  detalle: string;
  conteo: number;
  unidad: string;
  color: string;
  cargando: boolean;
  onElegir: (modo: ModoMapa) => void;
}

function TarjetaModo({ modo, icono, titulo, bajada, detalle, conteo, unidad, color, cargando, onElegir }: TarjetaModoProps) {
  return (
    <button
      type="button"
      onClick={() => onElegir(modo)}
      className={cn(
        'card-app card-app-interactiva group flex flex-col gap-3 border-l-4 p-5 text-left',
        'transition-transform duration-(--tiempo) ease-(--curva) hover:-translate-y-0.5',
        'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring',
      )}
      style={{ borderColor: color }}
    >
      <div className="flex items-center gap-2" style={{ color }}>
        {icono}
        <span className="text-[0.65rem] font-medium tracking-wide uppercase">{bajada}</span>
      </div>

      <div className="flex flex-col gap-1">
        <span className="text-base font-semibold text-foreground">{titulo}</span>
        <p className="text-xs leading-relaxed text-muted-foreground">{detalle}</p>
      </div>

      <div className="mt-auto flex items-end justify-between pt-2">
        {/* Mientras la instantánea viaja se muestra un guión y no un 0: un cero
            es una afirmación sobre la red («no hay nada activo») y todavía no
            sabemos nada. */}
        <span className="flex items-baseline gap-1.5">
          <span className="dato-mono text-2xl leading-none font-semibold text-foreground">
            {cargando ? '—' : conteo}
          </span>
          <span className="text-[0.7rem] text-muted-foreground">{unidad}</span>
        </span>
        <ArrowRight
          className="size-4 shrink-0 text-muted-foreground transition-transform duration-(--tiempo) ease-(--curva) group-hover:translate-x-1"
          aria-hidden="true"
        />
      </div>
    </button>
  );
}
