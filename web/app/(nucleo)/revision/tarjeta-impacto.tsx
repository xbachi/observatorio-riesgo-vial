'use client';

import { useState } from 'react';
import { BotonMultiEstado } from '@/components/ui/boton-multiestado';
import { useAvisos } from '@/components/ui/avisos';
import { Textarea } from '@/components/ui/textarea';
import { MarcaTiempo } from '@/components/nucleo/comunes';
import { guardarConsecuencia } from '@/app/(nucleo)/revision/acciones';
import {
  AYUDA_CONSECUENCIA,
  CLASES_CONSECUENCIA,
  CONSECUENCIAS,
  ETIQUETA_CONSECUENCIA,
  etiquetaConsecuencia,
  etiquetaFenomeno,
  type Consecuencia,
} from '@/app/(nucleo)/revision/consecuencias';
import type { CasoImpacto } from '@/lib/consultas';
import { etiqueta, formatearFechaHora } from '@/lib/formato';

function formatearMagnitud(magnitud: number | null, unidad: string | null) {
  if (magnitud === null || magnitud === undefined) return 'sin dato';
  const redondeada = Math.abs(magnitud) >= 100 ? Math.round(magnitud) : magnitud;
  return `${redondeada}${unidad ? ` ${unidad}` : ''}`;
}

export function TarjetaImpacto({ caso }: { caso: CasoImpacto }) {
  const [notas, setNotas] = useState('');
  const [error, setError] = useState<string | null>(null);
  const { avisar } = useAvisos();

  async function decidir(consecuencia: Consecuencia) {
    setError(null);
    try {
      await guardarConsecuencia(caso.hecho_id, consecuencia, notas);
      avisar({
        estado: 'INFO',
        clave: `impacto-${caso.hecho_id}`,
        titulo: `Consecuencia firmada: ${ETIQUETA_CONSECUENCIA[consecuencia]}`,
        detalle: 'Es la fila del catálogo que no se puede recuperar después.',
      });
    } catch (e) {
      const mensaje = e instanceof Error ? e.message : 'No se pudo guardar';
      setError(mensaje);
      avisar({
        estado: 'WARNING',
        clave: `impacto-error-${caso.hecho_id}`,
        titulo: 'No se firmó la consecuencia',
        detalle: mensaje,
      });
      throw e;
    }
  }

  const derivada = caso.consecuencia as Consecuencia;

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
          {caso.alertado ? (
            <>
              Alerta
              {caso.prob_alerta !== null ? ` · ${caso.prob_alerta.toFixed(2)}` : ''}
            </>
          ) : (
            'Muestra'
          )}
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
          {caso.tramos} tramo{caso.tramos === 1 ? '' : 's'} · {caso.filas} fila{caso.filas === 1 ? '' : 's'}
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

      {/* Derivada automáticamente */}
      <p className="text-[11px] text-muted-foreground">
        Derivado del tipo:
        <span className="ml-1 font-medium text-foreground">{etiquetaConsecuencia(derivada)}</span>
        — es lo que dijo la fuente, no lo que pasó.
      </p>

      {/* Notas */}
      <Textarea
        value={notas}
        onChange={(e) => setNotas(e.target.value)}
        placeholder="Nota (opcional): cómo se verificó"
        rows={2}
        className="text-xs"
      />

      {/* Error */}
      {error && <p className="text-xs text-(--sev-critica)">{error}</p>}

      {/* Botonera de consecuencias */}
      <div className="flex flex-wrap gap-1.5">
        {CONSECUENCIAS.map((c) => (
          <BotonMultiEstado
            key={c}
            tamano="sm"
            etiqueta={ETIQUETA_CONSECUENCIA[c]}
            titulo={AYUDA_CONSECUENCIA[c]}
            etiquetaCargando="Firmando…"
            etiquetaHecho="Firmado"
            etiquetaError="No se firmó"
            clasesListo={`border-0 ${CLASES_CONSECUENCIA[c]} ${c === derivada ? 'ring-1 ring-foreground ring-offset-1' : ''}`}
            onAccion={() => decidir(c)}
          />
        ))}
      </div>
    </div>
  );
}
