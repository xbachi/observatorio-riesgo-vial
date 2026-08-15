import {
  formatearConfianza,
  formatearNumero,
  nivelConfianza,
} from "@/lib/formato";

/** Confianza como porcentaje + etiqueta cualitativa (el valor exacto va en el tooltip). */
export function BarraConfianza({ valor }: { valor: number | null }) {
  const v = Math.max(0, Math.min(1, valor ?? 0));
  const nivel = nivelConfianza(v);
  const color = v >= 0.8 ? "#059669" : v >= 0.5 ? "#d97706" : "#dc2626";
  return (
    <span
      className="inline-flex items-center gap-1.5 tabular-nums"
      title={`Confianza ${nivel}: ${formatearNumero(v, 2)} sobre 1 (Alta ≥ 0,80 · Media ≥ 0,50 · Baja < 0,50)`}
    >
      <span className="w-10 text-right text-xs">{formatearConfianza(v)}</span>
      <span className="text-xs" style={{ color }}>
        {nivel}
      </span>
      <span className="inline-block h-1.5 w-10 overflow-hidden rounded-full bg-neutral-200">
        <span
          className="block h-full rounded-full"
          style={{ width: `${v * 100}%`, backgroundColor: color }}
        />
      </span>
    </span>
  );
}
