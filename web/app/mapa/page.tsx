import { MapaCliente } from "@/components/mapa-cliente";

export const dynamic = "force-dynamic";

export default function PaginaMapa() {
  return (
    <div className="space-y-3">
      <div className="flex items-baseline justify-between">
        <h1 className="text-lg font-semibold tracking-tight">Mapa</h1>
        <p className="text-xs text-neutral-500">
          Hechos reportados e inferencia propia, en el instante que elige el
          deslizador
        </p>
      </div>
      <MapaCliente />
    </div>
  );
}
