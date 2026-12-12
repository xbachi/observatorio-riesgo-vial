import Link from "next/link";
import { ArrowLeft, ChevronLeft, ChevronRight } from "lucide-react";
import { formatearKm, formatearNumero as n, formatearProbabilidadAmenaza as estimacion } from "@/lib/formato";
import { etiquetaGrupo, formatearRiesgo, type ResumenRuta } from "@/lib/amenazas";
import type { FilaAmenaza } from "@/lib/consultas";
import { consultarInformativos, type ParametrosAmenazas } from "@/lib/informativos";
import { cantidad, nombreRuta } from "@/components/territorio/formatos";
import "./informativos.css";

type Resultado = ReturnType<typeof consultarInformativos>;
const tramo = (t: FilaAmenaza) => (t.km_oficial ? "" : "≈ ") + formatearKm(t.km_desde, t.km_hasta);

function Paginas({ q, pie = false }: { q: Resultado; pie?: boolean }) {
  if (q.paginas <= 1) return null;
  return <nav className="op-pestanas inf-paginas" aria-label={pie ? "Páginas de informativos al final" : "Páginas de informativos al inicio"}>
    {q.pagina > 1 && <Link prefetch={false} href={q.ir(q.pagina-1)}>
      <ChevronLeft size={15} aria-hidden /> Anterior
    </Link>}
    <span>{q.pagina} de {q.paginas}</span>
    {q.pagina < q.paginas && <Link prefetch={false} href={q.ir(q.pagina+1)}>
      Siguiente <ChevronRight size={15} aria-hidden />
    </Link>}
  </nav>;
}

function Filtros({ q }: { q: Resultado }) {
  return <form className="inf-filtros" action="/amenazas#informativas" method="get" aria-label="Filtrar cálculos informativos">
    {[...q.base].map(([k,v]) => <input type="hidden" key={k} name={k} value={v} />)}
    <input type="hidden" name="informativas" value="1" />
    {q.incluirAprox && <input type="hidden" name="aproxInfo" value="1" />}
    <label>Ruta
      <input className="vt-campo" type="search" name="rutaInfo" maxLength={120}
        placeholder="RN 3, RP 6…" defaultValue={q.ruta} />
    </label>
    <label>Provincia
      <select className="vt-campo" name="provinciaInfo" defaultValue={q.provincia}>
        <option value="">Todas</option>
        {q.provincia && !q.provincias.includes(q.provincia) && <option value={q.provincia}>{q.provincia} · sin datos</option>}
        {q.provincias.map(v => <option key={v}>{v}</option>)}
      </select>
    </label>
    <label>Kilómetro
      <input className="vt-campo" type="text" name="kmInfo" inputMode="decimal" maxLength={10}
        placeholder="Ej. 175,5" defaultValue={q.km} aria-invalid={q.error ? true : undefined} />
    </label>
    <button className="vt-boton vt-primario" type="submit">Aplicar</button>
    {(q.provincia || q.ruta || q.km || q.grupo) &&
      <Link prefetch={false} className="op-link" href={q.limpiar}>Limpiar</Link>}
  </form>;
}

function FilaRuta({ g, q }: { g: ResumenRuta; q: Resultado }) {
  const t = g.tramos[0];
  const lugar = t.provincia || "Provincia sin asignar";
  const nombre = nombreRuta(t.ruta);
  const km = g.sectores > 1 ? `${n(g.sectores)} sectores separados` :
    (t.km_oficial ? "" : "≈ ") + formatearKm(t.km_desde, g.km_hasta);
  const p = g.mayorProbabilidad, r = g.mayorRiesgo;
  return <li className="inf-fila">
    <div><strong>{nombre}</strong> · {lugar}
      <small>{km}</small>
    </div>
    <div>
      {g.senales.map(etiquetaGrupo).join(", ") || "Sin desglose"}
      {g.parciales > 0 && <small className="op-alerta">Cobertura parcial en {g.parciales} de {g.tramos.length}</small>}
      {g.sinControl > 0 && <small>Sin control de cobertura en {g.sinControl} de {g.tramos.length}</small>}
    </div>
    <div>
      <small>Estimación máx.</small>
      <Link prefetch={false} className="op-link" href={q.calculo(p.id)}
        aria-label={`Estimación máxima de ${nombre} en ${lugar}, ${tramo(p)}, ${estimacion(p.probabilidad)}`}>
        {estimacion(p.probabilidad)}
      </Link>
    </div>
    <div>
      <small>Riesgo máx.</small>
      {r ? <Link prefetch={false} className="op-link" href={q.calculo(r.id)}
        aria-label={`Riesgo máximo de ${nombre} en ${lugar}, ${tramo(r)}, ${formatearRiesgo(r.riesgo)}`}>
        {formatearRiesgo(r.riesgo)}</Link> : "Sin aforo"}
    </div>
    <Link prefetch={false} className="op-link inf-abrir"
      href={g.tramos.length === 1 ? q.calculo(t.id) : q.abrir(t.tramo_id)}
      aria-label={`Ver ${cantidad(g.tramos.length,"tramo","tramos")} de ${nombre} en ${lugar}`}>
      {cantidad(g.tramos.length,"tramo","tramos")} <ChevronRight aria-hidden size={16}/>
    </Link>
  </li>;
}

