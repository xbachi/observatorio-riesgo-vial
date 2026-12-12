'use client';

/**
 * Layout del explorador 3D: visor a pantalla completa con el panel de capas
 * al costado, y en pantalla chica el panel adentro de un `Sheet`.
 *
 * El visor se carga con `next/dynamic` y `ssr: false` a propósito. Cesium toca
 * `window`, `document` y WebGL en el momento de importarse; renderizarlo en el
 * servidor revienta el build. Es la misma razón por la que el mapa 2D con
 * MapLibre vive del lado del cliente.
 */
import Link from 'next/link';
import dynamic from 'next/dynamic';
import { useState } from 'react';
import { Layers, X } from 'lucide-react';

import { Button } from '@/components/ui/button';
import { ScrollArea } from '@/components/ui/scroll-area';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle, SheetTrigger } from '@/components/ui/sheet';

import { ControlesNavegacion3D } from './controles-3d/controles-navegacion-3d';
import { ImportadorKML } from './controles-3d/importador-kml';
import { SelectorCapas3D } from './controles-3d/selector-capas-3d';
import { ProveedorCesium, useCesium, useEstadoCesium } from './use-cesium-context';

const Mapa3D = dynamic(() => import('./mapa-3d').then((modulo) => modulo.Mapa3D), {
  ssr: false,
  loading: () => (
    <div className="flex h-full w-full items-center justify-center bg-muted/30 text-sm text-muted-foreground">
      Cargando el visor 3D…
    </div>
  ),
});

/** Contenido del panel; se usa igual en el costado y adentro del Sheet. */
function PanelCapas() {
  return (
    <div className="flex flex-col gap-5 p-4">
      <SelectorCapas3D />
      <ImportadorKML />
    </div>
  );
}

/** Detalle del rasgo seleccionado. Flota sobre el visor, abajo a la izquierda. */
function FichaSeleccion() {
  const { seleccion, fijarSeleccion } = useCesium();
  if (!seleccion) return null;

  return (
    <div className="pointer-events-auto absolute bottom-3 left-3 z-10 max-h-[45%] w-[min(22rem,calc(100%-1.5rem))] overflow-auto rounded-md border border-border/60 bg-background/95 p-3 shadow-lg backdrop-blur">
      <div className="flex items-start gap-2">
        <h4 className="min-w-0 flex-1 text-sm font-semibold leading-snug">{seleccion.titulo}</h4>
        <button
          type="button"
          title="Cerrar"
          className="rounded p-0.5 text-muted-foreground hover:bg-accent hover:text-foreground"
          onClick={() => fijarSeleccion(null)}
        >
          <X className="size-3.5" />
        </button>
      </div>

      {seleccion.campos.length === 0 ? (
        <p className="mt-2 text-xs text-muted-foreground">
          El rasgo no trae ninguna propiedad legible.
        </p>
      ) : (
        <dl className="mt-2 grid grid-cols-[minmax(0,auto)_minmax(0,1fr)] [overflow-wrap:anywhere] gap-x-3 gap-y-1 text-xs">
          {seleccion.campos.map((campo) => (
            <div key={campo.etiqueta} className="contents">
              <dt className="text-muted-foreground">{campo.etiqueta}</dt>
              <dd className="min-w-0 break-words font-medium">{campo.valor}</dd>
            </div>
          ))}
        </dl>
      )}
    </div>
  );
}

export function Explorador3D() {
  const estado = useEstadoCesium();
  const [fallo, mostrarFallo] = useState(false);
  const [camara, setCamara] = useState({ pitch: -90, heading: 0 });

  return (
    <ProveedorCesium value={estado}>
      <div className="flex h-full min-h-0 w-full">
        <div className="relative min-w-0 flex-1">
          {fallo ? (
            <div role="alert" className="flex h-full flex-col items-center justify-center gap-3 p-6 text-center text-sm">
              <p className="max-w-sm">No se pudo iniciar el visor 3D. Revisá si tu navegador tiene WebGL2 habilitado.</p>
              <Link href="/" className="op-link">Abrir el mapa nacional</Link>
              <Button variant="outline" type="button" onClick={() => mostrarFallo(false)}>Reintentar visor</Button>
            </div>
          ) : <>
            <Mapa3D alFallar={mostrarFallo}
              alCambiarCamara={(pitch, heading) => setCamara({ pitch, heading })} />
            <ControlesNavegacion3D pitch={camara.pitch} heading={camara.heading} />
            <FichaSeleccion />
          </>}

          {/* En pantalla chica el panel entra por abajo. */}
          <div className="pointer-events-auto absolute left-3 top-3 z-10 lg:hidden">
            <Sheet>
              <SheetTrigger
                render={<Button type="button" variant="secondary" size="sm" className="shadow-sm" />}
              >
                <Layers className="size-4" />
                Capas
              </SheetTrigger>
              <SheetContent side="bottom" className="max-h-[80svh] overflow-auto">
                <SheetHeader>
                  <SheetTitle>Capas</SheetTitle>
                  <SheetDescription>
                    Capas disponibles y archivos guardados en el observatorio.
                  </SheetDescription>
                </SheetHeader>
                <PanelCapas />
              </SheetContent>
            </Sheet>
          </div>
        </div>

        <aside className="hidden w-80 shrink-0 border-l border-border/60 lg:block">
          <h2 className="sr-only">Capas</h2>
          <ScrollArea className="h-full">
            <PanelCapas />
          </ScrollArea>
        </aside>
      </div>
    </ProveedorCesium>
  );
}
