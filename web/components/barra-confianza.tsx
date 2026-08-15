/** Número + barrita horizontal (0–1). */
export function BarraConfianza({ valor }: { valor: number | null }) {
  const v = Math.max(0, Math.min(1, valor ?? 0));
  const color = v >= 0.7 ? "#059669" : v >= 0.4 ? "#d97706" : "#dc2626";
  return (
    <span className="inline-flex items-center gap-1.5 tabular-nums">
      <span className="w-8 text-right text-xs">{v.toFixed(2)}</span>
      <span className="inline-block h-1.5 w-14 overflow-hidden rounded-full bg-neutral-200">
        <span
          className="block h-full rounded-full"
          style={{ width: `${v * 100}%`, backgroundColor: color }}
        />
      </span>
    </span>
  );
}
