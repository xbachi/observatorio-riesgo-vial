'use client';

import { useCallback, useMemo } from 'react';
import type { RefObject } from 'react';

import { CAJA_ARGENTINA, MapaNucleo } from '@/components/nucleo/mapa';
import type { ModoDibujo, RefMapaNucleo } from '@/components/nucleo/mapa';
import { Button } from '@/components/ui/button';
import { aColeccionAmenazas, aColeccionCrudos, aColeccionEventos, aColeccionObservaciones, SUBCATEGORIAS, useInstantanea } from '@/data';
import type { CapasVisibles, Posicion, UbicacionCarga } from '@/data';
import { useTema } from '@/lib/nucleo/tema';

import type { ModoUbicacion, VerticesDibujo } from './tipos-carga';
import { TituloBloque } from './titulo-bloque';

const VISIBLES: CapasVisibles = {
  conceptuales: { eventos: true, observaciones: false, predicciones: true, crudos: false },
  subcategorias: new Set(SUBCATEGORIAS),
};

const AYUDA_POR_MODO: Record<ModoUbicacion, string> = {
  pin: 'Hacé click en el mapa para ubicar el punto.',
  coordenadas: 'Escribí lat/lng en el formulario y tocá "Ubicar" para centrar el mapa acá.',
  linea: 'La línea se dibuja al marcar dos puntos. Con el mapa enfocado, Retroceso deshace y Esc limpia.',
  poligono: 'El área se cierra al marcar tres puntos. Con el mapa enfocado, Retroceso deshace y Esc limpia.',
  ruta_km: 'Al guardar se busca la ruta y el kilómetro en los mojones disponibles.',
  localidad: 'La localidad se registra sin coordenadas.',
};

function tipoDibujo(modo: ModoUbicacion): 'punto' | 'linea' | 'poligono' | null {
  if (modo === 'pin' || modo === 'coordenadas') return 'punto';
  if (modo === 'linea') return 'linea';
  if (modo === 'poligono') return 'poligono';
  return null;
}

function resumenGeometria(ubicacion: UbicacionCarga | null): string | null {
  if (!ubicacion) return null;
  switch (ubicacion.modo) {
    case 'pin':
    case 'punto':
      return `Lat. ${ubicacion.coordenadas[1].toFixed(4)} · Long. ${ubicacion.coordenadas[0].toFixed(4)}`;
    case 'linea':
      return `Línea · ${ubicacion.coordenadas.length} vértices`;
    case 'poligono':
      return `Polígono · ${ubicacion.anillo.length} vértices`;
    default:
      return null;
  }
}

interface MapaCargaProps {
  ubicacion: UbicacionCarga | null;
  modo: ModoUbicacion;
  verticesDibujo: VerticesDibujo;
  onCambioDibujo: (modo: 'pin' | 'linea' | 'poligono', coordenadas: Posicion[]) => void;
  refMapa: RefObject<RefMapaNucleo | null>;
}

/** Mapa embebido de la pantalla de carga: dibuja pin/línea/polígono según la pestaña activa y
 * muestra los eventos actuales como contexto (sin filtrar, sólo para ubicarse). */
export function MapaCarga({ ubicacion, modo, verticesDibujo, onCambioDibujo, refMapa }: MapaCargaProps) {
  const [tema] = useTema();
  const instantanea = useInstantanea();

  const colecciones = useMemo(
    () => ({
      eventos: aColeccionEventos(instantanea.eventos),
      observaciones: aColeccionObservaciones([]),
      amenazas: aColeccionAmenazas([]),
      crudos: aColeccionCrudos([], []),
    }),
    [instantanea.eventos],
  );

  const tipo = tipoDibujo(modo);

  const manejarCambioDibujo = useCallback(
    (coordenadas: Posicion[]) => {
      if (modo === 'pin' || modo === 'linea' || modo === 'poligono') onCambioDibujo(modo, coordenadas);
    },
    [modo, onCambioDibujo],
  );

  const modoDibujo: ModoDibujo | null = useMemo(() => {
    if (!tipo) return null;
    if (modo === 'coordenadas') return {
      tipo, soloLectura: true, coordenadas: ubicacion?.modo === 'punto' ? [ubicacion.coordenadas] : [], onCambio: manejarCambioDibujo,
    };
    const coordenadas = tipo === 'punto' ? verticesDibujo.pin : tipo === 'linea' ? verticesDibujo.linea : verticesDibujo.poligono;
    return { tipo, coordenadas, onCambio: manejarCambioDibujo };
  }, [tipo, modo, ubicacion, verticesDibujo, manejarCambioDibujo]);

  const resumen = resumenGeometria(ubicacion);

  return (
    <div className="card-app flex min-w-0 flex-col gap-2 p-3 sm:p-5">
      <TituloBloque>Ubicación en el mapa</TituloBloque>
      <p className="text-[11px] text-muted-foreground">{AYUDA_POR_MODO[modo]}</p>
      <div className="relative h-80 overflow-hidden rounded-[var(--radio-control)] shadow-[var(--sombra-card)]">
        <MapaNucleo
          ref={refMapa}
          colecciones={colecciones}
          visibles={VISIBLES}
          seleccionado={null}
          onSeleccionar={() => {}}
          modoDibujo={modoDibujo}
          tema={tema}
          ariaLabel="Mapa para ubicar la carga"
          alternativa="Elegí Coordenadas, Ruta + km o Localidad para indicar la ubicación sin dibujar."
          className="absolute inset-0"
        />
        <Button type="button" variant="outline" size="sm" onClick={() => refMapa.current?.encuadrar(CAJA_ARGENTINA)} className="absolute top-2 left-2 z-10 rounded-full bg-card/95">
          Encuadrar
        </Button>
      </div>
      {resumen && <p className="dato-mono text-[11px] text-muted-foreground">{resumen}</p>}
    </div>
  );
}
