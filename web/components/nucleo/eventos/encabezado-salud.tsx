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
}

function BotonDato({ onClick, etiqueta, children }: { onClick?: () => void; etiqueta: string; children: ReactNode }) {
  if (!onClick) return <>{children}</>;
  return (
    <button type="button" onClick={onClick} aria-label={etiqueta} className="rounded-lg text-left transition-opacity hover:opacity-80">
      {children}
    </button>
  );
}

/** Fila densa de estado del sistema: 5 datos + el escenario activo. */
export function EncabezadoSalud({ salud, escenario, ahora, onFiltrarPendientes, onVerFuentes }: EncabezadoSaludProps) {
  return (
    <div className="flex h-11 shrink-0 items-center gap-2 border-b border-border bg-card px-3">
      <DatoMono etiqueta="Eventos activos" valor={salud.eventos_activos} icono={Activity} />
      <DatoMono etiqueta="Fuentes online" valor={`${salud.fuentes_online}/${salud.fuentes_total}`} icono={Radio} />
      <BotonDato onClick={salud.fuentes_con_error > 0 ? onVerFuentes : undefined} etiqueta="Ver fuentes con error">
        <DatoMono etiqueta="Fuentes con error" valor={salud.fuentes_con_error} icono={AlertTriangle} tono={salud.fuentes_con_error > 0 ? 'error' : 'neutro'} />
      </BotonDato>
      <DatoMono etiqueta="Observaciones 24 h" valor={salud.observaciones_24h} icono={FileText} />
      <BotonDato onClick={onFiltrarPendientes} etiqueta="Filtrar pendientes de revisión">
        <DatoMono etiqueta="Pendientes" valor={salud.pendientes_revision} icono={ClipboardList} tono={salud.pendientes_revision > 0 ? 'atencion' : 'neutro'} />
      </BotonDato>

      <div className="ml-auto flex items-center gap-2">
        <Badge variant="outline" className="capitalize">
          {escenario}
        </Badge>
        <MarcaTiempo valor={ahora.startsWith("1970-") ? null : ahora} modo="ambos" className="dato-mono text-xs text-muted-foreground" />
      </div>
    </div>
  );
}
