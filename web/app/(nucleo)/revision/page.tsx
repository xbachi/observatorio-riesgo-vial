import Link from "next/link";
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

export default async function PaginaRevision({ searchParams }: { searchParams: Promise<{ pagina?: string }> }) {
  const { pagina: elegida } = await searchParams;
  const [colaPendientes, casos, totalImpactos] = await Promise.all([
    contarPendientesRevision(),
    listarColaImpactos(CASOS_IMPACTO, RESERVA_MUESTRA),
    contarColaImpactos(),
  ]);
  const paginas = Math.max(1,Math.ceil(colaPendientes.total/TOPE_PENDIENTES_REVISION));
  const pagina = Math.min(paginas,/^[1-9]\d{0,6}$/.test(elegida ?? "") ? Number(elegida) : 1);
  const pendientes = await listarPendientesRevision((pagina-1)*TOPE_PENDIENTES_REVISION);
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
    <div className="op-pagina op-revision">
      <header className="op-cabecera">
        <div>
          <h1>Revisión del turno</h1>
          <p>Registrá por separado el impacto observado en la ruta y la calidad de cada parte.</p>
        </div>
        <Link prefetch={false} className="vt-boton" href="/seguimiento">Ver seguimiento</Link>
      </header>
      <section className="space-y-3">
        <div className="flex items-baseline justify-between">
          <h2>
            ¿Qué pasó en la ruta? — {casos.length} caso
            {casos.length === 1 ? "" : "s"}
          </h2>
          <p className="text-xs text-muted-foreground">
            {alertados} llegaron a alerta · {casos.length - alertados} de muestra
            aleatoria
            {totalImpactos > casos.length
              ? ` · ${totalImpactos} sin firmar en total`
              : ""}
          </p>
        </div>
        <p className="max-w-4xl text-xs text-muted-foreground">
          La muestra reserva hasta {RESERVA_MUESTRA} de {CASOS_IMPACTO} lugares para tramos sin alerta vinculada
          dentro del catálogo de hechos. No cubre incidentes ausentes de las fuentes.
          Cada firma alcanza solo al tramo seleccionado.
        </p>

        {casos.length === 0 ? (
          <p className="text-sm text-muted-foreground">Sin tramos por verificar en el catálogo.</p>
        ) : (
          <div className="grid gap-3 xl:grid-cols-2">
            {casos.map((c) => (
              <TarjetaImpacto key={`${c.hecho_id}-${c.tramo_id}-${c.version}`} caso={c} />
            ))}
          </div>
        )}
      </section>

      <section className="space-y-3">
        <div className="flex items-baseline justify-between">
          <h2 className="text-lg font-semibold tracking-tight">
            Partes por revisar ·{" "}
            {colaPendientes.total > pendientes.length
              ? `${pendientes.length} de ${colaPendientes.total} pendientes`
              : `${pendientes.length} pendiente${pendientes.length === 1 ? "" : "s"}`}
          </h2>
          <p className="text-xs text-muted-foreground">
            Cambios de versión, conflictos y partes de menor confianza
            {colaPendientes.total > pendientes.length
              ? ` · tope de ${TOPE_PENDIENTES_REVISION} por página`
              : ""}
            {cerradosEnCola > 0
              ? ` · ${cerradosEnCola} fuera de vigencia`
              : ""}
          </p>
        </div>

        {pendientes.length === 0 ? (
          <p className="text-sm text-muted-foreground">No hay partes pendientes de revisión.</p>
        ) : (
          <div className="grid gap-3 xl:grid-cols-2">
            {pendientes.map((e) => (
              <TarjetaRevision
                key={e.version}
                evento={e}
                observaciones={porEvento.get(e.id) ?? []}
              />
            ))}
          </div>
        )}
        {paginas > 1 && <nav className="op-linea" aria-label="Páginas de revisión">
          {pagina>1 && <Link prefetch={false} className="vt-boton" href={`/revision?pagina=${pagina-1}`}>Anterior</Link>}
          Página {pagina} de {paginas}
          {pagina<paginas && <Link prefetch={false} className="vt-boton" href={`/revision?pagina=${pagina+1}`}>Siguiente</Link>}
        </nav>}
      </section>
    </div>
  );
}
