import Link from "next/link";
import {
  AvisoAmenazas,
  AvisoHidrico,
  AvisoRiesgo,
  BadgeEstadoAmenaza,
  ContadoresAmenazas,
  EtiquetasFenomenos,
  NotaMetodologica,
  Probabilidad,
  Riesgo,
  SelectorVentana,
} from "@/components/amenazas-ui";
import {
  LeyendaAlertas,
  MarcadorAlertas,
  TarjetaAlerta,
} from "@/components/alertas-ui";
import { EstadoVacio } from '@/components/estado-vacio';
import {
  agruparAmenazas,
  contarAmenazas,
  contarPorSenal,
  esGrupoHidrico,
  etiquetaGrupo,
  formatearRiesgo,
  priorizar,
  resumirPorRuta,
  type GrupoAmenaza,
  type ListaPriorizada,
  type ResumenRuta,
} from "@/lib/amenazas";
import {
  alertasExpiradasSinResponder,
  coberturaExposicion,
  contarAlertas,
  listarAlertas,
  listarAmenazas,
  metaAmenazas,
  rendimientoAlertas,
} from "@/lib/consultas";
import {
  UMBRALES_AMENAZA,
  esVentanaValida,
  formatearFechaHora,
  formatearHace,
  formatearKm,
  formatearNumero,
  formatearProbabilidadAmenaza,
  formatearVentana,
} from "@/lib/formato";

export const dynamic = "force-dynamic";

const VENTANA_POR_DEFECTO = 24;

type Busqueda = Record<string, string | string[] | undefined>;

