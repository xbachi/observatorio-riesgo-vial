"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import {
  Check, ChevronDown, CircleAlert, FlaskConical, MapPin, RefreshCw, ScanLine, Search, SlidersHorizontal, X,
} from "lucide-react";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { FENOMENOS, HORIZONTES, NIVELES, type FiltrosTerritoriales as Filtros } from "@/data/territorio";
import { formatearFechaHora, formatearHora } from "@/lib/formato";
import { CLASE, FENOMENO, FORMATO_DIA, NIVEL, n, provinciaCorta } from "./formatos";
import type { Consulta } from "./use-situacion";

function Cobertura({ datos }: Consulta) {
  if (!datos) return null;
  const c = datos.cobertura;
  const anterior = !c.vigente_hasta || Date.parse(c.vigente_hasta) <= Date.parse(datos.corte);
  const alerta = !c.tramos || anterior || c.evaluados < c.tramos || c.clima_completo < c.evaluados || c.degradados > 0;
  const estado = !c.tramos ? "Sin red" : !c.evaluado_en ? "Sin cálculo" : anterior ? "Cálculo vencido" :
    c.evaluados < c.tramos ? "Evaluación parcial" : c.clima_completo < c.evaluados ? "Clima parcial" :
    c.degradados > 0 ? "Datos parciales" : "Cobertura";
  return (
    <Popover>
      <PopoverTrigger className="vt-boton-texto vt-cobertura" aria-label="Consultar cobertura del motor" data-alerta={alerta}>
        {alerta ? <CircleAlert size={16}/> : <ScanLine size={17} />}
        <span>{estado}</span><ChevronDown size={14} />
      </PopoverTrigger>
      <PopoverContent className="vt-ayuda" align="end">
        <h3>Cobertura del motor · {c.horas} h</h3>
        <p>Tramos del ámbito geográfico seleccionado en la última evaluación. Los filtros de casos no alteran este recuento.</p>
        <dl className="vt-valores">
          <dt>Evaluados</dt><dd>{n(c.evaluados)} de {n(c.tramos)}</dd>
          <dt>Clima completo</dt><dd>{n(c.clima_completo)} de {n(c.evaluados)}</dd>
          <dt>Con señal vigente</dt><dd>{n(c.con_senal)}</dd>
          <dt>De ellas, informativas</dt><dd>{n(c.informativos)}</dd>
          <dt>Con datos parciales</dt><dd>{n(c.degradados)}</dd>
          <dt>Sin geometría</dt><dd>{n(c.sin_geometria)}</dd>
          <dt>Última evaluación</dt><dd>{c.evaluado_en ? formatearFechaHora(c.evaluado_en) : "Sin registro"}</dd>
          <dt>Válida hasta</dt><dd>{c.vigente_hasta ? formatearFechaHora(c.vigente_hasta) : "Sin registro"}</dd>
        </dl>
        {c.informativos > 0 && <p>La bandeja muestra estimaciones desde Atención.
          {" "}<Link prefetch={false} href={`/amenazas?ventana=${c.horas}&informativas=1#informativas`}
            className="vt-enlace">Ver informativas por ruta en todo el país</Link></p>}
        {datos.ventana === 0 && <p>Ahora muestra partes iniciados y revisiones. El cálculo de 6 h permite comprobar el respaldo de cierres.</p>}
        {alerta && <p className="vt-aviso">Verificá las fuentes antes de interpretar una ausencia de señales.</p>}
        <Link prefetch={false} href="/fuentes" className="vt-enlace">Estado de las fuentes</Link>
        <Link prefetch={false} href="/cobertura" className="vt-enlace">Cobertura nacional</Link>
      </PopoverContent>
    </Popover>
  );
}

