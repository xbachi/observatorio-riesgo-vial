'use client';

import { AlertTriangle } from 'lucide-react';
import type { CoberturaFuente } from '@/lib/consultas';
import { etiqueta, formatearFechaHora, formatearNumero } from '@/lib/formato';

const CICLOS_ATENCION = 3;
const CICLOS_ALARMA = 6;

export function BloqueFuentesAtraso({ fuentes }: { fuentes: CoberturaFuente[] }) {
  return (
    <div className="card-app space-y-4 p-4">
      <div className="flex flex-col gap-1">
        <h2 className="text-sm font-semibold text-foreground">Fuentes: atraso y aterrizaje</h2>
        <p className="text-[11px] text-muted-foreground leading-relaxed">
          <strong>Atraso</strong> = minutos desde el último dato dividido la frecuencia declarada:
          1,0 es a tiempo, {CICLOS_ALARMA} son {CICLOS_ALARMA} ciclos perdidos. Se mide desde la
          última corrida que <strong>trajo datos</strong> y no desde la última que se ejecutó: una
          corrida que termina en error no es un dato, y contarla como tal hacía que una fuente rota
          se viera sana. <strong>Aterrizaje</strong> = qué proporción de las observaciones trae
          geometría y cuánta de esa cae sobre un tramo de la red (a menos de 2 km): una fuente puede
          correr perfecto y no aportar nada al mapa.
        </p>
      </div>

      {fuentes.length === 0 ? (
        <div className="rounded-[var(--radio-card)] border border-border bg-muted p-4 text-[11px] text-muted-foreground">
          No hay fuentes cargadas en la tabla <code className="font-mono text-[10px]">sources</code>.
        </div>
      ) : (
        <div role="region" aria-label="Atraso por fuente" tabIndex={0} className="overflow-x-auto">
          <table className="w-full text-[11px]">
            <thead>
              <tr className="border-b border-border">
                <th className="px-2 py-2 text-left font-medium text-muted-foreground">Fuente</th>
                <th className="px-2 py-2 text-left font-medium text-muted-foreground">Categoría</th>
                <th className="px-2 py-2 text-right font-medium text-muted-foreground">Frecuencia</th>
                <th className="px-2 py-2 text-left font-medium text-muted-foreground">Último dato</th>
                <th className="px-2 py-2 text-right font-medium text-muted-foreground">Atraso</th>
                <th className="px-2 py-2 text-right font-medium text-muted-foreground">Corridas</th>
                <th className="px-2 py-2 text-right font-medium text-muted-foreground">Fallidas</th>
                <th className="px-2 py-2 text-right font-medium text-muted-foreground">Obs.</th>
                <th className="px-2 py-2 text-right font-medium text-muted-foreground">Geom</th>
                <th className="px-2 py-2 text-right font-medium text-muted-foreground">Tramo</th>
              </tr>
            </thead>
            <tbody>
              {fuentes.map((f) => (
                <FilaFuente key={f.source_id} f={f} />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function FilaFuente({ f }: { f: CoberturaFuente }) {
  const nuncaCorrio = f.activa && f.corridas === 0;
  const nuncaOk = f.activa && f.corridas > 0 && f.corridas_ok === 0;
  const ciclos = f.atraso_ciclos_ok;
  const alarma = f.activa && ciclos !== null && ciclos >= CICLOS_ALARMA;
  const atencion =
    f.activa && ciclos !== null && ciclos >= CICLOS_ATENCION && ciclos < CICLOS_ALARMA;

  const pctGeom =
    f.observaciones > 0 ? (f.observaciones_con_geom / f.observaciones) * 100 : null;
  const pctTramo =
    f.observaciones > 0 ? (f.observaciones_en_tramo / f.observaciones) * 100 : null;

  const rowClass =
    nuncaCorrio || nuncaOk || alarma
      ? 'bg-[var(--sev-critica-suave)]'
      : atencion
        ? 'bg-[var(--sev-media-suave)]'
        : '';

  return (
    <tr className={`border-b border-border hover:bg-accent ${rowClass}`}>
      <td className="px-2 py-2">
        <div className="flex items-center gap-2">
          {nuncaCorrio || nuncaOk || alarma ? (
            <AlertTriangle className="size-3 flex-shrink-0 text-[var(--sev-critica)]" />
          ) : atencion ? (
            <AlertTriangle className="size-3 flex-shrink-0 text-[var(--sev-media)]" />
          ) : null}
          <div>
            <p className="font-medium text-foreground">{f.nombre}</p>
            <p className="text-[10px] font-mono text-muted-foreground">{f.clave}</p>
          </div>
        </div>
        {!f.activa && (
          <p className="text-[10px] text-muted-foreground font-medium ml-5">inactiva</p>
        )}
      </td>
      <td className="px-2 py-2 text-foreground">{etiqueta(f.categoria_confianza)}</td>
      <td className="px-2 py-2 text-right text-foreground tabular-nums">
        {f.frecuencia_minutos !== null ? `${f.frecuencia_minutos} min` : '—'}
      </td>
      <td className="px-2 py-2 text-foreground text-[10px]">
        {f.ultima_corrida_ok ? (
          <div>
            <p>{formatearFechaHora(f.ultima_corrida_ok)}</p>
            {f.ultima_corrida && f.ultima_corrida.getTime() !== f.ultima_corrida_ok.getTime() ? (
              <p className="text-[var(--sev-media)]">
                corrió {formatearFechaHora(f.ultima_corrida)} y falló
              </p>
            ) : null}
          </div>
        ) : f.ultima_corrida ? (
          <p className={f.activa ? 'text-[var(--sev-critica)]' : 'text-muted-foreground'}>
            corrió y nunca trajo datos
          </p>
        ) : (
          <p className={f.activa ? 'text-[var(--sev-critica)]' : 'text-muted-foreground'}>
            nunca corrió
          </p>
        )}
      </td>
      <td
        className={
          alarma
            ? 'px-2 py-2 text-right font-semibold text-[var(--sev-critica)] tabular-nums'
            : atencion
              ? 'px-2 py-2 text-right font-semibold text-[var(--sev-media)] tabular-nums'
              : 'px-2 py-2 text-right text-foreground tabular-nums'
        }
        title={
          [
            ciclos !== null ? `${ciclos.toFixed(2)}× sin datos` : 'nunca trajo datos',
            f.atraso_min !== null ? `${f.atraso_min} min` : null,
          ]
            .filter(Boolean)
            .join(' · ')
        }
      >
        {ciclos !== null ? `${ciclos.toFixed(2)}×` : '—'}
      </td>
      <td
        className={
          nuncaCorrio || nuncaOk
            ? 'px-2 py-2 text-right font-semibold text-[var(--sev-critica)] tabular-nums'
            : 'px-2 py-2 text-right text-foreground tabular-nums'
        }
        title={
          nuncaOk
            ? `${f.corridas} veces, ninguna trajo datos`
            : `${f.corridas_ok} de ${f.corridas} con datos`
        }
      >
        {formatearNumero(f.corridas)}
      </td>
      <td
        className={
          f.corridas_fallidas > 0
            ? 'px-2 py-2 text-right font-semibold text-[var(--sev-critica)] tabular-nums'
            : 'px-2 py-2 text-right text-muted-foreground tabular-nums'
        }
      >
        {formatearNumero(f.corridas_fallidas)}
      </td>
      <td className="px-2 py-2 text-right text-foreground tabular-nums">
        {formatearNumero(f.observaciones)}
      </td>
      <CeldaPorcentaje valor={pctGeom} />
      <CeldaPorcentaje valor={pctTramo} />
    </tr>
  );
}

function CeldaPorcentaje({ valor }: { valor: number | null }) {
  if (valor === null) {
    return <td className="px-2 py-2 text-right text-muted-foreground">—</td>;
  }
  return (
    <td
      className={
        valor === 0
          ? 'px-2 py-2 text-right text-[var(--sev-media)] tabular-nums'
          : 'px-2 py-2 text-right text-foreground tabular-nums'
      }
    >
      {formatearNumero(valor, 0)} %
    </td>
  );
}
