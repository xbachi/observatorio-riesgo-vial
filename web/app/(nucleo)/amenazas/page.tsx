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
import { EstadoVacio } from "@/components/estado-vacio";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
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

/**
 * Amenazas: la inferencia propia, separada del feed de eventos.
 *
 * ORDEN DE LA PANTALLA, y por qué es ese:
 *   1. El aviso de que esto no son hechos. Va primero porque es lo único que
 *      impide que una conclusión nuestra se lea como un parte de Vialidad.
 *   2. Los cierres confirmados por autoridad, en su propia sección y sin
 *      probabilidad. Son hechos: no comparten lista con las estimaciones.
 *   3. Las inferencias por encima de Informativo, ordenadas por gravedad.
 *   4. Informativo, plegado y en gris. Son ~3.300 de ~3.500 filas y casi todo
 *      es ruido de fondo: si compitieran visualmente, taparían el 1 que
 *      importa.
 *
 * Con la distribución real de hoy (135 críticos, todos forzados por cierre; 1
 * en Atención; 0 en Alerta) la sección 3 queda casi vacía. Eso no se maquilla:
 * la pantalla lo dice.
 */
export default async function PaginaAmenazas({
  searchParams,
}: {
  searchParams: Promise<Busqueda>;
}) {
  const params = await searchParams;
  const cruda = Array.isArray(params.ventana) ? params.ventana[0] : params.ventana;
  const pedida = Number(cruda);
  const ventana = esVentanaValida(pedida) ? pedida : VENTANA_POR_DEFECTO;
  // Por defecto sólo las alertas VIGENTES. El histórico está a un clic y nunca
  // se borra: ver la nota del bloque de alertas más abajo.
  const alertasCrudo = Array.isArray(params.alertas)
    ? params.alertas[0]
    : params.alertas;
  const historicoAlertas = alertasCrudo === "historico";

  const TOPE_ALERTAS = 15;
  const [
    filas,
    meta,
    cobertura,
    alertas,
    conteoAlertas,
    marcador,
    vencidasSinResponder,
  ] = await Promise.all([
    listarAmenazas(ventana),
    metaAmenazas(ventana),
    coberturaExposicion(),
    listarAlertas(TOPE_ALERTAS, false, historicoAlertas),
    // El conteo va aparte y SIN `LIMIT`: contar sobre las 15 tarjetas
    // devolvía siempre «15 sin responder» hubiera 15 o 60.
    contarAlertas(historicoAlertas),
    rendimientoAlertas(),
    alertasExpiradasSinResponder(),
  ]);
  const sinResponder = conteoAlertas.sin_responder;
  const hayMasAlertas = conteoAlertas.total > alertas.length;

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
    <div className="space-y-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h1 className="text-lg font-semibold tracking-tight">Amenazas</h1>
        <p className="text-xs text-neutral-500">
          Inferencia propia por tramo de 10 km · ventana de{" "}
          {formatearVentana(ventana)} · calculado{" "}
          {formatearHace(meta.ultima)}
        </p>
      </div>

      <AvisoAmenazas meta={meta} />
      {/* El porcentaje de red sin mirada se calcula acá y no se escribe en el
          componente: `filas` son los tramos que la corrida vigente alcanzó a
          mirar en esta ventana y `cobertura.tramos` es la red entera. */}
      <LeyendaAlertas tramos={cobertura.tramos} tramosMirados={filas.length} />

      {/* ------------------------------------------------------- Alertas
          Va PRIMERO, antes de cualquier lista, y no es una preferencia de
          diseño: es lo único de esta pantalla que le pide algo a una persona.
          El resto se mira; esto se contesta, y de esas respuestas sale la única
          verdad de campo que el sistema va a tener.

          Y por eso se muestran sólo las VIGENTES: una lista que sólo crece se
          deja de mirar, y una lista que nadie mira no produce ninguna respuesta.
          El histórico está a un clic —nunca se borra— y una alerta vencida se
          puede seguir respondiendo. */}
      <Card className="gap-3 border-violet-400 py-4">
        <CardHeader className="px-4">
          <CardTitle className="flex flex-wrap items-center gap-2 text-sm">
            <span>
              Alertas{" "}
              <span className="font-normal text-neutral-500">
                {historicoAlertas ? "· histórico completo" : "· vigentes"}
              </span>
            </span>
            {sinResponder > 0 ? (
              <span className="rounded bg-violet-100 px-1.5 py-0.5 text-[11px] font-normal text-violet-900">
                {sinResponder} sin responder
              </span>
            ) : null}
            <Link
              href={
                historicoAlertas
                  ? `/amenazas?ventana=${ventana}`
                  : `/amenazas?ventana=${ventana}&alertas=historico`
              }
              className="ml-auto text-[11px] font-normal text-neutral-600 underline decoration-neutral-300 underline-offset-2 hover:text-neutral-900"
            >
              {historicoAlertas ? "ver sólo las vigentes" : "ver el histórico"}
            </Link>
          </CardTitle>
          <p className="text-[11px] leading-relaxed text-neutral-600">
            Una alerta es un <strong>cambio de estado</strong>, no un estado: se
            emite cuando un tramo <em>cruza</em> hacia arriba, y un tramo que se
            queda quieto no vuelve a avisar. Responderla acá mismo escribe la
            fila de verdad de campo en el catálogo de impactos —el número que
            hasta ahora estaba en cero y que bloquea toda la calibración—.{" "}
            {historicoAlertas ? (
              <>
                Estás viendo <strong>todas</strong>, incluidas las vencidas: una
                alerta vence cuando termina la ventana de la amenaza más el
                margen de gracia, y vencida <em>no</em> es cerrada —se puede
                responder igual—.
              </>
            ) : (
              <>
                Se listan las <strong>vigentes</strong>: las que ya vencieron
                salen de acá para que la cola no crezca sola, pero no se borran
                ni dejan de poder responderse.
              </>
            )}
          </p>
        </CardHeader>
        <CardContent className="space-y-3 px-4">
          <MarcadorAlertas r={marcador} />
          {alertas.length === 0 ? (
            <p className="text-xs text-neutral-500">
              {historicoAlertas
                ? "No hay alertas emitidas, ni vigentes ni vencidas."
                : "No hay alertas vigentes. Con el umbral de hoy sólo se avisa cuando un tramo cruza a Atención con el fenómeno corroborado por más de un rol, o cuando una autoridad confirma un cierre."}{" "}
              Que no haya avisos no significa que las rutas estén bien.
            </p>
          ) : (
            alertas.map((a) => <TarjetaAlerta key={a.id} a={a} />)
          )}
          {hayMasAlertas ? (
            <p className="text-[11px] text-neutral-500">
              Mostrando las {alertas.length} más recientes de{" "}
              {conteoAlertas.total}
              {historicoAlertas ? " emitidas" : " vigentes"}
              {sinResponder > 0 ? `, ${sinResponder} sin responder` : ""}.
            </p>
          ) : null}
          {/* El costo de filtrar por vigencia, dicho y no escondido: cada una
              de éstas es verdad de campo que se perdió. Si el número crece, el
              problema no es el vencimiento, es que la cola no se contesta. */}
          {vencidasSinResponder > 0 ? (
            <p className="text-[11px] text-amber-800">
              {vencidasSinResponder}{" "}
              {vencidasSinResponder === 1
                ? "alerta venció sin que nadie la respondiera"
                : "alertas vencieron sin que nadie las respondiera"}{" "}
              — verdad de campo que se perdió.{" "}
              {historicoAlertas ? (
                "Están en esta lista y todavía se pueden responder."
              ) : (
                <Link
                  href={`/amenazas?ventana=${ventana}&alertas=historico`}
                  className="underline decoration-amber-400 underline-offset-2"
                >
                  Verlas en el histórico
                </Link>
              )}
            </p>
          ) : null}
        </CardContent>
      </Card>

      <SelectorVentana ventana={ventana} />

      {filas.length === 0 ? (
        <EstadoVacio
          titulo={`Sin amenazas calculadas a ${formatearVentana(ventana)}`}
          detalle="La tabla `amenazas` no tiene filas para esta ventana: todavía no corrió `cli.py amenazas calcular`."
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
          <Card className="gap-3 border-red-300 py-4">
            <CardHeader className="px-4">
              <CardTitle className="text-sm text-red-900">
                Cierres confirmados por autoridad vial (
                {cierres.priorizados.length + cierres.sin_exposicion.length}{" "}
                {cierres.priorizados.length + cierres.sin_exposicion.length === 1
                  ? "tramo"
                  : "tramos"}{" "}
                contiguos, {formatearNumero(conteo.forzadas)} de 10 km)
              </CardTitle>
              <p className="text-[11px] leading-relaxed text-red-900">
                Esto <strong>no es una estimación</strong>. Una fuente con
                potestad sobre la calzada reportó la ruta cerrada, y el motor
                fuerza el estado crítico sin pasar por el cálculo. Se muestran
                acá para que no se confundan con lo que el modelo infiere, y por
                eso no llevan porcentaje.
              </p>
            </CardHeader>
            <CardContent className="px-4">
              <SeccionPriorizada
                lista={cierres}
                ventana={ventana}
                vacio="Ninguna autoridad reportó tramos cerrados que solapen con esta ventana."
              />
            </CardContent>
          </Card>

          {/* --------------------------------------- Inferencias del modelo */}
          <Card className="gap-3 border-violet-300 py-4">
            <CardHeader className="px-4">
              <CardTitle className="text-sm text-violet-950">
                Inferencias del modelo por encima de Informativo (
                {inferencias.priorizados.length +
                  inferencias.sin_exposicion.length}
                )
              </CardTitle>
              <p className="text-[11px] leading-relaxed text-violet-900">
                Tramos donde el cálculo superó el umbral de Atención sin que
                nadie haya confirmado un cierre. Es la anticipación que
                intentamos vender:{" "}
                <strong>nadie reportó esto todavía</strong>.
              </p>
            </CardHeader>
            <CardContent className="px-4">
              <SeccionPriorizada
                lista={inferencias}
                ventana={ventana}
                vacio={`Ningún tramo calculado llega al umbral de Atención (${formatearProbabilidadAmenaza(
                  0.4,
                )}) en esta ventana. Con la evidencia de hoy el modelo no anticipa nada por su cuenta: lo único crítico son los cierres ya reportados de arriba.`}
              />
            </CardContent>
          </Card>

          {hayHidrologia ? <AvisoHidrico /> : null}

          {/* ------------------------------------------- Ruido de fondo INFO */}
          <details className="rounded-md border border-neutral-200 bg-white">
            <summary className="cursor-pointer px-4 py-2.5 text-sm text-neutral-600">
              Informativo: {formatearNumero(conteo.info)} tramos en{" "}
              {informativas.length} rutas{" "}
              <span className="text-[11px] text-neutral-500">
                — casi todo ruido de fondo (alertas del SMN sobre áreas grandes).
                Plegado a propósito.
              </span>
            </summary>
            <div className="border-t border-neutral-200 px-4 py-3">
              <p className="mb-2 text-[11px] leading-relaxed text-neutral-500">
                Agrupado por ruta y no por tramo: son {formatearNumero(conteo.info)}{" "}
                filas de 10 km y ninguna llega al umbral de Atención. El enlace
                lleva al tramo de mayor probabilidad de cada ruta.
              </p>
              <TablaInformativas filas={informativas} />
            </div>
          </details>

          {/* ------------------------------------------------ De qué está hecho */}
          <div className="rounded-md border border-neutral-200 bg-white p-3">
            <p className="text-xs font-medium text-neutral-800">
              De qué está hecha esta ventana
            </p>
            <p className="mt-0.5 text-[11px] text-neutral-500">
              Tramos donde aparece cada fenómeno (un tramo puede tener varios).
              Se cuenta por fenómeno y no por señal: el alerta del SMN y nuestra
              clasificación del pronóstico son la misma nevada, y contarlas dos
              veces era decir que hay el doble de evidencia de la que hay.
            </p>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {porSenal.map(([senal, n]) => (
                <span
                  key={senal}
                  className="rounded border border-neutral-200 bg-neutral-50 px-1.5 py-0.5 text-[11px] text-neutral-700"
                >
                  {etiquetaGrupo(senal)}{" "}
                  <span className="tabular-nums text-neutral-500">
                    {formatearNumero(n)}
                  </span>
                </span>
              ))}
            </div>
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
