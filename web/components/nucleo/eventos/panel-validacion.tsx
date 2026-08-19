'use client';

import { useState } from 'react';
import { Check, Combine, Pencil, XCircle } from 'lucide-react';

import { AtajoTeclado } from '@/components/nucleo/comunes';
import { Button } from '@/components/ui/button';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import type { EventoNucleo } from '@/data';

interface PanelValidacionProps {
  evento: EventoNucleo;
  onConfirmar: () => void;
  onEditar: () => void;
  onDescartar: (veredicto: 'incorrecto' | 'no_es_vial') => void;
  onCombinar: () => void;
}

/** Las 4 acciones de un evento `pendiente_validacion`, con sus atajos (c/e/d/m). */
export function PanelValidacion({ evento, onConfirmar, onEditar, onDescartar, onCombinar }: PanelValidacionProps) {
  const [popoverAbierto, setPopoverAbierto] = useState(false);

  function elegirMotivo(v: 'incorrecto' | 'no_es_vial') {
    setPopoverAbierto(false);
    onDescartar(v);
  }

  return (
    <div className="sticky bottom-0 -mx-3 flex flex-col gap-2 border-t border-border bg-card/95 px-3 pt-2 pb-3 backdrop-blur-sm">
      <p className="text-[11px] font-medium tracking-[0.04em] text-muted-foreground uppercase">Pendiente de validar</p>
      <div className="flex flex-wrap gap-1.5">
        <Button size="sm" variant="outline" onClick={onConfirmar} aria-label={`Confirmar evento #${evento.id}`} className="gap-1.5">
          <Check className="size-3.5" aria-hidden="true" />
          Confirmar
          <AtajoTeclado teclas={['c']} />
        </Button>

        <Button size="sm" variant="outline" onClick={onEditar} aria-label={`Editar evento #${evento.id}`} className="gap-1.5">
          <Pencil className="size-3.5" aria-hidden="true" />
          Editar
          <AtajoTeclado teclas={['e']} />
        </Button>

        <Popover open={popoverAbierto} onOpenChange={setPopoverAbierto}>
          <PopoverTrigger render={<Button size="sm" variant="outline" aria-label={`Descartar evento #${evento.id}`} className="gap-1.5" />}>
            <XCircle className="size-3.5" aria-hidden="true" />
            Descartar
            <AtajoTeclado teclas={['d']} />
          </PopoverTrigger>
          <PopoverContent className="w-56">
            <p className="mb-1 text-xs font-medium text-foreground">Motivo del descarte</p>
            <div className="flex flex-col gap-1">
              <Button size="sm" variant="ghost" className="justify-start" onClick={() => elegirMotivo('incorrecto')}>
                Incorrecto
              </Button>
              <Button size="sm" variant="ghost" className="justify-start" onClick={() => elegirMotivo('no_es_vial')}>
                No es vial
              </Button>
            </div>
          </PopoverContent>
        </Popover>

        <Button size="sm" variant="outline" onClick={onCombinar} aria-label={`Combinar evento #${evento.id}`} className="gap-1.5">
          <Combine className="size-3.5" aria-hidden="true" />
          Combinar
          <AtajoTeclado teclas={['m']} />
        </Button>
      </div>
    </div>
  );
}
