"use client";

import * as React from "react";
import { motion } from "motion/react";

import { formatearNumero } from "@/lib/formato";

/** Sin librería de gráficos: SVG a mano, animado con motion. */

// Del vocabulario del núcleo, no de la paleta de Tailwind: estos SVG viven
// dentro de la cáscara del núcleo y tienen que seguir su tema (incluido el
// oscuro) sin que nadie se acuerde de actualizar dos listas de colores.
// El servidor y la hidratación entregan la figura completa. Las animaciones
// posteriores respetan los cambios de preferencia sin volver a crear el árbol.
const preferencia = '(prefers-reduced-motion: reduce)';
function suscribir(actualizar: () => void) {
  const medio = window.matchMedia(preferencia);
  medio.addEventListener("change", actualizar);
  return () => medio.removeEventListener("change", actualizar);
}
function useReducedMotion() {
  return React.useSyncExternalStore(suscribir, () => window.matchMedia(preferencia).matches, () => true);
}

const SERIE = "var(--mapa-seleccion)";
const MEDIA = "var(--sev-critica)";

export type PuntoSerie = { etiqueta: string; valor: number; media: number };

/**
 * El `viewBox` fija la proporción: como el SVG va a `width: 100%`, un lienzo
 * cuadrado en una tarjeta ancha se estira a 500 px de alto. Cada gráfico
 * declara el suyo según el ancho de la tarjeta que ocupa.
 */
const ALTO = 260;
const MARGEN = { arriba: 12, derecha: 12, abajo: 26, izquierda: 34 };

function escalas(datos: PuntoSerie[], ANCHO: number) {
  const maximo = Math.max(
    1,
    ...datos.map((d) => Math.max(d.valor, d.media)),
  );
  const anchoUtil = ANCHO - MARGEN.izquierda - MARGEN.derecha;
  const altoUtil = ALTO - MARGEN.arriba - MARGEN.abajo;
  const x = (i: number) =>
    MARGEN.izquierda +
    (datos.length <= 1 ? anchoUtil / 2 : (i * anchoUtil) / (datos.length - 1));
  const y = (v: number) => MARGEN.arriba + altoUtil - (v / maximo) * altoUtil;
  return { x, y, maximo, altoUtil, anchoUtil };
}

function camino(
  datos: PuntoSerie[],
  valor: (d: PuntoSerie) => number,
  ANCHO: number,
) {
  const { x, y } = escalas(datos, ANCHO);
  return datos
    .map((d, i) => `${i === 0 ? "M" : "L"} ${x(i)} ${y(valor(d))}`)
    .join(" ");
}