export function Encabezado({ q }: { q: Consulta }) {
  const d = q.datos;
  const corte = d?.corte;
  const [reciente, fecha] = useState(true);
  useEffect(() => {
    const comprobar = () => fecha(!corte || Date.now() - Date.parse(corte) < 3 * 60000);
    comprobar();
    const id = setInterval(comprobar, 15000);
    return () => clearInterval(id);
  }, [corte]);
  return (
    <>
      <header className="vt-cabecera">
        <h1>Situación vial</h1>
        <span className="vt-simulacion" data-visible={d?.simulacion}><FlaskConical size={14} aria-hidden />Datos simulados</span>
        {!!d?.seguimiento.abiertos && <Link prefetch={false} href="/seguimiento"
          className="op-plazos" data-vencidos={d.seguimiento.vencidos > 0}>
          {n(d.seguimiento.abiertos)} en seguimiento{d.seguimiento.vencidos > 0 &&
          ` · ${n(d.seguimiento.vencidos)} fuera de plazo`}
        </Link>}
        <div className="vt-control-tiempo">
          <Cobertura {...q} />
          {corte && <time dateTime={corte} title={`Última consulta en hora argentina · ${formatearFechaHora(corte)}`}>
            <span>{FORMATO_DIA.format(new Date(corte))} · </span>
            {formatearHora(corte)} ART
          </time>}
          <button className="vt-boton vt-actualizar" aria-label="Actualizar datos" title="Actualizar datos"
            onClick={q.actualizar} disabled={q.cargando || !!q.problema}>
            <RefreshCw size={15} aria-hidden/><span>{q.cargando ? "Consultando" : "Actualizar"}</span>
          </button>
        </div>
      </header>
      {d && (q.error || !reciente) && <div className="vt-aviso" role="alert">
        No se pudo renovar la vista. Se conserva la consulta de las {formatearHora(corte)} ART.
        <button className="vt-enlace" onClick={q.actualizar}>Reintentar</button>
      </div>}
      {d && d.ventana > 0 && (!d.cobertura.evaluado_en || !d.cobertura.vigente_hasta ||
        Date.parse(d.cobertura.vigente_hasta) <= Date.parse(d.corte)) && (
        <div className="vt-aviso" role="status">
          {d.cobertura.evaluado_en ? "Venció la última evaluación." : "Falta una evaluación del motor para este horizonte."}
          {" "}La cobertura de las estimaciones está sin verificar. <Link className="vt-enlace" href="/fuentes">Revisar fuentes</Link>
        </div>
      )}
    </>
  );
}

const normalizar = (s: string) => s.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase();
function Lugar({ catalogo, filtros: f, filtrar }: Consulta) {
  const [abierto, abrir] = useState(false);
  const [busqueda, buscar] = useState("");
  const z = catalogo?.zonas.find((z) => z.id === f.zona);
  const seleccion = f.zona ? `Zona ${f.zona} · ${z?.nombre ?? "SMN"}` : provinciaCorta(f.provincia) || "Todo el país";
  const texto = normalizar(busqueda.trim());
  const provincias = catalogo?.provincias.filter((p) => normalizar(p.nombre).includes(texto));
  const zonas = catalogo?.zonas.filter((z) => normalizar(`${z.id} ${z.nombre} ${z.region ?? ""}`).includes(texto));
  function elegir(provincia?: string, zona?: number) {
    filtrar({ provincia, zona, area: undefined }); abrir(false); buscar("");
  }
  return (
    <Popover open={abierto} onOpenChange={abrir}>
      <PopoverTrigger className="vt-boton vt-lugar" title={seleccion} aria-label={`Provincia o zona · ${seleccion}`}>
        <MapPin size={17} aria-hidden/><span>{seleccion}</span><ChevronDown size={15} aria-hidden/>
      </PopoverTrigger>
      <PopoverContent align="start" className="vt-buscador-zona">
        <input aria-label="Buscar provincia o zona" placeholder="Provincia, zona o código del SMN" type="search"
          className="vt-campo" value={busqueda} onChange={(e) => buscar(e.target.value)}/>
        <div className="vt-lugares">
          <button onClick={() => elegir()}>Todo el país {!f.provincia && !f.zona && <Check size={16}/>}</button>
          {!catalogo && <p>El catálogo no respondió. <button className="vt-enlace" onClick={() => location.reload()}>Volver a cargar</button></p>}
          {!!provincias?.length && <h3>Provincias</h3>}
          {provincias?.map((p) => <button key={p.nombre} onClick={() => elegir(p.nombre)}>
            {p.nombre}{f.provincia === p.nombre && <Check size={16}/>}</button>)}
          {!!zonas?.length && <h3>Zonas meteorológicas</h3>}
          {zonas?.map((z) => <button key={z.id} onClick={() => elegir(undefined, z.id)}>
            <span>{z.nombre}<small>SMN {z.id}{z.region ? ` · ${z.region}` : ""}</small></span>
            {f.zona === z.id && <Check size={16}/>}</button>)}
          {catalogo && !provincias?.length && !zonas?.length &&
            <p>{texto ? "No hay coincidencias. Probá con el nombre o código." : "El catálogo de provincias y zonas está vacío."}</p>}
        </div>
      </PopoverContent>
    </Popover>
  );
}

