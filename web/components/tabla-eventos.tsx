"use client";

import { consultarTablero } from "@/lib/nucleo/consulta-tablero";
import { useEffect, useState } from "react";
import Link from "next/link";
import { useParametroUrl } from "@/lib/nucleo/url";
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
  ADVERTENCIA_FENOMENO,
  REVISAR_EMISION,
  emisionPosterior,
  esAvisoDeAgua,
  horaIncierta,
  resumenParte,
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
      <p className="text-muted-foreground text-[11px]">
        Sin geometría: no se puede saber qué hay cerca.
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
          <div className="text-[11px] font-medium text-foreground">
            {ETIQUETA_CATEGORIA[cat]}
          </div>
          {filas.length === 0 ? (
            <p className="text-muted-foreground text-[11px]">
              Ninguno a {topeKm} km.
            </p>
          ) : (
            <ul className="mt-1 space-y-1">
              {filas.map((s) => (
                <li
                  key={s.id}
                  className="rounded-(--radio-control) border border-border bg-muted/30 p-2"
                >
                  <div className="flex flex-wrap items-baseline gap-2">
                    <span className="font-medium text-foreground">{s.nombre}</span>
                    <span className="tabular-nums text-muted-foreground text-[10px]">
                      a {formatearDistancia(s.distancia_m)}
                    </span>
                    {s.atencion_24h ? (
                      <Badge variant="outline" className="text-[10px]">24 h</Badge>
                    ) : null}
                  </div>
                  <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-[10px] text-muted-foreground">
                    <span>{s.telefono ?? "sin teléfono"}</span>
                    {s.localidad ? <span>{s.localidad}</span> : null}
                    {s.camas != null ? <span>{s.camas} camas</span> : null}
                    <span>
                      {s.actualizado_en
                        ? `actualizado ${formatearFecha(s.actualizado_en)}`
                        : "sin fecha"}
                    </span>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      ))}
      <p className="text-[10px] text-muted-foreground">
        Línea recta, no por ruta. Es contexto operativo: no cambia la amenaza.
      </p>
    </div>
  );
}

