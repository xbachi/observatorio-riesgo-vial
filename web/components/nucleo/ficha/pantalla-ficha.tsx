'use client';

import { useState } from 'react';
import { Bitacora } from '@/components/seguimiento/bitacora';
import { USA_MOCK } from '@/data';
import { Dictamen } from '@/components/seguimiento/dictamen';
import { formatearFechaHora } from '@/lib/formato';
import Link from 'next/link';

import { anunciar } from '@/components/nucleo/cascara/anunciador';
import { DialogoCombinar } from '@/components/nucleo/eventos/dialogo-combinar';
import { DialogoEditar } from '@/components/nucleo/eventos/dialogo-editar';
import { PanelValidacion } from '@/components/nucleo/eventos/panel-validacion';
import { repositorio, useEvento, useInstantanea } from '@/data';
import type { EventoNucleo } from '@/data';

import { useCalculos } from './use-calculos';
import { AmenazasRelacionadas } from './amenazas-relacionadas';
import { EncabezadoFicha } from './encabezado-ficha';
import { EvidenciaObservaciones } from './evidencia-observaciones';
import { LineaDeTiempo } from './linea-de-tiempo';
import { MapaFicha } from './mapa-ficha';
import { PanelConflicto } from './panel-conflicto';
import { RevisionesEvento } from './revisiones-evento';
import { VerificacionAnalista } from './verificacion-analista';
import { VigenciaEvento } from './vigencia-evento';

interface PantallaFichaProps {
  id: number;
  volver?: string;
}

function EsqueletoFicha() {
  return (
    <div className="mx-auto grid h-full max-w-[1600px] grid-cols-1 gap-5 overflow-y-auto p-5 xl:grid-cols-[minmax(0,1fr)_420px]" role="status" aria-label="Cargando evento">
      <div className="flex flex-col gap-5">
        <div className="h-24 animate-pulse rounded-[var(--radio-card)] bg-muted" />
        <div className="h-72 animate-pulse rounded-[var(--radio-card)] bg-muted" />
        <div className="h-56 animate-pulse rounded-[var(--radio-card)] bg-muted" />
      </div>
      <div className="flex flex-col gap-5">
        <div className="h-32 animate-pulse rounded-[var(--radio-card)] bg-muted" />
        <div className="h-48 animate-pulse rounded-[var(--radio-card)] bg-muted" />
        <div className="h-32 animate-pulse rounded-[var(--radio-card)] bg-muted" />
      </div>
    </div>
  );
}

/** Pantalla B: ficha de evento — resumen, mapa, evidencia agrupada por linaje y, a la derecha, vigencia/timeline/amenazas/revisiones. */
export function PantallaFicha({ id, volver }: PantallaFichaProps) {
  const detalle = useEvento(id);
  const vinculados = useCalculos(id, detalle);
  const instantanea = useInstantanea();
  // Congelar la versión vista al abrir. Una actualización de fondo no puede
  // cambiar la base del borrador ni el origen de una combinación en curso.
  const [enEdicion, editar] = useState<EventoNucleo | null>(null);
  const [enCombinacion, combinar] = useState<EventoNucleo | null>(null);

  if (detalle === undefined) {
    return <EsqueletoFicha />;
  }

  if (detalle === null) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-3 p-6 text-center">
        <h1 className="text-sm font-medium text-foreground">No se encontró el parte #{id}</h1>
        <Link href={volver || "/"} className="text-xs text-muted-foreground underline-offset-2 hover:text-foreground hover:underline">
          ← Volver al mapa
        </Link>
      </div>
    );
  }

  const { evento, observaciones, documentos, revisiones, hitos, fuentes, verificaciones } = detalle;

  async function manejarConfirmar() {
    await repositorio.validacion.confirmar(evento.id);
    anunciar(`Evento #${evento.id} confirmado`);
  }

  async function manejarDescartar(veredicto: 'incorrecto' | 'no_es_vial') {
    await repositorio.validacion.descartar(evento.id, veredicto);
    anunciar(`Evento #${evento.id} descartado`);
  }

  return (
    <div className="h-full overflow-y-auto">
      <div className="op-evento mx-auto grid max-w-[1600px] grid-cols-1 gap-5 p-5 xl:grid-cols-[minmax(0,1fr)_420px]">
        <div className="animar-escalonado flex flex-col gap-5">
          <EncabezadoFicha evento={evento} volver={volver} />
          <MapaFicha evento={evento} observaciones={observaciones} documentos={documentos} amenazas={vinculados.amenazas.filter((a) => !a.vigencia || a.vigencia === "vigente")} />
          <EvidenciaObservaciones observaciones={observaciones} documentos={documentos} fuentes={fuentes} cantidadFuentes={evento.cantidad_fuentes} />
          {evento.contradicciones.length > 0 && <PanelConflicto evento={evento} observaciones={observaciones} fuentes={fuentes} />}
          {!USA_MOCK && evento.version_revision && evento.motivo_revision ? (
            <section className="card-app op-ficha" id="revision-parte">
              <h2>Revisión del parte</h2>
              <Dictamen key={evento.id} clase="parte" id={evento.id}
                motivo={evento.motivo_revision} version={evento.version_revision}
                documento={evento.documento_revision} guardarEnFicha={async () => {
                  await repositorio.obtenerEvento(evento.id);
                }}/>
              {evento.estado !== "desmentido" && <div className="op-linea mt-3">
                <button className="vt-boton" onClick={() => editar(evento)}>Editar parte</button>
                <button className="vt-boton" onClick={() => combinar(evento)}>Combinar partes</button>
              </div>}
            </section>
          ) : USA_MOCK && evento.pendiente_validacion && (
            <PanelValidacion
              evento={evento}
              onConfirmar={manejarConfirmar}
              onEditar={() => editar(evento)}
              onDescartar={manejarDescartar}
              onCombinar={() => combinar(evento)}
            />
          )}
        </div>

        <div className="animar-escalonado flex flex-col gap-5">
          <VigenciaEvento evento={evento} observaciones={observaciones} ahora={instantanea.ahora} />
          {!USA_MOCK && <div className="card-app op-ficha">
            <Bitacora clave={`e-${id}`} />
          </div>}
          {!!evento.intervenciones?.length && <section className="card-app op-ficha">
            <h2>Revisiones del equipo</h2>
            <ol className="op-historial">
              {evento.intervenciones.map((i) => <li key={i.id}>
                <span>{i.actor} · {formatearFechaHora(i.registrada_en)} ART</span>
                <p>{({ editar: "Edición", confirmar: "Confirmación", descartar: "Descarte",
                    reabrir: "Reapertura", combinar: "Unificación" } as Record<string,string>)[i.accion] ?? i.accion}
                  {i.nota && ` · ${i.nota}`}</p>
              </li>)}
            </ol>
          </section>}
          <LineaDeTiempo hitos={hitos} fuentes={fuentes} />
          <AmenazasRelacionadas consulta={vinculados} />
          <VerificacionAnalista verificaciones={verificaciones} />
        </div>

        <div className="animar-aparecer xl:col-span-2">
          <RevisionesEvento revisiones={revisiones} />
        </div>
      </div>

      {enEdicion && <DialogoEditar evento={enEdicion} onCerrar={() => editar(null)} />}
      {enCombinacion && <DialogoCombinar origen={enCombinacion} candidatos={instantanea.eventos}
        onCerrar={() => combinar(null)} />}
    </div>
  );
}
