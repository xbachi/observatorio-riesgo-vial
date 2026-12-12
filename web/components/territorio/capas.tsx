"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";
import {
  ArrowLeft, ChevronRight, CloudRain, Crosshair, Dam, Flame, Gauge, MapPinned, Milestone, Mountain,
  Radius, Route, Thermometer, Waves, Wind, X, type LucideIcon,
} from "lucide-react";
import type { AlertaDeZona, Capa, DatoDeCapa, DatosDeCapa } from "@/data/territorio";
import { etiqueta, formatearFechaHora } from "@/lib/formato";
import { FORMATO_DIA, cantidad, fechaCorta, n } from "./formatos";
import { posicionDato } from "./proyeccion";
import type { Consulta, Lecturas, ResultadoCapa } from "./use-situacion";

export type Panel = { capa?: Capa; id?: string } | null;
export interface ManejoCapas {
  consulta: Consulta;
  lecturas: Lecturas;
  panel: Panel;
  mostrar: (panel: Panel, centrar?: boolean) => void;
}

interface Info { nombre: string; icono: LucideIcon; alcance: string }
export const INFO_CAPA: Record<Capa, Info> = {
  smn: { nombre: "Alertas del SMN", icono: Wind, alcance: "Hoy y los próximos tres días por zona meteorológica." },
  estaciones: { nombre: "Estaciones", icono: Thermometer, alcance: "Última observación útil de cada estación en las últimas 12 h." },
  pronostico: { nombre: "Lluvia prevista", icono: CloudRain, alcance: "Acumulado por celda en el horizonte elegido. En «Ahora» se usan las próximas 6 h." },
  pna: { nombre: "Alturas en puertos", icono: Gauge, alcance: "Prefectura · Última lectura en 7 días. Cada puerto tiene su propio cero." },
  rios: { nombre: "Ríos y caudales", icono: Waves, alcance: "Última lectura de cada estación en los últimos 7 días." },
  embalses: { nombre: "Embalses", icono: Dam, alcance: "ORSEP · Nivel o caudal comunicado en los últimos 7 días." },
  focos: { nombre: "Focos de calor", icono: Flame, alcance: "Detecciones satelitales en las horas previas. En «Ahora» se toman 24 h." },
  fwi: { nombre: "Peligro de incendio", icono: Radius, alcance: "Índice meteorológico de hoy según la escala de origen." },
  sismos: { nombre: "Sismos", icono: MapPinned, alcance: "Registros en las horas previas. En «Ahora» se toman 24 h." },
  volcanes: { nombre: "Volcanes", icono: Mountain, alcance: "Catálogo geográfico. El nivel corresponde a la fecha de carga." },
  pasos: { nombre: "Pasos fronterizos", icono: Milestone, alcance: "Último parte de Gendarmería. Revisá la hora de cada paso." },
  rutas: { nombre: "Red vial", icono: Route, alcance: "Tramos del catálogo instalado, progresivas y aforos disponibles." },
};

const GRUPOS: [string, Capa[]][] = [
  ["Tiempo", ["smn", "estaciones", "pronostico"]],
  ["Agua", ["pna", "rios", "embalses"]],
  ["Actividad en el territorio", ["focos", "fwi", "sismos", "volcanes"]],
  ["Circulación", ["pasos", "rutas"]],
];
const TIPOS = { medicion: "Medición", pronostico: "Pronóstico", catalogo: "Catálogo", parte: "Parte" };
const INTENSIDAD = ["baja", "media", "alta", "critica"];
const NOMBRES = ["Baja", "Media", "Alta", "Crítica"];
const normalizar = (s: string) => s.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase();
export const valor = (q: DatoDeCapa) => q.valor == null ? "" : `${n(q.valor)} ${q.unidad ?? ""}`.trim();
export const diaDe = (corte: string, dia: number) => new Date(Date.parse(corte) + dia * 86400000);
export function nivelDia(avisos: AlertaDeZona[], dia: Date) {
  // Días civiles actuales de la Argentina (UTC-3), independientes del
  // idioma y huso del navegador y con el fin del aviso excluido.
  const inicio = Math.floor((dia.getTime() - 10800000) / 86400000) * 86400000 + 10800000;
  return avisos.filter((a) => Date.parse(a.desde) < inicio + 86400000 && (!a.hasta || Date.parse(a.hasta) > inicio))
    .reduce((n, a) => Math.max(n, INTENSIDAD.indexOf(a.nivel)), -1);
}

function estado(r?: ResultadoCapa) {
  if (r?.estado === "fallo") return "Error de lectura";
  if (r?.estado !== "lista") return "Consultando…";
  return r.capa.total ? cantidad(r.capa.total, "registro", "registros") : "Sin datos en este ámbito";
}

function Indicaciones({ d }: { d: DatosDeCapa }) {
  return (
    <>
      {d.filtro_sin_cartografia && <p className="vt-aviso">Falta la cartografía provincial. Sólo se puede comprobar la provincia declarada.</p>}
      {d.total > d.datos.length && <p className="vt-aviso">Se muestran {n(d.datos.length)} de {n(d.total)} registros. Acotá el área para ver más detalle.</p>}
      {d.sin_ubicacion > 0 && <p className="vt-aclaracion">{n(d.sin_ubicacion)} sin coordenadas.</p>}
    </>
  );
}

