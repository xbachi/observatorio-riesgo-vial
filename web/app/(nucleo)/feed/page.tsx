import Link from "next/link";
import { rutaCanonica } from "@/lib/nucleo/normalizar";
import { ESTADOS_EVENTO, NATURALEZAS, SEVERIDADES, TIPOS_EVENTO } from "@/lib/formato";
import { ESTADO_VIGENTE, ESTADO_TODOS } from "@/lib/vigencia";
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

function texto(v: string | string[] | undefined): string | null {
  const s = Array.isArray(v) ? v[0] : v;
  return s && s.trim() !== "" ? s.trim() : null;
}

/**
 * Una fecha `YYYY-MM-DD` que además EXISTE en el calendario, o `null`.
 *
 * La regex sola no alcanza —`2026-13-45` la pasa— así que se comprueba que
 * `Date` devuelva exactamente la misma fecha (UTC para que el huso no corra el
 * día). Se descarta el filtro y se avisa; no se "corrige" a otra fecha, porque
 * mostrar un rango distinto del pedido sin decirlo es peor que no filtrar.
 */
function fechaISO(v: string | string[] | undefined): string | null {
  const s = texto(v);
  if (s === null) return null;
  if (s.startsWith("0000") || !/^\d{4}-\d{2}-\d{2}$/.test(s)) return null;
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

  const avisos: string[] = [];
  function opcion(clave: string, lista: readonly string[], etiqueta: string) {
    const valor = texto(params[clave]);
    if (valor && !lista.includes(valor)) {
      avisos.push(`Se ignoró el filtro «${etiqueta}» porque no coincide con ninguna opción.`);
      return null;
    }
    return valor;
  }
  const cruda = texto(params.confianza)?.replace(",", ".");
  const confianzaMin = cruda && /^(?:\d+(?:\.\d*)?|\.\d+)$/.test(cruda) && Number(cruda) <= 1 ? Number(cruda) : null;
  if (cruda && confianzaMin === null) avisos.push("Se ignoró la confianza mínima. Debe estar entre 0 y 1.");
  const elegida = texto(params.pagina);
  const solicitada = elegida && /^[1-9]\d{0,8}$/.test(elegida) ? Number(elegida) : 1;
  const estadoElegido = opcion("estado", [ESTADO_VIGENTE, ESTADO_TODOS, ...ESTADOS_EVENTO], "Estado") ?? ESTADO_POR_DEFECTO;
  const eventoAbierto = Number(texto(params.evento));

  const periodo = texto(params.revisarEmision);
  const revisar = periodo && /^[1-9]\d{0,2}$/.test(periodo) && Number(periodo) <= 365 ? Number(periodo) : null;
  if (periodo && !revisar) avisos.push("El período para revisar la emisión debe ser de 1 a 365 días.");
  const filtros: Filtros = {
    emisionPosteriorDias: revisar,
    corredor: texto(params.corredor),
    provincia: texto(params.provincia),
    ruta: rutaCanonica(texto(params.ruta) ?? "") || null,
    tipo: opcion("tipo", TIPOS_EVENTO, "Tipo"),
    severidad: opcion("severidad", SEVERIDADES, "Severidad"),
    estado: estadoElegido === ESTADO_TODOS ? null : estadoElegido,
    naturaleza: opcion("naturaleza", NATURALEZAS, "Naturaleza"),
    desde: fechaISO(params.desde),
    hasta: fechaISO(params.hasta),
    confianzaMin,
    inicio: texto(params.futuros) === "1" ? "futuro" : texto(params.futuros) === "0" ? "sin_inicio_futuro" : null,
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

  if (fechasDescartadas.length) avisos.push(`Se ignoraron fechas inválidas en «${fechasDescartadas.join("» y «")}». Usá AAAA-MM-DD.`);
  const invertido = !!(filtros.desde && filtros.hasta && filtros.desde > filtros.hasta);
  if (invertido) avisos.push("La fecha Desde es posterior a Hasta. Corregí el período de actualización.");
  const valores: Record<string, string> = {
    revisarEmision: revisar ? String(revisar) : "",
    corredor: filtros.corredor ?? "",
    provincia: filtros.provincia ?? "",
    ruta: filtros.ruta ?? "",
    tipo: filtros.tipo ?? "",
    naturaleza: filtros.naturaleza ?? "",
    severidad: filtros.severidad ?? "",
    estado: estadoElegido,
    desde: filtros.desde ?? "",
    hasta: filtros.hasta ?? "",
    confianza: confianzaMin === null ? "" : String(confianzaMin),
    futuros: filtros.inicio === null ? "" : filtros.inicio === "futuro" ? "1" : "0",
  };

  const [
    { eventos, total, pagina, paginas, inicio },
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
    listarEventos(filtros, solicitada),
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

  const totalVigentes =
    naturaleza.observada + naturaleza.anunciada + naturaleza.pronosticada + naturaleza.desconocida;
  const consulta = new URLSearchParams(Object.entries(valores).filter(
    ([clave, valor]) => valor !== "" && !(clave === "estado" && soloVigentes),
  ));
  const conFiltros = consulta.size > 0;
  if (filtros.corredor && !corredores.some((c) => c.id === filtros.corredor)) {
    avisos.push("El corredor del enlace no figura en el catálogo. Elegí otro o limpiá el filtro.");
  }
  const eventoInicial = Number.isSafeInteger(eventoAbierto) && eventoAbierto > 0 ? eventoAbierto : null;
  const rango = total === 0 ? "0 resultados" : total === 1 ? "1 parte" : `${inicio + 1}–${inicio + eventos.length} de ${total} partes`;

  return (
    <div className="animar-escalonado flex min-h-0 min-w-0 flex-1 flex-col gap-4 p-3 sm:p-5">
      <header className="flex flex-wrap items-baseline justify-between gap-2">
        <h1 className="text-[22px] font-semibold text-foreground">Partes de ruta</h1>
        <a href="#partes" className="text-sm underline underline-offset-2">Ir a los filtros y resultados</a>
      </header>
      <details className="min-w-0" key={consulta.toString()} open={!conFiltros && pagina === 1 && !eventoInicial}>
        <summary className="cursor-pointer rounded border-b border-border py-2 text-sm font-medium">
          Resumen nacional · {totalVigentes} {totalVigentes === 1 ? "parte vigente" : "partes vigentes"} · sin filtros
        </summary>
        <div className="mt-4 flex min-w-0 flex-col gap-4">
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

        </div>
      </details>

      <section id="partes" aria-labelledby="titulo-partes" className="flex min-w-0 flex-col gap-3">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 id="titulo-partes" className="text-base font-semibold">Buscar partes</h2>
          <p role="status" className="text-sm font-medium tabular-nums">{rango}{conFiltros && " · con filtros"}</p>
        </div>
        <p className="text-xs text-muted-foreground">
          {soloVigentes && "Incluye los programados. Elegí Todos para consultar el historial. "}
          Fechas de actualización en hora argentina (UTC−3). Más recientes primero.
        </p>
        {avisos.length > 0 && <div role="alert" className="rounded border border-border bg-muted px-3 py-2 text-sm">
          {avisos.map((aviso) => <p key={aviso}>{aviso}</p>)}
        </div>}
        <FiltrosFeed key={JSON.stringify(valores)} valores={valores} corredores={corredores} />
        {total === 0 && !invertido && (
          <EstadoVacio titulo={conFiltros ? "No hay coincidencias con estos filtros" : "Sin partes vigentes en la consulta"}
            detalle={conFiltros ? "Probá otra ruta, ampliá las fechas o limpiá los filtros." :
              "Consultá el historial o revisá la cobertura de las fuentes."} />
        )}
        <Paginas pagina={pagina} paginas={paginas} consulta={consulta} posicion="arriba" />
        {(total > 0 || eventoInicial !== null) && (
          <TablaEventos key={`${consulta}-${pagina}-${eventoInicial}`} eventos={eventos} />
        )}
        <Paginas pagina={pagina} paginas={paginas} consulta={consulta} posicion="abajo" />
      </section>
    </div>
  );
}

function Paginas({ pagina, paginas, consulta, posicion }: {
  pagina: number; paginas: number; consulta: URLSearchParams; posicion: string;
}) {
  if (paginas < 2) return null;
  const ir = (numero: number) => {
    const params = new URLSearchParams(consulta);
    params.set("pagina", String(numero));
    return `/feed?${params}#partes`;
  };
  const estilo = "inline-flex min-h-9 items-center rounded border border-border px-2.5 hover:bg-accent";
  return <nav className="flex flex-wrap items-center justify-between gap-2 text-xs" aria-label={`Páginas de partes, ${posicion}`}>
    {pagina > 1 ? <Link prefetch={false} href={ir(pagina - 1)} className={estilo}>Anterior</Link> : <span />}
    <span className="tabular-nums">Página {pagina} de {paginas}</span>
    {pagina < paginas ? <Link prefetch={false} href={ir(pagina + 1)} className={estilo}>Siguiente</Link> : <span />}
  </nav>;
}
