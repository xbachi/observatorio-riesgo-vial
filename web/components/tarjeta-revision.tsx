"use client";

import { useState } from "react";
import Link from "next/link";
import { Badge } from "@/components/ui/badge";
import { BotonMultiEstado } from "@/components/ui/boton-multiestado";
import { useAvisos } from "@/components/ui/avisos";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";
import { BarraConfianza } from "@/components/barra-confianza";
import { guardarVeredicto, type Veredicto } from "@/app/(nucleo)/revision/acciones";
import type { FilaEvento, ObservacionConEvento } from "@/lib/consultas";
import {
  clasesEstadoEvento,
  clasesSeveridad,
  etiqueta,
  formatearFechaHora,
  formatearKm,
  formatearVigencia,
} from "@/lib/formato";

export function TarjetaRevision({
  evento,
  observaciones,
}: {
  evento: FilaEvento;
  observaciones: ObservacionConEvento[];
}) {
  const [notas, setNotas] = useState("");
  const [error, setError] = useState<string | null>(null);
  const { avisar } = useAvisos();

  /**
   * El botón muestra el resultado; el aviso deja constancia. Si falla se
   * RELANZA a propósito: `BotonMultiEstado` distingue `hecho` de `error`
   * mirando si la promesa reventó, y tragarse la excepción acá pintaría de
   * verde un veredicto que no se guardó.
   */
  async function decidir(veredicto: Veredicto) {
    setError(null);
    try {
      await guardarVeredicto(evento.id, veredicto, notas);
      avisar({
        estado: "INFO",
        clave: `veredicto-${evento.id}`,
        titulo: `Evento #${evento.id} marcado ${etiqueta(veredicto)}`,
        detalle: "Queda como verdad de campo para la calibración.",
      });
    } catch (e) {
      const mensaje = e instanceof Error ? e.message : "No se pudo guardar";
      setError(mensaje);
      avisar({
        estado: "WARNING",
        clave: `veredicto-error-${evento.id}`,
        titulo: `No se guardó el veredicto de #${evento.id}`,
        detalle: mensaje,
      });
      throw e;
    }
  }

  return (
    <Card className="gap-3 py-4">
      <CardHeader className="px-4">
        <CardTitle className="flex flex-wrap items-center gap-2 text-sm">
          <Badge variant="outline" className={clasesSeveridad(evento.severidad)}>
            {etiqueta(evento.severidad)}
          </Badge>
          <span>{etiqueta(evento.tipo)}</span>
          <span className="text-neutral-500">
            {evento.ruta ?? "sin ruta"} {formatearKm(evento.km_desde, evento.km_hasta)}
          </span>
          <Badge variant="outline" className={clasesEstadoEvento(evento.estado)}>
            {etiqueta(evento.estado)}
          </Badge>
          <span className="ml-auto text-[11px] font-normal text-neutral-500">
            #{evento.id}
          </span>
        </CardTitle>
        <p className="text-xs text-neutral-700">{evento.resumen ?? "Sin resumen"}</p>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-neutral-500">
          <span className="flex items-center gap-1">
            Confianza <BarraConfianza valor={evento.confianza} />
          </span>
          <span>Fuentes: {evento.cantidad_fuentes}</span>
          <span>
            Vigencia: {formatearVigencia(evento.vigencia_desde, evento.vigencia_hasta)}
          </span>
          <span>Primera vez: {formatearFechaHora(evento.primera_vez_visto)}</span>
          <span>Actualizado: {formatearFechaHora(evento.ultima_actualizacion)}</span>
          <span>
            {evento.provincia ?? "sin provincia"}
            {evento.localidad ? ` · ${evento.localidad}` : ""}
          </span>
        </div>
      </CardHeader>

      <CardContent className="space-y-3 px-4 text-xs">
        <div>
          <p className="mb-1 text-[11px] font-medium text-neutral-500">
            Observaciones ({observaciones.length})
          </p>
          {observaciones.length === 0 ? (
            <p className="text-neutral-400">Sin observaciones asociadas.</p>
          ) : (
            <ul className="space-y-1.5">
              {observaciones.map((o) => (
                <li
                  key={o.id}
                  className="rounded border border-neutral-200 bg-neutral-50 p-2"
                >
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="font-medium">
                      {o.fuente_nombre ?? "Fuente desconocida"}
                    </span>
                    <span className="text-[11px] text-neutral-500">
                      {etiqueta(o.extraido_por)}
                      {o.modelo_llm ? ` · ${o.modelo_llm}` : ""} ·{" "}
                      {formatearFechaHora(o.creado_en)}
                    </span>
                    {o.raw_document_id ? (
                      <Link
                        href={`/raw/${o.raw_document_id}`}
                        className="text-[11px] text-blue-700 underline"
                      >
                        crudo #{o.raw_document_id}
                      </Link>
                    ) : null}
                  </div>
                  <p className="mt-1 whitespace-pre-wrap text-neutral-800">
                    {o.descripcion_original}
                  </p>
                </li>
              ))}
            </ul>
          )}
        </div>

        <Textarea
          value={notas}
          onChange={(e) => setNotas(e.target.value)}
          placeholder="Notas de revisión (opcional)"
          rows={2}
          className="text-xs"
        />

        {error ? <p className="text-red-600">{error}</p> : null}

        <div className="flex flex-wrap items-center gap-1.5">
          <BotonMultiEstado
            tamano="sm"
            etiqueta="Correcto"
            etiquetaCargando="Guardando…"
            etiquetaHecho="Guardado"
            etiquetaError="No se guardó"
            clasesListo="bg-emerald-600 text-white hover:bg-emerald-700"
            onAccion={() => decidir("correcto")}
          />
          <BotonMultiEstado
            tamano="sm"
            etiqueta="Incorrecto"
            etiquetaCargando="Guardando…"
            etiquetaHecho="Guardado"
            etiquetaError="No se guardó"
            clasesListo="border border-orange-300 bg-white text-orange-800 hover:bg-orange-50"
            onAccion={() => decidir("incorrecto")}
          />
          <BotonMultiEstado
            tamano="sm"
            etiqueta="No es un evento vial"
            etiquetaCargando="Guardando…"
            etiquetaHecho="Guardado"
            etiquetaError="No se guardó"
            clasesListo="border border-red-300 bg-white text-red-800 hover:bg-red-50"
            onAccion={() => decidir("no_es_vial")}
          />
        </div>
      </CardContent>
    </Card>
  );
}