export default async function PaginaAmenazas({
  searchParams,
}: {
  searchParams: Promise<Busqueda>;
}) {
  const params = await searchParams;
  const cruda = Array.isArray(params.ventana) ? params.ventana[0] : params.ventana;
  const pedida = Number(cruda);
  const ventana = esVentanaValida(pedida) ? pedida : VENTANA_POR_DEFECTO;
  const historico = params.alertas === "historico";
  const pendientes = params.alertas === "pendientes";
  const entero = (v?: string | string[]) => typeof v === "string" && /^[1-9]\d{0,14}$/.test(v) ? Number(v) : null;
  const aviso = entero(params.aviso);
  const tamano = 15;
  const [filas,meta,cobertura,conteoAlertas,marcador,vencidasSinResponder] = await Promise.all([
    listarAmenazas(ventana),
    metaAmenazas(ventana),
    coberturaExposicion(),
    contarAlertas(historico, pendientes ? null : ventana),
    rendimientoAlertas(),
    alertasExpiradasSinResponder(ventana),
  ]);
  const total = pendientes ? conteoAlertas.sin_responder : conteoAlertas.total;
  const paginas = Math.max(1,Math.ceil(total/tamano));
  const pagina = Math.min(paginas,entero(params.pagina) ?? 1);
  const inicio = (pagina-1)*tamano;
  const alertas = aviso
    ? await listarAlertas(1,false,true,null,0,aviso,true)
    : await listarAlertas(tamano,pendientes,historico,pendientes ? null : ventana,inicio,null,true);
  const ir = (p: number) => `/amenazas?ventana=${ventana}&pagina=${p}${historico ?
    "&alertas=historico" : pendientes ? "&alertas=pendientes" : ""}`;

  const conteo = contarAmenazas(filas);
  const porSenal = contarPorSenal(filas);
  const hayHidrologia = filas.some((f) => f.senales.some(esGrupoHidrico));

  // Los dos bloques se PRIORIZAN por riesgo, y los que no tienen dato de
  // tránsito quedan en su propia sublista ordenada por probabilidad. Ver
  // `priorizar()`: no se los ordena con un riesgo cero inventado.
  const cierres = priorizar(agruparAmenazas(filas.filter((f) => f.forzada_por_cierre)));
  const inferencias = priorizar(
    agruparAmenazas(filas.filter((f) => !f.forzada_por_cierre && f.estado !== "INFO")),
  );
  const gruposConRiesgo =
    cierres.priorizados.length + inferencias.priorizados.length;
  const gruposSinExposicion =
    cierres.sin_exposicion.length + inferencias.sin_exposicion.length;
  const informativas = resumirPorRuta(
    filas.filter((f) => !f.forzada_por_cierre && f.estado === "INFO"),
  );

  return (
    <div className="op-pagina op-amenazas">
      <header className="op-cabecera">
        <div><h1>Amenazas y alertas</h1>
          <p>Evaluación por tramo · {formatearVentana(ventana)} · {meta.ultima ? formatearHace(meta.ultima) : "Sin evaluación"}</p>
        </div>
        <SelectorVentana ventana={ventana} alertas={historico ? "historico" : undefined}/>
      </header>
      <div className="op-contexto">
        <AvisoAmenazas meta={meta}/>
        <LeyendaAlertas tramos={cobertura.tramos} meta={meta}/>
      </div>
      <section aria-label="Bandeja de alertas" className="op-bandeja">
        <div className="op-filtros">
          <h2>{aviso ? `Alerta #${aviso}` : pendientes ? "Alertas pendientes · todos los horizontes" :
            `Alertas · ${formatearVentana(ventana)}`}</h2>
          <nav aria-label="Filtrar alertas" className="op-pestanas">
            <Link prefetch={false} href={`/amenazas?ventana=${ventana}`}
              aria-current={!aviso && !pendientes && !historico ? "page" : undefined}>Vigentes</Link>
            <Link prefetch={false} href={`/amenazas?ventana=${ventana}&alertas=pendientes`}
              aria-current={!aviso && pendientes ? "page" : undefined}>Todas las pendientes</Link>
            <Link prefetch={false} href={`/amenazas?ventana=${ventana}&alertas=historico`}
              aria-current={!aviso && historico ? "page" : undefined}>Histórico</Link>
          </nav>
        </div>
        {!aviso && <p className="op-referencia">
          <b>{formatearNumero(conteoAlertas.sin_responder,0)}</b> sin responder
          {total > 0 && ` · Mostrando ${inicio+1} a ${inicio+alertas.length} de ${total}`}
          {!pendientes && !historico && vencidasSinResponder > 0 && <>
            {" · "}<Link prefetch={false} className="op-link" href={`/amenazas?ventana=${ventana}&alertas=historico`}>
              {vencidasSinResponder} sin respuesta fuera de vigencia</Link></>}
        </p>}
        <div className="op-lista">
          {alertas.length === 0 ? <p className="op-sin-avisos">
            {aviso ? "No se encontró el aviso solicitado." : pendientes ? "No hay alertas vigentes por responder." :
              historico ? "No hay alertas registradas para este horizonte." :
                "Sin alertas vigentes para este horizonte. Revisá la cobertura y las señales del motor."}
          </p> : alertas.map((a) => <TarjetaAlerta key={a.id} a={a}/>)}
        </div>
        {!aviso && paginas > 1 && <nav aria-label="Páginas de alertas" className="op-linea">
          {pagina > 1 && <Link prefetch={false} className="vt-boton" href={ir(pagina-1)}>Anterior</Link>}
          <span>Página {pagina} de {paginas}</span>
          {pagina < paginas && <Link prefetch={false} className="vt-boton" href={ir(pagina+1)}>Siguiente</Link>}
        </nav>}
        <MarcadorAlertas r={marcador}/>
      </section>
      <h2>Señales del motor · {formatearVentana(ventana)}</h2>
      {filas.length === 0 ? (
        <EstadoVacio
          titulo={`Sin señales vigentes a ${formatearVentana(ventana)}`}
          detalle={meta.corridas ? "Revisá la vigencia, el alcance de la última evaluación y la disponibilidad de las fuentes." :
            "Todavía no hay una evaluación registrada para este horizonte."}
        />
      ) : (
        <>
          <ContadoresAmenazas conteo={conteo} ventana={ventana} />

          <AvisoRiesgo
            priorizados={gruposConRiesgo}
            sinExposicion={gruposSinExposicion}
            cobertura={cobertura}
          />

          {/* ------------------------------------------- Cierres confirmados */}
          <div className="card-app space-y-3 border-l-4 p-4" style={{ borderColor: `var(--sev-critica)` }}>
            <div>
              <h2 className="text-sm font-semibold text-foreground">Cierres confirmados por autoridad vial</h2>
              <p className="mt-1 text-[11px] leading-relaxed text-muted-foreground">
                Consultá la fecha del parte y el horario de cada cierre antes de decidir.
              </p>
            </div>
            <SeccionPriorizada
              lista={cierres}
              ventana={ventana}
              vacio="Ninguna autoridad reportó tramos cerrados."
            />
          </div>

          {/* --------------------------------------- Inferencias del modelo */}
          <div className="card-app space-y-3 border-l-4 p-4" style={{ borderColor: `var(--capa-prediccion)` }}>
            <div>
              <h2 className="text-sm font-semibold text-foreground">Inferencias del modelo</h2>
              <p className="mt-1 text-[11px] leading-relaxed text-muted-foreground">
                Tramos desde el nivel Atención sin un cierre confirmado por la autoridad vial.
              </p>
            </div>
            <SeccionPriorizada
              lista={inferencias}
              ventana={ventana}
              vacio={`Ningún tramo llega a Atención (${formatearProbabilidadAmenaza(
                UMBRALES_AMENAZA.watch,
              )}) en esta ventana.`}
            />
          </div>

          {hayHidrologia ? <AvisoHidrico /> : null}

          {/* ------------------------------------------- Ruido de fondo INFO */}
          {conteo.info > 0 && (
            <div className="card-app p-4">
              <details className="space-y-3 scroll-mt-20" id="informativas" open={params.informativas === "1"}>
                <summary className="cursor-pointer text-sm font-semibold text-muted-foreground hover:text-foreground">
                  Informativo ({formatearNumero(conteo.info)} tramos)
                </summary>
                <div className="space-y-3 pt-2">
                  <p className="text-[11px] leading-relaxed text-muted-foreground">
                    Cálculos vigentes de todo el país, agrupados por ruta. Ninguno alcanza el nivel Atención.
                  </p>
                  <TablaInformativas filas={informativas} />
                </div>
              </details>
            </div>
          )}

          {/* ------------------------------------------------ De qué está hecho */}
          <div className="card-app p-4">
            <details className="space-y-3">
              <summary className="cursor-pointer text-sm font-semibold text-muted-foreground hover:text-foreground">
                Composición de esta ventana
              </summary>
              <div className="space-y-2 pt-2">
                <p className="text-[11px] leading-relaxed text-muted-foreground">
                  Tramos donde aparece cada fenómeno (un tramo puede tener varios). Se cuenta por fenómeno, no por señal.
                </p>
                <div className="flex flex-wrap gap-1.5">
                  {porSenal.map(([senal, n]) => (
                    <span
                      key={senal}
                      className="rounded-full border px-2 py-0.5 text-[11px] font-medium"
                      style={{
                        borderColor: `var(--border)`,
                        color: `var(--foreground)`,
                      }}
                    >
                      {etiquetaGrupo(senal)}{" "}
                      <span className="dato-mono text-muted-foreground">
                        {formatearNumero(n)}
                      </span>
                    </span>
                  ))}
                </div>
              </div>
            </details>
          </div>

          <NotaMetodologica meta={meta} ventana={ventana} conteo={conteo} />
        </>
      )}
    </div>
  );
}

