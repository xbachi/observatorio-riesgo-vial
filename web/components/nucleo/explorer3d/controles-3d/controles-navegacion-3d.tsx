'use client';

/**
 * Botonera flotante sobre el visor.
 *
 * El pitch y el heading se leen del `Viewer` con un listener de la cámara, no
 * con un intervalo: Cesium avisa cada vez que la cámara cambia y sondear a
 * mano agregaría renders en medio de un vuelo.
 */
import { useEffect, useState } from 'react';
import { Compass, Home, Minus, Plus } from 'lucide-react';

import { Button } from '@/components/ui/button';

import { useCesium } from '../use-cesium-context';

export function ControlesNavegacion3D({ pitch, heading }: { pitch: number; heading: number }) {
  const { mapa } = useCesium();
  const [montado, setMontado] = useState(false);

  // La API imperativa se llena recién cuando el visor terminó de construirse.
  useEffect(() => {
    const id = window.setTimeout(() => setMontado(true), 0);
    return () => window.clearTimeout(id);
  }, []);

  const deshabilitado = !montado;

  return (
    <div className="pointer-events-auto absolute right-3 top-3 z-10 flex flex-col items-end gap-2">
      <div className="flex gap-1 rounded-md border border-border/60 bg-background/90 p-1 shadow-sm backdrop-blur">
        <Button
          type="button"
          variant="ghost"
          size="icon"
          title="Acercar (+)"
          disabled={deshabilitado}
          onClick={() => mapa.current?.acercar(2)}
        >
          <Plus className="size-4" />
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          title="Alejar (−)"
          disabled={deshabilitado}
          onClick={() => mapa.current?.acercar(0.5)}
        >
          <Minus className="size-4" />
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          title="Centrar en Argentina (R o C)"
          disabled={deshabilitado}
          onClick={() => mapa.current?.reiniciarVista()}
        >
          <Home className="size-4" />
        </Button>
      </div>

      <div className="flex items-center gap-2 rounded-md border border-border/60 bg-background/90 px-2 py-1 text-[11px] tabular-nums text-muted-foreground shadow-sm backdrop-blur">
        <Compass className="size-3.5" style={{ transform: `rotate(${-heading}deg)` }} />
        <span>rumbo {Math.round(((heading % 360) + 360) % 360)}°</span>
        <span aria-hidden>·</span>
        <span>inclin. {Math.round(pitch)}°</span>
      </div>
    </div>
  );
}
