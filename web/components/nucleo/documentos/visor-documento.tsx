'use client';

import Link from 'next/link';
import { useRef, useState } from 'react';
import { esEnlaceWeb } from '@/lib/nucleo/normalizar';
import { EvidenciaManual } from './evidencia-manual';
import { ArrowLeft, Copy, ExternalLink, FileText } from 'lucide-react';

import { InsigniaSalud, InsigniaSituacion, MarcaTiempo } from '@/components/nucleo/comunes';
import { Button } from '@/components/ui/button';
import { useDocumento } from '@/data';
import { etiqueta } from '@/lib/formato';

interface VisorDocumentoProps {
  id: number;
}

function EsqueletoVisor() {
  return (
    <div className="mx-auto flex h-full max-w-3xl flex-col gap-4 overflow-y-auto p-5" role="status" aria-label="Cargando documento">
      <div className="h-8 w-24 animate-pulse rounded bg-muted" />
      <div className="h-20 animate-pulse rounded-[var(--radio-card)] bg-muted" />
      <div className="h-32 animate-pulse rounded-[var(--radio-card)] bg-muted" />
      <div className="h-64 animate-pulse rounded-[var(--radio-card)] bg-muted" />
    </div>
  );
}

/** Visor de un documento crudo: metadatos de captura, contenido tal cual llegó y qué observaciones se extrajeron de él. */
export function VisorDocumento({ id }: VisorDocumentoProps) {
  const detalle = useDocumento(id);
  const campoHash = useRef<HTMLInputElement>(null);
  const [aviso, avisar] = useState('');

  if (detalle === undefined) return <EsqueletoVisor />;

  if (detalle === null) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-3 p-6 text-center">
        <h1 className="text-sm font-medium text-foreground">No se encontró el documento #{id}</h1>
        <Link href="/" className="text-xs text-muted-foreground underline-offset-2 hover:text-foreground hover:underline">
          ← Mapa nacional
        </Link>
      </div>
    );
  }

  const { documento, fuente, observaciones, eventos } = detalle;
  const eventoPorId = new Map(eventos.map((e) => [e.id, e]));
  const hayMetadatos = Object.keys(documento.metadatos).length > 0;

  async function copiarHash() {
    try {
      await navigator.clipboard.writeText(documento.contenido_hash);
      avisar('Hash copiado.');
    } catch {
      campoHash.current?.focus();
      campoHash.current?.select();
      avisar('El navegador bloqueó la copia. Copiá el texto seleccionado.');
    }
  }

  return (
    <div className="mx-auto flex h-full max-w-3xl flex-col gap-4 overflow-y-auto p-5">
      <Link href="/" className="inline-flex w-fit items-center gap-1 text-xs text-muted-foreground hover:text-foreground hover:underline">
        <ArrowLeft className="size-3.5" aria-hidden="true" />
        Mapa nacional
      </Link>

      <div className="animar-escalonado flex flex-col gap-4">
        <div className="card-app flex flex-col gap-4 p-5">
          <div className="flex flex-col gap-2">
            <div className="flex items-center gap-2">
              <FileText className="size-5 text-muted-foreground" aria-hidden="true" />
              <h1 className="text-[20px] font-semibold text-foreground">Documento crudo #{documento.id}</h1>
            </div>
            <div className="flex flex-wrap items-center gap-1.5 text-[12px]">
              <InsigniaSalud estado={fuente.estado_salud} compacta />
              <span className="font-medium text-foreground">{fuente.nombre}</span>
              <span className="text-muted-foreground">{etiqueta(fuente.categoria_confianza)}</span>
              <span className="text-muted-foreground">· {etiqueta(fuente.metodo_ingesta)}</span>
            </div>
          </div>

          <dl className="dato-mono grid grid-cols-[minmax(0,auto)_minmax(0,1fr)] [overflow-wrap:anywhere] gap-x-3 gap-y-1.5 rounded-[var(--radio-control)] bg-muted/40 p-3 text-[12px]">
            <dt className="text-muted-foreground">Capturado en</dt>
            <dd>
              <MarcaTiempo valor={documento.capturado_en} modo="ambos" />
            </dd>
            <dt className="text-muted-foreground">Content-Type</dt>
            <dd>{documento.content_type ?? '—'}</dd>
            <dt className="text-muted-foreground">Hash</dt>
            <dd className="flex flex-wrap items-center gap-1.5">
              <input ref={campoHash} aria-label="Hash del documento" readOnly value={documento.contenido_hash}
                className="w-0 min-w-0 flex-1 truncate bg-transparent" onFocus={(e) => e.currentTarget.select()} />
              <Button variant="ghost" size="icon-sm" onClick={copiarHash} aria-label="Copiar hash">
                <Copy className="size-3.5" aria-hidden="true" />
              </Button>
              {aviso && <p role="status" className="w-full font-sans">{aviso}</p>}
            </dd>
            <dt className="text-muted-foreground">URL</dt>
            <dd>
              {documento.url && esEnlaceWeb(documento.url) ? (
                <a href={documento.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-foreground hover:underline">
                  <span>{documento.url}</span>
                  <ExternalLink className="size-3 shrink-0" aria-hidden="true" />
                </a>
              ) : (
                '—'
              )}
            </dd>
            <dt className="text-muted-foreground">Corrida de ingesta</dt>
            <dd>{documento.ingestion_run_id ?? '—'}</dd>
          </dl>
        </div>

        <div className="card-app flex flex-col gap-2 p-5">
          <span className="text-[14px] font-semibold text-foreground">Contenido</span>
          {documento.contenido_texto !== null ? (
            <pre tabIndex={0} aria-label="Contenido del documento" className="dato-mono max-h-[60vh] overflow-auto rounded-[var(--radio-control)] bg-muted/40 p-3 text-[12px] whitespace-pre-wrap break-words">{documento.contenido_texto}</pre>
          ) : (
            <p className="rounded-[var(--radio-control)] bg-muted/40 p-3 text-[12px] text-muted-foreground">
              sin texto: contenido binario en <span className="dato-mono">contenido_binario_path</span>
            </p>
          )}
        </div>

        {fuente.clave === 'manual' && <EvidenciaManual metadatos={documento.metadatos} />}

        {hayMetadatos && (
          <details className="card-app p-5 text-[12px]">
            <summary className="cursor-pointer text-[14px] font-semibold text-foreground">Metadatos</summary>
            <pre tabIndex={0} aria-label="Metadatos" className="dato-mono mt-2 overflow-auto text-[11px]">{JSON.stringify(documento.metadatos, null, 2)}</pre>
          </details>
        )}

        <div className="card-app flex flex-col gap-3 p-5">
          <span className="text-[14px] font-semibold text-foreground">Observaciones extraídas de este documento</span>
          {observaciones.length === 0 ? (
            <p className="text-[12px] text-muted-foreground">Ninguna.</p>
          ) : (
            <ul className="flex flex-col gap-1">
              {observaciones.map((o) => {
                const evento = o.event_id !== null ? eventoPorId.get(o.event_id) : undefined;
                return (
                  <li key={o.id} className="flex flex-wrap items-center gap-1.5 rounded-[var(--radio-control)] p-2 text-[12px] transition-colors hover:bg-muted/50">
                    <span className="text-foreground">{etiqueta(o.tipo)}</span>
                    <MarcaTiempo valor={o.publicado_en ?? o.creado_en} modo="relativo" className="dato-mono text-[11px] text-muted-foreground" />
                    {evento ? (
                      <Link href={`/eventos/${evento.id}`} className="inline-flex items-center gap-1 text-[11px] text-muted-foreground hover:text-foreground hover:underline">
                        <InsigniaSituacion situacion={evento.situacion} severidad={evento.severidad} compacta />
                        ver evento #{evento.id} →
                      </Link>
                    ) : (
                      <span className="text-[11px] text-muted-foreground">sin evento asociado</span>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </div>
    </div>
  );
}
