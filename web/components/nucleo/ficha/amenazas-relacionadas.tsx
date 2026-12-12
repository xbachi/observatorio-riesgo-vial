import Link from 'next/link';
import type { LucideIcon } from 'lucide-react';
import { AlertOctagon, AlertTriangle, Eye, Info } from 'lucide-react';

import { Badge } from '@/components/ui/badge';
import { VENTANAS_HORAS, type EstadoAmenaza } from '@/data';
import type { useCalculos } from './use-calculos';
import { useEffect, useRef } from 'react';
import { etiquetaEstadoAmenaza, formatearFechaHora, formatearKm, formatearProbabilidadAmenaza, formatearVentana } from '@/lib/formato';
import { cn } from '@/lib/utils';

import { TituloBloque } from './titulo-bloque';

const ICONO_POR_ESTADO: Record<EstadoAmenaza, LucideIcon> = {
  INFO: Info,
  WATCH: Eye,
  WARNING: AlertTriangle,
  CRITICAL: AlertOctagon,
};

// Clases literales por estado (no interpoladas) para que Tailwind las detecte.
const CLASES_POR_ESTADO: Record<EstadoAmenaza, string> = {
  INFO: 'bg-(--amenaza-info) text-(--sev-baja-texto)',
  WATCH: 'bg-(--amenaza-watch) text-(--sev-media-texto)',
  WARNING: 'bg-(--amenaza-warning) text-(--sev-alta-texto)',
  CRITICAL: 'bg-(--amenaza-critical) text-(--sev-critica-texto)',
};

type Consulta = ReturnType<typeof useCalculos>;

function SelectorCalculos({ consulta: q }: { consulta: Consulta }) {
  const estilo = 'min-h-9 min-w-0 max-w-full rounded-md border bg-background px-2 text-xs';
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs">
      <select aria-label="Ruta de los cálculos" value={q.ruta} className={estilo}
        onChange={(e) => q.filtrar({ rutaCalculos: e.target.value || null })}>
        <option value="">Todas las rutas</option>
        {q.ruta && !q.inicial?.rutas.includes(q.ruta) && <option>{q.ruta}</option>}
        {q.inicial?.rutas.map((r) => <option key={r}>{r}</option>)}
      </select>
      <select aria-label="Horizonte de los cálculos" value={q.ventana} className={estilo}
        onChange={(e) => q.filtrar({ horasCalculos: e.target.value || null })}>
        <option value="">Todos los horizontes</option>
        {VENTANAS_HORAS.map((h) => <option key={h} value={h}>{formatearVentana(h)}</option>)}
      </select>
      <label className="flex min-h-8 items-center gap-1">
        <input type="checkbox" checked={q.vigentes}
          onChange={(e) => q.filtrar({ vigentes: e.target.checked ? "1" : null })} />
        Solo vigentes
      </label>
      {(q.filtrado || q.error) && <button className="op-link" onClick={() =>
        q.filtrar({ horasCalculos: null, rutaCalculos: null, vigentes: null })}>Quitar filtros</button>}
    </div>
  );
}

export function AmenazasRelacionadas({ consulta: q }: { consulta: Consulta }) {
  const { amenazas, calculos: c } = q;
  const panel = useRef<HTMLElement>(null);
  useEffect(() => {
    if (location.hash === "#calculos") panel.current?.scrollIntoView({ block: "start" });
  }, []);
  const sinPagina = c && c.pagina > 1 && !amenazas.length;
  const inicio = c ? (c.pagina - 1) * c.tamano : 0;
  const regreso = new URLSearchParams({ parte: String(q.id), ficha: q.params.toString() });
  return (
    <section ref={panel} id="calculos" aria-label="Cálculos vinculados al parte" className="card-app flex flex-col gap-3 p-4">
      <TituloBloque>Cálculos vinculados al parte</TituloBloque>
      {(q.inicial?.total || q.filtrado || q.error) ? <SelectorCalculos consulta={q}/> : null}
      {q.cargando ? <p role="status" className="text-xs">Consultando cálculos…</p> :
       q.error ? <p role="alert" className="text-xs">{q.error} <button className="op-link" onClick={q.reintentar}>Reintentar</button></p> :
       q.cambio || sinPagina ? <p role="status" className="text-xs">Cambió la lista de cálculos. <button className="op-link" onClick={() => q.ir(1)}>Volver al inicio</button></p> :
       amenazas.length === 0 ? (
        <p role="status" className="text-xs text-muted-foreground">{q.filtrado ?
          "Ningún cálculo coincide con estos filtros." : "Ningún cálculo cita este parte como evidencia."}</p>
      ) : (
        <>
        {c && <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
          <span role="status">{inicio + 1}–{inicio + amenazas.length} de {c.total} · {c.vigentes} {c.vigentes === 1 ? "vigente" : "vigentes"}</span>
          {c.total > c.tamano && <div className="flex gap-2">
            <button type="button" className="op-link min-h-8 disabled:opacity-50" onClick={() => q.ir(c.pagina - 1)}
              disabled={c.pagina <= 1} aria-label="Cálculos anteriores">Anterior</button>
            <button type="button" className="op-link min-h-8 disabled:opacity-50" onClick={() => q.ir(c.pagina + 1)}
              disabled={inicio + amenazas.length >= c.total} aria-label="Cálculos siguientes">Siguiente</button>
          </div>}
        </div>}
        <ul className="flex flex-col gap-2">
          {amenazas.map((a) => {
            const Icono = ICONO_POR_ESTADO[a.estado];
            return (
              <li key={a.id} id={`calculo-${a.id}`} tabIndex={-1} className="flex flex-wrap items-center gap-1.5 rounded-[var(--radio-control)] bg-muted/40 p-2.5 text-[12px] transition-colors hover:bg-muted">
                <Badge variant="outline" className={cn('gap-1 border-transparent', CLASES_POR_ESTADO[a.estado])}>
                  <Icono className="size-3" aria-hidden="true" />
                  {a.forzada_por_cierre ? "Parte oficial" : etiquetaEstadoAmenaza(a.estado)}
                </Badge>
                <span className="dato-mono text-muted-foreground">{formatearVentana(a.ventana_horas)}</span>
                {!a.forzada_por_cierre && <span className="dato-mono text-muted-foreground">
                  Estimación {formatearProbabilidadAmenaza(a.probabilidad)}</span>}
                <span className="text-foreground [overflow-wrap:anywhere]">
                  {a.ruta ?? '—'} {a.km_oficial === false && '≈ '}{formatearKm(a.km_desde, a.km_hasta)}
                  {a.provincia && ` · ${a.provincia}`}
                </span>
                <span className="dato-mono text-muted-foreground">{formatearFechaHora(a.evaluado_en ?? a.calculado_en)} ART</span>
                <Badge variant="outline">{a.vigencia === "vigente" ? "Vigente" :
                  a.vigencia ? `Histórico · ${a.vigencia.replaceAll("_"," ")}` : "Vigencia desconocida"}</Badge>
                <Link prefetch={false} aria-label={`Ver cálculo #${a.id}`} href={`/amenazas/${a.id}?${regreso}`} className="op-link">Ver cálculo</Link>
                {a.cobertura_degradada === true && <Badge variant="outline">cobertura degradada</Badge>}
              </li>
            );
          })}
        </ul>
        </>
      )}
    </section>
  );
}
