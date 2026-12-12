import Link from 'next/link';
import { ArrowLeft } from 'lucide-react';

import { IconoFenomeno, InsigniaSeveridad, InsigniaSituacion, MarcaTiempo, SimboloSituacion } from '@/components/nucleo/comunes';
import type { EventoNucleo } from '@/data';
import { ETIQUETA_CATEGORIA, ETIQUETA_SUBCATEGORIA } from '@/data';
import { estadoAreaCap, ADVERTENCIA_FENOMENO, esAvisoDeAgua, resumenParte, etiqueta, formatearConfianza, formatearFechaHora, formatearKm, zonaSMN } from '@/lib/formato';

interface EncabezadoFichaProps {
  evento: EventoNucleo;
  volver?: string;
}

/** Barra superior de la ficha: identidad del evento + resumen de confianza/fuentes/tiempos. */
export function EncabezadoFicha({ evento, volver }: EncabezadoFichaProps) {
  const zona = evento.zona_smn;
  const km = formatearKm(evento.km_desde, evento.km_hasta);
  const ubicacion = evento.ruta ? [evento.ruta, km !== "—" && km].filter(Boolean).join(" · ")
    : evento.localidad || zonaSMN(zona?.nombre) || evento.provincia;
  const futuro = evento.ocurrido_desde && Date.parse(evento.ocurrido_desde) > Date.now();

  return (
    <div className="card-app animar-aparecer flex flex-col gap-4 p-5">
      <Link href={volver || `/?caso=e-${evento.id}`} className="inline-flex w-fit items-center gap-1 text-[12px] text-muted-foreground hover:text-foreground hover:underline">
        <ArrowLeft className="size-3.5" aria-hidden="true" />
        Volver al mapa
      </Link>

      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          <SimboloSituacion situacion={evento.situacion} severidad={evento.severidad} tamano={32} />
          <div className="flex flex-col gap-1.5">
            <div className="flex flex-wrap items-center gap-1.5">
              <h1 className="text-[20px] font-semibold text-foreground">
                {etiqueta(evento.tipo)}{ubicacion && ` · ${ubicacion}`}
              </h1>
              <span className="dato-mono text-[11px] text-muted-foreground">#{evento.id}</span>
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              {zona && <Link prefetch={false} href={`/?zona=${zona.id}`} className="op-link">
                Zona SMN {zona.id}
              </Link>}
              <InsigniaSituacion situacion={evento.situacion} severidad={evento.severidad} />
              <InsigniaSeveridad severidad={evento.severidad} />
              <span className="inline-flex items-center gap-1 text-[11px] text-muted-foreground">
                <IconoFenomeno fenomeno={evento.fenomeno} categoria={evento.categoria} tamano={14} />
                {ETIQUETA_CATEGORIA[evento.categoria]} · {ETIQUETA_SUBCATEGORIA[evento.subcategoria]}
              </span>
            </div>
          </div>
        </div>

        <dl className="dato-mono grid grid-cols-[auto_1fr] gap-x-2 gap-y-0.5 text-right text-[11px]">
          <dt className="text-muted-foreground">Confianza</dt>
          <dd>{formatearConfianza(evento.confianza)}</dd>
          <dt className="text-muted-foreground">Fuentes independientes</dt>
          <dd title={evento.cantidad_fuentes === 1 ? 'una sola fuente independiente; las repeticiones no suman' : undefined}>{evento.cantidad_fuentes}</dd>
          <dt className="text-muted-foreground">Naturaleza</dt>
          <dd>{etiqueta(evento.naturaleza_ventana)}</dd>
          <dt className="text-muted-foreground">Primera vez visto</dt>
          <dd>
            <MarcaTiempo valor={evento.primera_vez_visto} modo="relativo" />
          </dd>
          <dt className="text-muted-foreground">Actualizado</dt>
          <dd>
            <MarcaTiempo valor={evento.ultima_actualizacion} modo="relativo" />
          </dd>
        </dl>
      </div>

      {evento.control_area && <p className="vt-aviso">{estadoAreaCap(evento.control_area)}</p>}
      {esAvisoDeAgua(evento.tipo) && <p className="vt-aviso">{ADVERTENCIA_FENOMENO}</p>}
      {evento.resumen && <p className="text-sm text-foreground">{resumenParte(evento.resumen, evento.tipo)}</p>}
      <p className="op-referencia">
        {futuro ? "Inicio previsto" : "Inicio informado"} · {evento.ocurrido_desde ?
          formatearFechaHora(evento.ocurrido_desde) : "Sin precisar"} · Fin informado · {evento.ocurrido_hasta ?
          formatearFechaHora(evento.ocurrido_hasta) : "Sin precisar"} ART
      </p>
      {evento.motivo_revision && <a className="op-link" href="#revision-parte">Ir a la revisión pendiente</a>}
      {evento.notas_revision && <p className="op-referencia">Nota de revisión · {evento.notas_revision}</p>}
    </div>
  );
}
