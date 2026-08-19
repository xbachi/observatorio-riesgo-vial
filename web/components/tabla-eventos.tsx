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
import { HistorialRevisiones } from "@/components/historial-revisiones";
import {
  clasesEstadoEvento,
  clasesNaturaleza,
  clasesSeveridad,
  esFrontera,
  etiqueta,
  formatearEn,
  formatearFecha,
  formatearFechaHora,
  formatearFuentes,
  formatearHace,
  formatearKm,
  formatearVigencia,
  glosaNaturaleza,
  truncar,
  ubicacionEvento,
} from "@/lib/formato";
import type {
  FilaEvento,
  FilaRevision,
  ObservacionDetalle,
  ServicioCerca,
} from "@/lib/consultas";

type RespuestaDetalle = {
  evento: FilaEvento;
  observaciones: ObservacionDetalle[];
  revisiones: FilaRevision[];
  servicios: { tiene_geometria: boolean; servicios: ServicioCerca[] };
};

/**
 * El mismo tope que `TOPE_SERVICIOS_CERCA_M` en `lib/consultas.ts`, repetido
 * acá como literal a propósito: esto es un componente de cliente y un import de
 * valor desde `lib/consultas` arrastraría postgres.js al bundle del navegador.
 * Sólo se usa para redactar el "ninguno a menos de X km".
 */
const TOPE_SERVICIOS_CERCA_M = 25_000;

const ETIQUETA_CATEGORIA: Record<string, string> = {
  hospital: "Hospitales",
  comisaria: "Comisarías",
  bomberos: "Bomberos",
};

function formatearDistancia(metros: number) {
  return metros < 1000
    ? `${Math.round(metros)} m`
    : `${(metros / 1000).toFixed(1)} km`;
}

/**
 * Qué servicios de emergencia hay cerca del evento (catálogo CIPET).
 *
 * Es CONTEXTO, no inferencia: no cambia la severidad ni la amenaza del tramo.
 * Contesta qué hay cerca si el tramo se corta, no si va a cortarse.
 *
 * La ausencia se PUBLICA: cuando no hay ninguno dentro del tope se dice con
 * esas palabras, porque un panel vacío se lee como "no se buscó". Y la fecha
 * del registro se muestra siempre — el catálogo es de 2021-2023 y un hospital
 * de 2022 presentado sin fecha se lee como si fuera de hoy.
 */
