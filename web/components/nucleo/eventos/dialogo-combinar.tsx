'use client';

import { useMemo, useState } from 'react';

import { InsigniaSeveridad, InsigniaSituacion } from '@/components/nucleo/comunes';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import type { EventoNucleo } from '@/data';
import { formatearKm } from '@/lib/formato';
import { cn } from '@/lib/utils';

interface DialogoCombinarProps {
  origen: EventoNucleo | null;
  candidatos: EventoNucleo[];
  abierto: boolean;
  onCerrar: () => void;
  onCombinar: (idDestino: number) => void;
}

function normalizar(s: string): string {
  return s
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .trim();
}

/** Buscador de eventos destino para combinar `origen` en él. Sin sugerencia automática: es decisión humana. */
export function DialogoCombinar({ origen, candidatos, abierto, onCerrar, onCombinar }: DialogoCombinarProps) {
  const [texto, setTexto] = useState('');
  const [destino, setDestino] = useState<number | null>(null);

  const resultados = useMemo(() => {
    const disponibles = origen ? candidatos.filter((c) => c.id !== origen.id) : candidatos;
    const q = normalizar(texto);
    const filtrados = q ? disponibles.filter((c) => [c.ruta, c.localidad, String(c.id)].some((v) => v !== null && normalizar(v).includes(q))) : disponibles;
    return filtrados.slice(0, 20);
  }, [candidatos, origen, texto]);

  function cerrar() {
    onCerrar();
    setTexto('');
    setDestino(null);
  }

  return (
    <Dialog open={abierto} onOpenChange={(o) => !o && cerrar()}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Combinar evento #{origen?.id ?? '—'}</DialogTitle>
          <DialogDescription>El evento origen queda revocado y sus observaciones pasan al destino.</DialogDescription>
        </DialogHeader>

        <Input value={texto} onChange={(e) => setTexto(e.target.value)} placeholder="Buscar por ruta, localidad o id" aria-label="Buscar evento destino" />

        <ul className="flex max-h-80 flex-col gap-1 overflow-y-auto">
          {resultados.map((c) => (
            <li key={c.id}>
              <button
                type="button"
                onClick={() => setDestino(c.id)}
                aria-pressed={destino === c.id}
                className={cn(
                  'flex w-full items-center gap-2 rounded-md border border-transparent px-2 py-1.5 text-left text-xs hover:bg-accent',
                  destino === c.id && 'border-(--mapa-seleccion) bg-accent',
                )}
              >
                <InsigniaSituacion situacion={c.situacion} severidad={c.severidad} compacta />
                <InsigniaSeveridad severidad={c.severidad} compacta />
                <span className="dato-mono shrink-0">#{c.id}</span>
                <span className="truncate">
                  {c.ruta ?? c.localidad ?? '—'} · {formatearKm(c.km_desde, c.km_hasta)}
                </span>
              </button>
            </li>
          ))}
          {resultados.length === 0 && <li className="px-2 py-4 text-center text-xs text-muted-foreground">Sin coincidencias</li>}
        </ul>

        <Button disabled={destino === null} onClick={() => destino !== null && onCombinar(destino)}>
          {destino !== null ? `Combinar en #${destino}` : 'Elegí un destino'}
        </Button>
      </DialogContent>
    </Dialog>
  );
}