export function TablaEventos({ eventos }: { eventos: FilaEvento[] }) {
  const [parametro, cambiarSeleccion] = useParametroUrl("evento", null);
  const id = Number(parametro);
  const seleccionado = Number.isSafeInteger(id) && id > 0 ? id : null;
  const [intento, reintentar] = useState(0);
  const [respuesta, setDetalle] = useState<RespuestaDetalle | null>(null);
  const detalle = respuesta?.evento.id === seleccionado ? respuesta : null;
  const [cargando, setCargando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (seleccionado === null) {
      setDetalle(null);
      setError(null);
      setCargando(false);
      return;
    }
    const controlador = new AbortController();
    let vigente = true;
    setCargando(true);
    setError(null);
    setDetalle(null);
    consultarTablero(`/api/eventos/${seleccionado}`, {
      signal: AbortSignal.any([controlador.signal, AbortSignal.timeout(20000)]), cache: "no-store",
    })
      .then(async (r) => {
        if (r.status === 401) {
          throw new Error("sesion");
        }
        if (r.status === 404) throw new Error("inexistente");
        if (!r.ok) throw new Error();
        return (await r.json()) as RespuestaDetalle;
      })
      .then((d) => {
        if (vigente) setDetalle(d);
      })
      .catch((e: unknown) => {
        if (vigente) setError(e instanceof Error && e.message === "inexistente" ? "No se encontró este parte." :
          e instanceof Error && e.message === "sesion" ? "La sesión venció. Ingresá en otra pestaña y reintentá." :
          "No se pudo cargar el detalle. Revisá la conexión.");
      })
      .finally(() => {
        if (vigente) setCargando(false);
      });
    return () => {
      vigente = false;
      controlador.abort();
    };
  }, [seleccionado, intento]);

  return (
    <>
      {eventos.length > 0 && <div className="card-app min-w-0 overflow-hidden">
        <Table aria-label="Resultados de partes" className="text-xs">
          <TableHeader>
            <TableRow className="bg-muted">
              <TableHead className="h-9 text-foreground">Sev.</TableHead>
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
                title="Cómo lo describe la fuente. Consultá el inicio y fin en la columna Cuándo."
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
                onClick={() => cambiarSeleccion(String(e.id))}
                className="transicion-rapida cursor-pointer hover:bg-muted"
              >
                <TableCell className="py-1.5 text-foreground">
                  <Badge
                    variant="outline"
                    className={clasesSeveridad(e.severidad)}
                  >
                    {etiqueta(e.severidad)}
                  </Badge>
                </TableCell>
                <TableCell className="py-1.5 whitespace-nowrap text-foreground">
                  <button type="button" aria-haspopup="dialog"
                    aria-label={`Ver detalle del parte #${e.id} · ${etiqueta(e.tipo)} · ${ubicacionEvento(e).principal}`}
                    className="inline-flex min-h-8 items-center rounded px-1 text-left font-medium underline underline-offset-2 focus-visible:outline-ring"
                    onClick={(ev) => { ev.stopPropagation(); cambiarSeleccion(String(e.id)); }}>
                    {etiqueta(e.tipo)}
                  </button>
                  {e.es_futuro && <span className="block text-[11px] text-muted-foreground">Inicio futuro</span>}
                </TableCell>
                <TableCell className="py-1.5 whitespace-nowrap text-foreground">
                  <CeldaUbicacion evento={e} />
                </TableCell>
                <TableCell className="py-1.5 text-foreground">{e.provincia ?? "—"}</TableCell>
                <TableCell className="py-1.5">
                  <Badge
                    variant="outline"
                    className={clasesNaturaleza(e.naturaleza_ventana)}
                    title={glosaNaturaleza(e.naturaleza_ventana)}
                  >
                    {etiqueta(e.naturaleza_ventana)}
                  </Badge>
                </TableCell>
                <TableCell className="py-1.5 text-foreground">
                  <span className="block max-w-[28rem] truncate">
                    {truncar(e.resumen && resumenParte(e.resumen, e.tipo), 110)}
                  </span>
                </TableCell>
                <TableCell
                  className="py-1.5 whitespace-nowrap text-muted-foreground"
                  suppressHydrationWarning
                >
                  <CeldaCuando evento={e} />
                </TableCell>
                <TableCell className="py-1.5">
                  <BarraConfianza valor={e.confianza} />
                </TableCell>
                <TableCell
                  className="py-1.5 text-right tabular-nums text-foreground"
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
                  className="py-1.5 whitespace-nowrap text-muted-foreground"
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
      </div>}

      <Sheet
        open={seleccionado !== null}
        onOpenChange={(abierto) => {
          if (!abierto) cambiarSeleccion(null);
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
              {detalle && esAvisoDeAgua(detalle.evento.tipo) && <>{ADVERTENCIA_FENOMENO} </>}
              {detalle?.evento.resumen ? resumenParte(detalle.evento.resumen, detalle.evento.tipo) : "Detalle del evento y sus observaciones."}
            </SheetDescription>
          </SheetHeader>
          <Separator />
          <div className="space-y-4 px-4 pb-6 text-[11px]">
            {cargando ? <p className="text-muted-foreground">Cargando…</p> : null}
            {error ? (
              <div role="alert" className="space-y-2 text-sm text-foreground">
                <p>{error}</p>
                {error.startsWith("La sesión") && <a className="mr-3 underline" href="/login" target="_blank" rel="noopener">Ingresar</a>}
                <button type="button" className="rounded border border-border px-3 py-2" onClick={() => reintentar((n) => n + 1)}>Reintentar</button>
              </div>
            ) : null}

            {detalle ? (
              <>
                <Link className="inline-flex min-h-9 items-center rounded border border-border px-3 text-xs font-medium hover:bg-accent"
                  href={`/eventos/${detalle.evento.id}`}>Abrir ficha completa</Link>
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
                    {formatearFechaHora(detalle.evento.publicado_en)}
                    {horaIncierta(detalle.evento.publicado_en, detalle.observaciones) &&
                      <span className="block text-xs">{REVISAR_EMISION}</span>}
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
                    <p className="text-muted-foreground text-[11px]">
                      Sin observaciones.
                    </p>
                  ) : (
                    <ul className="space-y-2">
                      {detalle.observaciones.map((o) => (
                        <li
                          key={o.id}
                          className="rounded-(--radio-control) border border-border bg-muted/30 p-2"
                        >
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="font-medium text-foreground">
                              {o.fuente_nombre ?? "Desconocida"}
                            </span>
                            <Badge variant="outline" className="text-[10px]">{etiqueta(o.tipo)}</Badge>
                            <Badge
                              variant="outline"
                              className={`text-[10px] ${clasesNaturaleza(o.naturaleza_ventana)}`}
                              title={glosaNaturaleza(o.naturaleza_ventana)}
                            >
                              {etiqueta(o.naturaleza_ventana)}
                            </Badge>
                            <span className="text-muted-foreground text-[10px]">
                              {esFrontera(o.tipo)
                                ? `Paso ${o.localidad ?? "sin nombre"}`
                                : `${o.ruta ?? "sin ruta"} ${formatearKm(
                                    o.km_desde,
                                    o.km_hasta,
                                  )}`}
                            </span>
                          </div>
                          <p className="mt-1.5 whitespace-pre-wrap text-foreground text-[11px]">
                            {o.descripcion_original}
                          </p>
                          <div className="mt-1.5 flex flex-wrap gap-x-3 gap-y-1 text-[10px] text-muted-foreground">
                            <span>Extraído: {etiqueta(o.extraido_por)}</span>
                            {o.modelo_llm ? (
                              <span>Modelo: {o.modelo_llm}</span>
                            ) : null}
                            <span>
                              Confianza: {o.confianza_extraccion ?? "—"}
                            </span>
                            <span>
                              {formatearFechaHora(o.creado_en)}
                            </span>
                            {o.publicado_en ? (
                              <span>
                                {emisionPosterior(o.publicado_en, o.creado_en) ? "Emisión a verificar" : "Publicado"} {formatearFechaHora(o.publicado_en)}
                              </span>
                            ) : null}
                            {o.raw_document_id ? (
                              <Link
                                href={`/raw/${o.raw_document_id}`}
                                className="text-ring hover:underline"
                              >
                                Documento #{o.raw_document_id}
                              </Link>
                            ) : (
                              <span>Sin documento</span>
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
      <span className="font-medium text-foreground">{principal}</span>
      {secundario ? (
        <span className="text-muted-foreground"> {secundario}</span>
      ) : null}
      {esFrontera(evento.tipo) ? (
        <span className="ml-1 text-[10px] text-muted-foreground">(sin ruta)</span>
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
      <span className="text-muted-foreground">
        {evento.publicado_en ? (
          <>
            parte del {formatearFechaHora(evento.publicado_en)}
            <span className="block text-[10px]">
              sin ventana
            </span>
          </>
        ) : (
          "sin ventana"
        )}
      </span>
    );
  }

  return (
    <>
      {formatearVigencia(desde, hasta)}
      {evento.es_futuro ? (
        <Badge className="ml-1.5 bg-ring text-card">
          en {formatearEn(desde)}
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
      <dt className="text-[10px] text-muted-foreground">{titulo}</dt>
      <dd className="text-foreground">{children}</dd>
    </div>
  );
}
