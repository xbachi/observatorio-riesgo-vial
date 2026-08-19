'use client';

import Link from 'next/link';

import { useFuente, useInstantanea } from '@/data';

import { CuotaApi } from './cuota-api';
import { EncabezadoFuente } from './encabezado-fuente';
import { ErroresParser } from './errores-parser';
import { HistorialCorridas } from './historial-corridas';
import { ObservacionesHoy } from './observaciones-hoy';
import { PrecisionHistorica } from './precision-historica';
import { Repetidoras } from './repetidoras';
import { UltimoDocumento } from './ultimo-documento';

interface PantallaDetalleFuenteProps {
  id: number;
}

function EsqueletoDetalle() {
  return (
    <div className="mx-auto grid h-full max-w-[1600px] grid-cols-1 gap-5 overflow-y-auto p-5 xl:grid-cols-[minmax(0,1fr)_380px]" role="status" aria-label="Cargando fuente">
      <div className="flex flex-col gap-5">
        <div className="h-40 animate-pulse rounded-[var(--radio-card)] bg-muted" />
        <div className="h-40 animate-pulse rounded-[var(--radio-card)] bg-muted" />
        <div className="h-32 animate-pulse rounded-[var(--radio-card)] bg-muted" />
        <div className="h-48 animate-pulse rounded-[var(--radio-card)] bg-muted" />
      </div>
      <div className="flex flex-col gap-5">
        <div className="h-40 animate-pulse rounded-[var(--radio-card)] bg-muted" />
        <div className="h-28 animate-pulse rounded-[var(--radio-card)] bg-muted" />
        <div className="h-32 animate-pulse rounded-[var(--radio-card)] bg-muted" />
      </div>
    </div>
  );
}

/** Pantalla C detalle: identidad/salud + corridas/errores/observaciones a la izquierda; documento/precisión/linaje a la derecha. */
export function PantallaDetalleFuente({ id }: PantallaDetalleFuenteProps) {
  const detalle = useFuente(id);
  const { ahora } = useInstantanea();

  if (detalle === undefined) {
    return <EsqueletoDetalle />;
  }

  if (detalle === null) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-3 p-6 text-center">
        <p className="text-sm font-medium text-foreground">Fuente #{id} no existe en el escenario actual</p>
        <Link href="/fuentes" className="text-xs text-muted-foreground underline-offset-2 hover:text-foreground hover:underline">
          ← Fuentes
        </Link>
      </div>
    );
  }

  const { fuente, fallos_parseo, corridas, ultimo_documento, observaciones_hoy, repetidoras, originadora } = detalle;

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto grid max-w-[1600px] grid-cols-1 gap-5 p-5 xl:grid-cols-[minmax(0,1fr)_380px]">
        <div className="animar-escalonado flex flex-col gap-5">
          <EncabezadoFuente fuente={fuente} originadora={originadora} />
          <HistorialCorridas corridas={corridas} ahora={ahora} frecuenciaMinutos={fuente.frecuencia_minutos} />
          <ErroresParser corridas={corridas} erroresParser24h={fuente.errores_parser_24h} fallosParseo={fallos_parseo} />
          <ObservacionesHoy observaciones={observaciones_hoy} />
        </div>

        <div className="animar-escalonado flex flex-col gap-5">
          <UltimoDocumento documento={ultimo_documento} />
          <CuotaApi cuota={fuente.cuota} claveFuente={fuente.clave} />
          <PrecisionHistorica precision={fuente.precision_historica} />
          <Repetidoras repetidoras={repetidoras} originadora={originadora} />
        </div>
      </div>
    </div>
  );
}