/**
 * Una sección con sus DOS listas: la que se puede priorizar y la que no.
 *
 * Están separadas y no ordenadas juntas porque los criterios son distintos y
 * mezclarlos exigiría inventar un riesgo para los tramos sin aforo. Los 16.946
 * tramos sin TMDA no son tramos de riesgo cero: son tramos de riesgo
 * desconocido, y la diferencia es toda la diferencia.
 */
function SeccionPriorizada({
  lista,
  ventana,
  vacio,
}: {
  lista: ListaPriorizada;
  ventana: number;
  vacio: string;
}) {
  if (lista.priorizados.length === 0 && lista.sin_exposicion.length === 0) {
    return <p className="text-xs text-neutral-500">{vacio}</p>;
  }
  return (
    <div className="space-y-3">
      {lista.priorizados.length > 0 ? (
        <div>
          <p className="mb-1 text-[11px] font-medium text-neutral-700">
            Ordenado por riesgo ({lista.priorizados.length})
            <span className="ml-1 font-normal text-neutral-500">
              — probabilidad × exposición × vulnerabilidad. El mayor riesgo del
              grupo, no el promedio.
            </span>
          </p>
          <TablaGrupos grupos={lista.priorizados} ventana={ventana} />
        </div>
      ) : null}

      {lista.sin_exposicion.length > 0 ? (
        <div>
          <p className="mb-1 text-[11px] font-medium text-neutral-700">
            Sin dato de tránsito, ordenado por probabilidad (
            {lista.sin_exposicion.length})
            <span className="ml-1 font-normal text-neutral-500">
              — no hay estación de conteo de la DNV que cubra estos tramos. No
              se les inventa un riesgo cero: se los ordena con el otro criterio y
              se dice cuál es.
            </span>
          </p>
          <TablaGrupos grupos={lista.sin_exposicion} ventana={ventana} />
        </div>
      ) : null}
    </div>
  );
}

