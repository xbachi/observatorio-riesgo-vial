'use client';

import { useState } from 'react';
import Link from 'next/link';

import { anunciar } from '@/components/nucleo/cascara/anunciador';
import { DialogoCombinar } from '@/components/nucleo/eventos/dialogo-combinar';
import { DialogoEditar } from '@/components/nucleo/eventos/dialogo-editar';
import { PanelValidacion } from '@/components/nucleo/eventos/panel-validacion';
import { repositorio, useEvento, useInstantanea } from '@/data';
import type { CambiosEdicion } from '@/data';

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
export function PantallaFicha({ id }: PantallaFichaProps) {
  const detalle = useEvento(id);
  const instantanea = useInstantanea();
  const [dialogoEditarAbierto, setDialogoEditarAbierto] = useState(false);
  const [dialogoCombinarAbierto, setDialogoCombinarAbierto] = useState(false);

  if (detalle === undefined) {
    return <EsqueletoFicha />;
  }

  if (detalle === null) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-3 p-6 text-center">
        <p className="text-sm font-medium text-foreground">Evento #{id} no existe en el escenario actual</p>
        <Link href="/mapa" className="text-xs text-muted-foreground underline-offset-2 hover:text-foreground hover:underline">
          ← Volver al mapa
        </Link>
      </div>
    );
  }

  const { evento, observaciones, documentos, revisiones, amenazas, hitos, fuentes, verificaciones } = detalle;

  async function manejarConfirmar() {
    await repositorio.validacion.confirmar(evento.id);
    anunciar(`Evento #${evento.id} confirmado`);
  }

  async function manejarDescartar(veredicto: 'incorrecto' | 'no_es_vial') {
    await repositorio.validacion.descartar(evento.id, veredicto);
    anunciar(`Evento #${evento.id} descartado`);
  }

  async function manejarGuardarEdicion(cambios: CambiosEdicion) {
    await repositorio.validacion.editar(evento.id, cambios);
    anunciar(`Evento #${evento.id} editado`);
  }

  async function manejarCombinar(idDestino: number) {
    const idOrigen = evento.id;
    await repositorio.validacion.combinar(idOrigen, idDestino);
    anunciar(`Evento #${idOrigen} combinado en #${idDestino}`);
    setDialogoCombinarAbierto(false);
  }

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto grid max-w-[1600px] grid-cols-1 gap-5 p-5 xl:grid-cols-[minmax(0,1fr)_420px]">
        <div className="animar-escalonado flex flex-col gap-5">
          <EncabezadoFicha evento={evento} />
          <MapaFicha evento={evento} observaciones={observaciones} documentos={documentos} amenazas={amenazas} />
          <EvidenciaObservaciones observaciones={observaciones} documentos={documentos} fuentes={fuentes} cantidadFuentes={evento.cantidad_fuentes} />
          {evento.contradicciones.length > 0 && <PanelConflicto evento={evento} observaciones={observaciones} fuentes={fuentes} />}
          {evento.pendiente_validacion && (
            <PanelValidacion
              evento={evento}
              onConfirmar={manejarConfirmar}
              onEditar={() => setDialogoEditarAbierto(true)}
              onDescartar={manejarDescartar}
              onCombinar={() => setDialogoCombinarAbierto(true)}
            />
          )}
        </div>

        <div className="animar-escalonado flex flex-col gap-5">
          <VigenciaEvento evento={evento} ahora={instantanea.ahora} />
          <LineaDeTiempo hitos={hitos} fuentes={fuentes} />
          <AmenazasRelacionadas amenazas={amenazas} />
          <VerificacionAnalista verificaciones={verificaciones} />
        </div>

        <div className="animar-aparecer xl:col-span-2">
          <RevisionesEvento revisiones={revisiones} />
        </div>
      </div>

      <DialogoEditar evento={evento} abierto={dialogoEditarAbierto} onCerrar={() => setDialogoEditarAbierto(false)} onGuardar={manejarGuardarEdicion} />
      <DialogoCombinar origen={evento} candidatos={instantanea.eventos} abierto={dialogoCombinarAbierto} onCerrar={() => setDialogoCombinarAbierto(false)} onCombinar={manejarCombinar} />
    </div>
  );
}