function Tramos({ q }: { q: Resultado }) {
  const t = q.grupo!.tramos[0];
  return <>
    <div className="op-filtros">
      <h3>{nombreRuta(t.ruta)} · {t.provincia || "Provincia sin asignar"}</h3>
      <Link className="op-link inline-flex items-center gap-1" prefetch={false} href={q.volver}>
        <ArrowLeft size={14} aria-hidden/> Volver a las rutas
      </Link>
    </div>
    <ul className="inf-lista" aria-label="Tramos informativos">
      {q.tramos!.map(f => <li className="inf-fila" key={f.id}>
        <div><strong>{tramo(f)}</strong><small>Tramo #{f.tramo_id}</small></div>
        <div>{f.senales.map(etiquetaGrupo).join(", ") || "Sin desglose"}
          {f.cobertura_degradada !== false && <small className="op-alerta">
            {f.cobertura_degradada ? "Cobertura parcial" : "Cobertura sin verificar"}</small>}
        </div>
        <div><small>Estimación</small>{estimacion(f.probabilidad)}</div>
        <div><small>Riesgo</small>{f.riesgo === null ? "Sin aforo" : formatearRiesgo(f.riesgo)}</div>
        <Link prefetch={false} className="op-link inf-abrir" href={q.calculo(f.id)}
          aria-label={`Ver cálculo del tramo ${f.tramo_id}, ${tramo(f)}`}>
          Ver cálculo <ChevronRight aria-hidden size={16}/>
        </Link>
      </li>)}
    </ul>
  </>;
}

export function Informativos({ filas, ventana, params }: {
  filas: FilaAmenaza[]; ventana: number; params: ParametrosAmenazas;
}) {
  const q = consultarInformativos(filas, ventana, params);
  return (
    <details className="card-app inf-panel" id="informativas" open={params.informativas === "1"}>
      <summary>Informativos por ruta <span>· {cantidad(filas.length,"tramo","tramos")}</span></summary>
      <section aria-label="Cálculos informativos" className="inf-contenido">
        <p className="op-referencia">Resultados vigentes por debajo de Atención en todo el país.
          Los máximos de estimación y riesgo abren el tramo que aporta cada valor.</p>
        <Filtros key={`${q.provincia}|${q.ruta}|${q.km}`} q={q} />
        {!!q.km && q.aproximados > 0 && !q.cambio && <p className="op-referencia">
          {q.incluirAprox ? "La consulta incluye distancias aproximadas." :
            "Se consultan solo kilómetros oficiales. Hay tramos con distancias aproximadas en la traza."}{" "}
          <Link prefetch={false} className="op-link" href={q.alternar}>{q.incluirAprox ? "Solo kilómetros oficiales" :
            `Incluir ${cantidad(q.aproximados,"tramo aproximado","tramos aproximados")}`}</Link>
        </p>}
        {q.error ? <p role="alert" className="op-alerta">{q.error}</p> :
          q.cambio ? <p role="status">Cambió el conjunto de cálculos.{" "}
            <Link prefetch={false} className="op-link" href={q.inicio}>Volver al inicio</Link></p> :
          !q.total ? <p role="status">{q.km && q.aproximados > 0 ? "Sin coincidencias con progresiva oficial." :
            "Sin cálculos informativos para esta consulta. Revisá la cobertura y los filtros."}</p> :
          <>
            <div className="op-filtros">
              <p role="status">{q.grupo ? "Tramos" : "Grupos"} {n(q.desde+1)}–{n(q.hasta)} de {n(q.total)}
                {!q.grupo && <> · {cantidad(q.coincidencias,"tramo","tramos")}</>}</p>
              <Paginas q={q} />
            </div>
            {q.aproximados > 0 && (!q.km || q.incluirAprox) && <p className="op-referencia">≈ km indica una distancia aproximada en la traza.
              Verificá la progresiva en la fuente antes de ubicar un hecho.</p>}
            {q.grupo ? <Tramos q={q} /> : <ul className="inf-lista" aria-label="Rutas con cálculos informativos">
              {q.grupos.map(g => <FilaRuta g={g} q={q} key={g.clave} />)}
            </ul>}
            <Paginas q={q} pie />
          </>}
      </section>
    </details>
  );
}
