"use client";

import { etiqueta } from "@/lib/formato";
import { useState } from "react";
import { ChevronRight, ZoomIn } from "lucide-react";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import type { Capa, Caso, DatoDeCapa, PuntoCaso } from "@/data/territorio";
import { Simbolo } from "./bandeja";
import { INFO_CAPA, valor } from "./capas";
import { NIVEL, cantidad, esFuturo, fechaCorta, forma, lugar, nombreRuta, tipoCaso } from "./formatos";
import type { Grupo, XY } from "./proyeccion";

interface PuntoLectura { lat: number; lon: number; capa: Capa; dato: DatoDeCapa }
export type Medicion = PuntoLectura;
interface BaseGrupo {
  ampliar: (items: { lon: number; lat: number }[]) => void;
  desplazar?: XY;
}

function descripcion(punto: PuntoCaso, c?: Caso) {
  return c ? [nombreRuta(c.ruta), tipoCaso(c), lugar(c)].filter(Boolean).join(" · ") :
    [nombreRuta(punto.ruta ?? null), punto.tipo && punto.tipo !== "amenaza" ? etiqueta(punto.tipo) :
      `Caso ${punto.posicion}`, lugar(punto), NIVEL[punto.nivel]].filter(Boolean).join(" · ");
}

function ventana(x: number, y: number) {
  return { left: x, top: y };
}

function masImportante(a: PuntoCaso, b: PuntoCaso) {
  const peso = (p: PuntoCaso) => p.clase === "oficial" ? 6 :
    p.nivel === "revisar" ? 5 : p.nivel === "critico" ? 4 : p.nivel === "alto" ? 3 : p.nivel === "atencion" ? 2 : 1;
  return peso(a) === peso(b) ? (a.posicion <= b.posicion ? a : b) : peso(a) > peso(b) ? a : b;
}

export function MarcaCaso({ grupo, casos, corte, foco, seleccion, resaltar, abrir, ampliar, compacto, lado }: BaseGrupo & {
  grupo: Grupo<PuntoCaso>; casos: Map<string, Caso>; corte: string; foco?: string;
  seleccion?: string; resaltar: (id?: string) => void; abrir: (id: string) => void;
  compacto: boolean; lado: "izq" | "der";
}) {
  const [abierto, mostrar] = useState(false);
  const { miembros: items, x, y } = grupo;
  const elegido = items.find((m) => m.id === seleccion);
  const destacado = items.find((m) => m.id === foco);
  const principal = items.reduce(masImportante);
  const p = destacado ?? elegido ?? principal;
  const categoria = {
    cierre: "Cierre oficial", aviso: "Pronóstico SMN", revision: "Por revisar", modelo: "Estimación del motor", parte: "Parte o anuncio",
  }[forma(principal)];
  const c = casos.get(p.id);
  const texto = descripcion(p, c);
  const rotulo = c && (destacado || elegido || (!compacto && p.clase === "oficial"));
  const multi = items.length > 1;
  const props = {
    className: "vt-marca", style: ventana(x, y), "data-marca": p.id, "data-nivel": principal.nivel,
    "data-resaltada": !!(destacado || elegido || abierto), "data-multiple": multi,
    "aria-label": multi ? `Abrir grupo de ${items.length} casos · ${categoria} · ${descripcion(principal, casos.get(principal.id))}` :
      `Localizar ${categoria} · ${texto}`,
    onPointerEnter: (e: React.PointerEvent) => { if (e.pointerType === "mouse") resaltar(p.id); },
    onPointerLeave: () => resaltar(), onFocus: () => resaltar(p.id), onBlur: () => resaltar(),
  };
  const contenido = (
    <>
      <Simbolo caso={principal} />
      {multi && <b aria-hidden>{items.length}</b>}
      {rotulo && <span className="vt-callout" data-lado={lado}>
        {nombreRuta(c.ruta) || tipoCaso(c)}
        {destacado || elegido ? (c.ruta ? ` · ${tipoCaso(c)}` : "") :
          esFuturo(c, corte) && c.desde ? ` · ${fechaCorta(c.desde, corte)}` : ""}
      </span>}
    </>
  );
  if (!multi) return <button type="button" {...props} onClick={() => abrir(p.id)}>{contenido}</button>;
  return (
    <Popover open={abierto} onOpenChange={mostrar}>
      <PopoverTrigger {...props}>{contenido}</PopoverTrigger>
      <PopoverContent className="vt-grupo-mapa">
        <button className="vt-boton" onClick={() => { mostrar(false); ampliar(items); }}>
          <ZoomIn size={15}/> Ampliar {cantidad(items.length, "caso", "casos")}</button>
        {items.slice(0, 100).map((m) => (
          <button key={m.id} className="vt-opcion-mapa" onClick={() => { mostrar(false); abrir(m.id); }}>
            <Simbolo caso={m}/><span>{descripcion(m, casos.get(m.id))}</span><ChevronRight size={15} />
          </button>
        ))}
        {items.length > 100 && <p>Se listan los primeros 100. Ampliá el mapa o filtrá la bandeja.</p>}
      </PopoverContent>
    </Popover>
  );
}

export function MarcaMedicion({ grupo, elegir, ampliar, activa, desplazar }: BaseGrupo & {
  grupo: Grupo<Medicion>; elegir: (m: Medicion) => void; activa?: string;
}) {
  const [abierto, mostrar] = useState(false);
  const { miembros: items, x, y } = grupo;
  const [m] = items;
  const Icono = INFO_CAPA[m.capa].icono;
  const etiqueta = [m.dato.nombre, valor(m.dato) || m.dato.estado].filter(Boolean).join(" · ");
  const props = {
    className: "vt-marca-dato", style: ventana(x + (desplazar?.x ?? 0), y + (desplazar?.y ?? 0)),
    "data-activa": activa && items.some(({ capa, dato }) => `${capa}:${dato.id}` === activa),
  };
  const conector = desplazar && <svg className="vt-conector" width="1" height="1" aria-hidden>
    <line x2={-desplazar.x} y2={-desplazar.y} />
  </svg>;
  if (items.length === 1) return (
    <button {...props} aria-label={etiqueta} title={etiqueta} onClick={() => elegir(m)}>
      {conector}<Icono size={15} aria-hidden />{valor(m.dato) || (m.capa === "pasos" && m.dato.estado)}
    </button>
  );
  return (
    <Popover open={abierto} onOpenChange={mostrar}>
      <PopoverTrigger {...props} aria-label={`Abrir grupo de ${items.length} lecturas`}>
        {conector}<Icono size={15} aria-hidden />{items.length}
      </PopoverTrigger>
      <PopoverContent className="vt-grupo-mapa">
        <button className="vt-boton" onClick={() => { mostrar(false); ampliar(items); }}>
          <ZoomIn size={15}/> Ampliar {items.length} registros</button>
        {items.slice(0, 100).map((m) => (
          <button key={`${m.capa}:${m.dato.id}`} className="vt-opcion-mapa" onClick={() => { mostrar(false); elegir(m); }}>
            <span>{m.dato.nombre} · {valor(m.dato) || INFO_CAPA[m.capa].nombre}</span><ChevronRight size={15} />
          </button>
        ))}
        {items.length > 100 && <p>Se listan los primeros 100. Consultá la capa para ver más.</p>}
      </PopoverContent>
    </Popover>
  );
}
