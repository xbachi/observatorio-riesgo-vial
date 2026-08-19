"use client";

import { Button } from "@/components/ui/button";

export interface MedicionRendimiento {
  fps: number;
  frames: number;
  ms: number;
  rasgosRenderizados: number;
}

export interface PanelRendimientoProps {
  primerRenderMs: number | null;
  ultimaMedicion: MedicionRendimiento | null;
  onMedir: () => void;
  midiendo: boolean;
}

/**
 * Cajita fija de diagnóstico (abajo a la izquierda). Puramente
 * presentacional: la medición de FPS/pan la hace el componente de mapa,
 * este componente sólo la muestra.
 */
export function PanelRendimiento({ primerRenderMs, ultimaMedicion, onMedir, midiendo }: PanelRendimientoProps) {
  return (
    <div className="fixed bottom-3 left-[calc(var(--carril-ancho)+0.75rem)] z-30 flex flex-col gap-1 rounded-md border border-border bg-card/95 px-2.5 py-2 text-xs text-muted-foreground shadow-sm backdrop-blur-sm">
      <div className="flex items-center justify-between gap-3">
        <span className="font-medium text-foreground">Rendimiento</span>
        <Button size="xs" variant="outline" onClick={onMedir} disabled={midiendo}>
          {midiendo ? "Midiendo…" : "Medir pan"}
        </Button>
      </div>
      <dl className="dato-mono grid grid-cols-[auto_1fr] gap-x-2 gap-y-0.5 tabular-nums">
        <dt className="text-muted-foreground">primer render</dt>
        <dd>{primerRenderMs !== null ? `${primerRenderMs.toFixed(0)} ms` : "—"}</dd>
        {ultimaMedicion ? (
          <>
            <dt className="text-muted-foreground">fps</dt>
            <dd>{ultimaMedicion.fps.toFixed(0)}</dd>
            <dt className="text-muted-foreground">frames</dt>
            <dd>{ultimaMedicion.frames}</dd>
            <dt className="text-muted-foreground">duración</dt>
            <dd>{ultimaMedicion.ms.toFixed(0)} ms</dd>
            <dt className="text-muted-foreground">rasgos</dt>
            <dd>{ultimaMedicion.rasgosRenderizados}</dd>
          </>
        ) : null}
      </dl>
    </div>
  );
}
