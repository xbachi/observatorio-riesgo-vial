'use client';

import { useState } from 'react';
import type { RefObject } from 'react';
import { Trash2 } from 'lucide-react';

import type { RefMapaNucleo } from '@/components/nucleo/mapa';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import type { Posicion, Sentido, UbicacionCarga } from '@/data';
import { RUTAS_CONOCIDAS, SENTIDOS } from '@/data';
import { etiqueta } from '@/lib/formato';

import { CAMPOS_UBICACION_TEXTO_VACIO, ubicacionDesdeTexto, type CamposUbicacionTexto, type ModoUbicacion, type VerticesDibujo } from './tipos-carga';

const PESTANAS: { valor: ModoUbicacion; etiqueta: string }[] = [
  { valor: 'pin', etiqueta: 'Pin' },
  { valor: 'coordenadas', etiqueta: 'Coordenadas' },
  { valor: 'linea', etiqueta: 'Línea' },
  { valor: 'poligono', etiqueta: 'Polígono' },
  { valor: 'ruta_km', etiqueta: 'Ruta + km' },
  { valor: 'localidad', etiqueta: 'Localidad' },
];

function mono(p: Posicion): string {
  return `${p[0].toFixed(4)}, ${p[1].toFixed(4)}`;
}

interface SelectorUbicacionProps {
  modo: ModoUbicacion;
  onCambiarModo: (modo: ModoUbicacion) => void;
  verticesDibujo: VerticesDibujo;
  onCambiarVerticesDibujo: (modo: 'pin' | 'linea' | 'poligono', coordenadas: Posicion[]) => void;
  onCambiarUbicacion: (ubicacion: UbicacionCarga | null) => void;
  refMapa: RefObject<RefMapaNucleo | null>;
  error?: string;
}

/** Selector de ubicación por 6 modos: pin, coordenadas, línea, polígono, ruta+km y localidad.
 * Cambiar de pestaña conserva lo tipeado en cada una; sólo la pestaña activa va al borrador. */
