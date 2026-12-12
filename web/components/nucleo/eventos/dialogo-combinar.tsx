'use client';

import { useMemo, useState } from 'react';

import { InsigniaSeveridad, InsigniaSituacion } from '@/components/nucleo/comunes';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { repositorio, USA_MOCK, type EventoNucleo } from '@/data';
import { useAvisos } from '@/components/ui/avisos';
import { Label } from '@/components/ui/label';
import { rutaCanonica } from '@/lib/nucleo/normalizar';
import { formatearKm } from '@/lib/formato';
import { cn } from '@/lib/utils';

interface DialogoCombinarProps {
  origen: EventoNucleo;
  candidatos: EventoNucleo[];
  onCerrar: () => void;
}

function normalizar(s: string): string {
  return s
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .trim();
}

/** Buscador de eventos destino para combinar `origen` en él. Sin sugerencia automática: es decisión humana. */
export function DialogoCombinar({ origen, candidatos, onCerrar }: DialogoCombinarProps) {
  const [texto, setTexto] = useState('');
  const [destino, setDestino] = useState<EventoNucleo | null>(null);
  const [actor, identificar] = useState('');
  const [error, indicar] = useState('');
  const [ocupado, ocupar] = useState(false);
  const { avisar } = useAvisos();

  const resultados = useMemo(() => {
    const disponibles = candidatos.filter((c) => c.id !== origen.id && ['activo', 'dudoso'].includes(c.estado));
    const q = normalizar(rutaCanonica(texto));
    const filtrados = q ? disponibles.filter((c) => [c.ruta, c.localidad, String(c.id)].some((v) => v !== null && normalizar(rutaCanonica(v)).includes(q))) : disponibles;
    return filtrados.sort((a,b) => Number(String(b.id) === q) - Number(String(a.id) === q));
  }, [candidatos, origen, texto]);

  const elegido = resultados.slice(0, 20).find((c) => c.id === destino?.id);
  const cambio = destino !== null && (!elegido || elegido.version_revision !== destino.version_revision);

  async function guardar() {
    if (!destino || ocupado || cambio) return;
    if (!USA_MOCK && !actor.trim()) return indicar('Indicá tu nombre o turno.');
    ocupar(true);
    indicar('');
    try {
      await repositorio.validacion.combinar(origen.id, destino.id, {
        actor: actor.trim(), version: origen.version_revision ?? '', versionDestino: destino.version_revision,
      });
      avisar({ estado: 'INFO', clave: `combinar-${origen.id}`, titulo: `Parte #${origen.id} combinado en #${destino.id}` });
      onCerrar();
    } catch (e) {
      indicar(e instanceof Error ? e.message : 'No se pudo completar la combinación.');
    } finally { ocupar(false); }
  }

  return (
    <Dialog open onOpenChange={(o) => !o && !ocupado && onCerrar()}>
      <DialogContent showCloseButton={!ocupado} className="max-h-[90dvh] overflow-y-auto sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Combinar evento #{origen.id}</DialogTitle>
          <DialogDescription>El evento origen queda revocado y sus observaciones pasan al destino.</DialogDescription>
        </DialogHeader>

        <Input disabled={ocupado} value={texto} onChange={(e) => { setTexto(e.target.value); setDestino(null); indicar(''); }} placeholder="Buscar por ruta, localidad o id" aria-label="Buscar evento destino" />

        {resultados.length > 20 && <p className="text-xs text-muted-foreground">Se muestran 20 de {resultados.length}. Buscá por número para elegir otro.</p>}
        <ul className="flex max-h-80 flex-col gap-1 overflow-y-auto">
          {resultados.slice(0, 20).map((c) => (
            <li key={c.id}>
              <button
                type="button"
                disabled={ocupado}
                onClick={() => { setDestino(c); indicar(''); }}
                aria-pressed={!cambio && destino?.id === c.id}
                className={cn(
                  'flex w-full items-center gap-2 rounded-md border border-transparent px-2 py-1.5 text-left text-xs hover:bg-accent',
                  !cambio && destino?.id === c.id && 'border-(--mapa-seleccion) bg-accent',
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

        {!USA_MOCK && <>
          <Label htmlFor="combinar-actor">Responsable</Label>
          <Input id="combinar-actor" required disabled={ocupado} value={actor} onChange={(e) => identificar(e.target.value)}
            placeholder="Tu nombre o turno" maxLength={160} />
        </>}
        {cambio && <p role="alert" className="text-sm text-destructive">El destino cambió. Revisalo antes de volver a seleccionarlo.</p>}
        {error && <p role="alert" className="text-sm text-destructive">{error}
            {error.startsWith('La sesión') && <a className="ml-1 underline" href="/login" target="_blank" rel="noopener">Ingresar</a>}
          </p>}
        <Button disabled={ocupado || !destino || cambio} onClick={guardar}>
          {ocupado ? 'Combinando…' : destino && !cambio ? `Combinar en #${destino.id}` : 'Elegí un destino'}
        </Button>
      </DialogContent>
    </Dialog>
  );
}
