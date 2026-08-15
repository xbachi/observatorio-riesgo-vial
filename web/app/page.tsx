import { EstadoVacio } from "@/components/estado-vacio";
import { FiltrosFeed } from "@/components/filtros-feed";
import { ResumenAhora } from "@/components/resumen-ahora";
import { TablaEventos } from "@/components/tabla-eventos";
import {
  eventosMasGraves,
  listarCorredores,
  listarEventos,
  resumenPorCorredor,
  resumenProximos,
  type FiltrosFeed as Filtros,
} from "@/lib/consultas";

export const dynamic = "force-dynamic";

type Busqueda = Record<string, string | string[] | undefined>;

/** Valor por defecto del filtro Estado: sin él, el feed sería una pared de vencidos. */
const ESTADO_POR_DEFECTO = "activo";
const ESTADO_TODOS = "todos";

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

  // Sin parámetro de estado se muestra solo lo vigente; "todos" lo desactiva.
  const estadoElegido = texto(params.estado) ?? ESTADO_POR_DEFECTO;
  const eventoAbierto = Number(texto(params.evento));

  const filtros: Filtros = {
    corredor: texto(params.corredor),
    tipo: texto(params.tipo),
    severidad: texto(params.severidad),
    estado: estadoElegido === ESTADO_TODOS ? null : estadoElegido,
    desde: texto(params.desde),
    hasta: texto(params.hasta),
    confianzaMin,
    soloFuturos: texto(params.futuros) === "1",
  };

  const valores: Record<string, string> = {
    corredor: filtros.corredor ?? "",
    tipo: filtros.tipo ?? "",
    severidad: filtros.severidad ?? "",
    estado: estadoElegido,
    desde: filtros.desde ?? "",
    hasta: filtros.hasta ?? "",
    confianza: confianzaCruda ?? "",
    futuros: filtros.soloFuturos ? "1" : "",
  };

  const [eventos, corredores, porCorredor, graves, proximos] =
    await Promise.all([
      listarEventos(filtros),
      listarCorredores(),
      resumenPorCorredor(),
      eventosMasGraves(3),
      resumenProximos(),
    ]);

  const soloVigentes = estadoElegido === ESTADO_POR_DEFECTO;

  return (
    <div className="space-y-3">
      <h1 className="text-lg font-semibold tracking-tight">
        Estado de los corredores
      </h1>

      <ResumenAhora
        corredores={corredores}
        porCorredor={porCorredor}
        graves={graves}
        proximos={proximos}
      />

      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        <h2 className="text-sm font-semibold tracking-tight">
          Feed de eventos
        </h2>
        <p className="text-xs text-neutral-700">
          {eventos.length}{" "}
          {soloVigentes
            ? "eventos vigentes"
            : estadoElegido === ESTADO_TODOS
              ? "eventos (todos los estados)"
              : `eventos con estado ${estadoElegido}`}
          {eventos.length === 200 ? " · tope de 200 filas alcanzado" : ""} ·
          ordenado por última actualización
        </p>
      </div>
      {soloVigentes ? (
        <p className="text-[11px] text-neutral-500">
          No se muestran los vencidos: cambiá el filtro Estado a &laquo;Todos
          (incluye vencidos)&raquo; para verlos.
        </p>
      ) : null}

      <FiltrosFeed valores={valores} corredores={corredores} />

      {eventos.length === 0 ? (
        <EstadoVacio
          titulo="No hay eventos con estos filtros"
          detalle={
            soloVigentes
              ? "Ninguna fuente reporta eventos vigentes ahora mismo. Probá con Estado «Todos (incluye vencidos)» para ver el histórico, o revisá en Fuentes si la ingesta corrió."
              : "Ningún evento coincide con los filtros elegidos. Limpiá los filtros para volver al estado vigente."
          }
        />
      ) : (
        <TablaEventos
          eventos={eventos}
          eventoInicial={Number.isFinite(eventoAbierto) && eventoAbierto > 0 ? eventoAbierto : null}
        />
      )}
    </div>
  );
}
