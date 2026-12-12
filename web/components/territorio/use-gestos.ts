"use client";

import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import type { Area } from "@/data/territorio";
import { acotar, encuadrar, proyectar, type Proyeccion, type Vista, type XY } from "./proyeccion";

function centro(puntos: Map<number, XY>) {
  const [a, b] = Array.from(puntos.values());
  if (!b) return { x: a.x, y: a.y, distancia: 0 };
  return {
    x: (a.x + b.x) / 2, y: (a.y + b.y) / 2,
    distancia: Math.max(1, Math.hypot(a.x - b.x, a.y - b.y)),
  };
}

interface Gesto {
  inicio: ReturnType<typeof centro>;
  proyeccion: Proyeccion;
}

const interactivo = (target: EventTarget | null) =>
  target instanceof Element && target.closest("a, button, input, select, [data-control]");

export function useGestos(area: Area) {
  const lienzo = useRef<HTMLDivElement>(null);
  const [tamano, dimensionar] = useState({ ancho: 790, alto: 720 });
  const [movida, mover] = useState<Vista>();
  const vista = useMemo(() => movida ?? encuadrar(area, tamano), [area, movida, tamano]);
  const p = useMemo(() => proyectar(vista, tamano), [vista, tamano]);
  const contactos = useRef(new Map<number, XY>());
  const inicio = useRef<Gesto | null>(null);
  const arrastre = useRef(false);
  const [agarrado, agarrar] = useState(false);

  useEffect(() => {
    const nodo = lienzo.current;
    if (!nodo) return;
    const obs = new ResizeObserver(([e]) => {
      const { width, height } = e.contentRect;
      if (width > 0 && height > 0) dimensionar({ ancho: width, alto: height });
    });
    obs.observe(nodo);
    return () => obs.disconnect();
  }, []);
  useEffect(() => {
    const nodo = lienzo.current;
    if (!nodo) return;
    function rueda(e: WheelEvent) {
      if (!nodo || e.ctrlKey || e.metaKey || interactivo(e.target)) return;
      e.preventDefault();
      const { x, y } = nodo.getBoundingClientRect();
      const paso = Math.max(-180, Math.min(180, e.deltaY * (e.deltaMode === 1 ? 18 : 1)));
      mover((v) => proyectar(v ?? vista, tamano).acercar(
        Math.exp(-paso * .0035), e.clientX - x, e.clientY - y,
      ));
    }
    nodo.addEventListener("wheel", rueda, { passive: false });
    return () => nodo.removeEventListener("wheel", rueda);
  }, [vista, tamano]);

  function teclas(e: KeyboardEvent<HTMLDivElement>) {
    if (e.target !== e.currentTarget || e.ctrlKey || e.metaKey || e.altKey) return;
    const cambios: Record<string, () => Vista | undefined> = {
      "+": () => p.acercar(1.7), "=": () => p.acercar(1.7), "-": () => p.acercar(1 / 1.7),
      ArrowLeft: () => p.desplazar(60, 0), ArrowRight: () => p.desplazar(-60, 0),
      ArrowUp: () => p.desplazar(0, 60), ArrowDown: () => p.desplazar(0, -60),
      Home: () => undefined,
    };
    if (Object.hasOwn(cambios, e.key)) {
      e.preventDefault();
      mover(cambios[e.key]());
    }
  }

  function comenzar(e: PointerEvent<HTMLDivElement>) {
    if (e.button !== 0 || interactivo(e.target) || contactos.current.size === 2) return;
    const { x, y } = e.currentTarget.getBoundingClientRect();
    contactos.current.set(e.pointerId, { x: e.clientX - x, y: e.clientY - y });
    arrastre.current = contactos.current.size > 1;
    inicio.current = { inicio: centro(contactos.current), proyeccion: p };
    // La captura en el elemento tocado conserva el clic sobre áreas SVG.
    (e.target as Element).setPointerCapture(e.pointerId);
  }
  function desplazar(e: PointerEvent<HTMLDivElement>) {
    const gesto = inicio.current;
    if (!gesto || !contactos.current.has(e.pointerId)) return;
    const r = e.currentTarget.getBoundingClientRect();
    contactos.current.set(e.pointerId, { x: e.clientX - r.x, y: e.clientY - r.y });
    const ahora = centro(contactos.current);
    const { inicio: a, proyeccion: anterior } = gesto;
    if (!arrastre.current && Math.hypot(a.x - ahora.x, a.y - ahora.y) < 4) return;
    arrastre.current = true;
    agarrar(true);
    const v = a.distancia ? anterior.acercar(ahora.distancia / a.distancia, a.x, a.y) : anterior.vista;
    mover(proyectar(v, tamano).desplazar(ahora.x - a.x, ahora.y - a.y));
  }
  function terminar(e: PointerEvent<HTMLDivElement>) {
    if (!contactos.current.delete(e.pointerId)) return;
    inicio.current = contactos.current.size ? { inicio: centro(contactos.current), proyeccion: p } : null;
    if (!inicio.current) agarrar(false);
  }

  function localizar(lon: number, lat: number, acercar = false) {
    const { x, y } = p.aPantalla(lon, lat);
    if (!acercar && x >= 42 && x <= p.ancho - 42 && y >= 65 && y <= p.alto - 66) return;
    mover(acotar({ ...vista, lon, lat, alto: acercar ? Math.min(vista.alto, 1.4) : vista.alto }));
  }

  return {
    p, mover, localizar, tamano, agarrado,
    eventos: {
      ref: lienzo, onKeyDown: teclas, onPointerDown: comenzar,
      onPointerMove: desplazar, onPointerUp: terminar, onPointerCancel: terminar,
      onLostPointerCapture: terminar,
      onDoubleClick: (e: React.MouseEvent<HTMLDivElement>) => {
        if (interactivo(e.target)) return;
        const r = e.currentTarget.getBoundingClientRect();
        mover(p.acercar(2, e.clientX - r.x, e.clientY - r.y));
      },
      onClickCapture: (e: React.MouseEvent<HTMLDivElement>) => {
        if (!interactivo(e.target) && arrastre.current) {
          e.stopPropagation();
          arrastre.current = false;
        }
      },
    },
  };
}
