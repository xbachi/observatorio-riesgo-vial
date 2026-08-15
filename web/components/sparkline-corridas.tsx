import { colorEstadoRun } from "@/lib/formato";
import type { CorridaSparkline } from "@/lib/consultas";

/** Barras SVG: altura = duración de la corrida, color = estado. */
export function SparklineCorridas({
  corridas,
  alto = 34,
}: {
  corridas: CorridaSparkline[];
  alto?: number;
}) {
  if (corridas.length === 0) {
    return (
      <p className="text-[11px] text-neutral-400">Sin corridas registradas</p>
    );
  }

  const anchoBarra = 6;
  const separacion = 2;
  const ancho = corridas.length * (anchoBarra + separacion);
  const maximo = Math.max(...corridas.map((c) => c.duracion_ms ?? 0), 1);

  return (
    <svg
      width={ancho}
      height={alto}
      viewBox={`0 0 ${ancho} ${alto}`}
      role="img"
      aria-label="Duración de las últimas corridas"
      className="overflow-visible"
    >
      {corridas.map((c, i) => {
        const valor = c.duracion_ms ?? 0;
        const altura = Math.max(2, (valor / maximo) * (alto - 2));
        return (
          <rect
            key={`${c.iniciada_en}-${i}`}
            x={i * (anchoBarra + separacion)}
            y={alto - altura}
            width={anchoBarra}
            height={altura}
            rx={1}
            fill={colorEstadoRun(c.estado)}
          >
            <title>
              {`${valor} ms · ${c.estado ?? "sin estado"}`}
            </title>
          </rect>
        );
      })}
    </svg>
  );
}
