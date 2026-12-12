import { esEnlaceWeb } from '@/lib/nucleo/normalizar';
import Link from 'next/link';
import { ExternalLink, Repeat } from 'lucide-react';

import { InsigniaSalud, MarcaTiempo } from '@/components/nucleo/comunes';
import { Badge } from '@/components/ui/badge';
import type { FuenteNucleo, Licencia } from '@/data';
import { AlcanceFuente } from './estado-datos';
import { etiqueta, formatearEn, formatearFechaHora, formatearNumero } from '@/lib/formato';
import { cn } from '@/lib/utils';

import { TituloBloque } from './titulo-bloque';

interface EncabezadoFuenteProps {
  fuente: FuenteNucleo;
  originadora: FuenteNucleo | null;
}

/** `desconocido` no es un permiso: se pinta neutro (--salud-neutra), no verde ni rojo. */
const TONO_LICENCIA: Record<Licencia, string> = {
  permitido: 'border-(--salud-sana) text-(--salud-sana)',
  prohibido: 'border-(--salud-error) text-(--salud-error)',
  requiere_autorizacion: 'border-(--salud-atencion) text-(--salud-atencion)',
  desconocido: 'border-(--salud-neutra) text-(--salud-neutra)',
};

function detalleSalud(fuente: FuenteNucleo): string | undefined {
  switch (fuente.estado_salud) {
    case 'caida':
      return fuente.ultima_clase_fallo
        ? `${etiqueta(fuente.ultima_clase_fallo)} · ${formatearNumero(fuente.fallidas_24h)} fallidas`
        : `${formatearNumero(fuente.fallidas_24h)} fallidas`;
    case 'atrasada':
      return fuente.atraso_ciclos !== null ? `×${formatearNumero(fuente.atraso_ciclos, 1)} ciclos` : undefined;
    case 'ok_sin_dato_nuevo':
      return 'corre OK, sin dato nuevo';
    case 'sin_cerrar':
      return 'corrida abierta';
    case 'pausada':
      return fuente.pausada_motivo ?? undefined;
    case 'apagada':
      return fuente.motivo_desactivacion ?? undefined;
    case 'sana':
      return undefined;
    default: {
      const _exhaustivo: never = fuente.estado_salud;
      return _exhaustivo;
    }
  }
}

