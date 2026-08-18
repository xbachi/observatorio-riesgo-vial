'use client';

import type { LucideIcon } from 'lucide-react';
import type { ReactNode } from 'react';
import { Activity, AlertTriangle, ClipboardList, FileText, Radio } from 'lucide-react';

import { MarcaTiempo } from '@/components/nucleo/comunes';
import { Badge } from '@/components/ui/badge';
import type { NombreEscenario, SaludSistema } from '@/data';
import { cn } from '@/lib/utils';

interface EncabezadoSaludProps {
  salud: SaludSistema;
  /** no vive en `SaludSistema`: viene de la instantánea completa */
  escenario: NombreEscenario;
  ahora: string;
  onFiltrarPendientes: () => void;
  onVerFuentes: () => void;
  /** mientras la instantánea todavía no llegó: la tira muestra su propio skeleton */
  cargando?: boolean;
}

type TonoFrase = 'neutro' | 'atencion' | 'error';

const CLASES_TONO: Record<TonoFrase, string> = {
  neutro: 'text-foreground',
  atencion: 'text-(--salud-atencion)',
  error: 'text-(--salud-error)',
};

/** Concordancia de plural simple: "evento activo" / "eventos activos". */
function plural(n: number, singular: string, formaPlural: string) {
  return n === 1 ? singular : formaPlural;
}

interface FraseProps {
  icono: LucideIcon;
  children: ReactNode;
  tono?: TonoFrase;
  onClick?: () => void;
  etiquetaBoton?: string;
}

function Frase({ icono: Icono, children, tono = 'neutro', onClick, etiquetaBoton }: FraseProps) {
  const contenido = (
    <span className={cn('flex items-center gap-1.5 text-[13px] whitespace-nowrap', CLASES_TONO[tono])}>
      <Icono className="size-3.5 shrink-0" aria-hidden="true" />
      {children}
    </span>
  );
  if (!onClick) return contenido;
  return (
    <button type="button" onClick={onClick} aria-label={etiquetaBoton} className="-mx-1 rounded px-1 hover:bg-muted">
      {contenido}
    </button>
  );
}

function Separador() {
  return <span className="h-4 w-px shrink-0 bg-border" aria-hidden="true" />;
}

/** Tira inline de estado del sistema: frases en lenguaje llano, separadas por filetes, + el escenario activo. */
export function EncabezadoSalud({ salud, escenario, ahora, onFiltrarPendientes, onVerFuentes, cargando = false }: EncabezadoSaludProps) {
  if (cargando) {
    return (
      <div className="flex h-11 shrink-0 items-center gap-3 border-b border-border bg-card px-3">
        {Array.from({ length: 5 }, (_, i) => (
          <div key={i} className="h-4 w-20 animate-pulse rounded bg-muted" />
        ))}
      </div>
    );
  }

  return (
    <div className="flex min-h-11 shrink-0 flex-wrap items-center gap-x-3 gap-y-1 border-b border-border bg-card px-3 py-1.5">
      <Frase icono={Activity}>
        <span className="font-semibold">{salud.eventos_activos}</span> {plural(salud.eventos_activos, 'evento activo', 'eventos activos')}
      </Frase>
      <Separador />
      <Frase icono={Radio}>
        <span className="font-semibold">{salud.fuentes_online}</span> de <span className="font-semibold">{salud.fuentes_total}</span> fuentes en línea
      </Frase>
      {salud.fuentes_con_error > 0 && (
        <>
          <Separador />
          <Frase icono={AlertTriangle} tono="error" onClick={onVerFuentes} etiquetaBoton="Ver fuentes con error">
            <span className="font-semibold">{salud.fuentes_con_error}</span> {plural(salud.fuentes_con_error, 'fuente con problemas', 'fuentes con problemas')}
          </Frase>
        </>
      )}
      <Separador />
      <Frase icono={FileText}>
        <span className="font-semibold">{salud.observaciones_24h}</span> {plural(salud.observaciones_24h, 'observación en 24 h', 'observaciones en 24 h')}
      </Frase>
      <Separador />
      <Frase
        icono={ClipboardList}
        tono={salud.pendientes_revision > 0 ? 'atencion' : 'neutro'}
        onClick={onFiltrarPendientes}
        etiquetaBoton="Filtrar pendientes de revisión"
      >
        <span className="font-semibold">{salud.pendientes_revision}</span> {plural(salud.pendientes_revision, 'pendiente de revisar', 'pendientes de revisar')}
      </Frase>

      <div className="ml-auto flex shrink-0 items-center gap-2 whitespace-nowrap">
        <Badge variant="outline" className="capitalize">
          {escenario}
        </Badge>
        <span className="dato-mono text-xs whitespace-nowrap text-muted-foreground">
          actualizado <MarcaTiempo valor={ahora.startsWith('1970-') ? null : ahora} modo="relativo" />
        </span>
      </div>
    </div>
  );
}
