import Link from "next/link";
import { EstadoVacio } from "@/components/estado-vacio";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { listarAparcaderos, type FilaAparcadero } from "@/lib/consultas";
import { normalizarTexto, rutaCanonica } from "@/lib/nucleo/normalizar";
import {
  DIAS_DATO_VIEJO, clasesDatoViejo, diasDesde, formatearAntiguedad,
  formatearFechaHora, formatearKm, formatearNumero, formatearPorcentaje,
} from "@/lib/formato";

export const dynamic = "force-dynamic";

const ESTADOS = {
  reciente: "Recientes",
  antigua: "Antiguas",
  sin_dato: "Sin lectura",
  revisar: "Para verificar",
};

// La fuente puede declarar lugares libres aunque haya tantos camiones
// como plazas. Conservar los valores originales y señalar la discrepancia.
// La ocupación se calcula en la base con aparcados / capacidad.
function evaluar(p: FilaAparcadero) {
  const dias = diasDesde(p.actualizado);
  const { capacidad, aparcados, libre } = p;
  const problemas: string[] = [];
  if (dias !== null && dias < 0) problemas.push("Fecha futura");
  if ([capacidad, aparcados, libre].some((n) => n !== null && n < 0)) problemas.push("Conteo negativo");
  if (capacidad !== null && aparcados !== null && libre !== null && aparcados + libre !== capacidad) {
    problemas.push("Aparcados y libres no suman la capacidad");
  } else if (capacidad !== null && ((aparcados ?? 0) > capacidad || (libre ?? 0) > capacidad)) {
    problemas.push("Conteo superior a la capacidad");
  }
  const estado = problemas.length ? "revisar" :
    p.ocupacion_pct === null ? "sin_dato" :
    dias === null ? "revisar" : dias >= DIAS_DATO_VIEJO ? "antigua" : "reciente";
  return { ...p, estado, problemas };
}

type Playa = ReturnType<typeof evaluar>;

function cantidad(n: number | null) {
  return n === null ? "—" : formatearNumero(n);
}

function Lugar({ playa: p }: { playa: Playa }) {
  const ubicacion = [p.provincia, p.ruta, p.km !== null ? formatearKm(p.km, null) : ""].filter(Boolean).join(" · ");
  return <>
    <strong className="font-semibold">{p.nombre}</strong>
    <p>{ubicacion || p.ubicacion_texto || "Sin ubicación informada"}</p>
    <p className="text-xs text-muted-foreground">Fuente · {p.capa}</p>
  </>;
}

function Ocupacion({ playa: p }: { playa: Playa }) {
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap items-baseline gap-x-2">
        {p.ocupacion_pct === null ? <span>Sin lectura de ocupación</span> : (
          <span className={`font-semibold tabular-nums ${p.problemas.length
            ? "text-muted-foreground line-through" : clasesDatoViejo(p.actualizado)}`}>
            {formatearPorcentaje(p.ocupacion_pct, 0)}
          </span>
        )}
        <span className="text-xs">{formatearAntiguedad(p.actualizado)}</span>
      </div>
      {p.actualizado && <p className="text-xs text-muted-foreground">{formatearFechaHora(p.actualizado)} ART</p>}
      {p.problemas.map((motivo) => <p key={motivo} className="text-xs font-medium">Revisar · {motivo}</p>)}
    </div>
  );
}

const CAMPOS = { capacidad: "Capacidad", aparcados: "Aparcados", libre: "Libres" };
const claves = Object.keys(CAMPOS) as (keyof typeof CAMPOS)[];

function Conteo({ playa, campo }: { playa: Playa; campo: keyof typeof CAMPOS }) {
  // También marcar las cifras de origen. Un número en la columna Libres
  // que se lee aislado de su antigüedad puede llevar a una decisión errónea.
  const dudoso = campo !== "capacidad" && playa.estado !== "reciente" && playa[campo] !== null;
  return <span className={dudoso ? "text-muted-foreground line-through" : undefined}>
    {dudoso && <span className="sr-only">Sin verificar · </span>}{cantidad(playa[campo])}
  </span>;
}

