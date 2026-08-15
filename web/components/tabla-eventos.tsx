"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Badge } from "@/components/ui/badge";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Separator } from "@/components/ui/separator";
import { BarraConfianza } from "@/components/barra-confianza";
import {
  clasesEstadoEvento,
  clasesSeveridad,
  etiqueta,
  formatearFechaHora,
  formatearFuentes,
  formatearKm,
  formatearVigencia,
  truncar,
} from "@/lib/formato";
import type { FilaEvento, ObservacionDetalle } from "@/lib/consultas";

type RespuestaDetalle = {
  evento: FilaEvento;
  observaciones: ObservacionDetalle[];
};

export function TablaEventos({
  eventos,
  eventoInicial = null,
}: {
  eventos: FilaEvento[];
  eventoInicial?: number | null;
}) {
  const [seleccionado, setSeleccionado] = useState<number | null>(eventoInicial);
  const [detalle, setDetalle] = useState<RespuestaDetalle | null>(null);
  const [cargando, setCargando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (seleccionado === null) return;
    let vigente = true;
    setCargando(true);
    setError(null);
    setDetalle(null);
    fetch(`/api/eventos/${seleccionado}`)
      .then(async (r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return (await r.json()) as RespuestaDetalle;
      })
      .then((d) => {
        if (vigente) setDetalle(d);
      })
      .catch((e: unknown) => {
        if (vigente) setError(e instanceof Error ? e.message : "Error");
      })
      .finally(() => {
        if (vigente) setCargando(false);
      });
    return () => {
      vigente = false;
    };
  }, [seleccionado]);

  return (
    <>
      <div className="overflow-x-auto rounded-md border border-neutral-200 bg-white">
        <Table className="text-xs">
          <TableHeader>
            <TableRow className="bg-neutral-100">
              <TableHead className="h-8">Sev.</TableHead>
              <TableHead className="h-8">Tipo</TableHead>
              <TableHead className="h-8">Ruta / km</TableHead>
              <TableHead className="h-8">Provincia</TableHead>
              <TableHead className="h-8">Resumen</TableHead>
              <TableHead className="h-8">Vigencia</TableHead>
              <TableHead
                className="h-8"
                title="Confianza del evento: Alta ≥ 80 % · Media 50–79 % · Baja < 50 %"
              >
                Confianza
              </TableHead>
              <TableHead
                className="h-8 text-right"
                title="Cuántas fuentes independientes reportaron el mismo hecho"
              >
                Fuentes
              </TableHead>
              <TableHead className="h-8">Estado</TableHead>
              <TableHead className="h-8">Actualizado</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {eventos.map((e) => (
              <TableRow
                key={e.id}
                onClick={() => setSeleccionado(e.id)}
                className="cursor-pointer hover:bg-neutral-50"
              >
                <TableCell className="py-1.5">
                  <Badge
                    variant="outline"
                    className={clasesSeveridad(e.severidad)}
                  >
                    {etiqueta(e.severidad)}
                  </Badge>
                </TableCell>
                <TableCell className="py-1.5 whitespace-nowrap">
                  {etiqueta(e.tipo)}
                </TableCell>
                <TableCell className="py-1.5 whitespace-nowrap">
                  <span className="font-medium">{e.ruta ?? "—"}</span>{" "}
                  <span className="text-neutral-500">
                    {formatearKm(e.km_desde, e.km_hasta)}
                  </span>
                </TableCell>
                <TableCell className="py-1.5">{e.provincia ?? "—"}</TableCell>
                <TableCell className="py-1.5 text-neutral-700">
                  <span className="block max-w-[28rem] truncate">
                    {truncar(e.resumen, 110)}
                  </span>
                </TableCell>
                <TableCell className="py-1.5 whitespace-nowrap text-neutral-600">
                  {formatearVigencia(e.vigencia_desde, e.vigencia_hasta)}
                  {e.es_futuro ? (
                    <Badge className="ml-1.5 bg-indigo-600 text-white">
                      FUTURO
                    </Badge>
                  ) : null}
                </TableCell>
                <TableCell className="py-1.5">
                  <BarraConfianza valor={e.confianza} />
                </TableCell>
                <TableCell
                  className="py-1.5 text-right tabular-nums"
                  title={`${formatearFuentes(e.cantidad_fuentes)} independiente(s) reportaron este hecho`}
                >
                  {e.cantidad_fuentes}
                </TableCell>
                <TableCell className="py-1.5">
                  <Badge
                    variant="outline"
                    className={clasesEstadoEvento(e.estado)}
                  >
                    {etiqueta(e.estado)}
                  </Badge>
                </TableCell>
                <TableCell className="py-1.5 whitespace-nowrap text-neutral-600">
                  {formatearFechaHora(e.ultima_actualizacion)}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>

      <Sheet
        open={seleccionado !== null}
        onOpenChange={(abierto) => {
          if (!abierto) setSeleccionado(null);
        }}
      >
        <SheetContent className="w-full overflow-y-auto sm:max-w-xl!">
          <SheetHeader>
            <SheetTitle>
              {detalle
                ? `${etiqueta(detalle.evento.tipo)} — ${detalle.evento.ruta ?? "sin ruta"}`
                : `Evento #${seleccionado ?? ""}`}
            </SheetTitle>
            <SheetDescription>
              {detalle?.evento.resumen ?? "Detalle del evento y sus observaciones."}
            </SheetDescription>
          </SheetHeader>
          <Separator />
          <div className="space-y-4 px-4 pb-6 text-xs">
            {cargando ? <p className="text-neutral-500">Cargando…</p> : null}
            {error ? (
              <p className="text-red-600">No se pudo cargar: {error}</p>
            ) : null}

            {detalle ? (
              <>
                <dl className="grid grid-cols-2 gap-x-3 gap-y-1.5">
                  <Dato titulo="Severidad">
                    <Badge
                      variant="outline"
                      className={clasesSeveridad(detalle.evento.severidad)}
                    >
                      {etiqueta(detalle.evento.severidad)}
                    </Badge>
                  </Dato>
                  <Dato titulo="Estado">
                    <Badge
                      variant="outline"
                      className={clasesEstadoEvento(detalle.evento.estado)}
                    >
                      {etiqueta(detalle.evento.estado)}
                    </Badge>
                  </Dato>
                  <Dato titulo="Tramo">
                    {formatearKm(
                      detalle.evento.km_desde,
                      detalle.evento.km_hasta,
                    )}
                  </Dato>
                  <Dato titulo="Provincia / localidad">
                    {detalle.evento.provincia ?? "—"}
                    {detalle.evento.localidad
                      ? ` · ${detalle.evento.localidad}`
                      : ""}
                  </Dato>
                  <Dato titulo="Vigencia">
                    {formatearVigencia(
                      detalle.evento.vigencia_desde,
                      detalle.evento.vigencia_hasta,
                    )}
                  </Dato>
                  <Dato titulo="Corredores">
                    {detalle.evento.corredores?.length
                      ? detalle.evento.corredores.join(", ")
                      : "—"}
                  </Dato>
                  <Dato titulo="Confianza">
                    <BarraConfianza valor={detalle.evento.confianza} />
                  </Dato>
                  <Dato titulo="Fuentes independientes">
                    {formatearFuentes(detalle.evento.cantidad_fuentes)}
                  </Dato>
                  <Dato titulo="Primera vez visto">
                    {formatearFechaHora(detalle.evento.primera_vez_visto)}
                  </Dato>
                  <Dato titulo="Última actualización">
                    {formatearFechaHora(detalle.evento.ultima_actualizacion)}
                  </Dato>
                </dl>

                <div>
                  <h3 className="mb-2 text-sm font-medium">
                    Observaciones ({detalle.observaciones.length})
                  </h3>
                  {detalle.observaciones.length === 0 ? (
                    <p className="text-neutral-500">
                      Este evento no tiene observaciones asociadas.
                    </p>
                  ) : (
                    <ul className="space-y-2">
                      {detalle.observaciones.map((o) => (
                        <li
                          key={o.id}
                          className="rounded border border-neutral-200 bg-neutral-50 p-2"
                        >
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="font-medium">
                              {o.fuente_nombre ?? "Fuente desconocida"}
                            </span>
                            <Badge variant="outline">{etiqueta(o.tipo)}</Badge>
                            <span className="text-neutral-500">
                              {o.ruta ?? "sin ruta"}{" "}
                              {formatearKm(o.km_desde, o.km_hasta)}
                            </span>
                          </div>
                          <p className="mt-1.5 whitespace-pre-wrap text-neutral-800">
                            {o.descripcion_original}
                          </p>
                          <div className="mt-1.5 flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-neutral-500">
                            <span>Extraído por: {etiqueta(o.extraido_por)}</span>
                            {o.modelo_llm ? (
                              <span>Modelo: {o.modelo_llm}</span>
                            ) : null}
                            <span>
                              Confianza extracción:{" "}
                              {o.confianza_extraccion ?? "—"}
                            </span>
                            <span>{formatearFechaHora(o.creado_en)}</span>
                            {o.raw_document_id ? (
                              <Link
                                href={`/raw/${o.raw_document_id}`}
                                className="text-blue-700 underline"
                              >
                                Ver documento crudo #{o.raw_document_id}
                              </Link>
                            ) : (
                              <span>Sin documento crudo</span>
                            )}
                          </div>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </>
            ) : null}
          </div>
        </SheetContent>
      </Sheet>
    </>
  );
}

function Dato({
  titulo,
  children,
}: {
  titulo: string;
  children: React.ReactNode;
}) {
  return (
    <div>
      <dt className="text-[11px] text-neutral-500">{titulo}</dt>
      <dd className="text-neutral-900">{children}</dd>
    </div>
  );
}