export function LineaAnimada({
  datos,
  ancho = 900,
}: {
  datos: PuntoSerie[];
  ancho?: number;
}) {
  const sinMovimiento = useReducedMotion();
  if (datos.length === 0) return <SinDatos />;

  const ANCHO = ancho;
  const { x, y, maximo, altoUtil } = escalas(datos, ANCHO);
  const ticksY = [...new Set([0, 0.25, 0.5, 0.75, 1].map((f) => Math.round(maximo * f)))];
  const pasoX = Math.max(1, Math.ceil(datos.length / 7));

  const transicion = sinMovimiento
    ? { duration: 0 }
    : { duration: 1.2, ease: "easeInOut" as const };

  return (
    <svg
      viewBox={`0 0 ${ANCHO} ${ALTO}`}
      width="100%"
      role="img"
      aria-label="Eventos vistos por día"
      className="overflow-visible"
    >
      {ticksY.map((t) => (
        <g key={t}>
          <line
            x1={MARGEN.izquierda}
            x2={ANCHO - MARGEN.derecha}
            y1={y(t)}
            y2={y(t)}
            stroke="currentColor"
            strokeDasharray="2 4"
            className="text-(--border)"
          />
          <text
            x={MARGEN.izquierda - 6}
            y={y(t) + 3}
            textAnchor="end"
            className="fill-(--muted-foreground) text-[9px]"
          >
            {t}
          </text>
        </g>
      ))}

      <motion.path
        d={camino(datos, (d) => d.valor, ANCHO)}
        fill="none"
        stroke={SERIE}
        strokeWidth={2}
        strokeLinecap="round"
        strokeLinejoin="round"
        initial={{ pathLength: sinMovimiento ? 1 : 0 }}
        animate={{ pathLength: 1 }}
        transition={transicion}
      />
      <motion.path
        d={camino(datos, (d) => d.media, ANCHO)}
        fill="none"
        stroke={MEDIA}
        strokeWidth={2}
        strokeDasharray="4 3"
        strokeLinecap="round"
        initial={{ pathLength: sinMovimiento ? 1 : 0 }}
        animate={{ pathLength: 1 }}
        transition={{ ...transicion, delay: sinMovimiento ? 0 : 0.2 }}
      />

      {datos.map((d, i) => (
        <motion.circle
          key={d.etiqueta}
          cx={x(i)}
          cy={y(d.valor)}
          r={3}
          fill={SERIE}
          initial={{ scale: sinMovimiento ? 1 : 0 }}
          animate={{ scale: 1 }}
          transition={
            sinMovimiento
              ? { duration: 0 }
              : { delay: 0.4 + (i * 0.8) / datos.length, duration: 0.25 }
          }
        >
          <title>{`${d.etiqueta}: ${d.valor}`}</title>
        </motion.circle>
      ))}

      {datos.map((d, i) =>
        i % pasoX === 0 ? (
          <text
            key={`x-${d.etiqueta}`}
            x={x(i)}
            y={MARGEN.arriba + altoUtil + 16}
            textAnchor="middle"
            className="fill-(--muted-foreground) text-[9px]"
          >
            {d.etiqueta}
          </text>
        ) : null,
      )}
    </svg>
  );
}

export type Barra = { etiqueta: string; valor: number };