export function SelectorUbicacion({ modo, onCambiarModo, verticesDibujo, onCambiarVerticesDibujo, onCambiarUbicacion, refMapa, error }: SelectorUbicacionProps) {
  const [campos, setCampos] = useState<CamposUbicacionTexto>(CAMPOS_UBICACION_TEXTO_VACIO);

  function actualizarCampos(cambios: Partial<CamposUbicacionTexto>) {
    const siguiente = { ...campos, ...cambios };
    setCampos(siguiente);
    onCambiarUbicacion(ubicacionDesdeTexto(modo, siguiente));
  }

  function manejarCambiarModo(nuevo: string) {
    const nuevoModo = nuevo as ModoUbicacion;
    onCambiarModo(nuevoModo);
    if (nuevoModo === 'coordenadas' || nuevoModo === 'ruta_km' || nuevoModo === 'localidad') {
      onCambiarUbicacion(ubicacionDesdeTexto(nuevoModo, campos));
    }
    // 'pin' | 'linea' | 'poligono': el padre ya recomputa desde `verticesDibujo` al cambiar el modo.
  }

  function manejarUbicar() {
    const lat = Number(campos.lat);
    const lng = Number(campos.lng);
    if (!Number.isFinite(lat) || lat < -90 || lat > 90) return;
    if (!Number.isFinite(lng) || lng < -180 || lng > 180) return;
    const punto: Posicion = [lng, lat];
    actualizarCampos({ puntoConfirmado: punto });
    refMapa.current?.encuadrar([lng - 0.3, lat - 0.3, lng + 0.3, lat + 0.3], { maxZoom: 10 });
  }

  function quitarVertice(m: 'linea' | 'poligono', indice: number) {
    const nuevos = verticesDibujo[m].filter((_, i) => i !== indice);
    onCambiarVerticesDibujo(m, nuevos);
  }

  function limpiar() {
    if (modo === 'pin' || modo === 'linea' || modo === 'poligono') {
      onCambiarVerticesDibujo(modo, []);
    } else if (modo === 'coordenadas') {
      actualizarCampos({ lat: '', lng: '', puntoConfirmado: null });
    } else if (modo === 'ruta_km') {
      actualizarCampos({ ruta: '', kmDesde: '', kmHasta: '', sentido: 'desconocido' });
    } else {
      actualizarCampos({ localidad: '', provincia: '' });
    }
  }

  return (
    <div className="flex flex-col gap-2">
      <div id="carga-ubicacion-tabs" role="group" aria-label="Ubicación" tabIndex={-1} aria-describedby={error ? 'carga-ubicacion-error' : undefined}>
        <Tabs value={modo} onValueChange={(v) => manejarCambiarModo(String(v))}>
          <TabsList className="w-full rounded-full">
            {PESTANAS.map((p) => (
              <TabsTrigger key={p.valor} value={p.valor} className="flex-1 rounded-full">
                {p.etiqueta}
              </TabsTrigger>
            ))}
          </TabsList>

          <TabsContent value="pin" className="flex flex-col gap-1.5 pt-2">
            <p className="text-[11px] text-muted-foreground">Hacé click en el mapa para ubicar el punto.</p>
            {verticesDibujo.pin[0] ? (
              <p className="dato-mono text-[13px] text-foreground">{mono(verticesDibujo.pin[0])}</p>
            ) : (
              <p className="text-[13px] text-muted-foreground">Todavía no hay punto.</p>
            )}
          </TabsContent>

          <TabsContent value="coordenadas" className="flex flex-col gap-2 pt-2">
            <div className="grid grid-cols-2 gap-2">
              <div className="flex flex-col gap-1">
                <Label htmlFor="carga-ubicacion-lat">Latitud</Label>
                <Input id="carga-ubicacion-lat" type="number" step="any" min={-90} max={90} value={campos.lat} onChange={(e) => actualizarCampos({ lat: e.target.value })} />
              </div>
              <div className="flex flex-col gap-1">
                <Label htmlFor="carga-ubicacion-lng">Longitud</Label>
                <Input id="carga-ubicacion-lng" type="number" step="any" min={-180} max={180} value={campos.lng} onChange={(e) => actualizarCampos({ lng: e.target.value })} />
              </div>
            </div>
            <Button type="button" variant="outline" size="sm" className="w-fit rounded-full" onClick={manejarUbicar}>
              Ubicar
            </Button>
            {campos.puntoConfirmado && <p className="dato-mono text-[13px] text-foreground">{mono(campos.puntoConfirmado)}</p>}
          </TabsContent>

          <TabsContent value="linea" className="flex flex-col gap-1.5 pt-2">
            <p className="text-[11px] text-muted-foreground">Click agrega vértice · doble click o Enter cierra · Backspace deshace · Esc limpia. Requiere al menos 2 vértices.</p>
            {verticesDibujo.linea.length > 0 ? (
              <ul className="flex flex-col gap-1">
                {verticesDibujo.linea.map((v, i) => (
                  <li key={i} className="flex items-center justify-between gap-2 rounded-[var(--radio-control)] bg-muted/50 px-3 py-1.5 text-[13px]">
                    <span className="dato-mono text-foreground">{mono(v)}</span>
                    <Button type="button" variant="ghost" size="icon-sm" onClick={() => quitarVertice('linea', i)} aria-label={`Quitar vértice ${i + 1}`}>
                      <Trash2 className="size-3.5" aria-hidden={true} />
                    </Button>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-[13px] text-muted-foreground">Todavía no hay vértices.</p>
            )}
          </TabsContent>

          <TabsContent value="poligono" className="flex flex-col gap-1.5 pt-2">
            <p className="text-[11px] text-muted-foreground">Click agrega vértice · doble click cierra el polígono · Backspace deshace · Esc limpia. Requiere al menos 3 vértices.</p>
            {verticesDibujo.poligono.length > 0 ? (
              <ul className="flex flex-col gap-1">
                {verticesDibujo.poligono.map((v, i) => (
                  <li key={i} className="flex items-center justify-between gap-2 rounded-[var(--radio-control)] bg-muted/50 px-3 py-1.5 text-[13px]">
                    <span className="dato-mono text-foreground">{mono(v)}</span>
                    <Button type="button" variant="ghost" size="icon-sm" onClick={() => quitarVertice('poligono', i)} aria-label={`Quitar vértice ${i + 1}`}>
                      <Trash2 className="size-3.5" aria-hidden={true} />
                    </Button>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-[13px] text-muted-foreground">Todavía no hay vértices.</p>
            )}
          </TabsContent>

          <TabsContent value="ruta_km" className="flex flex-col gap-2 pt-2">
            <div className="flex flex-col gap-1">
              <Label htmlFor="carga-ubicacion-ruta">Ruta</Label>
              <Input id="carga-ubicacion-ruta" list="carga-rutas-conocidas" value={campos.ruta} onChange={(e) => actualizarCampos({ ruta: e.target.value })} placeholder="RN9" />
              <datalist id="carga-rutas-conocidas">
                {RUTAS_CONOCIDAS.map((r) => (
                  <option key={r} value={r} />
                ))}
              </datalist>
              <p className="text-[11px] text-muted-foreground">Las rutas conocidas se geolocalizan; otra ruta queda sin geometría hasta que el backend la resuelva.</p>
            </div>
            <div className="grid grid-cols-3 gap-2">
              <div className="flex flex-col gap-1">
                <Label htmlFor="carga-ubicacion-km-desde">Km desde</Label>
                <Input id="carga-ubicacion-km-desde" type="number" step="any" min={0} value={campos.kmDesde} onChange={(e) => actualizarCampos({ kmDesde: e.target.value })} />
              </div>
              <div className="flex flex-col gap-1">
                <Label htmlFor="carga-ubicacion-km-hasta">Km hasta</Label>
                <Input id="carga-ubicacion-km-hasta" type="number" step="any" min={0} value={campos.kmHasta} onChange={(e) => actualizarCampos({ kmHasta: e.target.value })} />
              </div>
              <div className="flex flex-col gap-1">
                <Label htmlFor="carga-ubicacion-sentido">Sentido</Label>
                <Select value={campos.sentido} onValueChange={(v) => actualizarCampos({ sentido: v as Sentido })}>
                  <SelectTrigger id="carga-ubicacion-sentido" className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {SENTIDOS.map((s) => (
                      <SelectItem key={s} value={s}>
                        {etiqueta(s)}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            </div>
          </TabsContent>

          <TabsContent value="localidad" className="flex flex-col gap-2 pt-2">
            <div className="grid grid-cols-2 gap-2">
              <div className="flex flex-col gap-1">
                <Label htmlFor="carga-ubicacion-localidad">Localidad</Label>
                <Input id="carga-ubicacion-localidad" value={campos.localidad} onChange={(e) => actualizarCampos({ localidad: e.target.value })} />
              </div>
              <div className="flex flex-col gap-1">
                <Label htmlFor="carga-ubicacion-provincia">Provincia</Label>
                <Input id="carga-ubicacion-provincia" value={campos.provincia} onChange={(e) => actualizarCampos({ provincia: e.target.value })} />
              </div>
            </div>
            <p className="text-[11px] text-muted-foreground">Queda sin geolocalizar hasta que el backend la resuelva.</p>
          </TabsContent>
        </Tabs>
      </div>

      <div className="flex items-center justify-between gap-2">
        <Button type="button" variant="ghost" size="sm" onClick={limpiar} className="w-fit rounded-full">
          Limpiar ubicación
        </Button>
        {error && (
          <p id="carga-ubicacion-error" className="text-[11px] text-destructive">
            {error}
          </p>
        )}
      </div>
    </div>
  );
}
