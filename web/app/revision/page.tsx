import { EstadoVacio } from "@/components/estado-vacio";
import { TarjetaRevision } from "@/components/tarjeta-revision";
import {
  listarObservacionesDeEventos,
  listarPendientesRevision,
  type ObservacionConEvento,
} from "@/lib/consultas";

export const dynamic = "force-dynamic";

export default async function PaginaRevision() {
  const pendientes = await listarPendientesRevision();
  const observaciones = await listarObservacionesDeEventos(
    pendientes.map((e) => e.id),
  );

  const porEvento = new Map<number, ObservacionConEvento[]>();
  for (const o of observaciones) {
    const lista = porEvento.get(Number(o.event_id)) ?? [];
    lista.push(o);
    porEvento.set(Number(o.event_id), lista);
  }

  return (
    <div className="space-y-3">
      <div className="flex items-baseline justify-between">
        <h1 className="text-lg font-semibold tracking-tight">
          Cola de revisión — {pendientes.length} pendiente
          {pendientes.length === 1 ? "" : "s"}
        </h1>
        <p className="text-xs text-neutral-500">
          Confianza entre 0,30 y 0,70 o estado dudoso, sin revisar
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
    </div>
  );
}