/**
 * Tabla de grupos contiguos. Cada fila es "un problema" (RN40 km 2.030–3.230),
 * no un tramo de 10 km, y se despliega para ver los tramos que la componen con
 * su enlace al detalle.
 */
function TablaGrupos({
  grupos,
  ventana,
}: {
  grupos: GrupoAmenaza[];
  ventana: number;
}) {
  return (
    <div className="divide-y divide-neutral-200">
      {grupos.map((g) => (
        <div key={g.clave} className="py-2">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <BadgeEstadoAmenaza
              estado={g.estado}
              forzada={g.forzada_por_cierre}
            />
            <Link
              href={`/amenazas/${g.tramos[0].id}`}
              className="text-sm font-medium text-neutral-900 underline decoration-neutral-300 underline-offset-2 hover:decoration-neutral-900"
            >
              {g.ruta}
            </Link>
            <span className="text-xs text-neutral-600">
              {formatearKm(g.km_desde, g.km_hasta)}
            </span>
            <span className="text-[11px] text-neutral-500">
              {g.tramos.length} {g.tramos.length === 1 ? "tramo" : "tramos"} de
              10 km
            </span>
            {g.provincias.length > 0 ? (
              <span className="text-[11px] text-neutral-500">
                {g.provincias.join(", ")}
              </span>
            ) : null}
            {/* A CIEGAS. Va acá, en la fila del listado, y no sólo en el detalle:
                hasta la migración 083 la vista `amenazas_vigentes` no exponía
                `cobertura_degradada`, así que para saber si una amenaza se
                calculó con una fuente muerta había que abrir cada una. Se
                muestra el CONTEO y no un ícono: "3 de 20 tramos a ciegas" y
                "20 de 20" son dos afirmaciones distintas sobre el mismo grupo. */}
            {g.tramos_cobertura_degradada > 0 ? (
              <span
                className="rounded border border-amber-300 bg-amber-50 px-1.5 py-0.5 text-[11px] font-medium text-amber-800"
                title={
                  `${g.tramos_cobertura_degradada} de ${g.tramos.length} ` +
                  "tramos se calcularon con alguna fuente que llevaba más ciclos " +
                  "de los tolerados sin traer datos. No baja el estado ni cambia " +
                  "la probabilidad: la declara."
                }
              >
                a ciegas {g.tramos_cobertura_degradada}/{g.tramos.length}
              </span>
            ) : null}
            <Probabilidad
              valor={g.probabilidad_max}
              forzada={g.forzada_por_cierre}
              estado={g.estado}
            />
            {/* Columna PROPIA. Nunca reemplaza a la de arriba: son dos
                magnitudes distintas y leerlas como una sola es el error que
                haría imposible verificar la probabilidad contra la realidad. */}
            <Riesgo
              valor={g.riesgo_max}
              exposicion={g.exposicion_max}
              tmda={g.tmda_max}
            />
            {g.tramos_sin_exposicion > 0 && g.riesgo_max !== null ? (
              <span
                className="text-[11px] text-neutral-400"
                title="Parte del grupo no tiene estación de conteo: el riesgo mostrado es el de los tramos que sí la tienen."
              >
                {g.tramos_sin_exposicion} de {g.tramos.length} sin aforo
              </span>
            ) : null}
            <span
              className="text-[11px] text-neutral-500"
              title={`Inicio de la racha en este estado: ${formatearFechaHora(g.estado_desde)}`}
            >
              en este estado desde {formatearHace(g.estado_desde)}
            </span>
          </div>
          <div className="mt-1 flex flex-wrap items-center gap-2">
            <EtiquetasFenomenos claves={g.senales} />
          </div>
          {g.tramos.length > 1 ? (
            <details className="mt-1">
              <summary className="cursor-pointer text-[11px] text-neutral-500">
                ver los {g.tramos.length} tramos
              </summary>
              <div className="mt-1 flex flex-wrap gap-1.5">
                {g.tramos.map((t) => (
                  <Link
                    key={t.id}
                    href={`/amenazas/${t.id}`}
                    className="rounded border border-neutral-200 bg-neutral-50 px-1.5 py-0.5 text-[10px] text-neutral-700 hover:bg-neutral-100"
                  >
                    {formatearKm(t.km_desde, t.km_hasta)}
                  </Link>
                ))}
              </div>
            </details>
          ) : null}
          <span className="sr-only">
            Ventana de {formatearVentana(ventana)}
          </span>
        </div>
      ))}
    </div>
  );
}