function ServiciosCerca({
  servicios,
  tieneGeometria,
}: {
  servicios: ServicioCerca[];
  tieneGeometria: boolean;
}) {
  const topeKm = Math.round(TOPE_SERVICIOS_CERCA_M / 1000);
  if (!tieneGeometria) {
    return (
      <p className="text-neutral-500">
        El evento no tiene geometría, así que no se puede decir qué hay cerca.
      </p>
    );
  }
  const porCategoria = Object.keys(ETIQUETA_CATEGORIA).map((cat) => ({
    cat,
    filas: servicios.filter((s) => s.categoria === cat),
  }));
  return (
    <div className="space-y-2">
      {porCategoria.map(({ cat, filas }) => (
        <div key={cat}>
          <div className="text-[11px] font-medium text-neutral-600">
            {ETIQUETA_CATEGORIA[cat]}
          </div>
          {filas.length === 0 ? (
            <p className="text-neutral-500">
              Ninguno a menos de {topeKm} km.
            </p>
          ) : (
            <ul className="mt-1 space-y-1">
              {filas.map((s) => (
                <li
                  key={s.id}
                  className="rounded border border-neutral-200 bg-neutral-50 p-2"
                >
                  <div className="flex flex-wrap items-baseline gap-2">
                    <span className="font-medium">{s.nombre}</span>
                    <span className="tabular-nums text-neutral-600">
                      a {formatearDistancia(s.distancia_m)}
                    </span>
                    {s.atencion_24h ? (
                      <Badge variant="outline">24 h</Badge>
                    ) : null}
                  </div>
                  <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-neutral-500">
                    <span>{s.telefono ?? "sin teléfono en el catálogo"}</span>
                    {s.localidad ? <span>{s.localidad}</span> : null}
                    {s.camas != null ? <span>{s.camas} camas</span> : null}
                    <span>
                      Dato del catálogo,{" "}
                      {s.actualizado_en
                        ? `actualizado ${formatearFecha(s.actualizado_en)}`
                        : "sin fecha de actualización"}
                    </span>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      ))}
      <p className="text-[11px] text-neutral-500">
        Distancia en línea recta al punto del servicio, no por ruta. Es contexto
        operativo: no entra al motor de riesgo ni cambia la amenaza del tramo.
      </p>
    </div>
  );
}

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
              <TableHead
                className="h-8"
                title="Ruta y km, o nombre del paso cuando el evento es fronterizo"
              >
                Ruta / km · paso
              </TableHead>
              <TableHead className="h-8">Provincia</TableHead>
              <TableHead
                className="h-8"
                title="Hecho = está pasando · Anuncio y Pronóstico = todavía no pasó"
              >
                Qué es
              </TableHead>
              <TableHead className="h-8">Resumen</TableHead>
              <TableHead className="h-8">Cuándo</TableHead>
              <TableHead
                className="h-8"
                title="Confianza del evento: Alta ≥ 80 % · Media 50–79 % · Baja < 50 %"
              >
                Confianza
              </TableHead>
              {/*
                `cantidad_fuentes` es una columna de `events` que cuenta
                `source_id` distintos: cuántas fuentes PUBLICARON el hecho. No
                se recalcula acá por `linaje_raiz` (migración 067) a propósito:
                es el mismo número que guarda `event_revisiones` y que imprime
                `cli.py`, y hacerlo divergir sólo en la UI haría imposible leer
                el historial. Lo que se corrigió es la etiqueta: decía
                "independientes", y desde la 067 eso significa otra cosa —dos
                fuentes del mismo linaje son un solo testigo y no suman
                confianza—, así que la columna prometía una corroboración que
                el número no respalda. La corroboración se lee en la barra de
                confianza de al lado, que sí colapsa por linaje.
              */}
              <TableHead
                className="h-8 text-right"
                title="Cuántas fuentes publicaron el mismo hecho. No es corroboración: dos fuentes del mismo linaje (una republica a la otra) son un solo testigo y no suben la confianza"
              >
                Fuentes
              </TableHead>
              <TableHead className="h-8">Estado</TableHead>
              <TableHead
                className="h-8"
                title="Antigüedad del dato: cuándo lo reportó por última vez alguna fuente"
              >
                Antigüedad
              </TableHead>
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
                  <CeldaUbicacion evento={e} />
                </TableCell>
                <TableCell className="py-1.5">{e.provincia ?? "—"}</TableCell>
                <TableCell className="py-1.5">
                  <Badge
                    variant="outline"
                    className={clasesNaturaleza(e.naturaleza_ventana)}
                    title={glosaNaturaleza(e.naturaleza_ventana)}
                  >
                    {etiqueta(e.naturaleza_ventana)}
                  </Badge>
                </TableCell>
                <TableCell className="py-1.5 text-neutral-700">
                  <span className="block max-w-[28rem] truncate">
                    {truncar(e.resumen, 110)}
                  </span>
                </TableCell>
                <TableCell
                  className="py-1.5 whitespace-nowrap text-neutral-600"
                  suppressHydrationWarning
                >
                  <CeldaCuando evento={e} />
                </TableCell>
                <TableCell className="py-1.5">
                  <BarraConfianza valor={e.confianza} />
                </TableCell>
                <TableCell
                  className="py-1.5 text-right tabular-nums"
                  title={`${formatearFuentes(e.cantidad_fuentes)} publicaron este hecho`}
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
                <TableCell
                  className="py-1.5 whitespace-nowrap text-neutral-600"
                  title={`Última actualización: ${formatearFechaHora(
                    e.ultima_actualizacion,
                  )}`}
                  // La antigüedad se calcula contra el reloj: entre el render
                  // del servidor y la hidratación puede cruzar un minuto.
                  suppressHydrationWarning
                >
                  {formatearHace(e.ultima_actualizacion)}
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
                ? `${etiqueta(detalle.evento.tipo)} — ${
                    ubicacionEvento(detalle.evento).principal
                  }`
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
                  <Dato titulo="Qué es este dato">
                    <Badge
                      variant="outline"
                      className={clasesNaturaleza(
                        detalle.evento.naturaleza_ventana,
                      )}
                    >
                      {etiqueta(detalle.evento.naturaleza_ventana)}
                    </Badge>
                    <span className="mt-0.5 block text-[11px] text-neutral-500">
                      {glosaNaturaleza(detalle.evento.naturaleza_ventana)}
                    </span>
                  </Dato>
                  <Dato titulo="Cuándo ocurre">
                    {formatearVigencia(
                      detalle.evento.ocurrido_desde ??
                        detalle.evento.vigencia_desde,
                      detalle.evento.ocurrido_hasta ??
                        detalle.evento.vigencia_hasta,
                    )}
                  </Dato>
                  <Dato titulo="Publicado por la fuente">
                    {detalle.evento.publicado_en
                      ? `${formatearFechaHora(detalle.evento.publicado_en)} (${formatearHace(
                          detalle.evento.publicado_en,
                        )})`
                      : "—"}
                  </Dato>
                  <Dato titulo="Corredores">
                    {detalle.evento.corredores?.length
                      ? detalle.evento.corredores.join(", ")
                      : "—"}
                  </Dato>
                  <Dato titulo="Confianza">
                    <BarraConfianza valor={detalle.evento.confianza} />
                  </Dato>
                  {/* Ver el comentario de la columna "Fuentes": el número
                      cuenta `source_id`, o sea quién lo publicó. Quiénes son
                      está abajo, en la lista de observaciones. */}
                  <Dato titulo="Fuentes que lo publicaron">
                    {formatearFuentes(detalle.evento.cantidad_fuentes)}
                  </Dato>
                  <Dato titulo="Primera vez visto">
                    {formatearFechaHora(detalle.evento.primera_vez_visto)}
                  </Dato>
                  <Dato titulo="Última actualización">
                    {formatearFechaHora(detalle.evento.ultima_actualizacion)}{" "}
                    <span className="text-neutral-500">
                      ({formatearHace(detalle.evento.ultima_actualizacion)})
                    </span>
                  </Dato>
                </dl>

                <div>
                  <h3 className="mb-2 text-sm font-medium">
                    Historial de revisiones ({detalle.revisiones?.length ?? 0})
                  </h3>
                  <HistorialRevisiones revisiones={detalle.revisiones ?? []} />
                </div>

                <div>
                  <h3 className="mb-2 text-sm font-medium">
                    Servicios cerca (
                    {detalle.servicios?.servicios.length ?? 0})
                  </h3>
                  <ServiciosCerca
                    servicios={detalle.servicios?.servicios ?? []}
                    tieneGeometria={Boolean(detalle.servicios?.tiene_geometria)}
                  />
                </div>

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
                            <Badge
                              variant="outline"
                              className={clasesNaturaleza(o.naturaleza_ventana)}
                              title={glosaNaturaleza(o.naturaleza_ventana)}
                            >
                              {etiqueta(o.naturaleza_ventana)}
                            </Badge>
                            <span className="text-neutral-500">
                              {esFrontera(o.tipo)
                                ? `Paso ${o.localidad ?? "sin nombre"}`
                                : `${o.ruta ?? "sin ruta"} ${formatearKm(
                                    o.km_desde,
                                    o.km_hasta,
                                  )}`}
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
                            <span>
                              Ingestado {formatearFechaHora(o.creado_en)} (
                              {formatearHace(o.creado_en)})
                            </span>
                            {o.publicado_en ? (
                              <span>
                                Publicado {formatearFechaHora(o.publicado_en)}
                              </span>
                            ) : null}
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

/**
 * Ubicación de un evento. Los eventos fronterizos (73 pasos cerrados hoy) no
 * tienen ruta ni km: si se mostrara la columna «Ruta / km» quedaría vacía y el
 * evento se leería como si no se supiera dónde pasa. Se muestra el paso.
 */
function CeldaUbicacion({ evento }: { evento: FilaEvento }) {
  const { principal, secundario } = ubicacionEvento(evento);
  return (
    <>
      <span className="font-medium">{principal}</span>
      {secundario ? (
        <span className="text-neutral-500"> {secundario}</span>
      ) : null}
      {esFrontera(evento.tipo) ? (
        <span className="ml-1 text-[10px] text-neutral-400">(sin ruta)</span>
      ) : null}
    </>
  );
}

/**
 * Cuándo pasa (o va a pasar) el fenómeno, según `ocurrido_desde/hasta`.
 * Si la fuente no declara ventana, se cae a `publicado_en` (fecha del parte) y
 * se dice explícitamente que es eso, no la ventana del hecho.
 */
function CeldaCuando({ evento }: { evento: FilaEvento }) {
  const desde = evento.ocurrido_desde ?? evento.vigencia_desde;
  const hasta = evento.ocurrido_hasta ?? evento.vigencia_hasta;

  if (!desde && !hasta) {
    return (
      <span className="text-neutral-500">
        {evento.publicado_en ? (
          <>
            parte del {formatearFechaHora(evento.publicado_en)}
            <span className="block text-[10px] text-neutral-400">
              sin ventana declarada
            </span>
          </>
        ) : (
          "sin ventana declarada"
        )}
      </span>
    );
  }

  return (
    <>
      {formatearVigencia(desde, hasta)}
      {evento.es_futuro ? (
        <Badge className="ml-1.5 bg-indigo-600 text-white">
          empieza {formatearEn(desde)}
        </Badge>
      ) : null}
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
