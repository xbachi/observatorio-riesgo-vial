import Link from "next/link";
import { ArrowRight, BookMarked, RefreshCw, Search } from "lucide-react";
import { Bitacora } from "@/components/seguimiento/bitacora";
import { formatearFechaHora, formatearKm } from "@/lib/formato";
import { listarSeguimientos, type FiltroSeguimiento } from "@/lib/seguimiento";
import { n, nombreRuta } from "@/components/territorio/formatos";

export const dynamic = "force-dynamic";
export const metadata = { title: "Seguimiento · Observatorio de Riesgo Vial" };

const SECCIONES: Record<FiltroSeguimiento, string> = {
  abiertos: "Abiertos", vencidos: "Plazo cumplido", cambios: "Con cambios", cerrados: "Cerrados",
};
const ESTADO: Record<string, string> = {
  sin_datos: "Sin dato actual", unificado: "Parte unificado", en_revision: "Parte en revisión",
  vigente: "Vigente", programado: "Programado", retirado: "Parte retirado", expirada: "Sin vigencia",
  desactualizada: "Cálculo vencido", sin_senal: "Sin señal actual", vencida: "Cálculo vencido",
};

export default async function Seguimientos({ searchParams }: {
  searchParams: Promise<{ lista?: string; buscar?: string; pagina?: string }>;
}) {
  const p = await searchParams;
  const lista = Object.keys(SECCIONES).find((k) => k === p.lista) as FiltroSeguimiento || "abiertos";
  const buscar = typeof p.buscar === "string" ? p.buscar.trim().slice(0,100) : "";
  const pagina = /^[1-9]\d{0,6}$/.test(p.pagina ?? "") ? Number(p.pagina) : 1;
  const d = await listarSeguimientos(lista, buscar, pagina);
  const ir = (f: FiltroSeguimiento, nro = 1) => {
    const q = new URLSearchParams({ lista: f });
    if (buscar) q.set("buscar", buscar);
    if (nro > 1) q.set("pagina", String(nro));
    return `/seguimiento?${q}`;
  };
  return (
    <div className="op-pagina">
      <header className="op-cabecera">
        <div><h1>Seguimiento</h1>
          <p>Notas del equipo y próximas revisiones en hora argentina. Los plazos se consultan acá.</p></div>
        <a className="vt-boton" href={ir(lista, d.pagina)}><RefreshCw size={15}/>Actualizar</a>
      </header>
      <div className="op-filtros">
        <nav className="op-pestanas" aria-label="Filtrar seguimientos">
          {(Object.keys(SECCIONES) as FiltroSeguimiento[]).map((f) =>
            <Link key={f} href={ir(f)} prefetch={false} aria-current={f === lista ? "page" : undefined}>
              {SECCIONES[f]} <b>{n(d[f])}</b>
            </Link>)}
        </nav>
        <form className="op-buscar" action="/seguimiento">
          <input type="hidden" name="lista" value={lista}/>
          <input name="buscar" key={buscar} defaultValue={buscar} placeholder="Buscar ruta, zona o responsable"
            aria-label="Buscar seguimientos" type="search" maxLength={100}/>
          <button type="submit" className="vt-boton" aria-label="Buscar"><Search size={16}/></button>
          {buscar && <Link className="op-link" href={`/seguimiento?lista=${lista}`}>Limpiar</Link>}
        </form>
      </div>
      {d.casos.length === 0 && <div className="op-vacio">
        <BookMarked size={24} aria-hidden />
        <h2>{buscar ? "Sin coincidencias" : "No hay casos en esta lista"}</h2>
        <p>Desde el mapa, abrí un parte o una estimación y elegí Seguimiento para dejar una nota.</p>
        <Link prefetch={false} className="vt-boton" href="/">Ver situación vial <ArrowRight size={16}/></Link>
      </div>}
      <ol className="op-lista">
        {d.casos.map((s) => {
          const r = s.referencia;
          const ubicacion = [nombreRuta(r.ruta), r.km_desde != null && formatearKm(r.km_desde,r.km_hasta) +
            (r.km_oficial === false ? " aprox." : ""), r.localidad,r.provincia].filter(Boolean).join(" · ");
          const actual = s.unificado_en ?? s.evento_id;
          return (
            <li className="op-seguimiento" key={s.clave}>
              <div>
                <span className="op-referencia">
                  {s.evento_id ? `Parte #${s.evento_id}` : `Tramo #${s.tramo_id} · ${s.ventana_horas} h`}
                  {" · "}{ESTADO[s.vigencia] ?? s.vigencia.replaceAll("_", " ")}
                </span>
                <h2>{ubicacion || r.tipo?.replaceAll("_", " ") || "Sin ubicación"}</h2>
                {s.cambio && <p className="op-alerta">La referencia cambió desde la última nota.</p>}
                <div className="op-linea">
                  {actual ? <Link className="op-link" href={`/eventos/${actual}`} prefetch={false}>
                    {s.unificado_en ? "Abrir parte unificado" : "Revisar parte"}</Link> :
                    <>
                      <Link className="op-link" href={`/amenazas/${s.amenaza_id}`} prefetch={false}>Cálculo guardado</Link>
                      {s.calculo_actual && s.calculo_actual !== s.amenaza_id &&
                        <Link className="op-link" href={`/amenazas/${s.calculo_actual}`} prefetch={false}>Último cálculo</Link>}
                    </>}
                </div>
              </div>
              <div>
                <span className="op-referencia">{s.responsable} · {formatearFechaHora(s.registrado_en)}</span>
                <p className="op-nota">{s.nota}</p>
              </div>
              <div>
                <span className={s.vencido ? "op-alerta" : "op-referencia"}>
                  {!s.abierto ? "Cerrado" : !s.revisar_en ? "Sin plazo" :
                    `${s.vencido ? "Plazo cumplido" : "Revisar"} · ${formatearFechaHora(s.revisar_en)}`}
                </span>
                <Bitacora clave={s.clave} amenaza={s.calculo_actual ?? s.amenaza_id} activo={s.abierto} enLista />
              </div>
            </li>
          );
        })}
      </ol>
      {d.paginas > 1 && <nav aria-label="Páginas de seguimiento" className="op-linea">
        {d.pagina > 1 && <Link className="vt-boton" href={ir(lista,d.pagina-1)}>Anterior</Link>}
        <span>Página {d.pagina} de {d.paginas}</span>
        {d.pagina < d.paginas && <Link className="vt-boton" href={ir(lista,d.pagina+1)}>Siguiente</Link>}
      </nav>}
    </div>
  );
}
