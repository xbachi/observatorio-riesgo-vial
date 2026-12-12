"use client";

import { useEffect, useRef } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Bitacora } from "@/components/seguimiento/bitacora";
import {
  ArrowLeft, ArrowRight, ArrowUpDown, ChevronLeft, ChevronRight, Clock3, Crosshair,
  MapPinOff, ShieldQuestion, X,
} from "lucide-react";
import type { Caso, PuntoCaso } from "@/data/territorio";
import {
  zonaSMN, estadoAreaCap, ADVERTENCIA_FENOMENO, REVISAR_EMISION, emisionPosterior, esAvisoDeAgua,
  formatearFechaHora, formatearKm, formatearProbabilidadAmenaza, resumenParte,
} from "@/lib/formato";
import {
  CLASE, NIVEL, cantidad, esFuturo, fechaCorta, forma, lugar, n, nombreRuta,
  origenCaso, tiempoRelativo, tipoCaso, tramo,
} from "./formatos";
import type { Consulta } from "./use-situacion";

export function Simbolo({ caso }: { caso: Parameters<typeof forma>[0] & Pick<PuntoCaso, "nivel"> }) {
  const marca = forma(caso);
  return (
    <svg viewBox="0 0 24 24" className="vt-simbolo" width={24} height={24} aria-hidden data-nivel={caso.nivel}>
      {marca === "cierre" ? (
        <><circle cx={12} cy={12} r={10.4} /><path d="M6 12h12" stroke="white" strokeWidth="3.3" strokeLinecap="round" /></>
      ) : marca === "aviso" ? (
        <><circle cx={12} cy={12} r={10.8}/>
          <path d="M8.25 14a3 3 0 0 1-.27-5.98 4.42 4.42 0 0 1 8.44.63A2.7 2.7 0 0 1 16 14Z"
            stroke="none" fill="white" />
          <path d="m9.5 16-1 1.8m4-1.8-1 1.8m4-1.8-1 1.8" fill="none" stroke="white" strokeWidth="1.6" strokeLinecap="round" /></>
      ) : marca === "modelo" ? (
        <><path d="M12 1 23 12 12 23 1 12Z" strokeLinejoin="round"/><circle cx={12} cy={12} r={3.5} fill="white" stroke="none"/></>
      ) : marca === "revision" ? (
        <><rect x="2.25" y="2.25" width="19.5" height="19.5" rx="5" />
          <path d="M9 8.5c0-4 7-4 6.1 0-.5 2-3.1 2-3.1 4.4m0 4h.03" fill="none" stroke="white" strokeWidth="2.2" strokeLinecap="round" /></>
      ) : (
        <><circle cx={12} cy={12} r={8.5} /><circle cx={12} cy={12} r={3.2} fill="white" stroke="none" /></>
      )}
    </svg>
  );
}

interface Manejo {
  consulta: Consulta;
  abrir: (caso: string) => void;
  localizar: (c: Caso) => void;
  enfasis?: string;
  resaltar: (id?: string) => void;
}

export function BandaCaso({ c, corte }: { c: Caso; corte: string }) {
  const futura = esFuturo(c, corte);
  return (
    <span className="vt-resumen-caso">
      <span className="vt-asunto" data-nivel={c.nivel}>
        <strong>{c.clase === "oficial" && futura ? "Cierre programado" : tipoCaso(c)}</strong>
        <span className="vt-nivel">{NIVEL[c.nivel]}</span>
        {c.coincidentes && c.coincidentes.length > 1 &&
          <span className="vt-varios">{n(c.coincidentes.length)} partes</span>}
      </span>
      <span className="vt-camino">
        {c.ruta && <b>{nombreRuta(c.ruta)}</b>}
        {[lugar(c), tramo(c)].filter(Boolean).join(" · ") || (c.ruta ? "" : "Sin ubicación declarada")}
      </span>
      <span className="vt-procedencia">
        <span>{origenCaso(c)}</span>
        {futura && c.desde ? <span className="vt-futura"><Clock3 size={12} aria-hidden /> Desde {fechaCorta(c.desde, corte)}</span> :
          <span>{c.clase === "estimacion" ? "Evaluada " : "Actualizado "}{tiempoRelativo(c.clase === "estimacion" && c.evaluado_en ? c.evaluado_en : c.actualizado, corte)}</span>}
        {c.lat == null && <span><MapPinOff size={12} aria-hidden />Sin punto</span>}
        {c.degradada && <span>Cobertura parcial</span>}
        {c.entrega_parcial && <span>Entrega parcial</span>}
      </span>
    </span>
  );
}

