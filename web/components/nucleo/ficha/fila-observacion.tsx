import { esEnlaceWeb } from '@/lib/nucleo/normalizar';
import Link from 'next/link';
import { ExternalLink, FileText } from 'lucide-react';

import { InsigniaSeveridad, HoraParte } from '@/components/nucleo/comunes';
import type { DocumentoCrudo, FuenteNucleo, ObservacionNucleo } from '@/data';
import { etiqueta, formatearConfianza, formatearNumero } from '@/lib/formato';

interface FilaObservacionProps {
  observacion: ObservacionNucleo;
  fuente: FuenteNucleo | null;
  documento: DocumentoCrudo | null;
}

/** Una observación de la evidencia: quién la dijo, cuándo, cómo se extrajo y el link al crudo. */
export function FilaObservacion({ observacion: o, fuente, documento }: FilaObservacionProps) {
  return (
    <div id={`observacion-${o.id}`} tabIndex={-1} className="focus:ring-2 focus:ring-foreground flex flex-col gap-1 rounded-[var(--radio-control)] bg-muted/50 p-3 text-[13px] transition-colors hover:bg-muted">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span className="dato-mono text-[11px] text-muted-foreground">Observación #{o.id}</span>
        {o.severidad && <InsigniaSeveridad severidad={o.severidad} compacta />}
        <span className="text-foreground">{etiqueta(o.tipo)}</span>
        <HoraParte parte={o} modo="ambos" className="dato-mono text-[11px] text-muted-foreground" />
        {fuente && <span className="dato-mono text-[11px] text-muted-foreground">{fuente.clave}</span>}
        <span className="dato-mono text-[11px] text-muted-foreground">
          {etiqueta(o.extraido_por)}
          {o.modelo_llm ? ` · ${o.modelo_llm}` : ''}
        </span>
        {o.confianza_extraccion !== null && <span className="dato-mono text-[11px] text-muted-foreground">lectura {formatearNumero(o.confianza_extraccion, 2)}</span>}
        {o.probabilidad_ocurrencia !== null && <span className="dato-mono text-[11px] text-muted-foreground">prob. {formatearConfianza(o.probabilidad_ocurrencia)}</span>}
        <span className="ml-auto flex items-center gap-2">
          {o.raw_document_id !== null ? (
            <Link
              href={`/documentos/${o.raw_document_id}`}
              className="inline-flex items-center gap-1 text-[11px] text-muted-foreground hover:text-foreground hover:underline"
            >
              <FileText className="size-3" aria-hidden="true" />
              Documento crudo →
            </Link>
          ) : (
            <span className="text-[11px] text-muted-foreground">sin documento</span>
          )}
          {documento?.url && esEnlaceWeb(documento.url) && (
            <a href={documento.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-[11px] text-muted-foreground hover:text-foreground hover:underline">
              <ExternalLink className="size-3" aria-hidden="true" />
              fuente original
            </a>
          )}
        </span>
      </div>
      <p className="whitespace-pre-wrap text-[12px] text-muted-foreground [overflow-wrap:anywhere]">
        {o.descripcion_original}
      </p>
      {(o.restriccion_tonelaje_max_kg !== null || o.restriccion_cadenas !== null || o.restriccion_clase_vehiculo !== null) && (
        <div className="flex flex-wrap gap-1">
          {o.restriccion_tonelaje_max_kg !== null && (
            <span className="dato-mono rounded-full bg-card px-2 py-0.5 text-[10px] text-muted-foreground">≤ {formatearNumero(o.restriccion_tonelaje_max_kg)} kg</span>
          )}
          {o.restriccion_cadenas !== null && (
            <span className="dato-mono rounded-full bg-card px-2 py-0.5 text-[10px] text-muted-foreground">{o.restriccion_cadenas ? 'cadenas obligatorias' : 'sin cadenas'}</span>
          )}
          {o.restriccion_clase_vehiculo !== null && (
            <span className="dato-mono rounded-full bg-card px-2 py-0.5 text-[10px] text-muted-foreground">{etiqueta(o.restriccion_clase_vehiculo)}</span>
          )}
        </div>
      )}
    </div>
  );
}
