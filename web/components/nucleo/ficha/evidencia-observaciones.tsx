import type { DocumentoCrudo, FuenteNucleo, ObservacionNucleo } from '@/data';

import { GrupoOriginadora } from './grupo-originadora';
import { TituloBloque } from './titulo-bloque';

interface EvidenciaObservacionesProps {
  observaciones: ObservacionNucleo[];
  documentos: DocumentoCrudo[];
  fuentes: FuenteNucleo[];
  /** ya viene calculado en `evento.cantidad_fuentes`: NO se recalcula acá. */
  cantidadFuentes: number;
}

function horaDe(o: ObservacionNucleo): string {
  return o.publicado_en ?? o.creado_en;
}

/** La evidencia que formó el evento, agrupada por `linaje_raiz`: cada grupo es un linaje independiente. */
export function EvidenciaObservaciones({ observaciones, documentos, fuentes, cantidadFuentes }: EvidenciaObservacionesProps) {
  const fuentePorClave = new Map(fuentes.map((f) => [f.clave, f]));

  const gruposPorLinaje = new Map<string, ObservacionNucleo[]>();
  for (const o of observaciones) {
    const grupo = gruposPorLinaje.get(o.linaje_raiz) ?? [];
    grupo.push(o);
    gruposPorLinaje.set(o.linaje_raiz, grupo);
  }

  const grupos = [...gruposPorLinaje.entries()]
    .map(([linaje, obs]) => {
      const ordenadas = [...obs].sort((a, b) => horaDe(a).localeCompare(horaDe(b)));
      const primeraHora = ordenadas.reduce((min, o) => (horaDe(o) < min ? horaDe(o) : min), horaDe(ordenadas[0]!));
      return { linaje, observaciones: ordenadas, primeraHora };
    })
    .sort((a, b) => a.primeraHora.localeCompare(b.primeraHora));

  return (
    <div className="flex flex-col gap-3 rounded-lg border border-border bg-card p-3">
      <TituloBloque>
        Evidencia · {observaciones.length} {observaciones.length === 1 ? 'observación' : 'observaciones'} · {cantidadFuentes} {cantidadFuentes === 1 ? 'linaje independiente' : 'linajes independientes'}
      </TituloBloque>
      {grupos.length === 0 ? (
        <p className="text-[12px] text-muted-foreground">Sin observaciones asociadas.</p>
      ) : (
        <div className="flex flex-col gap-4">
          {grupos.map((g) => {
            const originadora = fuentePorClave.get(g.linaje) ?? null;
            const observacionesPropias = g.observaciones.filter((o) => o.fuente_clave === g.linaje);
            const observacionesRepetidoras = g.observaciones.filter((o) => o.fuente_clave !== g.linaje);

            const repetidorasPorClave = new Map<string, ObservacionNucleo[]>();
            for (const o of observacionesRepetidoras) {
              const arr = repetidorasPorClave.get(o.fuente_clave) ?? [];
              arr.push(o);
              repetidorasPorClave.set(o.fuente_clave, arr);
            }
            const repetidoras = [...repetidorasPorClave.entries()].map(([clave, obs]) => ({
              fuente: fuentePorClave.get(clave) ?? null,
              clave,
              observaciones: obs,
            }));

            return (
              <GrupoOriginadora
                key={g.linaje}
                linaje={g.linaje}
                originadora={originadora}
                observacionesPropias={observacionesPropias}
                repetidoras={repetidoras}
                documentos={documentos}
              />
            );
          })}
        </div>
      )}
    </div>
  );
}
