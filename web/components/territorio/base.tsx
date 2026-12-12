"use client";

import { memo, useEffect, useMemo, useState } from "react";
import type { Area } from "@/data/territorio";
import type { Base, Proyeccion, XY } from "./proyeccion";

let descarga: Promise<Base> | undefined;
export function useBase() {
  const [base, guardar] = useState<Base>();
  const [error, fallar] = useState(false);
  const [intento, repetir] = useState(0);
  useEffect(() => {
    let vigente = true;
    descarga ??= fetch("/cartografia/referencia-v1.json").then(async (r) => {
      if (!r.ok) throw Error();
      const contenido: Base = await r.json();
      if (!contenido?.paises?.ARG || !contenido.ciudades?.length) throw Error();
      return contenido;
    });
    descarga.then((d) => { if (vigente) guardar(d); }).catch(() => {
      descarga = undefined;
      if (vigente) fallar(true);
    });
    return () => { vigente = false; };
  }, [intento]);
  return { base, error, reintentar: () => { fallar(false); repetir((i) => i + 1); } };
}

/** Fondo generalizado. Las selecciones operativas usan los polígonos de
 * PostGIS. El trazo de estas provincias sólo es un acceso al filtro. */
export const Cartografia = memo(function Cartografia({
  base, p, provincia, area, elegir,
}: { base: Base; p: Proyeccion; provincia?: string; area?: Area; elegir: (nombre: string) => void }) {
  return (
    <g className="vt-base" transform={p.transformar} fillRule="evenodd" aria-hidden>
      <path d={base.plataforma} className="vt-plataforma" />
      <path d={base.profundo} className="vt-profundo" />
      {Object.entries(base.paises).map(([id, d]) => (
        <path key={id} d={d} className={id === "ARG" || id === "FLK" ? "vt-arg" : "vt-vecino"} />
      ))}
      <path d={base.vecinos} fill="none" className="vt-frontera" />
      {Object.entries(base.provincias).map(([nombre, d]) => (
        <path key={nombre} className="vt-provincia" d={d} data-marcada={nombre === provincia || undefined}
          onClick={() => elegir(nombre)}>
          <title>{nombre === provincia ? "Volver al país" : `Filtrar por ${nombre}`}</title>
        </path>
      ))}
      <path d={base.hielos} className="vt-hielo" />
      <path d={base.afluentes} fill="none" className="vt-afluentes"/>
      <path d={base.rios} fill="none" className="vt-rios" />
      <path d={base.lagos} className="vt-lagos" />
      <path d={base.secundarias} fill="none" className="vt-secundarias" />
      <path d={base.rutas} fill="none" className="vt-rutas" />
      <path d={base.paises.ARG} fill="none" className="vt-limite" />
      {area && <rect x={(area[0] + 80) * 1000} y={(-area[3] - 20) * 1000}
        width={(area[2] - area[0]) * 1000} height={(area[3] - area[1]) * 1000} className="vt-recuadro" />}
    </g>
  );
});

type Rotulo = [texto: string, lon: number, lat: number, angulo?: number, tipo?: string];
const ROTULOS: Rotulo[] = [
  ["BRASIL", -51.4, -26], ["PARAGUAY", -58.85, -22.2], ["BOLIVIA", -66.5, -19.8],
  ["URUGUAY", -56.3, -32.8], ["CHILE", -72.3, -36.8, -79],
  ["OCÉANO PACÍFICO", -83, -37, -67, "agua"], ["OCÉANO ATLÁNTICO", -49, -42, 0, "agua"],
  ["Mar Argentino", -60, -45.6, 25, "mar"], ["Islas Malvinas", -58.9, -52.9, 0, "islas"],
];

interface Caja { izq: number; der: number; arriba: number; abajo: number }
const cabe = (c: Caja, usadas: Caja[]) => usadas.every((o) =>
  c.izq > o.der || c.der < o.izq || c.arriba > o.abajo || c.abajo < o.arriba);

export const Nombres = memo(function Nombres({ base, p, marcas }: { base: Base; p: Proyeccion; marcas: XY[] }) {
  const rotulos = useMemo(() => {
    const { alto, ancho } = p;
    const usadas = marcas.map(({ x, y }) => ({ izq: x - 16, der: x + 16, arriba: y - 16, abajo: y + 16 }));
    const amplificacion = 38 / p.vista.alto;
    const resultado: React.ReactNode[] = [];
    if (amplificacion < 3) {
      for (const [texto, lon, lat, angulo = 0, tipo = "pais"] of ROTULOS) {
        const { x, y } = p.aPantalla(lon, lat);
        const w = texto.length * (Math.abs(angulo) > 60 ? 1.8 : 4.5);
        const h = Math.abs(angulo) > 60 ? texto.length * 5 : 10;
        const caja = { izq: x - w, der: x + w, arriba: y - h, abajo: y + h };
        if (x < w || x > ancho - w || y < h || y > alto - h || !cabe(caja, usadas)) continue;
        usadas.push(caja);
        resultado.push(<text key={texto} className={`vt-rotulo vt-${tipo}`} x={x} y={y}
          transform={`rotate(${angulo} ${x} ${y})`} textAnchor="middle">{texto}</text>);
      }
    }
    for (const [nombre, lon, lat, zoom, habitantes, pais] of base.ciudades) {
      const arg = pais === "ARG";
      const grande = arg && (habitantes > 500000 || zoom < 4.5);
      if (zoom > 4.85 + Math.log2(Math.max(.45, amplificacion) * (arg ? 1.95 : .82)) && !grande) continue;
      const { x, y } = p.aPantalla(lon, lat);
      const anchoNombre = nombre.length * (grande ? 7.6 : 6.4) + 10;
      if (x < 7 || y < 12 || x > ancho - 8 || y > alto - 13) continue;
      for (const signo of [1, -1]) {
        const caja = { izq: x + (signo === 1 ? -5 : -anchoNombre), der: x + (signo === 1 ? anchoNombre : 5),
          arriba: y - 9, abajo: y + 10 };
        if (caja.izq < 5 || caja.der > ancho - 5 || !cabe(caja, usadas)) continue;
        usadas.push(caja);
        resultado.push(
          <g key={`${nombre}-${lon}`} transform={`translate(${x} ${y})`} className={`vt-ciudad${grande ? " vt-capital" : ""}${arg ? "" : " vt-exterior"}`}>
            <circle r={grande ? 2.8 : 1.8} />
            <text x={signo * 6} y={4} textAnchor={signo === 1 ? "start" : "end"}>{nombre}</text>
          </g>
        );
        break;
      }
    }
    return resultado;
  }, [p, base, marcas]);
  return <g className="vt-nombres" aria-hidden>{rotulos}</g>;
});