function AlcanceAviso({ c, volver }: { c: Caso; volver: string }) {
  const rutas = c.rutas_zona ?? [];
  const elegida = useSearchParams().get("rutaAviso") ?? "";
  const ruta = rutas.includes(elegida) ? elegida : "";
  function elegir(valor: string) {
    const url = new URL(window.location.href);
    if (valor) url.searchParams.set("rutaAviso", valor);
    else url.searchParams.delete("rutaAviso");
    window.history.replaceState(null, "", url);
  }
  const coincidencias = c.coincidentes ?? [];
  if (!c.area_aviso) return null;
  return (
    <div className="vt-alcance">
      {c.zona_id && <p><b>Zona SMN {c.zona_id}</b> · {zonaSMN(c.zona_nombre)}</p>}
      <p className="vt-aclaracion">El contorno indica el área del aviso. La provincia y la marca ubican un punto de referencia. El aviso puede abarcar más de una provincia.</p>
      {rutas.length > 0 && <div>
        <label className="op-tramos">Rutas en el área consultada
          <select value={ruta} onChange={(e) => elegir(e.target.value)}>
            <option value="">{cantidad(rutas.length,"ruta","rutas")} · elegí una</option>
            {rutas.map((r) => <option value={r} key={r}>{nombreRuta(r)}</option>)}
          </select>
        </label>
        {ruta && <Link prefetch={false} className="op-link"
          href={`/eventos/${c.evento_id}?volver=${volver}&rutaCalculos=${encodeURIComponent(ruta)}#calculos`}>
          Consultar cálculos de {nombreRuta(ruta)} <ArrowRight size={14} aria-hidden />
        </Link>}
      </div>}
      {coincidencias.length > 1 && <details>
        <summary>{coincidencias.length} partes coincidentes del SMN</summary>
        <p className="vt-aclaracion">Misma área, vigencia, nivel y texto en el mismo minuto. Cada parte conserva su propia revisión y seguimiento.</p>
        <ul>
          {coincidencias.map((a) => <li key={a.evento}>
            <Link prefetch={false} href={`/eventos/${a.evento}?volver=${volver}`}
              className="op-link">Parte #{a.evento}{a.evento === c.evento_id && " · actual"}</Link>
            {a.documento && <Link prefetch={false} className="vt-enlace"
              href={`/documentos/${a.documento}`}>Documento #{a.documento}</Link>}
          </li>)}
        </ul>
      </details>}
      {c.entrega_parcial && c.fuente_cap && <Link prefetch={false} className="vt-enlace"
        href={`/fuentes/${c.fuente_cap}`}>Revisar la entrega parcial del SMN</Link>}
    </div>
  );
}

function Acciones({ consulta: q, localizar }: Pick<Manejo, "consulta" | "localizar">) {
  const params = useSearchParams();
  const elegido = Number(params.get("tramo"));
  const volver = encodeURIComponent(params.toString());
  function elegir(id: string) {
    const url = new URL(window.location.href);
    url.searchParams.set("tramo", id);
    history.replaceState(null, "", url);
  }
  const c = q.caso, d = q.datos;
  if (!c || !d) return null;
  const opciones = (c.tramos ?? []).map((t) => d.vinculos[t]).filter(Boolean);
  const tramo = opciones.find((t) => t.tramo === elegido) ??
    opciones.find((t) => t.amenaza === c.amenaza_id) ?? opciones[0];
  const clave = c.evento_id ? c.id : tramo?.clave;
  const abiertos = d.seguimiento.visibles;
  return (
    <>
      <AlcanceAviso c={c} volver={volver} />
      {tramo && opciones.length > 1 && <label className="op-tramos">
        Tramo para revisar
        <select value={tramo.tramo} onChange={(e) => elegir(e.target.value)}>
          {opciones.map((t) => (
            <option key={t.tramo} value={t.tramo}>
              {nombreRuta(t.ruta)} · {t.km_oficial === false ? "≈ " : ""}{formatearKm(t.km_desde,t.km_hasta)}
              {abiertos.includes(t.clave) ? " · En seguimiento" : ""}
            </option>
          ))}
        </select>
      </label>}
      <div className="vt-acciones">
        {c.evento_id && <Link prefetch={false} className="vt-boton vt-primario" href={`/eventos/${c.evento_id}?volver=${volver}`}>
          Ver parte y fuentes <ArrowRight size={16}/></Link>}
        {tramo && <Link prefetch={false} className={`vt-boton${c.evento_id ? "" : " vt-primario"}`}
          href={`/amenazas/${tramo.amenaza}?volver=${volver}`}>Ver evidencia del cálculo <ArrowRight size={16}/></Link>}
        {c.lat != null && <button className="vt-boton" onClick={() => localizar(c)}>
          <Crosshair size={16}/> Acercar mapa</button>}
      </div>
      {clave && <div className="op-informe">
        <Bitacora clave={clave} amenaza={c.evento_id ? null : tramo?.amenaza}
          activo={abiertos.includes(clave)} alGuardar={q.actualizar}/>
      </div>}
    </>
  );
}

export function Bandeja({ consulta, abrir, enfasis, resaltar, localizar }: Manejo) {
  const { datos: d, filtros, caso, filtrar, seleccionar, limpiar } = consulta;
  const lista = useRef<HTMLDivElement>(null);
  const foco = useRef<HTMLButtonElement>(null);
  const anterior = useRef<string | undefined>(undefined);
  const seleccionadoId = caso?.id;
  useEffect(() => {
    if (seleccionadoId) {
      foco.current?.focus({ preventScroll: true });
      anterior.current = seleccionadoId;
    } else if (anterior.current) {
      const fila = lista.current?.querySelector<HTMLButtonElement>(`[data-caso="${anterior.current}"]`);
      fila?.focus({ preventScroll: true });
      fila?.scrollIntoView({ block: "nearest" });
      anterior.current = undefined;
    }
  }, [seleccionadoId]);
  if (!d) return null;
  const clase = filtros.clase;
  const abiertos = new Set(d.seguimiento.visibles);
  const atras = () => seleccionar(undefined);

  if (caso) {
    const i = caso.posicion - (d.pagina - 1) * d.tamano - 1;
    const prev = d.casos[i - 1]?.id ?? d.antes_de_pagina;
    const sig = d.casos[i + 1]?.id ?? d.despues_de_pagina;
    return (
      <section className="vt-panel" aria-label="Detalle del caso">
        <div className="vt-panel-titulo">
          <button ref={foco} className="vt-boton-texto" onClick={atras}><ArrowLeft size={17} /> Casos</button>
          <div className="vt-anterior">
            <span>{n(caso.posicion)} de {n(d.total)}</span>
            <button aria-label="Caso anterior" className="vt-icono" disabled={!prev}
              onClick={() => prev && abrir(prev)}><ChevronLeft size={17}/></button>
            <button aria-label="Caso siguiente" className="vt-icono" disabled={!sig}
              onClick={() => sig && abrir(sig)}><ChevronRight size={17}/></button>
          </div>
        </div>
        <div className="vt-panel-cuerpo" key={caso.id}>
          <div className="vt-encabezado-caso"><Simbolo caso={caso}/><BandaCaso c={caso} corte={d.corte} /></div>
          {esAvisoDeAgua(caso.tipo) && <p className="vt-aviso">{ADVERTENCIA_FENOMENO}</p>}
          {caso.control_area && <p className="vt-aviso">{estadoAreaCap(caso.control_area)}</p>}
          {caso.resumen && <p className="vt-relato">{resumenParte(caso.resumen, caso.tipo)}{caso.resumen.length === 300 && "…"}</p>}
          {emisionPosterior(caso.publicado_en, caso.recibido_en) &&
            <p className="vt-aviso vt-revisar">{REVISAR_EMISION}</p>}
          {caso.pendiente && <p className="vt-aviso vt-revisar">
            <ShieldQuestion size={18} aria-hidden /> {caso.conflicto ?
              "Hay versiones incompatibles. Revisá los documentos antes de decidir." :
              caso.motivo_pendiente === "confianza" ? "Por revisar según la confianza del parte. Consultá las fuentes antes de decidir." :
              "Falta verificar el parte o su respaldo. Consultá las fuentes antes de decidir."}
          </p>}
          {caso.clase === "estimacion" && (
            <p className="vt-aviso">Estimación sin calibrar. {caso.probabilidad != null &&
              <>El valor más alto del grupo es {formatearProbabilidadAmenaza(caso.probabilidad)}. </>}
              Para confirmar un cierre hace falta un parte de la autoridad vial.</p>
          )}
          <dl className="vt-valores">
            <dt>{caso.clase === "estimacion" ? "Evaluación" : "Inicio informado"}</dt>
            <dd>{caso.desde ? formatearFechaHora(caso.desde) : "Sin confirmar"}</dd>
            <dt>{caso.clase === "estimacion" ? "Fin del horizonte" : "Fin informado"}</dt>
            <dd>{caso.hasta ? formatearFechaHora(caso.hasta) : "Sin confirmar"}</dd>
            {caso.publicado_en && <><dt>Publicación</dt><dd>{formatearFechaHora(caso.publicado_en)}</dd></>}
            {caso.recibido_en && <><dt>Recepción</dt><dd>{formatearFechaHora(caso.recibido_en)}</dd></>}
            {caso.vigente_hasta && <><dt>Reevaluar antes de</dt><dd>{formatearFechaHora(caso.vigente_hasta)}</dd></>}
            {caso.tramos?.length ? <><dt>Tramos asociados</dt><dd>{n(caso.tramos.length)}</dd></> : null}
            <dt>Ubicación</dt><dd>{caso.lon == null ? "Sin coordenadas" :
              caso.por_tramo ? "Referencia del tramo" : "Punto o zona del parte"}</dd>
          </dl>
          {caso.degradada && <p className="vt-aviso">Faltan datos de una o más fuentes para esta evaluación.</p>}
          <Acciones consulta={consulta} localizar={localizar}/>
        </div>
      </section>
    );
  }
  return (
    <section className="vt-panel" aria-label="Bandeja de casos">
      <div className="vt-panel-titulo">
        <h2>Casos <span className="vt-total">{n(d.total)}</span>
            {d.coincidencias > 0 && <small className="vt-cuenta-coincidentes">
              {n(d.coincidencias)} {d.coincidencias === 1 ? "coincidencia" : "coincidencias"}</small>}
          </h2>
        <label className="vt-orden">
          <ArrowUpDown size={15} aria-hidden />
          <select aria-label="Ordenar casos" value={filtros.orden}
            onChange={(e) => filtrar({ orden: e.target.value as "reciente" | "prioridad" })}>
            <option value="prioridad">Prioridad</option>
            <option value="reciente">Más recientes</option>
          </select>
        </label>
      </div>
      {filtros.caso && <div role="status" className="vt-aviso">El caso ya no está en esta consulta. <button onClick={atras} className="vt-enlace">Cerrar</button></div>}
      <div className="vt-resumen" aria-label="Filtrar casos por origen">
        {clase ? <button className="vt-seleccion" onClick={() => filtrar({ clase: undefined })}>
          {CLASE[clase]} <X size={15} aria-label="Quitar filtro"/></button> : (
          <>
            <button onClick={() => filtrar({ clase: "oficial" })} title="Cierres con respaldo oficial">
              <Simbolo caso={{ clase: "oficial", nivel: "critico", pendiente: false }}/>
              {cantidad(d.oficiales, "cierre", "cierres")}</button>
            <button onClick={() => filtrar({ clase: "estimacion" })} title="Estimaciones a partir del nivel Atención">
              <Simbolo caso={{ clase: "estimacion", nivel: "alto", pendiente: false }} />
              {cantidad(d.estimaciones, "estimación", "estimaciones")}</button>
            <button onClick={() => filtrar({ clase: "pendientes" })}>
              <Simbolo caso={{ clase: "parte", nivel: "revisar", pendiente: true }} />
              {n(d.pendientes)} por revisar</button>
          </>
        )}
      </div>
      <div className="vt-lista" ref={lista} key={`${d.pagina}-${filtros.orden}-${filtros.clase}`}>
        {!d.casos.length && <div className="vt-vacio">
          <h3>Sin casos para esta consulta</h3>
          <p>La falta de registros no acredita que el camino esté libre. Revisá la cobertura o ampliá la zona.</p>
          <button className="vt-boton" onClick={limpiar}>Restablecer vista nacional</button>
          <Link className="vt-enlace" href="/fuentes">Ver estado de fuentes</Link>
        </div>}
        {d.casos.map((c) => (
          <button key={c.id} data-caso={c.id} data-enfasis={c.id === enfasis || undefined}
            className="vt-fila" onClick={() => abrir(c.id)}
            onPointerEnter={(e) => { if (e.pointerType === "mouse") resaltar(c.id); }}
            onPointerLeave={() => resaltar()} onFocus={() => resaltar(c.id)} onBlur={() => resaltar()}>
            <Simbolo caso={c} />
            <span className="min-w-0">
              <BandaCaso c={c} corte={d.corte} />
              {(abiertos.has(c.id) || c.tramos?.some((t) => abiertos.has(d.vinculos[t]?.clave))) &&
                <span className="op-referencia">En seguimiento</span>}
            </span>
            <ChevronRight aria-hidden size={17} />
          </button>
        ))}
      </div>
      {d.paginas > 1 && <div className="vt-paginacion">
        <button className="vt-boton" disabled={d.pagina <= 1} onClick={() => filtrar({ pagina: d.pagina - 1 })}>
          <ChevronLeft size={16}/> Anterior</button>
        <span>{n(d.pagina)} de {n(d.paginas)}</span>
        <button className="vt-boton" disabled={d.pagina >= d.paginas} onClick={() => filtrar({ pagina: d.pagina + 1 })}>
          Siguiente <ChevronRight size={16}/></button>
      </div>}
    </section>
  );
}