/** Las informativas, en gris y por ruta: existen, pero no piden atención. */
function TablaInformativas({ filas }: { filas: ResumenRuta[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-xs text-neutral-500">
        <thead>
          <tr className="border-b border-neutral-200 text-left">
            <th className="py-1 font-medium">Ruta</th>
            <th className="py-1 font-medium">Tramo cubierto</th>
            <th className="py-1 text-right font-medium">Tramos</th>
            <th className="py-1 text-right font-medium">Probabilidad máx.</th>
            <th className="py-1 text-right font-medium">Riesgo máx.</th>
            <th className="py-1 font-medium">Fenómenos</th>
          </tr>
        </thead>
        <tbody>
          {filas.map((r) => (
            <tr key={r.ruta} className="border-b border-neutral-100">
              <td className="py-1">
                <Link
                  href={`/amenazas/${r.amenaza_id}`}
                  className="underline decoration-neutral-300 underline-offset-2 hover:text-neutral-900"
                >
                  {r.ruta}
                </Link>
              </td>
              <td className="py-1">{formatearKm(r.km_desde, r.km_hasta)}</td>
              <td className="py-1 text-right tabular-nums">{r.tramos}</td>
              <td className="py-1 text-right tabular-nums">
                {formatearProbabilidadAmenaza(r.probabilidad_max)}
              </td>
              <td className="py-1 text-right tabular-nums">
                {r.riesgo_max === null ? (
                  <span title="Ningún tramo de esta ruta tiene estación de conteo de la DNV.">
                    —
                  </span>
                ) : (
                  formatearRiesgo(r.riesgo_max)
                )}
              </td>
              <td className="py-1">
                <EtiquetasFenomenos claves={r.senales} max={3} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
