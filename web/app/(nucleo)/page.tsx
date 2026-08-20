import { ESTADO_VIGENTE } from "@/lib/vigencia";
import { EstadoVacio } from "@/components/estado-vacio";
import { FiltrosFeed } from "@/components/filtros-feed";
import { MedicionAhora } from "@/components/medicion-ahora";
import { ResumenAhora } from "@/components/resumen-ahora";
import { ResumenTerritorio } from "@/components/resumen-territorio";
import { TablaEventos } from "@/components/tabla-eventos";
import {
  eventosMasGraves,
  listarCorredores,
  listarEventos,
  medicionAhora,
  resumenFronteras,
  resumenNaturaleza,
  resumenPorCorredor,
  resumenPorProvincia,
  resumenPorRuta,
  resumenProximos,
  type FiltrosFeed as Filtros,
} from "@/lib/consultas";

export const dynamic = "force-dynamic";

type Busqueda = Record<string, string | string[] | undefined>;

/** Valor por defecto del filtro Estado: sin él, el feed sería una pared de vencidos. */
// El default del feed es la MISMA pregunta que contesta el mapa, no el enum
// `activo`: ver `lib/vigencia.ts`.
const ESTADO_POR_DEFECTO = ESTADO_VIGENTE;
const ESTADO_TODOS = "todos";

function texto(v: string | string[] | undefined): string | null {
  const s = Array.isArray(v) ? v[0] : v;
  return s && s.trim() !== "" ? s.trim() : null;
}

/**
 * Una fecha `YYYY-MM-DD` que además EXISTE en el calendario, o `null`.
 *
 * `listarEventos` pega el valor a `' 00:00:00 America/…'` y lo castea a
 * `timestamptz` en Postgres: cualquier cosa que no sea una fecha revienta la
 * consulta y la pantalla principal devuelve 500 (medido: `/?desde=hola` y
 * `/?desde=2026-13-45`). El formulario usa `type="date"`, pero un link
 * compartido con un typo no tiene por qué tumbar la home.
 *
 * La regex sola no alcanza —`2026-13-45` la pasa— así que se comprueba que
 * `Date` devuelva exactamente la misma fecha (UTC para que el huso no corra el
 * día). Se descarta el filtro y se avisa; no se "corrige" a otra fecha, porque
 * mostrar un rango distinto del pedido sin decirlo es peor que no filtrar.
 */