function Filas({ d, mostrar, dia, cambiarDia }: {
  d: DatosDeCapa; mostrar: ManejoCapas["mostrar"]; dia: number; cambiarDia: (dia: number) => void;
}) {
  const [buscar, escribir] = useState("");
  const [limite, ampliar] = useState(50);
  const [soloAvisos, filtrar] = useState(false);
  const texto = normalizar(buscar).replaceAll(" ", "");
  const smn = d.capa === "smn";
  const elegido = diaDe(d.corte, dia);
  const todas = d.datos.filter((m) =>
    (!texto || normalizar([m.nombre, m.fuente, m.estado, m.detalle["Zona"]].join("")).replaceAll(" ", "").includes(texto))
    && (!smn || !soloAvisos || nivelDia(m.avisos ?? [], elegido) >= 0),
  );
  return (
    <>
      <Indicaciones d={d} />
      {smn && (
        <>
          <div className="vt-dias" role="group" aria-label="Día de las alertas en el mapa">
            {[0, 1, 2, 3].map((i) => (
              <button key={i} aria-pressed={i === dia} onClick={() => cambiarDia(i)}>
                {i === 0 ? "Hoy" : FORMATO_DIA.format(diaDe(d.corte, i))}
              </button>
            ))}
          </div>
          <label className="vt-check"><input type="checkbox" checked={soloAvisos}
            onChange={(e) => filtrar(e.target.checked)} />Solo zonas con avisos para el día elegido</label>
          <p className="vt-aclaracion">B indica nivel bajo, M medio, A alto y C crítico. Un guion indica que no se registró un aviso para la zona. Los avisos CAP sin zona equivalente siguen en Partes.</p>
          {d.datos.some((m) => m.avisos?.some((a) => a.parciales)) &&
            <p className="vt-aviso">Entrega parcial del SMN. Pueden faltar avisos.</p>}
        </>
      )}
      {d.datos.length > 4 && <input className="vt-campo" type="search" aria-label="Buscar en la capa"
        placeholder={smn ? "Zona o código del SMN" : "Buscar en esta capa"} value={buscar}
        onChange={(e) => { escribir(e.target.value); ampliar(50); }} />}
      {todas.length === 0 && <p className="vt-vacio">{d.total
        ? "Ningún registro coincide. Revisá los filtros de la capa."
        : "Sin lecturas para esta zona y período. Probá otra zona o revisá la fuente."}</p>}
      {todas.slice(0, limite).map((m) => (
        <button key={m.id} className="vt-linea-dato" onClick={() => mostrar({ capa: d.capa, id: m.id }, true)}>
          <span>
            <strong>{m.nombre}</strong>
            <small>{smn ? `Zona ${m.id}` : [m.estado ?? m.fuente, m.fecha && fechaCorta(m.fecha, d.corte)].filter(Boolean).join(" · ")}</small>
          </span>
          {smn ? (
            <span className="vt-matriz">
              {[0, 1, 2, 3].map((i) => {
                const fecha = diaDe(d.corte, i);
                const nivel = nivelDia(m.avisos ?? [], fecha);
                const etiqueta = `${FORMATO_DIA.format(fecha)} · ${NOMBRES[nivel] ?? "Sin aviso"}`;
                return <span data-nivel={INTENSIDAD[nivel]} aria-label={etiqueta} title={etiqueta} key={i}>
                  {NOMBRES[nivel]?.[0] ?? "–"}</span>;
              })}
            </span>
          ) : <b>{valor(m)}</b>}
          <ChevronRight size={16} aria-hidden />
        </button>
      ))}
      {limite < todas.length && <button className="vt-boton" onClick={() => ampliar((x) => x + 50)}>
        Ver más · {n(limite)} de {n(todas.length)}
      </button>}
    </>
  );
}

