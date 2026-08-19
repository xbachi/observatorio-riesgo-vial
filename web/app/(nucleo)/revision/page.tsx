import { EstadoVacio } from "@/components/estado-vacio";
import { TarjetaRevision } from "@/components/tarjeta-revision";
import { TarjetaImpacto } from "@/app/(nucleo)/revision/tarjeta-impacto";
import {
  contarColaImpactos,
  contarPendientesRevision,
  listarColaImpactos,
  listarObservacionesDeEventos,
  listarPendientesRevision,
  TOPE_PENDIENTES_REVISION,
  type ObservacionConEvento,
} from "@/lib/consultas";

export const dynamic = "force-dynamic";

// Media hora por día es el presupuesto real de verificación, y hay que
// repartirlo entre las dos preguntas. `¿qué pasó en la ruta?` se lleva la mayor
// parte porque es la única que produce verdad de campo (tabla `impactos`): el
// veredicto sobre la fuente se puede reconstruir después leyendo el crudo, la
// consecuencia sobre la calzada no se puede reconstruir nunca.
//
// La RESERVA no es un detalle de tamaño: garantiza que al menos 4 de los 12
// casos salgan de la muestra aleatoria aunque haya 50 alertas esperando. Sin
// ella la cola se llenaría de alertas y sólo se medirían los falsos positivos.
const CASOS_IMPACTO = 12;
const RESERVA_MUESTRA = 4;

export default async function PaginaRevision() {
  const [pendientes, colaPendientes, casos, totalImpactos] = await Promise.all([
    listarPendientesRevision(),
    contarPendientesRevision(),
    listarColaImpactos(CASOS_IMPACTO, RESERVA_MUESTRA),
    contarColaImpactos(),
  ]);
  const cerradosEnCola = colaPendientes.total - colaPendientes.abiertos;
  const observaciones = await listarObservacionesDeEventos(
    pendientes.map((e) => e.id),
  );

  const porEvento = new Map<number, ObservacionConEvento[]>();
  for (const o of observaciones) {
    const lista = porEvento.get(Number(o.event_id)) ?? [];
    lista.push(o);
    porEvento.set(Number(o.event_id), lista);
  }

  const alertados = casos.filter((c) => c.alertado).length;

  return (
    <div className="space-y-6">
      <section className="space-y-3">
        <div className="flex items-baseline justify-between">
          <h1 className="text-lg font-semibold tracking-tight">
            ¿Qué pasó en la ruta? — {casos.length} caso
            {casos.length === 1 ? "" : "s"}
          </h1>
          <p className="text-xs text-neutral-500">
            {alertados} llegaron a alerta · {casos.length - alertados} de muestra
            aleatoria
            {totalImpactos > casos.length
              ? ` · ${totalImpactos} sin firmar en total`
              : ""}
          </p>
        </div>
        <p className="max-w-4xl text-xs text-neutral-600">
          Cada firma acá es una fila del catálogo histórico que vincula la
          magnitud del fenómeno con la consecuencia real sobre la calzada. Es lo
          único del sistema que no se puede reconstruir después: la cola está
          topeada en {CASOS_IMPACTO} casos para que entre en media hora, con{" "}
          {RESERVA_MUESTRA} lugares reservados para la muestra aleatoria. La
          muestra no es opcional: sin ella sólo se medirían los falsos positivos
          y nunca los falsos negativos.
        </p>

        {casos.length === 0 ? (
          <EstadoVacio
            titulo="Nada que firmar"
            detalle="No hay hechos cerrados esperando verificación. Corré `uv run cli.py impactos registrar` después de la ingesta."
          />
        ) : (
          <div className="grid gap-3 xl:grid-cols-2">
            {casos.map((c) => (
              <TarjetaImpacto key={c.hecho_id} caso={c} />
            ))}
          </div>
        )}
      </section>

      <section className="space-y-3">
        <div className="flex items-baseline justify-between">
          <h2 className="text-lg font-semibold tracking-tight">
            ¿Acertó la fuente? —{" "}
            {colaPendientes.total > pendientes.length
              ? `${pendientes.length} de ${colaPendientes.total} pendientes`
              : `${pendientes.length} pendiente${pendientes.length === 1 ? "" : "s"}`}
          </h2>
          <p className="text-xs text-neutral-500">
            Confianza entre 0,30 y 0,70 o estado dudoso, sin revisar
            {colaPendientes.total > pendientes.length
              ? ` · tope de ${TOPE_PENDIENTES_REVISION} por página`
              : ""}
            {cerradosEnCola > 0
              ? ` · ${cerradosEnCola} ya cerrados (van al final)`
              : ""}
          </p>
        </div>

        {pendientes.length === 0 ? (
          <EstadoVacio
            titulo="Sin datos todavía"
            detalle="No hay eventos esperando revisión humana."
          />
        ) : (
          <div className="grid gap-3 xl:grid-cols-2">
            {pendientes.map((e) => (
              <TarjetaRevision
                key={e.id}
                evento={e}
                observaciones={porEvento.get(e.id) ?? []}
              />
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
