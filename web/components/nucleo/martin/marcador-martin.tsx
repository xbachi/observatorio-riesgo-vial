'use client';

import { useState } from 'react';
import { AlertCircle, Check, Loader2, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import type { RespuestaMarcar } from '@/lib/nucleo/consultas-martin';

interface StateMarcador {
  estado: 'espera' | 'entrada' | 'guardando' | 'exito' | 'error';
  punto: { lat: number; lng: number } | null;
  nombre: string;
  resultado: RespuestaMarcar | null;
  error: string | null;
}

interface PropsMarcador {
  abierto: boolean;
  onCerrar: () => void;
  punto: { lat: number; lng: number } | null;
}

export function MarcadorMartín({ abierto, onCerrar, punto }: PropsMarcador) {
  const [state, setState] = useState<StateMarcador>({
    estado: 'espera',
    punto: null,
    nombre: '',
    resultado: null,
    error: null,
  });

  function abrirEntrada(lat: number, lng: number) {
    setState({
      estado: 'entrada',
      punto: { lat, lng },
      nombre: '',
      resultado: null,
      error: null,
    });
  }

  async function guardar() {
    if (!state.punto || !state.nombre.trim()) return;

    setState((s) => ({ ...s, estado: 'guardando' }));

    try {
      const res = await fetch('/api/nucleo/tramos-martin', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          nombre: state.nombre.trim(),
          lat: state.punto.lat,
          lng: state.punto.lng,
        }),
      });

      if (!res.ok) {
        const { error } = (await res.json()) as { error?: string };
        throw new Error(error || `Error ${res.status}`);
      }

      const resultado = (await res.json()) as RespuestaMarcar;
      setState((s) => ({
        ...s,
        estado: 'exito',
        resultado,
        error: null,
      }));
    } catch (err) {
      const mensaje = err instanceof Error ? err.message : 'Error desconocido';
      setState((s) => ({
        ...s,
        estado: 'error',
        error: mensaje,
      }));
    }
  }

  function reset() {
    setState({
      estado: 'espera',
      punto: null,
      nombre: '',
      resultado: null,
      error: null,
    });
    onCerrar();
  }

  if (!abierto) return null;

  return (
    <Dialog open={abierto} onOpenChange={reset}>
      <DialogContent className="sm:max-w-[400px]">
        {state.estado === 'entrada' && state.punto && (
          <>
            <DialogHeader>
              <DialogTitle>Marcar lugar en la ruta</DialogTitle>
              <DialogDescription>
                <span className="text-xs text-muted-foreground">
                  {state.punto.lat.toFixed(4)}, {state.punto.lng.toFixed(4)}
                </span>
              </DialogDescription>
            </DialogHeader>
            <div className="space-y-4">
              <Input
                placeholder="¿Cómo le decís a este lugar? (ej: paso de la 70, curva de Recreo)"
                value={state.nombre}
                onChange={(e) =>
                  setState((s) => ({ ...s, nombre: e.target.value }))
                }
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && state.nombre.trim()) guardar();
                }}
                autoFocus
              />
              <div className="flex gap-2">
                <Button
                  variant="outline"
                  onClick={reset}
                >
                  Cancelar
                </Button>
                <Button
                  onClick={guardar}
                  disabled={!state.nombre.trim()}
                >
                  Marcar
                </Button>
              </div>
            </div>
          </>
        )}

        {state.estado === 'guardando' && (
          <>
            <DialogHeader>
              <DialogTitle>Guardando...</DialogTitle>
            </DialogHeader>
            <div className="flex justify-center py-8">
              <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
            </div>
          </>
        )}

        {state.estado === 'exito' && state.resultado && (
          <>
            <DialogHeader>
              <DialogTitle className="flex items-center gap-2">
                <Check className="h-5 w-5 text-green-600" />
                Lugar marcado
              </DialogTitle>
            </DialogHeader>
            <div className="space-y-3 text-sm">
              <div>
                <span className="font-medium">{state.resultado.nombre}</span>
              </div>
              {state.resultado.ruta && (
                <div className="text-muted-foreground">
                  Ruta: {state.resultado.ruta}
                  {state.resultado.km_desde !== null && (
                    <span>
                      {' '}
                      (km {state.resultado.km_desde.toFixed(1)}–
                      {state.resultado.km_hasta?.toFixed(1)})
                    </span>
                  )}
                </div>
              )}
              <div className="rounded-md bg-blue-50 p-2 text-blue-900 dark:bg-blue-950 dark:text-blue-50">
                <span className="font-semibold">
                  {state.resultado.tramos_vinculados}
                </span>{' '}
                {state.resultado.tramos_vinculados === 1 ? 'tramo' : 'tramos'} de
                red vial vinculado
                {state.resultado.tramos_vinculados !== 1 ? 's' : ''}
              </div>
              <Button onClick={reset} className="w-full">
                Listo
              </Button>
            </div>
          </>
        )}

        {state.estado === 'error' && (
          <>
            <DialogHeader>
              <DialogTitle className="flex items-center gap-2">
                <AlertCircle className="h-5 w-5 text-red-600" />
                Error
              </DialogTitle>
            </DialogHeader>
            <div className="space-y-4">
              <p className="text-sm text-red-900 dark:text-red-50">
                {state.error}
              </p>
              <div className="flex gap-2">
                <Button
                  variant="outline"
                  onClick={reset}
                  className="flex-1"
                >
                  Cerrar
                </Button>
                <Button
                  onClick={() => {
                    setState((s) => ({
                      ...s,
                      estado: 'entrada',
                      error: null,
                    }));
                  }}
                  className="flex-1"
                >
                  Reintentar
                </Button>
              </div>
            </div>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
