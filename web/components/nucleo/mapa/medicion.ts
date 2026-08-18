/**
 * Medición de rendimiento del mapa: tiempo hasta el primer render con datos y
 * FPS de un pan controlado. Funciones puras sobre una instancia de MapLibre +
 * la Performance API del navegador — nada de React acá.
 */
import type { Map as MapaLibre } from 'maplibre-gl';

import type { MedicionRendimiento } from '@/components/nucleo/cascara/panel-rendimiento';

const MARCA_MONTAJE = 'nucleo:mapa:montaje';
const MARCA_PRIMER_RENDER = 'nucleo:mapa:primer-render';
const MEDIDA_PRIMER_RENDER = 'nucleo:mapa:hasta-primer-render';

/** Marca el instante de montaje del componente (`performance.mark`) y devuelve `performance.now()`. */
export function iniciarMarcaMontaje(): number {
  const ahora = performance.now();
  performance.mark(MARCA_MONTAJE);
  return ahora;
}

/**
 * Tiempo (ms) hasta el primer `idle` del mapa DESPUÉS del primer `setData`
 * con datos: `idle` sólo garantiza "no hay trabajo pendiente", no que haya
 * algo dibujado — por eso hay que esperar a que ya se haya cargado data antes
 * de llamar a esto.
 */
export function medirPrimerRender(mapa: MapaLibre, desde: number): Promise<number> {
  return new Promise((resolve) => {
    mapa.once('idle', () => {
      try {
        performance.mark(MARCA_PRIMER_RENDER);
        const medida = performance.measure(MEDIDA_PRIMER_RENDER, MARCA_MONTAJE, MARCA_PRIMER_RENDER);
        resolve(medida.duration);
      } catch {
        resolve(performance.now() - desde);
      }
    });
  });
}

/** Pan controlado de 3 s (siempre la misma duración, para que las mediciones sean comparables entre sí). */
export function medirPan(mapa: MapaLibre): Promise<MedicionRendimiento> {
  return new Promise((resolve) => {
    const centro = mapa.getCenter();
    let frames = 0;
    let activo = true;
    const inicio = performance.now();

    const contar = () => {
      if (!activo) return;
      frames += 1;
      requestAnimationFrame(contar);
    };
    requestAnimationFrame(contar);

    mapa.easeTo({
      center: [centro.lng + 0.6, centro.lat],
      duration: 3000,
      easing: (t: number) => t,
    });

    mapa.once('moveend', () => {
      activo = false;
      const ms = performance.now() - inicio;
      const rasgosRenderizados = mapa.queryRenderedFeatures().length;
      const fps = Math.round((frames / (ms / 1000)) * 10) / 10;
      const resultado: MedicionRendimiento = { fps, frames, ms, rasgosRenderizados };
      if (process.env.NODE_ENV !== 'production') {
        console.table([resultado]);
      }
      resolve(resultado);
    });
  });
}
