'use client';

import { useEffect, useState } from 'react';
import { Repeat } from 'lucide-react';

import { InsigniaSalud } from '@/components/nucleo/comunes';
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible';
import type { DocumentoCrudo, FuenteNucleo, ObservacionNucleo } from '@/data';
import { etiqueta } from '@/lib/formato';

import { FilaObservacion } from './fila-observacion';

interface RepetidoraGrupo {
  fuente: FuenteNucleo | null;
  clave: string;
  observaciones: ObservacionNucleo[];
}

interface GrupoOriginadoraProps {
  linaje: string;
  originadora: FuenteNucleo | null;
  observacionesPropias: ObservacionNucleo[];
  repetidoras: RepetidoraGrupo[];
  documentos: DocumentoCrudo[];
}

/** Un linaje independiente de evidencia: la originadora y, colapsadas, sus repetidoras. */
export function GrupoOriginadora({ linaje, originadora, observacionesPropias, repetidoras, documentos }: GrupoOriginadoraProps) {
  const [abierto, setAbierto] = useState(repetidoras.length <= 3);
  // Un enlace al respaldo puede apuntar a una fuente colapsada.
  const repetidas = repetidoras.flatMap(r => r.observaciones.map(o => o.id)).join(',');
  const propias = observacionesPropias.map(o => o.id).join(',');
  useEffect(() => {
    function ubicar() {
      const id = /^#observacion-([1-9][0-9]*)$/.exec(location.hash)?.[1];
      if (!id) return;
      const repetida = repetidas.split(',').includes(id);
      if (!repetida && !propias.split(',').includes(id)) return;
      if (repetida) setAbierto(true);
      requestAnimationFrame(() => {
        const fila = document.getElementById(`observacion-${id}`);
        fila?.focus({ preventScroll: true });
        fila?.scrollIntoView({ block: 'center' });
      });
    }
    ubicar();
    window.addEventListener('hashchange', ubicar);
    return () => window.removeEventListener('hashchange', ubicar);
  }, [propias, repetidas]);
  const documentoPorId = new Map(documentos.map((d) => [d.id, d]));

  function documentoDe(o: ObservacionNucleo): DocumentoCrudo | null {
    return o.raw_document_id !== null ? (documentoPorId.get(o.raw_document_id) ?? null) : null;
  }

  return (
    <div className="flex flex-col gap-2.5">
      <div className="flex flex-wrap items-center gap-1.5">
        {originadora && <InsigniaSalud estado={originadora.estado_salud} compacta />}
        <span className="text-[13px] font-medium text-foreground">{originadora ? originadora.nombre : <span className="dato-mono">{linaje}</span>}</span>
        {originadora && <span className="text-[11px] text-muted-foreground">{etiqueta(originadora.categoria_confianza)}</span>}
        <span className="text-[11px] text-muted-foreground">· originadora</span>
      </div>

      {observacionesPropias.length > 0 ? (
        <div className="flex flex-col gap-2">
          {observacionesPropias.map((o) => (
            <FilaObservacion key={o.id} observacion={o} fuente={originadora} documento={documentoDe(o)} />
          ))}
        </div>
      ) : (
        <p className="text-[11px] text-muted-foreground">Sin observación propia en este evento.</p>
      )}

      {repetidoras.length > 0 && (
        <Collapsible open={abierto} onOpenChange={setAbierto}>
          <CollapsibleTrigger className="flex items-center gap-1.5 text-[11px] text-muted-foreground transition-colors hover:text-foreground">
            <Repeat className="size-3" aria-hidden="true" />
            Repetida por {repetidoras.length} {repetidoras.length === 1 ? 'fuente' : 'fuentes'} — no cuenta como evidencia independiente
          </CollapsibleTrigger>
          <CollapsibleContent className="animar-desplegar flex flex-col gap-3 border-l-2 border-border py-2 pl-3">
            {repetidoras.map((r) => (
              <div key={r.clave} className="flex flex-col gap-1.5">
                <span className="text-[12px] font-medium text-foreground">{r.fuente?.nombre ?? r.clave}</span>
                <div className="flex flex-col gap-2">
                  {r.observaciones.map((o) => (
                    <FilaObservacion key={o.id} observacion={o} fuente={r.fuente} documento={documentoDe(o)} />
                  ))}
                </div>
              </div>
            ))}
          </CollapsibleContent>
        </Collapsible>
      )}
    </div>
  );
}