/** Identidad + salud de la fuente: la `dl` separa "corrió" / "corrió OK" / "dato nuevo" — las tres fechas que distinguen el caso `OK · sin dato nuevo`. */
export function EncabezadoFuente({ fuente, originadora }: EncabezadoFuenteProps) {
  return (
    <div className="card-app animar-aparecer flex flex-col gap-4 p-5">
      <Link href="/fuentes" className="inline-flex w-fit items-center gap-1 text-[12px] text-muted-foreground hover:text-foreground hover:underline">
        ← Fuentes
      </Link>

      <div className="flex flex-col gap-1.5">
        <InsigniaSalud estado={fuente.estado_salud} detalle={detalleSalud(fuente)} />
        <div className="flex flex-wrap items-center gap-1.5">
          <h1 className="text-[20px] font-semibold text-foreground">{fuente.nombre}</h1>
          <span className="dato-mono text-[11px] text-muted-foreground">{fuente.clave}</span>
        </div>
        <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground">
          <span>{etiqueta(fuente.categoria_confianza)}</span>
          <span aria-hidden="true">·</span>
          <span>{etiqueta(fuente.metodo_ingesta)}</span>
          {fuente.url_base && esEnlaceWeb(fuente.url_base) && (
            <>
              <span aria-hidden="true">·</span>
              <a
                href={fuente.url_base}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-0.5 hover:text-foreground hover:underline"
              >
                {fuente.url_base}
                <ExternalLink className="size-3" aria-hidden="true" />
              </a>
            </>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {originadora && (
            <Link
              href={`/fuentes/${originadora.id}`}
              className="inline-flex items-center gap-1 rounded border border-border px-1.5 py-0.5 text-[11px] text-muted-foreground hover:text-foreground hover:underline"
            >
              <Repeat className="size-2.5" aria-hidden="true" />
              repite a {originadora.nombre}
            </Link>
          )}
          <Badge variant="outline" className={cn('text-[10px]', TONO_LICENCIA[fuente.reuso_comercial])}>
            reúso comercial: {etiqueta(fuente.reuso_comercial)}
          </Badge>
          <Badge variant="outline" className={cn('text-[10px]', TONO_LICENCIA[fuente.redistribucion])}>
            redistribución: {etiqueta(fuente.redistribucion)}
          </Badge>
          {fuente.requiere_atribucion && (
            <Badge variant="outline" className="text-[10px]">
              requiere atribución
            </Badge>
          )}
        </div>
      </div>

      <AlcanceFuente fuente={fuente} />
      <TituloBloque>Frecuencia y estado</TituloBloque>
      <dl className="dato-mono grid grid-cols-2 gap-x-4 gap-y-3 rounded-[var(--radio-control)] bg-muted/40 p-3 text-[12px] sm:grid-cols-3">
        <div className="flex flex-col gap-0.5">
          <dt className="text-[11px] font-normal text-muted-foreground">Frecuencia</dt>
          <dd>{fuente.frecuencia_minutos > 0 ? `${formatearNumero(fuente.frecuencia_minutos)} min` : 'no programada'}</dd>
        </div>
        <div className="flex flex-col gap-0.5">
          <dt className="text-[11px] font-normal text-muted-foreground">Corrió</dt>
          <dd>
            <MarcaTiempo valor={fuente.ultima_corrida} modo="relativo" vacio="nunca" />
          </dd>
        </div>
        <div className="flex flex-col gap-0.5">
          <dt className="text-[11px] font-normal text-muted-foreground">Corrió OK</dt>
          <dd>
            <MarcaTiempo valor={fuente.ultima_corrida_ok} modo="relativo" vacio="nunca" />
          </dd>
        </div>
        <div className="flex flex-col gap-0.5">
          <dt className="text-[11px] font-normal text-muted-foreground">Dato nuevo</dt>
          <dd className={cn(fuente.estado_salud === 'ok_sin_dato_nuevo' && 'font-semibold text-(--salud-atencion)')}>
            <MarcaTiempo valor={fuente.ultimo_dato_nuevo_en} modo="relativo" vacio="nunca" />
          </dd>
        </div>
        <div className="flex flex-col gap-0.5">
          <dt className="text-[11px] font-normal text-muted-foreground">Atraso</dt>
          <dd>
            {fuente.atraso_min !== null
              ? `${formatearNumero(fuente.atraso_min)} min${fuente.atraso_ciclos !== null ? ` · ×${formatearNumero(fuente.atraso_ciclos, 1)}` : ''}`
              : '—'}
          </dd>
        </div>
        <div className="flex flex-col gap-0.5">
          <dt className="text-[11px] font-normal text-muted-foreground">Corridas 24 h</dt>
          <dd>
            {formatearNumero(fuente.corridas_24h)} · {formatearNumero(fuente.fallidas_24h)} fallidas
            {fuente.corridas_sin_cerrar > 0 ? ` · ${formatearNumero(fuente.corridas_sin_cerrar)} sin cerrar` : ''}
          </dd>
        </div>
        {fuente.pausada_hasta && (
          <div className="col-span-2 flex flex-col gap-0.5 sm:col-span-3">
            <dt className="text-[11px] font-normal text-muted-foreground">Pausada hasta</dt>
            <dd>
              {/* `pausada_hasta` es un límite a futuro: MarcaTiempo usa `formatearHace` (pasado) y diría "recién" para una fecha que no llegó. */}
              <time dateTime={fuente.pausada_hasta}>
                {formatearFechaHora(fuente.pausada_hasta)} ({formatearEn(fuente.pausada_hasta)})
              </time>
              {fuente.pausada_motivo ? ` — ${fuente.pausada_motivo}` : ''}
            </dd>
          </div>
        )}
        {!fuente.activa && (
          <div className="col-span-2 flex flex-col gap-0.5 sm:col-span-3">
            <dt className="text-[11px] font-normal text-muted-foreground">Apagada</dt>
            <dd>{fuente.motivo_desactivacion ?? '—'}</dd>
          </div>
        )}
      </dl>
    </div>
  );
}
