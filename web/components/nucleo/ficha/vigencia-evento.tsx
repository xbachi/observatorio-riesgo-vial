import type { EventoNucleo, ObservacionNucleo } from '@/data';
import { etiqueta, formatearFechaHora, horaIncierta, REVISAR_EMISION } from '@/lib/formato';

import { TituloBloque } from './titulo-bloque';

const ANCHO = 1000;

function aEpoch(valor: string | null): number | null {
  if (!valor) return null;
  const t = new Date(valor).getTime();
  return Number.isNaN(t) ? null : t;
}

interface VigenciaEventoProps {
  evento: EventoNucleo;
  observaciones: ObservacionNucleo[];
  ahora: string;
}

/** Dos ejes temporales sobre la misma escala: "el hecho" (`ocurrido_*`) y "lo que supimos" (nuestro conocimiento). */
export function VigenciaEvento({ evento, ahora, observaciones }: VigenciaEventoProps) {
  const prevision = evento.naturaleza_ventana === 'pronosticada' ? 'Pronóstico' :
    evento.naturaleza_ventana === 'anunciada' ? 'Anuncio' : null;
  const revisar = horaIncierta(evento.publicado_en, observaciones);
  const ahoraT = aEpoch(ahora);
  const hechoDesde = aEpoch(evento.ocurrido_desde);
  const hechoHasta = aEpoch(evento.ocurrido_hasta);
  const publicado = aEpoch(evento.publicado_en);
  const conocidoDesde = aEpoch(evento.primera_vez_visto);
  const conocidoHasta = aEpoch(evento.ultima_actualizacion);

  const candidatos = [hechoDesde, hechoHasta, publicado, conocidoDesde, conocidoHasta, ahoraT].filter((t): t is number => t !== null);

  return (
    <div className="card-app flex flex-col gap-3 p-4">
      <TituloBloque>Vigencia</TituloBloque>
      {revisar && <p className="vt-aviso vt-revisar">{REVISAR_EMISION}</p>}
      {candidatos.length === 0 ? (
        <p className="text-[12px] text-muted-foreground">Sin fechas suficientes para graficar.</p>
      ) : (
        (() => {
          const minT = Math.min(...candidatos);
          const maxT = Math.max(...candidatos);
          const rango = maxT - minT || 3_600_000;
          const dominioDesde = minT - rango * 0.1;
          const dominioHasta = maxT + rango * 0.1;
          const anchoDominio = dominioHasta - dominioDesde || 1;
          const x = (t: number) => ((t - dominioDesde) / anchoDominio) * ANCHO;
          const colorHecho = `var(--sev-${evento.severidad ?? 'desconocida'})`;

          const pct = (t: number) => `${((t - dominioDesde) / anchoDominio) * 100}%`;
          const xAhora = ahoraT !== null ? pct(ahoraT) : null;

          // Las barras van en SVG (escalan al ancho); los rótulos son HTML,
          // porque con `preserveAspectRatio="none"` cualquier <text> se deforma.
          const Fila = ({ etiquetaFila, children }: { etiquetaFila: string; children: React.ReactNode }) => (
            <div className="grid grid-cols-[110px_1fr] items-center gap-2">
              <span className="text-[11px] text-muted-foreground">{etiquetaFila}</span>
              <div className="relative h-5">
                <svg viewBox={`0 0 ${ANCHO} 20`} preserveAspectRatio="none" className="h-5 w-full" aria-hidden="true">
                  {children}
                </svg>
                {xAhora !== null && <span aria-hidden="true" className="absolute top-0 h-full w-px border-l border-dashed border-(--mapa-seleccion)" style={{ left: xAhora }} />}
              </div>
            </div>
          );

          return (
            <div className="flex flex-col gap-1.5" role="img" aria-label="Vigencia informada y período de conocimiento del equipo">
              <Fila etiquetaFila={prevision ?? 'El hecho'}>
                {hechoDesde !== null && (
                  <line x1={x(hechoDesde)} y1={10} x2={hechoHasta !== null ? x(hechoHasta) : ANCHO} y2={10} stroke={colorHecho} strokeWidth={5} strokeLinecap="round" />
                )}
                {hechoDesde !== null && hechoHasta === null && <polygon points={`${ANCHO - 12},5 ${ANCHO - 1},10 ${ANCHO - 12},15`} fill={colorHecho} />}
                {publicado !== null && <rect x={x(publicado) - 3} y={7} width={6} height={6} fill={colorHecho} transform={`rotate(45 ${x(publicado)} 10)`} />}
              </Fila>
              <Fila etiquetaFila="Lo que supimos">
                {conocidoDesde !== null && conocidoHasta !== null && (
                  <line x1={x(conocidoDesde)} y1={10} x2={x(conocidoHasta)} y2={10} stroke="var(--capa-observacion)" strokeWidth={5} strokeLinecap="round" />
                )}
              </Fila>
              <p className="pl-[118px] text-[10px] text-muted-foreground">
                <span className="text-(--mapa-seleccion)">┆</span> ahora · <span style={{ color: colorHecho }}>◆</span> publicado
                {hechoDesde !== null && hechoHasta === null ? ' · ▶ sin fin declarado' : ''}
              </p>
            </div>
          );
        })()
      )}
      <dl className="dato-mono grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-[11px]">
        <dt className="text-muted-foreground">{prevision ? 'Válido desde' : 'Ocurrido desde'}</dt>
        <dd>{formatearFechaHora(evento.ocurrido_desde)}</dd>
        <dt className="text-muted-foreground">{prevision ? 'Válido hasta' : 'Ocurrido hasta'}</dt>
        <dd>{formatearFechaHora(evento.ocurrido_hasta)}</dd>
        <dt className="text-muted-foreground">{revisar ? 'Emisión a verificar' : 'Publicado en'}</dt>
        <dd>{formatearFechaHora(evento.publicado_en)}</dd>
        <dt className="text-muted-foreground">Primera vez visto</dt>
        <dd>{formatearFechaHora(evento.primera_vez_visto)}</dd>
        <dt className="text-muted-foreground">Última actualización</dt>
        <dd>{formatearFechaHora(evento.ultima_actualizacion)}</dd>
        <dt className="text-muted-foreground">Naturaleza</dt>
        <dd>{etiqueta(evento.naturaleza_ventana)}</dd>
      </dl>
    </div>
  );
}
