import { InsigniaSeveridad } from '@/components/nucleo/comunes';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import type { EventoRevision, MotivoRevision } from '@/data';
import { etiqueta, formatearConfianza, formatearFechaHora } from '@/lib/formato';
import { cn } from '@/lib/utils';

import { TituloBloque } from './titulo-bloque';

const ETIQUETA_MOTIVO: Record<MotivoRevision, string> = {
  alta: 'Alta',
  cambio: 'Cambio',
  reproceso: 'Reproceso',
  latido: 'Latido',
  backfill: 'Backfill',
};

interface RevisionesEventoProps {
  revisiones: EventoRevision[];
}

/** Historial bitemporal del evento: qué sabía el sistema en cada momento, no qué sabe hoy. */
export function RevisionesEvento({ revisiones }: RevisionesEventoProps) {
  const ordenadas = [...revisiones].sort((a, b) => b.conocido_desde.localeCompare(a.conocido_desde));

  return (
    <div className="card-app flex flex-col gap-3 p-5">
      <TituloBloque>Historial de revisiones (lo que sabía el sistema en cada momento)</TituloBloque>
      {ordenadas.length === 0 ? (
        <p className="text-[12px] text-muted-foreground">Sin revisiones registradas.</p>
      ) : (
        <Table>
          <TableHeader>
            <TableRow className="hover:bg-transparent">
              <TableHead className="text-[11px]">Vigencia (nuestro conocimiento)</TableHead>
              <TableHead className="text-[11px]">Motivo</TableHead>
              <TableHead className="text-[11px]">Campos cambiados</TableHead>
              <TableHead className="text-[11px]">Foto</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {ordenadas.map((r) => (
              <TableRow key={r.id} className="h-[52px]">
                <TableCell className="dato-mono text-[11px] whitespace-nowrap">
                  {formatearFechaHora(r.conocido_desde)} → {r.conocido_hasta ? formatearFechaHora(r.conocido_hasta) : 'abierta'}
                </TableCell>
                <TableCell className="text-[11px]">
                  <span
                    className={cn('rounded-full bg-muted px-2 py-0.5', r.motivo === 'backfill' && 'text-muted-foreground')}
                    title={r.motivo === 'backfill' ? 'reconstruido, no observado' : undefined}
                  >
                    {ETIQUETA_MOTIVO[r.motivo]}
                  </span>
                </TableCell>
                <TableCell className="whitespace-normal">
                  <span className="flex flex-wrap gap-1">
                    {r.campos_cambiados.length === 0 ? (
                      <span className="text-[11px] text-muted-foreground">—</span>
                    ) : (
                      r.campos_cambiados.map((c) => (
                        <span key={c} className="dato-mono rounded-full bg-muted px-2 py-0.5 text-[10px] text-muted-foreground">
                          {c}
                        </span>
                      ))
                    )}
                  </span>
                </TableCell>
                <TableCell className="whitespace-nowrap">
                  <span className="flex items-center gap-1.5">
                    <InsigniaSeveridad severidad={r.severidad} compacta />
                    <span className="text-[11px] text-foreground">{etiqueta(r.estado)}</span>
                    <span className="dato-mono text-[11px] text-muted-foreground">{formatearConfianza(r.confianza)}</span>
                  </span>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </div>
  );
}
