import { EstadoVacio } from "@/components/estado-vacio";
import { FiltrosFeed } from "@/components/filtros-feed";
import { TablaEventos } from "@/components/tabla-eventos";
import { listarCorredores, listarEventos, type FiltrosFeed as Filtros } from "@/lib/consultas";

export const dynamic = "force-dynamic";

type Busqueda = Record<string, string | string[] | undefined>;

function texto(v: string | string[] | undefined): string | null {
  const s = Array.isArray(v) ? v[0] : v;
  return s && s.trim() !== "" ? s.trim() : null;
}

export default async function PaginaFeed({
  searchParams,
}: {
  searchParams: Promise<Busqueda>;
}) {
  const params = await searchParams;

  const confianzaCruda = texto(params.confianza);
  const confianzaMin =
    confianzaCruda !== null && !Number.isNaN(Number(confianzaCruda))
      ? Number(confianzaCruda)
      : null;

  const filtros: Filtros = {
    corredor: texto(params.corredor),
    tipo: texto(params.tipo),
    severidad: texto(params.severidad),
    estado: texto(params.estado),
    desde: texto(params.desde),
    hasta: texto(params.hasta),
    confianzaMin,
    soloFuturos: texto(params.futuros) === "1",
  };

  const valores: Record<string, string> = {
    corredor: filtros.corredor ?? "",
    tipo: filtros.tipo ?? "",
    severidad: filtros.severidad ?? "",
    estado: filtros.estado ?? "",
    desde: filtros.desde ?? "",
    hasta: filtros.hasta ?? "",
    confianza: confianzaCruda ?? "",
    futuros: filtros.soloFuturos ? "1" : "",
  };

  const [eventos, corredores] = await Promise.all([
    listarEventos(filtros),
    listarCorredores(),
  ]);

  return (
    <div className="space-y-3">
      <div className="flex items-baseline justify-between">
        <h1 className="text-lg font-semibold tracking-tight">Feed de eventos</h1>
        <p className="text-xs text-neutral-500">
          {eventos.length} evento(s) · máximo 200 · ordenado por última
          actualización
        </p>
      </div>

      <FiltrosFeed valores={valores} corredores={corredores} />

      {eventos.length === 0 ? (
        <EstadoVacio detalle="No hay eventos que coincidan con los filtros. Cuando la ingesta cargue datos van a aparecer acá." />
      ) : (
        <TablaEventos eventos={eventos} />
      )}
    </div>
  );
}
