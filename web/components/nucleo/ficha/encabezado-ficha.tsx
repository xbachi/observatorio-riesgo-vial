import Link from 'next/link';
import { ArrowLeft } from 'lucide-react';

import { IconoFenomeno, InsigniaSeveridad, InsigniaSituacion, MarcaTiempo, SimboloSituacion } from '@/components/nucleo/comunes';
import type { EventoNucleo } from '@/data';
import { ETIQUETA_CATEGORIA, ETIQUETA_SUBCATEGORIA } from '@/data';
import { etiqueta, formatearConfianza, formatearEn, formatearKm } from '@/lib/formato';

interface EncabezadoFichaProps {
  evento: EventoNucleo;
}

/** Barra superior de la ficha: identidad del evento + resumen de confianza/fuentes/tiempos. */
export function EncabezadoFicha({ evento }: EncabezadoFichaProps) {
  const ubicacion = evento.ruta ? `${evento.ruta} · ${formatearKm(evento.km_desde, evento.km_hasta)}` : (evento.localidad ?? '—');
  const motivoCorto = evento.notas_revision ?? evento.resumen;

  return (
    <div className="flex flex-col gap-3 rounded-lg border border-border bg-card p-3 shadow-[var(--sombra-flotante)]">
      <Link href={`/nucleo?seleccionado=${evento.id}`} className="inline-flex w-fit items-center gap-1 text-[12px] text-muted-foreground hover:text-foreground hover:underline">
        <ArrowLeft className="size-3.5" aria-hidden="true" />
        Mapa
      </Link>

      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-start gap-2">
          <SimboloSituacion situacion={evento.situacion} severidad={evento.severidad} tamano={28} />
          <div className="flex flex-col gap-1.5">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-[15px] font-semibold text-foreground">
                {etiqueta(evento.tipo)} · {ubicacion}
              </span>
              <span className="dato-mono text-[11px] text-muted-foreground">#{evento.id}</span>
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              <InsigniaSituacion situacion={evento.situacion} severidad={evento.severidad} />
              <InsigniaSeveridad severidad={evento.severidad} />
              <span className="inline-flex items-center gap-1 text-[11px] text-muted-foreground">
                <IconoFenomeno fenomeno={evento.fenomeno} categoria={evento.categoria} tamano={14} />
                {ETIQUETA_CATEGORIA[evento.categoria]} · {ETIQUETA_SUBCATEGORIA[evento.subcategoria]}
              </span>
            </div>
          </div>
        </div>

        <dl className="dato-mono grid grid-cols-[auto_1fr] gap-x-2 gap-y-0.5 text-right text-[11px]">
          <dt className="text-muted-foreground">Confianza</dt>
          <dd>{formatearConfianza(evento.confianza)}</dd>
          <dt className="text-muted-foreground">Linajes indep.</dt>
          <dd title={evento.cantidad_fuentes === 1 ? 'una sola fuente independiente; las repeticiones no suman' : undefined}>{evento.cantidad_fuentes}</dd>
          <dt className="text-muted-foreground">Naturaleza</dt>
          <dd>{etiqueta(evento.naturaleza_ventana)}</dd>
          <dt className="text-muted-foreground">Primera vez visto</dt>
          <dd>
            <MarcaTiempo valor={evento.primera_vez_visto} modo="relativo" />
          </dd>
          <dt className="text-muted-foreground">Actualizado</dt>
          <dd>
            <MarcaTiempo valor={evento.ultima_actualizacion} modo="relativo" />
          </dd>
        </dl>
      </div>

      {evento.situacion === 'PRONOSTICADO' && <p className="text-[12px] text-muted-foreground">Empieza {formatearEn(evento.ocurrido_desde)}.</p>}
      {(evento.situacion === 'VENCIDO' || evento.situacion === 'REVOCADO') && motivoCorto && <p className="text-[12px] text-muted-foreground">{motivoCorto}</p>}
    </div>
  );
}
