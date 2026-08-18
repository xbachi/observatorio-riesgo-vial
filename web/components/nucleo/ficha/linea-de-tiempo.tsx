import type { LucideIcon } from 'lucide-react';
import { ArrowUpDown, BadgeCheck, Eye, Expand, History, Plus, RefreshCw, Users } from 'lucide-react';

import { InsigniaSeveridad, MarcaTiempo } from '@/components/nucleo/comunes';
import type { ClaseHito, FuenteNucleo, HitoEvento, Severidad } from '@/data';
import { SEVERIDADES } from '@/data';
import { etiqueta } from '@/lib/formato';

import { TituloBloque } from './titulo-bloque';

const ICONO_POR_CLASE: Record<ClaseHito, LucideIcon> = {
  primera_observacion: Eye,
  segunda_fuente: Users,
  creacion: Plus,
  confirmacion: BadgeCheck,
  cambio_severidad: ArrowUpDown,
  cambio_estado: RefreshCw,
  extension_geografica: Expand,
  revision: History,
};

function esSeveridad(valor: string | null): valor is Severidad {
  return valor !== null && (SEVERIDADES as readonly string[]).includes(valor);
}

interface LineaDeTiempoProps {
  hitos: HitoEvento[];
  fuentes: FuenteNucleo[];
}

/** Timeline de evolución del evento: un nodo por hito, ordenado cronológicamente. */
export function LineaDeTiempo({ hitos, fuentes }: LineaDeTiempoProps) {
  const fuentePorClave = new Map(fuentes.map((f) => [f.clave, f]));
  const ordenados = [...hitos].sort((a, b) => a.en.localeCompare(b.en));

  return (
    <div className="flex flex-col gap-2 rounded-lg border border-border bg-card p-3">
      <TituloBloque>Evolución</TituloBloque>
      {ordenados.length === 0 ? (
        <p className="text-[12px] text-muted-foreground">Sin hitos registrados.</p>
      ) : (
        <ol className="flex flex-col gap-3">
          {ordenados.map((h) => {
            const Icono = ICONO_POR_CLASE[h.clase];
            const fuente = h.fuente_clave ? fuentePorClave.get(h.fuente_clave) : undefined;
            return (
              <li key={h.id} className="relative flex flex-col gap-1 border-l border-border pl-4">
                <Icono className="absolute -left-[7px] top-0 size-3.5 rounded-full bg-card text-muted-foreground" aria-hidden="true" />
                <span className="text-[13px] text-foreground">{h.titulo}</span>
                {h.detalle && <span className="text-[11px] text-muted-foreground">{h.detalle}</span>}
                {h.clase === 'cambio_severidad' && esSeveridad(h.antes) && esSeveridad(h.despues) && (
                  <span className="flex items-center gap-1.5">
                    <InsigniaSeveridad severidad={h.antes} compacta />
                    <span className="text-[11px] text-muted-foreground">→</span>
                    <InsigniaSeveridad severidad={h.despues} compacta />
                  </span>
                )}
                {h.clase === 'cambio_estado' && (
                  <span className="text-[11px] text-muted-foreground">
                    {etiqueta(h.antes)} → {etiqueta(h.despues)}
                  </span>
                )}
                <span className="flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground">
                  {fuente && <span className="dato-mono">{fuente.nombre}</span>}
                  <MarcaTiempo valor={h.en} modo="ambos" />
                </span>
              </li>
            );
          })}
        </ol>
      )}
    </div>
  );
}
