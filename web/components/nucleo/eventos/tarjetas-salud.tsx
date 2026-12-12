'use client';

import Link from 'next/link';
import type { LucideIcon } from 'lucide-react';
import type { ReactNode } from 'react';
import { Activity, AlertTriangle, ClipboardList, FileText, Radio } from 'lucide-react';

import { MarcaTiempo } from '@/components/nucleo/comunes';
import { Badge } from '@/components/ui/badge';
import { USA_MOCK } from '@/data';
import type { NombreEscenario, SaludSistema } from '@/data';
import { cn } from '@/lib/utils';

interface TarjetasSaludProps {
  salud: SaludSistema;
  /** no vive en `SaludSistema`: viene de la instantánea completa */
  escenario: NombreEscenario;
  ahora: string;
  /** "N partes vigentes": vuelve al estado base de filtros */
  onLimpiarFiltros: () => void;
  /** "N pendientes de revisar": el filtro rápido que ya existe */
  onFiltrarPendientes: () => void;
  /** "N observaciones en 24 h": enciende la capa conceptual "Observaciones" del mapa */
  onActivarObservaciones: () => void;
  /** mientras la instantánea todavía no llegó: la tira muestra su propio skeleton */
  cargando?: boolean;
}

type Tono = 'neutro' | 'atencion' | 'error';

const CLASE_TONO: Record<Tono, string> = {
  neutro: 'text-foreground',
  atencion: 'text-(--salud-atencion)',
  error: 'text-(--salud-error)',
};

/** Concordancia de plural simple: "parte vigente" / "partes vigentes". */
function plural(n: number, singular: string, formaPlural: string) {
  return n === 1 ? singular : formaPlural;
}

const CLASE_TARJETA = 'card-app card-app-interactiva flex min-w-28 shrink-0 flex-col gap-1 px-3 py-2 text-left';
/** Métrica en cero: control deshabilitado, no lleva a una pantalla vacía. */
const CLASE_TARJETA_DESHABILITADA = 'pointer-events-none opacity-60';

interface ContenidoMetricaProps {
  icono: LucideIcon;
  valor: number;
  etiqueta: ReactNode;
  tono: Tono;
}

function ContenidoMetrica({ icono: Icono, valor, etiqueta, tono }: ContenidoMetricaProps) {
  return (
    <>
      <Icono className={cn('size-4 shrink-0', tono === 'neutro' ? 'text-muted-foreground' : CLASE_TONO[tono])} aria-hidden="true" />
      <span key={valor} className={cn('animar-aparecer dato-mono text-xl leading-none font-semibold', CLASE_TONO[tono])}>
        {valor}
      </span>
      <span className="truncate text-[11px] text-muted-foreground">{etiqueta}</span>
    </>
  );
}

interface TarjetaMetricaBotonProps extends ContenidoMetricaProps {
  onClick: () => void;
  etiquetaBoton: string;
  deshabilitada?: boolean;
}

/** Tarjeta-métrica clicable que actúa sobre esta misma pantalla (filtros, capas del mapa). */
function TarjetaMetricaBoton({ onClick, etiquetaBoton, deshabilitada = false, ...contenido }: TarjetaMetricaBotonProps) {
  return (
    <button
      type="button"
      onClick={deshabilitada ? undefined : onClick}
      aria-label={etiquetaBoton}
      aria-disabled={deshabilitada || undefined}
      className={cn(CLASE_TARJETA, deshabilitada && CLASE_TARJETA_DESHABILITADA)}
    >
      <ContenidoMetrica {...contenido} />
    </button>
  );
}

interface TarjetaMetricaEnlaceProps extends ContenidoMetricaProps {
  href: string;
  etiquetaBoton: string;
  deshabilitada?: boolean;
}

/** Tarjeta-métrica clicable que navega a otra pantalla. */
function TarjetaMetricaEnlace({ href, etiquetaBoton, deshabilitada = false, ...contenido }: TarjetaMetricaEnlaceProps) {
  return (
    <Link
      href={href}
      aria-label={etiquetaBoton}
      aria-disabled={deshabilitada || undefined}
      onClick={(e) => {
        if (deshabilitada) e.preventDefault();
      }}
      className={cn(CLASE_TARJETA, deshabilitada && CLASE_TARJETA_DESHABILITADA)}
    >
      <ContenidoMetrica {...contenido} />
    </Link>
  );
}