function fechaISO(v: string | string[] | undefined): string | null {
  const s = texto(v);
  if (s === null) return null;
  if (!/^\d{4}-\d{2}-\d{2}$/.test(s)) return null;
  const d = new Date(`${s}T00:00:00Z`);
  return !Number.isNaN(d.getTime()) && d.toISOString().slice(0, 10) === s
    ? s
    : null;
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
    provincia: texto(params.provincia),
    ruta: texto(params.ruta),
    tipo: texto(params.tipo),
    severidad: texto(params.severidad),
    estado: estadoElegido === ESTADO_TODOS ? null : estadoElegido,
    naturaleza: texto(params.naturaleza),
    desde: fechaISO(params.desde),
    hasta: fechaISO(params.hasta),
    confianzaMin,
    soloFuturos: texto(params.futuros) === "1",
  };

  // Un filtro de fecha que se descarta en silencio deja creer que se aplicó.
  const fechasDescartadas = (
    [
      ["Desde", texto(params.desde), filtros.desde],
      ["Hasta", texto(params.hasta), filtros.hasta],
    ] as const
  )
    .filter(([, crudo, valido]) => crudo !== null && valido === null)
    .map(([nombre]) => nombre);

  const valores: Record<string, string> = {
    corredor: filtros.corredor ?? "",
    provincia: filtros.provincia ?? "",
    ruta: filtros.ruta ?? "",
    tipo: filtros.tipo ?? "",
    naturaleza: filtros.naturaleza ?? "",
    severidad: filtros.severidad ?? "",
    estado: estadoElegido,
    desde: filtros.desde ?? "",
    hasta: filtros.hasta ?? "",
    confianza: confianzaCruda ?? "",
    futuros: filtros.soloFuturos ? "1" : "",
  };

  const [
    eventos,
    corredores,
    porCorredor,
    graves,
    proximos,
    naturaleza,
    fronteras,
    porProvincia,
    porRuta,
    medicion,
  ] = await Promise.all([
    listarEventos(filtros),
    listarCorredores(),
    resumenPorCorredor(),
    eventosMasGraves(3),
    resumenProximos(),
    resumenNaturaleza(),
    resumenFronteras(),
    resumenPorProvincia(10),
    resumenPorRuta(10),
    // La MEDICIÓN que sostiene las inferencias: hasta ahora el dashboard
    // mostraba hechos e inferencias y nada de lo que las arma.
    medicionAhora(24),
  ]);

  // La agrupación por provincia trae la fila `null` (eventos sin provincia):
  // se saca de la tabla y se informa aparte para no leerla como una provincia.
  const provinciasConDato = porProvincia.filter((f) => f.clave !== null);

  const soloVigentes = estadoElegido === ESTADO_POR_DEFECTO;

  // `listarEventos` topea en 200 filas y la línea de arriba decía
  // "200 evento(s) vigente(s)" cuando había 454: se leía como el total y era
  // el tope. El total real sale de la clasificación por naturaleza, que ya
  // está pedida y cuenta lo mismo (los cuatro valores son exhaustivos).
  const totalVigentes =
    naturaleza.observada + naturaleza.anunciada + naturaleza.pronosticada + naturaleza.desconocida;
  const truncado = soloVigentes && eventos.length < totalVigentes;

  return (
    <div className="animar-escalonado flex min-h-0 min-w-0 flex-1 flex-col gap-4 overflow-y-auto p-5">
      <div className="flex flex-col gap-1">
        <h1 className="text-[22px] font-semibold text-foreground">
          Estado de las rutas del país
        </h1>
        <p className="text-[12px] text-muted-foreground">
          Resumen nacional ·{' '}
          {truncado
            ? `${eventos.length} de ${totalVigentes} evento(s) vigente(s)`
            : `${eventos.length} evento(s) ${soloVigentes ? 'vigente(s)' : 'con filtros aplicados'}`}{' '}
          · ordenado por última actualización
        </p>
      </div>

      <ResumenAhora
        corredores={corredores}
        porCorredor={porCorredor}
        graves={graves}
        proximos={proximos}
        naturaleza={naturaleza}
        fronteras={fronteras}
      />

      {/* La medición va DESPUÉS del resumen de hechos y ANTES del territorio:
          es lo que sostiene las inferencias, no un hecho más. */}
      <MedicionAhora filas={medicion} ventanaHoras={24} />

      <ResumenTerritorio
        porProvincia={provinciasConDato}
        porRuta={porRuta}
        sinProvincia={naturaleza.sin_provincia}
        sinRuta={naturaleza.sin_ruta}
      />

      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-[15px] font-semibold text-foreground">
          Feed de eventos
        </h2>
        <p className="text-[11px] text-muted-foreground">
          {eventos.length}{" "}
          {soloVigentes
            ? "vigentes"
            : estadoElegido === ESTADO_TODOS
              ? "(todos los estados)"
              : `estado ${estadoElegido}`}
          {eventos.length === 200 ? " · tope 200" : ""}
        </p>
      </div>
      {soloVigentes ? (
        <p className="text-[11px] text-muted-foreground">
          Vencidos ocultos. Cambiar Estado a «Todos» para verlos.
        </p>
      ) : null}

      {fechasDescartadas.length > 0 ? (
        <div className="rounded-(--radio-card) border border-(--sev-media) bg-(--sev-media-suave) px-3 py-2 text-[11px] text-foreground">
          {fechasDescartadas.join(" y ")}{" "}
          {fechasDescartadas.length === 1 ? "no es" : "no son"} fecha válida (AAAA-MM-DD): ignorado.
        </div>
      ) : null}

      <FiltrosFeed valores={valores} corredores={corredores} />

      {eventos.length === 0 ? (
        <EstadoVacio
          titulo="No hay eventos con estos filtros"
          detalle={
            soloVigentes
              ? "Ninguna fuente reporta eventos vigentes. Probá Estado «Todos» para histórico, o revisá Fuentes."
              : "Ningún evento con estos filtros. Limpiá los filtros."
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