function DetalleLectura({ m, capa, mostrar, consulta }: ManejoCapas & { m: DatoDeCapa; capa: Capa }) {
  const punto = posicionDato(m);
  const origen = useSearchParams().toString();
  return (
    <div className="vt-dato">
      <h3>{m.nombre}</h3>
      <p className="vt-fuente">{TIPOS[m.tipo]} · {m.fuente}</p>
      {m.valor != null && <strong className="vt-medida">{valor(m)}</strong>}
      {m.estado && capa !== "smn" && <p className="vt-estado-dato">{m.estado}</p>}
      <dl className="vt-valores">
        {m.fecha && <><dt>{capa === "smn" ? "Última recepción" :
          m.tipo === "pronostico" ? (capa === "fwi" ? "Válido para" : "Emisión") : "Fecha"}</dt>
          <dd>{formatearFechaHora(m.fecha)}</dd></>}
        {capa !== "smn" && <><dt>Incorporación</dt><dd>{m.captura ? formatearFechaHora(m.captura) : "Sin fecha"}</dd></>}
        {Object.entries(m.detalle).map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd>{typeof v === "boolean" ? (v ? "Sí" : "No") : typeof v === "number" ?
              (k === "Año de aforo" || k === "Documento" || k === "Zona" ? v : n(v)) :
              k === "Última hora" && v ? formatearFechaHora(v) : v ?? "Sin dato"}</dd>
          </div>
        ))}
      </dl>
      {punto ? <button className="vt-boton" onClick={() => mostrar({ capa, id: m.id }, true)}>
        <Crosshair size={16} aria-hidden /> Localizar en el mapa</button>
        : <p className="vt-aclaracion">Registro sin ubicación.</p>}
      {capa === "smn" && (
        <>
          <button className="vt-boton vt-primario" onClick={() => {
            consulta.filtrar({ zona: Number(m.id), provincia: undefined, area: undefined }); mostrar(null);
          }}>Ver los casos de la zona</button>
          {m.avisos?.some((a) => a.parciales) && <p className="vt-aviso">
            El SMN entregó un lote parcial. Pueden faltar avisos.
          </p>}
          {m.avisos?.length ? m.avisos.map((a) => (
            <Link prefetch={false} key={`${a.evento}-${a.desde}-${a.titulo}`} className="vt-linea-dato" href={`/eventos/${a.evento}?volver=${encodeURIComponent(origen)}`}>
              <span><strong>{a.titulo} · {etiqueta(a.nivel)}</strong>
                <small>{formatearFechaHora(a.desde)} – {formatearFechaHora(a.hasta)}</small>
                <small>{a.canal} · {etiqueta(a.naturaleza)}{a.partes > 1 && ` · ${a.partes} partes coincidentes`}</small></span>
              <ChevronRight size={16} aria-hidden />
            </Link>
          )) : <p className="vt-aclaracion">Sin avisos registrados en esta zona.</p>}
        </>
      )}
      {capa === "pasos" && m.detalle["Documento"] != null &&
        <Link prefetch={false} className="vt-enlace" href={`/raw/${m.detalle["Documento"]}`}>Consultar documento de origen</Link>}
    </div>
  );
}

export function InspectorCapas(props: ManejoCapas & { dia: number; cambiarDia: (dia: number) => void }) {
  const { panel, lecturas, mostrar, consulta, dia, cambiarDia } = props;
  const capa = panel?.capa;
  const lectura = capa ? lecturas[capa] : undefined;
  const d = lectura?.estado === "lista" ? lectura.capa : undefined;
  const registro = d && panel?.id && d.datos.find((f) => f.id === panel.id);
  return (
    <section className="vt-panel" aria-label="Capas de información">
      <div className="vt-panel-titulo">
        {capa && <button onClick={() => mostrar(panel?.id ? { capa } : {})} className="vt-icono"
          aria-label="Volver a las capas"><ArrowLeft size={18} /></button>}
        <h2>{capa ? INFO_CAPA[capa].nombre : "Capas del mapa"}</h2>
        <button className="vt-icono" aria-label="Volver a los casos" onClick={() => mostrar(null)}><X size={18} /></button>
      </div>
      <div className="vt-panel-cuerpo" key={panel?.id ?? capa ?? "grupo"}>
        {!capa ? (
          <>
            <p className="vt-aclaracion">Superponé lecturas de la zona o abrí la lista de una capa para consultar el detalle.</p>
            {GRUPOS.map(([titulo, grupo]) => (
              <div key={titulo}>
                <h3 className="vt-grupo">{titulo}</h3>
                {grupo.map((k) => {
                  const { icono: Icono, nombre } = INFO_CAPA[k];
                  const activa = consulta.capas.includes(k);
                  return (
                    <div className="vt-fila-capa" key={k} data-activa={activa}>
                      <label className="vt-check">
                        <input type="checkbox" checked={activa} onChange={() => consulta.alternar(k)} aria-label={nombre} />
                      </label>
                      <button onClick={() => { if (!activa) consulta.alternar(k); mostrar({ capa: k }); }}>
                        <Icono size={18} aria-hidden /><span>{nombre}
                          {activa && <small>{estado(lecturas[k])}</small>}</span><ChevronRight size={16} aria-hidden />
                      </button>
                    </div>
                  );
                })}
              </div>
            ))}
          </>
        ) : (
          <>
            <p className="vt-aclaracion">{INFO_CAPA[capa].alcance}</p>
            {!d ? <p role="status">{estado(lectura)} {lectura?.estado === "fallo" &&
              <button className="vt-enlace" onClick={consulta.actualizar}>Actualizar datos</button>}</p> :
              panel?.id ? registro ? <DetalleLectura {...props} capa={capa} m={registro} /> :
                <p className="vt-aviso">El registro quedó fuera de esta consulta. Volvé a la lista para ver la última lectura.</p> :
                <Filas d={d} mostrar={mostrar} dia={dia} cambiarDia={cambiarDia} />}
          </>
        )}
      </div>
    </section>
  );
}
