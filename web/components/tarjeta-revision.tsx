'use client';

import { useState } from 'react';
import Link from 'next/link';
import { BotonMultiEstado } from '@/components/ui/boton-multiestado';
import { useAvisos } from '@/components/ui/avisos';
import { Textarea } from '@/components/ui/textarea';
import { InsigniaSeveridad, MarcaTiempo } from '@/components/nucleo/comunes';
import { guardarVeredicto, type Veredicto } from '@/app/(nucleo)/revision/acciones';
import type { FilaEvento, ObservacionConEvento } from '@/lib/consultas';
import { etiqueta, formatearKm } from '@/lib/formato';

export function TarjetaRevision({
  evento,
  observaciones,
}: {
  evento: FilaEvento;
  observaciones: ObservacionConEvento[];
}) {
  const [notas, setNotas] = useState('');
  const [error, setError] = useState<string | null>(null);
  const { avisar } = useAvisos();

  async function decidir(veredicto: Veredicto) {
    setError(null);
    try {
      await guardarVeredicto(evento.id, veredicto, notas);
      avisar({
        estado: 'INFO',
        clave: `veredicto-${evento.id}`,
        titulo: `Evento #${evento.id} marcado ${etiqueta(veredicto)}`,
        detalle: 'Queda como verdad de campo para la calibración.',
      });
    } catch (e) {
      const mensaje = e instanceof Error ? e.message : 'No se pudo guardar';
      setError(mensaje);
      avisar({
        estado: 'WARNING',
        clave: `veredicto-error-${evento.id}`,
        titulo: `No se guardó el veredicto de #${evento.id}`,
        detalle: mensaje,
      });
      throw e;
    }
  }

  const severidadDelEvento = (['baja', 'media', 'alta', 'critica'] as const).find(
    (s) => s === evento.severidad,
  ) ?? null;

  return (
    <div className="card-app flex flex-col gap-3 p-3">
      {/* Encabezado compacto */}
      <div className="flex flex-wrap items-start gap-2">
        {/* `lib/consultas` devuelve `severidad` como `string`; la insignia del
            núcleo espera el enum. Se estrecha acá y lo que no encaje va sin
            insignia, que es más honesto que pintarlo con una severidad
            inventada. */}
        <InsigniaSeveridad severidad={severidadDelEvento} />
        <div className="flex-1 text-sm">
          <p className="font-medium text-foreground">
            {etiqueta(evento.tipo)} · <span className="text-muted-foreground">{evento.ruta ?? 'sin ruta'}</span> {formatearKm(evento.km_desde, evento.km_hasta)}
          </p>
          <p className="text-[11px] text-muted-foreground">#{evento.id}</p>
        </div>
      </div>

      {/* Resumen */}
      {evento.resumen && <p className="text-xs leading-snug text-foreground">{evento.resumen}</p>}

      {/* Datos clave */}
      <dl className="dato-mono text-[11px] grid grid-cols-2 gap-x-2 gap-y-1">
        <dt className="text-muted-foreground">Confianza</dt>
        <dd className="text-foreground">{Math.round(Math.max(0, Math.min(1, evento.confianza)) * 100)}%</dd>
        <dt className="text-muted-foreground">Fuentes</dt>
        <dd className="text-foreground">{evento.cantidad_fuentes}</dd>
        <dt className="text-muted-foreground">Provincia</dt>
        <dd className="text-foreground">{evento.provincia ?? '—'}</dd>
        <dt className="text-muted-foreground">Primera vez</dt>
        <dd className="text-foreground">
          <MarcaTiempo valor={evento.primera_vez_visto.toISOString()} modo="relativo" />
        </dd>
      </dl>

      {/* Observaciones */}
      {observaciones.length > 0 && (
        <div className="flex flex-col gap-1.5">
          <p className="text-[11px] font-medium text-muted-foreground">Observaciones ({observaciones.length})</p>
          <ul className="flex flex-col gap-1">
            {observaciones.map((o) => (
              <li key={o.id} className="flex items-start gap-2 rounded border border-border bg-muted p-2">
                <div className="min-w-0 flex-1">
                  <p className="text-xs font-medium text-foreground">{o.fuente_nombre ?? 'Fuente desconocida'}</p>
                  <p className="text-[11px] text-muted-foreground">
                    {etiqueta(o.extraido_por)}{o.modelo_llm ? ` · ${o.modelo_llm}` : ''} · <MarcaTiempo valor={o.creado_en.toISOString()} modo="relativo" />
                  </p>
                  <p className="mt-1 text-xs text-foreground">{o.descripcion_original}</p>
                </div>
                {o.raw_document_id ? (
                  <Link href={`/documentos/${o.raw_document_id}`} className="shrink-0 text-[11px] text-muted-foreground hover:text-foreground hover:underline">
                    ver
                  </Link>
                ) : null}
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Notas */}
      <Textarea
        value={notas}
        onChange={(e) => setNotas(e.target.value)}
        placeholder="Notas de revisión (opcional)"
        rows={2}
        className="text-xs"
      />

      {/* Error */}
      {error && <p className="text-xs text-(--sev-critica)">{error}</p>}

      {/* Botonera: confirmar vs descartar */}
      <div className="flex flex-wrap gap-1.5">
        <BotonMultiEstado
          tamano="sm"
          etiqueta="Correcto"
          etiquetaCargando="Guardando…"
          etiquetaHecho="Guardado"
          etiquetaError="No se guardó"
          clasesListo="bg-(--sev-baja) text-(--sev-baja-texto) hover:bg-(--sev-baja) hover:opacity-90"
          onAccion={() => decidir('correcto')}
        />
        <BotonMultiEstado
          tamano="sm"
          etiqueta="Incorrecto"
          etiquetaCargando="Guardando…"
          etiquetaHecho="Guardado"
          etiquetaError="No se guardó"
          clasesListo="bg-(--sev-alta) text-(--sev-alta-texto) hover:bg-(--sev-alta) hover:opacity-90"
          onAccion={() => decidir('incorrecto')}
        />
        <BotonMultiEstado
          tamano="sm"
          etiqueta="No es vial"
          etiquetaCargando="Guardando…"
          etiquetaHecho="Guardado"
          etiquetaError="No se guardó"
          clasesListo="bg-(--sev-critica) text-(--sev-critica-texto) hover:bg-(--sev-critica) hover:opacity-90"
          onAccion={() => decidir('no_es_vial')}
        />
      </div>
    </div>
  );
}
