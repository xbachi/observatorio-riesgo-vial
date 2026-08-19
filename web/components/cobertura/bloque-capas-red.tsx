'use client';

import { AlertCircle } from 'lucide-react';
import type { ResumenCoberturaRed } from '@/lib/consultas';
import { formatearNumero, formatearPorcentaje } from '@/lib/formato';

type Capa = {
  clave: string;
  titulo: string;
  glosa: string;
  cubiertos: number;
  total: number;
  pendiente?: string;
};

export function BloqueCpasRed({ resumen, total }: { resumen: ResumenCoberturaRed; total: number }) {
  const capas: Capa[] = [
    {
      clave: 'geom',
      titulo: 'Geometría',
      glosa: 'Traza cargada',
      cubiertos: resumen.con_geom,
      total,
    },
    {
      clave: 'mojones',
      titulo: 'Mojones km',
      glosa: 'Georreferencia',
      cubiertos: resumen.con_mojones,
      total,
    },
    {
      clave: 'clima',
      titulo: 'Clima < 30 km',
      glosa: 'Muestra cercana',
      cubiertos: resumen.con_clima,
      total,
    },
    {
      clave: 'tmda',
      titulo: 'TMDA',
      glosa: 'Tránsito diario',
      cubiertos: resumen.con_tmda,
      total,
      pendiente:
        resumen.con_tmda === 0
          ? 'Ninguna fuente de TMDA ingerida aún. Hueco conocido del plan.'
          : undefined,
    },
    {
      clave: 'senal',
      titulo: 'Señal histórica',
      glosa: 'Evidencia registrada',
      cubiertos: resumen.con_senal,
      total,
    },
  ];

  return (
    <div className="card-app space-y-4 p-4">
      <div className="flex flex-col gap-1">
        <h2 className="text-sm font-semibold text-foreground">Capas de la red vial</h2>
        <p className="text-[11px] text-muted-foreground">
          Porcentaje de {formatearNumero(total)} tramos. Promedio:{' '}
          <strong>{resumen.capas_promedio.toFixed(2)}/5</strong> capas por tramo.
        </p>
      </div>

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        {capas.map((c) => (
          <TarjetaCapa key={c.clave} capa={c} />
        ))}
      </div>

      <div className="border-t border-border pt-3">
        <div className="grid gap-3 text-[11px] sm:grid-cols-2 lg:grid-cols-4">
          <MetricaCapa
            titulo="Km oficial declarado"
            valor={formatearPorcentaje((resumen.km_oficial / total) * 100)}
            detalle={`${formatearNumero(resumen.km_oficial)} tramos`}
          />
          <MetricaCapa
            titulo="Con evento < 2 km"
            valor={formatearPorcentaje((resumen.con_eventos_cerca / total) * 100)}
            detalle={`${formatearNumero(resumen.con_eventos_cerca)} tramos`}
          />
          <MetricaCapa
            titulo="Con amenaza calculada"
            valor={formatearPorcentaje((resumen.con_amenazas / total) * 100)}
            detalle={`${formatearNumero(resumen.con_amenazas)} tramos`}
          />
          <MetricaCapa
            titulo="Sin ninguna capa"
            valor={formatearPorcentaje((resumen.tramos_sin_ninguna_capa / total) * 100)}
            detalle={`${formatearNumero(resumen.tramos_sin_ninguna_capa)} a ciegas`}
          />
        </div>
      </div>
    </div>
  );
}

function TarjetaCapa({ capa }: { capa: Capa }) {
  const porcentaje = capa.total > 0 ? (capa.cubiertos / capa.total) * 100 : 0;
  const pendiente = Boolean(capa.pendiente);

  return (
    <div
      className={
        pendiente
          ? 'rounded-[var(--radio-card)] border border-[var(--sev-media)] bg-[color-mix(in_srgb,var(--sev-media)_8%,var(--card))] p-3'
          : 'rounded-[var(--radio-card)] border border-border bg-card p-3'
      }
    >
      <div className="mb-2 flex items-baseline justify-between gap-2">
        <span className="text-[11px] font-medium text-foreground">{capa.titulo}</span>
        {pendiente && (
          <span className="inline-flex items-center gap-1 rounded-full bg-[var(--sev-media)] px-2 py-1 text-[10px] font-medium text-[var(--sev-media-texto)]">
            <AlertCircle className="size-3" />
            sin fuente
          </span>
        )}
      </div>
      <p className="text-xl font-semibold text-foreground tabular-nums">
        {formatearPorcentaje(porcentaje)}
      </p>
      <div className="my-2 h-1.5 w-full overflow-hidden rounded-full bg-border">
        <div
          className={pendiente ? 'h-full bg-[var(--sev-media)]' : 'h-full bg-foreground'}
          style={{ width: `${Math.min(100, Math.max(0, porcentaje))}%` }}
        />
      </div>
      <p className="text-[10px] text-muted-foreground">
        {formatearNumero(capa.cubiertos)} de {formatearNumero(capa.total)} · {capa.glosa}
      </p>
      {capa.pendiente && <p className="mt-1 text-[10px] text-foreground">{capa.pendiente}</p>}
    </div>
  );
}

function MetricaCapa({
  titulo,
  valor,
  detalle,
}: {
  titulo: string;
  valor: string;
  detalle: string;
}) {
  return (
    <div>
      <p className="text-muted-foreground">{titulo}</p>
      <p className="font-semibold text-foreground tabular-nums">{valor}</p>
      <p className="text-muted-foreground">{detalle}</p>
    </div>
  );
}
