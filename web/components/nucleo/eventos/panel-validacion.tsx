'use client';

import { useState } from 'react';
import { Check, Combine, Pencil, XCircle } from 'lucide-react';

import { Button } from '@/components/ui/button';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { USA_MOCK, repositorio, type EventoNucleo } from '@/data';
import { Dictamen } from '@/components/seguimiento/dictamen';

interface PanelValidacionProps {
  evento: EventoNucleo;
  onConfirmar: () => void;
  onEditar: () => void;
  onDescartar: (veredicto: 'incorrecto' | 'no_es_vial') => void;
  onCombinar: () => void;
}

/** La revisión real exige el mismo respaldo en el mapa y en la ficha. */
export function PanelValidacion({ evento, onConfirmar, onEditar, onDescartar, onCombinar }: PanelValidacionProps) {
  const [popoverAbierto, setPopoverAbierto] = useState(false);

  if (!USA_MOCK) {
    if (!evento.version_revision || !evento.motivo_revision) return null;
    return <section className="op-ficha border-t border-border pt-3">
      <Dictamen clase="parte" id={evento.id} version={evento.version_revision}
        motivo={evento.motivo_revision} documento={evento.documento_revision}
        guardarEnFicha={() => repositorio.cargarEscenario('base')} />
      {evento.estado !== 'desmentido' && <div className="mt-3 flex flex-wrap gap-2">
        <Button size="sm" variant="outline" onClick={onEditar}>Editar parte</Button>
        <Button size="sm" variant="outline" onClick={onCombinar}>Combinar partes</Button>
      </div>}
    </section>;
  }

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

        </Button>

        <Button size="sm" variant="outline" onClick={onEditar} aria-label={`Editar evento #${evento.id}`} className="gap-1.5">
          <Pencil className="size-3.5" aria-hidden="true" />
          Editar

        </Button>

        <Popover open={popoverAbierto} onOpenChange={setPopoverAbierto}>
          <PopoverTrigger render={<Button size="sm" variant="outline" aria-label={`Descartar evento #${evento.id}`} className="gap-1.5" />}>
            <XCircle className="size-3.5" aria-hidden="true" />
            Descartar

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

        </Button>
      </div>
    </div>
  );
}