function Buscar({ actual, filtrar }: { actual: string; filtrar: Consulta["filtrar"] }) {
  const [texto, escribir] = useState(actual);
  useEffect(() => { escribir(actual); }, [actual]);
  useEffect(() => {
    if (texto.trim() === actual) return;
    const id = setTimeout(() => filtrar({ buscar: texto.trim() || undefined }), 350);
    return () => clearTimeout(id);
  }, [texto, actual, filtrar]);
  return (
    <label className="vt-buscar">
      <Search size={16} aria-hidden />
      <input type="search" maxLength={100} aria-label="Buscar ruta, km o localidad" placeholder="Ruta, km o localidad"
        value={texto} onChange={(e) => escribir(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Enter") filtrar({ buscar: texto.trim() || undefined }); }} />
    </label>
  );
}

function FiltrosExtra({ filtros: f, filtrar }: Consulta) {
  const texto = [f.nivel && NIVEL[f.nivel], f.fenomeno && FENOMENO[f.fenomeno], f.clase && CLASE[f.clase]].filter(Boolean);
  const cuenta = texto.length;
  return (
    <Popover>
      <PopoverTrigger className="vt-boton vt-filtros-extra" aria-label="Más filtros" title={texto.join(" · ") || "Más filtros"} data-activo={cuenta > 0}>
        <SlidersHorizontal size={16} aria-hidden /><span>Filtros</span>{cuenta > 0 && <b>{cuenta}</b>}
      </PopoverTrigger>
      <PopoverContent className="vt-ayuda" align="end">
        <h3>Filtros de casos</h3>
        <label>Nivel
          <select className="vt-campo" value={f.nivel ?? ""}
            onChange={(e) => filtrar({ nivel: e.target.value as Filtros["nivel"] || undefined })}>
            <option value="">Todos los niveles</option>
            {NIVELES.map((k) => <option value={k} key={k}>{NIVEL[k]}</option>)}
          </select>
        </label>
        <label>Tipo de caso
          <select className="vt-campo" value={f.clase ?? ""}
            onChange={(e) => filtrar({ clase: e.target.value as Filtros["clase"] || undefined })}>
            <option value="">Todos los casos</option>
            {Object.entries(CLASE).map(([k, v]) => <option value={k} key={k}>{v}</option>)}
          </select>
        </label>
        <label>Fenómeno
          <select className="vt-campo" value={f.fenomeno ?? ""}
            onChange={(e) => filtrar({ fenomeno: e.target.value as Filtros["fenomeno"] || undefined })}>
            <option value="">Todos los fenómenos</option>
            {FENOMENOS.map((k) => <option value={k} key={k}>{FENOMENO[k]}</option>)}
          </select>
        </label>
        <button className="vt-boton" disabled={!cuenta} onClick={() => filtrar({ nivel: undefined, clase: undefined, fenomeno: undefined })}>
          Borrar estos filtros</button>
      </PopoverContent>
    </Popover>
  );
}

export function Controles({ q }: { q: Consulta }) {
  const f = q.filtros;
  const filtros = !!(f.area || f.provincia || f.zona || f.clase || f.nivel || f.fenomeno || f.buscar);
  return (
    <>
    <div className="vt-filtros" aria-label="Filtros de mapa y bandeja">
      <div className="vt-horas" role="group" aria-label="Horizonte desde ahora">
        {HORIZONTES.map((h) => (
          <button key={h} title={h ? `Próximas ${h} horas` : "Partes iniciados y revisiones pendientes"}
            aria-pressed={f.ventana === h} onClick={() => q.filtrar({ ventana: h })}>
            {h === 0 ? "Ahora" : h === 168 ? "7 días" : `${h} h`}
          </button>
        ))}
      </div>
      <Lugar {...q} />
      <Buscar actual={f.buscar ?? ""} filtrar={q.filtrar}/>
      <FiltrosExtra {...q} />
      {filtros && <button className="vt-icono vt-reset" title="Quitar filtros" aria-label="Quitar filtros"
        onClick={() => q.filtrar({ zona: undefined, provincia: undefined, buscar: undefined, area: undefined,
          clase: undefined, nivel: undefined, fenomeno: undefined })}><X size={17}/></button>}
    </div>
    {!!(f.nivel || f.fenomeno || (f.provincia && f.zona)) &&
      <div className="vt-aplicados" aria-label="Filtros activos">
        {f.provincia && f.zona && <button onClick={() => q.filtrar({ provincia: undefined })}>{f.provincia} <X size={14}/></button>}
        {f.nivel && <button onClick={() => q.filtrar({ nivel: undefined })}>{NIVEL[f.nivel]} <X size={14}/></button>}
        {f.fenomeno && <button onClick={() => q.filtrar({ fenomeno: undefined })}>{FENOMENO[f.fenomeno]} <X size={14}/></button>}
      </div>}
    </>
  );
}