/** Fila de tarjetas-métrica: estado del sistema en lenguaje llano + el escenario activo. Cada tarjeta es un control real. */
export function TarjetasSalud({ salud, escenario, ahora, onLimpiarFiltros, onFiltrarPendientes, onActivarObservaciones, cargando = false }: TarjetasSaludProps) {
  if (cargando) {
    return (
      <div className="flex shrink-0 items-stretch gap-2 overflow-x-auto">
        {Array.from({ length: 5 }, (_, i) => (
          <div key={i} className="card-app h-16 w-28 shrink-0 animate-pulse" />
        ))}
      </div>
    );
  }

  return (
    <div className="animar-escalonado flex shrink-0 items-stretch gap-2 overflow-x-auto [@media(max-height:500px)]:hidden">
      <TarjetaMetricaBoton
        icono={Activity}
        valor={salud.eventos_activos}
        etiqueta={plural(salud.eventos_activos, 'parte vigente', 'partes vigentes')}
        tono="neutro"
        onClick={onLimpiarFiltros}
        etiquetaBoton="Limpiar filtros y ver todos los partes vigentes"
        deshabilitada={salud.eventos_activos === 0}
      />
      <TarjetaMetricaEnlace
        icono={Radio}
        valor={salud.fuentes_online}
        etiqueta={salud.fuentes_total ? `de ${salud.fuentes_total} fuentes al día` : 'fuentes habilitadas'}
        tono="neutro"
        href="/fuentes"
        etiquetaBoton="Ver fuentes"
      />
      {salud.fuentes_con_error > 0 && (
        <TarjetaMetricaEnlace
          icono={AlertTriangle}
          valor={salud.fuentes_con_error}
          etiqueta={plural(salud.fuentes_con_error, 'fuente con problemas', 'fuentes con problemas')}
          tono="error"
          href="/fuentes?estado=problema"
          etiquetaBoton="Ver fuentes con problemas"
        />
      )}
      {USA_MOCK ? <TarjetaMetricaBoton
        icono={FileText}
        valor={salud.observaciones_24h}
        etiqueta={plural(salud.observaciones_24h, 'observación en 24 h', 'observaciones en 24 h')}
        tono="neutro"
        onClick={onActivarObservaciones}
        etiquetaBoton="Mostrar la capa de observaciones en el mapa"
        deshabilitada={salud.observaciones_24h === 0}
      /> : <TarjetaMetricaEnlace icono={FileText} valor={salud.observaciones_24h}
        etiqueta={plural(salud.observaciones_24h, 'observación en 24 h', 'observaciones en 24 h')}
        tono="neutro" href="/fuentes" etiquetaBoton="Consultar las observaciones por fuente" />}
      <TarjetaMetricaBoton
        icono={ClipboardList}
        valor={salud.pendientes_revision}
        etiqueta={plural(salud.pendientes_revision, 'pendiente de revisar', 'pendientes de revisar')}
        tono={salud.pendientes_revision > 0 ? 'atencion' : 'neutro'}
        onClick={onFiltrarPendientes}
        etiquetaBoton="Filtrar pendientes de revisión"
        deshabilitada={salud.pendientes_revision === 0}
      />

      <div className="ml-auto flex shrink-0 items-center gap-2 self-center pl-1 whitespace-nowrap">
        {/* El nombre del escenario sólo significa algo con fixtures; con datos
            reales el único escenario es el mundo. */}
        {USA_MOCK && (
          <Badge variant="outline" className="capitalize">
            {escenario}
          </Badge>
        )}
        <span className="dato-mono text-xs whitespace-nowrap text-muted-foreground">
          actualizado <MarcaTiempo valor={ahora.startsWith('1970-') ? null : ahora} modo="relativo" />
        </span>
      </div>
    </div>
  );
}
