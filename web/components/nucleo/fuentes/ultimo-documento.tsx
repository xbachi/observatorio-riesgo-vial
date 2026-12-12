import { esEnlaceWeb } from '@/lib/nucleo/normalizar';
import Link from 'next/link';
import { ExternalLink } from 'lucide-react';

import { MarcaTiempo } from '@/components/nucleo/comunes';
import type { DocumentoCrudo } from '@/data';

import { TituloBloque } from './titulo-bloque';

interface UltimoDocumentoProps {
  documento: DocumentoCrudo | null;
}

/** Tarjeta "Último documento": metadatos de captura + primeras líneas del crudo + salida al visor completo. */
export function UltimoDocumento({ documento }: UltimoDocumentoProps) {
  return (
    <div className="card-app flex flex-col gap-2 p-4">
      <TituloBloque>Último documento</TituloBloque>
      {!documento ? (
        <p className="text-[12px] text-muted-foreground">Sin documentos.</p>
      ) : (
        <div className="flex flex-col gap-2">
          <dl className="dato-mono grid grid-cols-[auto_1fr] gap-x-2 gap-y-1 rounded-[var(--radio-control)] bg-muted/40 p-2.5 text-[12px]">
            <dt className="text-muted-foreground">Capturado</dt>
            <dd>
              <MarcaTiempo valor={documento.capturado_en} modo="ambos" />
            </dd>
            <dt className="text-muted-foreground">Content-Type</dt>
            <dd>{documento.content_type ?? '—'}</dd>
            <dt className="text-muted-foreground">Hash</dt>
            <dd className="truncate" title={documento.contenido_hash}>
              {documento.contenido_hash.slice(0, 12)}…
            </dd>
            {documento.url && esEnlaceWeb(documento.url) && (
              <>
                <dt className="text-muted-foreground">URL</dt>
                <dd className="truncate">
                  <a href={documento.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-0.5 hover:text-foreground hover:underline">
                    {documento.url}
                    <ExternalLink className="size-3 shrink-0" aria-hidden="true" />
                  </a>
                </dd>
              </>
            )}
          </dl>
          {documento.contenido_texto && (
            <pre className="dato-mono max-h-16 overflow-hidden rounded-[var(--radio-control)] bg-muted p-2.5 text-[11px] whitespace-pre-wrap text-muted-foreground">
              {documento.contenido_texto.split('\n').slice(0, 3).join('\n')}
            </pre>
          )}
          <Link href={`/documentos/${documento.id}`} className="w-fit text-[12px] text-(--mapa-seleccion) hover:underline">
            Abrir crudo →
          </Link>
        </div>
      )}
    </div>
  );
}
