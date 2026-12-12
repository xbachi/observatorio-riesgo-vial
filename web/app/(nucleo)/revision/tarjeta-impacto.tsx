'use client';

import Link from 'next/link';
import { Dictamen } from '@/components/seguimiento/dictamen';
import { MarcaTiempo } from '@/components/nucleo/comunes';
import { etiquetaConsecuencia, etiquetaFenomeno } from './consecuencias';
import type { CasoImpacto } from '@/lib/consultas';
import { etiqueta, formatearFechaHora, formatearKm } from '@/lib/formato';

function formatearMagnitud(magnitud: number | null, unidad: string | null) {
  if (magnitud === null || magnitud === undefined) return 'sin dato';
  const redondeada = Math.abs(magnitud) >= 100 ? Math.round(magnitud) : magnitud;
  return `${redondeada}${unidad ? ` ${unidad}` : ''}`;
}

export function TarjetaImpacto({ caso }: { caso: CasoImpacto }) {
  return (
    <div className="card-app flex flex-col gap-3 p-3">
      {/* Encabezado compacto */}
      <div className="flex flex-wrap items-start gap-2">
        {/* Alerta vs Muestra */}
        <div
          className="rounded px-1.5 py-0.5 text-xs font-medium"
          style={{
            backgroundColor: caso.alertado ? 'var(--sev-critica)' : 'var(--sev-desconocida)',
            color: caso.alertado ? 'var(--sev-critica-texto)' : 'var(--sev-desconocida-texto)',
          }}
        >
          {caso.alertado ? 'Con alerta' : 'Muestra sin alerta'}
        </div>

        {/* Severidad */}
        <div
          className="rounded px-1.5 py-0.5 text-xs font-medium"
          style={{
            backgroundColor: `var(--sev-${caso.severidad})`,
            color: `var(--sev-${caso.severidad}-texto)`,
          }}
        >
          {etiqueta(caso.severidad)}
        </div>

        {/* Tipo y ubicación */}
        <div className="flex-1">
          <p className="text-sm font-medium text-foreground">
            {etiqueta(caso.tipo)} · <span className="text-muted-foreground">{caso.rutas_tramo.length > 0 ? caso.rutas_tramo.join(', ') : caso.ruta ?? 'sin ruta'}</span>
          </p>
          <p className="text-[11px] text-muted-foreground">#{caso.hecho_id}</p>
        </div>
      </div>

      {/* Resumen */}
      {caso.resumen && <p className="text-xs leading-snug text-foreground">{caso.resumen}</p>}

      {/* Ventana y cobertura */}
      <dl className="dato-mono text-[11px] grid grid-cols-2 gap-x-2 gap-y-1">
        <dt className="text-muted-foreground">Ventana</dt>
        <dd className="text-foreground">
          {/* `MarcaTiempo` toma ISO: estos vienen como `Date` de postgres.js. */}
          <MarcaTiempo valor={caso.desde.toISOString()} modo="relativo" /> →{' '}
          <MarcaTiempo valor={caso.hasta.toISOString()} modo="relativo" />
        </dd>
        <dt className="text-muted-foreground">Cobertura</dt>
        <dd className="text-foreground">
          {caso.provincia ? `${caso.provincia} · ` : ''}
          {caso.km_oficial === false ? '≈ ' : ''}{formatearKm(caso.km_desde,caso.km_hasta)} · tramo #{caso.tramo_id}
        </dd>
      </dl>

      {/* Magnitudes medidas */}
      {caso.magnitudes.length > 0 && (
        <div className="flex flex-col gap-1.5">
          <p className="text-[11px] font-medium text-muted-foreground">Qué se midió en ese tramo y ventana</p>
          <div className="flex flex-wrap gap-1">
            {caso.magnitudes.map((m) => (
              <div
                key={m.fenomeno}
                className="rounded border px-2 py-1 text-[11px]"
                style={{
                  borderColor: m.fenomeno === 'sin_medicion' ? 'var(--border)' : 'var(--border)',
                  backgroundColor: m.fenomeno === 'sin_medicion' ? 'var(--muted)' : 'var(--card)',
                }}
              >
                <span className="text-muted-foreground">{etiquetaFenomeno(m.fenomeno)}</span> <span className="font-medium">{formatearMagnitud(m.magnitud, m.unidad)}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      <p className="op-referencia">
        Período del hecho · {formatearFechaHora(caso.desde)} a {formatearFechaHora(caso.hasta)} ART
      </p>
      <Link prefetch={false} className="op-link" href={`/eventos/${caso.hecho_id}`}>
        Consultar parte #{caso.hecho_id} y fuentes
      </Link>
      <details className="op-desglose">
        <summary>Clasificación automática del parte</summary>
        <p>{etiquetaConsecuencia(caso.consecuencia)} · Requiere verificación en ruta.</p>
      </details>
      <Dictamen clase="impacto" id={caso.hecho_id} tramo={caso.tramo_id} version={caso.version}/>
    </div>
  );
}
