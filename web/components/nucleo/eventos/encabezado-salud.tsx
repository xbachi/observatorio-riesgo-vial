'use client';

import type { ReactNode } from 'react';
import { Activity, AlertTriangle, ClipboardList, FileText, Radio } from 'lucide-react';

import { DatoMono, MarcaTiempo } from '@/components/nucleo/comunes';
import { Badge } from '@/components/ui/badge';
import type { NombreEscenario, SaludSistema } from '@/data';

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

function BotonDato({ onClick, etiqueta, children }: { onClick?: () => void; etiqueta: string; children: ReactNode }) {
  if (!onClick) return <>{children}</>;
  return (
    <button type="button" onClick={onClick} aria-label={etiqueta} className="-mx-1 rounded px-1 hover:bg-muted">
      {children}
    </button>
  );
}

function Separador() {
  return <span className="h-4 w-px shrink-0 bg-border" aria-hidden="true" />;
}

/** Tira inline de estado del sistema: 5 datos separados por filetes + el escenario activo. */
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
    <div className="flex h-11 shrink-0 items-center gap-3 border-b border-border bg-card px-3">
      <DatoMono variante="linea" etiqueta="Eventos activos" valor={salud.eventos_activos} icono={Activity} />
      <Separador />
      <DatoMono variante="linea" etiqueta="Fuentes online" valor={`${salud.fuentes_online}/${salud.fuentes_total}`} icono={Radio} />
      <Separador />
      <BotonDato onClick={salud.fuentes_con_error > 0 ? onVerFuentes : undefined} etiqueta="Ver fuentes con error">
        <DatoMono
          variante="linea"
          etiqueta="Fuentes con error"
          valor={salud.fuentes_con_error}
          icono={AlertTriangle}
          tono={salud.fuentes_con_error > 0 ? 'error' : 'neutro'}
        />
      </BotonDato>
      <Separador />
      <DatoMono variante="linea" etiqueta="Observaciones 24 h" valor={salud.observaciones_24h} icono={FileText} />
      <Separador />
      <BotonDato onClick={onFiltrarPendientes} etiqueta="Filtrar pendientes de revisión">
        <DatoMono
          variante="linea"
          etiqueta="Pendientes"
          valor={salud.pendientes_revision}
          icono={ClipboardList}
          tono={salud.pendientes_revision > 0 ? 'atencion' : 'neutro'}
        />
      </BotonDato>

      <div className="ml-auto flex shrink-0 items-center gap-2 whitespace-nowrap">
        <Badge variant="outline" className="capitalize">
          {escenario}
        </Badge>
        <MarcaTiempo valor={ahora.startsWith('1970-') ? null : ahora} modo="relativo" className="dato-mono text-xs whitespace-nowrap text-muted-foreground" />
      </div>
    </div>
  );
}