export default async function PaginaAparcaderos({ searchParams }: {
  searchParams: Promise<{ buscar?: string; lectura?: string }>;
}) {
  const [datos, consulta] = await Promise.all([listarAparcaderos(), searchParams]);
  const buscar = typeof consulta.buscar === "string" ? consulta.buscar.trim() : "";
  const estado = typeof consulta.lectura === "string" && Object.hasOwn(ESTADOS, consulta.lectura)
    ? consulta.lectura : "";
  const texto = normalizarTexto(rutaCanonica(buscar));
  const playas = datos.map(evaluar).filter((p) =>
    (!estado || p.estado === estado) && (!texto ||
      [p.nombre, p.provincia, p.ubicacion_texto, p.ruta && rutaCanonica(p.ruta)]
        .some((v) => v && normalizarTexto(v).includes(texto))));
  const recientes = playas.filter((p) => p.estado === "reciente");
  const capacidad = playas.flatMap((p) => p.capacidad !== null && p.capacidad > 0 ? [p.capacidad] : []);
  return (
    <div className="op-pagina">
      <header className="op-cabecera">
        <div>
          <h1>Playas de camiones</h1>
          <p>Capacidad y ocupación declaradas por las fuentes provinciales</p>
        </div>
        <Link className="op-link" href="/fuentes">Consultar fuentes</Link>
      </header>
      {datos.length === 0 ? <EstadoVacio titulo="No hay playas cargadas"
        detalle="Todavía no se recibieron ubicaciones ni lecturas de ocupación." /> : <>
        <form action="/aparcaderos" role="search" aria-label="Buscar playas" className="op-form">
          <div className="flex flex-wrap items-end gap-3">
            <label className="min-w-0 flex-[2_1_260px]">Ruta, playa o provincia
              <input type="search" name="buscar" defaultValue={buscar} placeholder="RN7, Zapala, Neuquén…" />
            </label>
            <label className="min-w-0 flex-[1_1_160px]">Lecturas
              <select name="lectura" defaultValue={estado}>
                <option value="">Todas</option>
                {Object.entries(ESTADOS).map(([v, t]) => <option key={v} value={v}>{t}</option>)}
              </select>
            </label>
            <button type="submit" className="vt-boton vt-primario">Filtrar</button>
            {(buscar || estado) && <Link className="op-link py-2" href="/aparcaderos">Limpiar filtros</Link>}
          </div>
        </form>
        {playas.length === 0 ? <EstadoVacio titulo="Ninguna playa coincide con estos filtros" /> : <>
          <div className="grid gap-1">
            <h2>{playas.length === 1 ? "1 playa" : `${playas.length} playas`} · {recientes.length} con lectura reciente</h2>
            <p className="op-referencia">
              {capacidad.length ? `Capacidad declarada de ${cantidad(capacidad.reduce((a,b) => a + b, 0))} camiones en ${capacidad.length} de ${playas.length} playas.`
                : "Sin capacidad declarada."}{" "}
              {recientes[0] && `Última lectura reciente · ${formatearFechaHora(recientes[0].actualizado)} ART.`}
            </p>
            <p className="op-referencia">
              Las lecturas recientes tienen menos de {DIAS_DATO_VIEJO} días. Los datos tachados son antiguos,
              incompletos o requieren verificación. Confirmá la disponibilidad antes de decidir una parada.
            </p>
          </div>
          <div className="hidden min-w-0 border-y border-border lg:block">
            <Table aria-label="Lecturas por playa" className="text-[13px]">
              <TableHeader>
                <TableRow>
                  <TableHead>Playa y ubicación</TableHead>
                  {claves.map((k) => <TableHead key={k} className="text-right">{CAMPOS[k]}</TableHead>)}
                  <TableHead>Ocupación y antigüedad</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {playas.map((p) => <TableRow key={p.id}>
                  <TableCell className="max-w-80 whitespace-normal [overflow-wrap:anywhere]"><Lugar playa={p} /></TableCell>
                  {claves.map((k) => <TableCell key={k} className="text-right tabular-nums">
                    <Conteo playa={p} campo={k} />
                  </TableCell>)}
                  <TableCell className="max-w-80 whitespace-normal"><Ocupacion playa={p} /></TableCell>
                </TableRow>)}
              </TableBody>
            </Table>
          </div>
          <ul aria-label="Lecturas por playa" className="divide-y divide-border border-y border-border lg:hidden">
            {playas.map((p) => <li key={p.id} className="space-y-3 py-4 [overflow-wrap:anywhere]">
              <div><Lugar playa={p} /></div>
              <dl className="grid grid-cols-3 gap-2 tabular-nums">
                {claves.map((k) => <div key={k}>
                  <dt className="text-xs text-muted-foreground">{CAMPOS[k]}</dt>
                  <dd><Conteo playa={p} campo={k} /></dd>
                </div>)}
              </dl>
              <Ocupacion playa={p} />
            </li>)}
          </ul>
        </>}
      </>}
    </div>
  );
}