export function BarrasAnimadas({
  datos,
  ancho = 1400,
}: {
  datos: Barra[];
  ancho?: number;
}) {
  const sinMovimiento = useReducedMotion();
  if (datos.length === 0) return <SinDatos />;

  const ANCHO = ancho;
  const maximo = Math.max(1, ...datos.map((d) => d.valor));
  const anchoUtil = ANCHO - MARGEN.izquierda - MARGEN.derecha;
  const altoUtil = ALTO - MARGEN.arriba - MARGEN.abajo;
  const paso = anchoUtil / datos.length;
  const anchoBarra = Math.min(46, paso * 0.6);
  const ticksY = [...new Set([0, 0.5, 1].map((f) => Math.round(maximo * f)))];
  const y = (v: number) => MARGEN.arriba + altoUtil - (v / maximo) * altoUtil;

  return (
    <svg
      viewBox={`0 0 ${ANCHO} ${ALTO}`}
      width="100%"
      role="img"
      aria-label="Eventos por provincia"
    >
      {ticksY.map((t) => (
        <g key={t}>
          <line
            x1={MARGEN.izquierda}
            x2={ANCHO - MARGEN.derecha}
            y1={y(t)}
            y2={y(t)}
            stroke="currentColor"
            strokeDasharray="2 4"
            className="text-(--border)"
          />
          <text
            x={MARGEN.izquierda - 6}
            y={y(t) + 3}
            textAnchor="end"
            className="fill-(--muted-foreground) text-[15px]"
          >
            {t}
          </text>
        </g>
      ))}

      {datos.map((d, i) => {
        const cx = MARGEN.izquierda + paso * i + paso / 2;
        const alto = (d.valor / maximo) * altoUtil;
        return (
          <g key={d.etiqueta}>
            <motion.rect
              x={cx - anchoBarra / 2}
              y={MARGEN.arriba + altoUtil - alto}
              width={anchoBarra}
              height={alto}
              rx={4}
              fill={SERIE}
              initial={{ scaleY: sinMovimiento ? 1 : 0 }}
              animate={{ scaleY: 1 }}
              style={{ originY: 1, transformBox: "fill-box" }}
              transition={
                sinMovimiento
                  ? { duration: 0 }
                  : { delay: i * 0.06, duration: 0.5, ease: "easeOut" }
              }
            >
              <title>{`${d.etiqueta}: ${d.valor}`}</title>
            </motion.rect>
            <text
              x={cx}
              y={MARGEN.arriba + altoUtil + 16}
              textAnchor="middle"
              className="fill-(--muted-foreground) text-[16px]"
            >
              {d.etiqueta}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

export type Porcion = { etiqueta: string; valor: number; color: string };

const RADIO = 88;
const GROSOR = 30;

function arco(desde: number, hasta: number, cx: number, cy: number) {
  const r = RADIO;
  const p = (a: number) => [
    cx + r * Math.cos(a - Math.PI / 2),
    cy + r * Math.sin(a - Math.PI / 2),
  ];
  const [x1, y1] = p(desde);
  const [x2, y2] = p(hasta);
  const largo = hasta - desde > Math.PI ? 1 : 0;
  return `M ${x1} ${y1} A ${r} ${r} 0 ${largo} 1 ${x2} ${y2}`;
}

export function TortaAnimada({
  datos,
  ancho = 560,
}: {
  datos: Porcion[];
  ancho?: number;
}) {
  const sinMovimiento = useReducedMotion();
  const total = datos.reduce((a, d) => a + d.valor, 0);
  if (total === 0) return <SinDatos />;

  const ANCHO = ancho;

  const cx = ANCHO / 2;
  const cy = ALTO / 2 - 8;
  let acumulado = 0;

  return (
    <svg
      viewBox={`0 0 ${ANCHO} ${ALTO}`}
      width="100%"
      role="img"
      aria-label="Eventos por naturaleza de ventana"
      className="overflow-visible"
    >
      <circle
        cx={cx}
        cy={cy}
        r={RADIO}
        fill="none"
        stroke="currentColor"
        strokeWidth={GROSOR}
        className="text-(--border)"
      />
      {datos.map((d, i) => {
        if (d.valor <= 0) return null;
        const desde = (acumulado / total) * Math.PI * 2;
        acumulado += d.valor;
        const hasta = (acumulado / total) * Math.PI * 2;
        return (
          <g key={d.etiqueta}>
            <motion.path
              d={arco(desde, hasta - Math.min(0.02, (hasta - desde) * 0.05), cx, cy)}
              fill="none"
              stroke={d.color}
              strokeWidth={GROSOR}
              strokeLinecap="butt"
              initial={{ pathLength: sinMovimiento ? 1 : 0, opacity: sinMovimiento ? 1 : 0.2 }}
              animate={{ pathLength: 1, opacity: 1 }}
              transition={
                sinMovimiento
                  ? { duration: 0 }
                  : { delay: i * 0.15, duration: 0.8, ease: "easeOut" }
              }
            >
              <title>{`${d.etiqueta}: ${d.valor}`}</title>
            </motion.path>
          </g>
        );
      })}
      <text
        x={cx}
        y={cy - 4}
        textAnchor="middle"
        className="fill-(--foreground) text-[20px] font-semibold"
      >
        {formatearNumero(total)}
      </text>
      <text
        x={cx}
        y={cy + 14}
        textAnchor="middle"
        className="fill-(--muted-foreground) text-[11px]"
      >
        eventos
      </text>

      {/* Leyenda dentro del viewBox: las etiquetas radiales las recortaba la tarjeta. */}
      {datos.map((d, i) => {
        const anchoItem = ANCHO / datos.length;
        const lx = anchoItem * i + 12;
        const ly = ALTO - 8;
        return (
          <g key={`leyenda-${d.etiqueta}`}>
            <rect x={lx} y={ly - 9} width={9} height={9} rx={2} fill={d.color} />
            <text x={lx + 14} y={ly} className="fill-(--muted-foreground) text-[12px]">
              {`${d.etiqueta} ${Math.round((d.valor / total) * 100)}%`}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

function SinDatos() {
  return (
    <p className="px-1 py-10 text-center text-xs text-muted-foreground">
      Sin datos todavía
    </p>
  );
}
