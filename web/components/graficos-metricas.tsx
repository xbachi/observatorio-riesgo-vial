import { etiqueta, formatearDiaMes } from "@/lib/formato";
import type { BinConfianza, EventosPorDiaTipo } from "@/lib/consultas";

/** Paleta estable para los tipos de evento (SVG a mano, sin librerías). */
/**
 * Paleta CATEGÓRICA para las series. Es lo único de este archivo que no sale de
 * los tokens del núcleo, y a propósito: los tokens son semánticos (severidad,
 * salud, capa) y acá el color no significa nada — sólo separa una serie de la
 * de al lado. Usar `--sev-critica` para "la tercera categoría" sería decir que
 * esa categoría es grave.
 *
 * Son valores de saturación media que se leen en claro y en oscuro, y ninguna
 * serie depende sólo del color: todas van rotuladas en la leyenda.
 */
const PALETA = [
  "#1f77b4",
  "#d62728",
  "#ff7f0e",
  "#2ca02c",
  "#9467bd",
  "#8c564b",
  "#e377c2",
  "#7f7f7f",
  "#bcbd22",
  "#17becf",
  "#393b79",
  "#b5cf6b",
  "#ad494a",
  "#a55194",
];

export function colorTipo(tipos: string[], tipo: string) {
  const i = tipos.indexOf(tipo);
  return PALETA[(i < 0 ? 0 : i) % PALETA.length];
}

/** Barras apiladas por tipo, una barra por día. */
export function BarrasEventosPorDia({
  datos,
  dias,
}: {
  datos: EventosPorDiaTipo[];
  dias: number;
}) {
  if (datos.length === 0) {
    return (
      <p className="px-1 py-6 text-center text-xs text-muted-foreground">
        Sin datos todavía
      </p>
    );
  }

  // Serie completa de días para que no queden huecos.
  const hoy = new Date();
  const clavesDia: string[] = [];
  for (let i = dias - 1; i >= 0; i--) {
    const d = new Date(hoy.getTime() - i * 86400000);
    clavesDia.push(d.toISOString().slice(0, 10));
  }
  const presentes = new Set(datos.map((d) => d.dia));
  const listaDias = clavesDia.filter(
    (d) => presentes.has(d) || clavesDia.length <= 40,
  );

  const tipos = Array.from(new Set(datos.map((d) => d.tipo))).sort();
  const porDia = new Map<string, Map<string, number>>();
  for (const d of datos) {
    const m = porDia.get(d.dia) ?? new Map<string, number>();
    m.set(d.tipo, (m.get(d.tipo) ?? 0) + d.cantidad);
    porDia.set(d.dia, m);
  }

  const totales = listaDias.map((d) =>
    Array.from(porDia.get(d)?.values() ?? []).reduce((a, b) => a + b, 0),
  );
  const maximo = Math.max(...totales, 1);

  const alto = 160;
  const margenX = 26;
  const margenInferior = 22;
  const anchoBarra = Math.max(6, Math.min(22, 640 / Math.max(listaDias.length, 1)));
  const separacion = 3;
  const ancho =
    margenX + listaDias.length * (anchoBarra + separacion) + separacion;
  const altoUtil = alto - margenInferior;

  return (
    <div className="space-y-2">
      <div className="overflow-x-auto">
        <svg
          width={ancho}
          height={alto}
          viewBox={`0 0 ${ancho} ${alto}`}
          role="img"
          aria-label="Eventos por día, apilados por tipo"
        >
          {[0, 0.5, 1].map((f) => (
            <g key={f}>
              <line
                x1={margenX}
                x2={ancho}
                y1={altoUtil - f * altoUtil}
                y2={altoUtil - f * altoUtil}
                stroke="var(--border)"
              />
              <text
                x={0}
                y={altoUtil - f * altoUtil + 3}
                fontSize={9}
                fill="var(--muted-foreground)"
              >
                {Math.round(maximo * f)}
              </text>
            </g>
          ))}

          {listaDias.map((dia, i) => {
            const m = porDia.get(dia);
            let acumulado = 0;
            const x = margenX + i * (anchoBarra + separacion);
            return (
              <g key={dia}>
                {tipos.map((t) => {
                  const v = m?.get(t) ?? 0;
                  if (v === 0) return null;
                  const h = (v / maximo) * altoUtil;
                  const y = altoUtil - acumulado - h;
                  acumulado += h;
                  return (
                    <rect
                      key={t}
                      x={x}
                      y={y}
                      width={anchoBarra}
                      height={h}
                      fill={colorTipo(tipos, t)}
                    >
                      <title>{`${dia} · ${etiqueta(t)}: ${v}`}</title>
                    </rect>
                  );
                })}
                {i % Math.ceil(listaDias.length / 12 || 1) === 0 ? (
                  <text
                    x={x + anchoBarra / 2}
                    y={alto - 6}
                    fontSize={9}
                    fill="var(--muted-foreground)"
                    textAnchor="middle"
                  >
                    {formatearDiaMes(`${dia}T12:00:00Z`)}
                  </text>
                ) : null}
              </g>
            );
          })}
        </svg>
      </div>

      <div className="flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-muted-foreground">
        {tipos.map((t) => (
          <span key={t} className="flex items-center gap-1">
            <span
              className="inline-block size-2.5 rounded-sm"
              style={{ backgroundColor: colorTipo(tipos, t) }}
            />
            {etiqueta(t)}
          </span>
        ))}
      </div>
    </div>
  );
}

/** Histograma de confianza en 10 bins de 0,1. */
export function HistogramaConfianza({ bins }: { bins: BinConfianza[] }) {
  const conteos = Array.from({ length: 10 }, (_, i) => {
    const encontrado = bins.find((b) => b.bin === i + 1);
    return encontrado?.cantidad ?? 0;
  });
  const total = conteos.reduce((a, b) => a + b, 0);

  if (total === 0) {
    return (
      <p className="px-1 py-6 text-center text-xs text-muted-foreground">
        Sin datos todavía
      </p>
    );
  }

  const maximo = Math.max(...conteos, 1);
  const alto = 130;
  const margenInferior = 20;
  const altoUtil = alto - margenInferior;
  const anchoBarra = 26;
  const separacion = 5;
  const ancho = 10 * (anchoBarra + separacion);

  return (
    <div className="overflow-x-auto">
      <svg
        width={ancho}
        height={alto}
        viewBox={`0 0 ${ancho} ${alto}`}
        role="img"
        aria-label="Distribución de la confianza"
      >
        {conteos.map((v, i) => {
          const h = (v / maximo) * altoUtil;
          const x = i * (anchoBarra + separacion);
          return (
            <g key={i}>
              <rect
                x={x}
                y={altoUtil - h}
                width={anchoBarra}
                height={Math.max(h, v > 0 ? 2 : 0)}
                rx={1}
                fill="var(--foreground)"
              >
                <title>{`${(i / 10).toFixed(1)}–${((i + 1) / 10).toFixed(1)}: ${v}`}</title>
              </rect>
              <text
                x={x + anchoBarra / 2}
                y={altoUtil - h - 3}
                fontSize={9}
                fill="var(--muted-foreground)"
                textAnchor="middle"
              >
                {v || ""}
              </text>
              <text
                x={x + anchoBarra / 2}
                y={alto - 6}
                fontSize={8.5}
                fill="var(--muted-foreground)"
                textAnchor="middle"
              >
                {(i / 10).toFixed(1)}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}
