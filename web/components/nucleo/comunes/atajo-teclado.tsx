'use client';

import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { cn } from '@/lib/utils';

interface AtajoTecladoProps {
  teclas: string[];
  className?: string;
}

/** Combinación de teclas en `<kbd>` mono, separadas por "+". */
export function AtajoTeclado({ teclas, className }: AtajoTecladoProps) {
  return (
    <span className={cn('inline-flex items-center gap-0.5', className)}>
      {teclas.map((tecla, indice) => (
        <span key={`${tecla}-${indice}`} className="inline-flex items-center">
          <kbd className="rounded border border-border bg-muted px-1.5 py-0.5 font-mono text-[0.7rem] text-muted-foreground">
            {tecla}
          </kbd>
          {indice < teclas.length - 1 && <span className="px-0.5 text-muted-foreground">+</span>}
        </span>
      ))}
    </span>
  );
}

interface AtajoDescripcion {
  teclas: string[];
  descripcion: string;
}

interface HojaAtajosProps {
  atajos: AtajoDescripcion[];
  abierto: boolean;
  onCerrar: () => void;
}

/** Diálogo con la lista completa de atajos disponibles en la pantalla actual. */
export function HojaAtajos({ atajos, abierto, onCerrar }: HojaAtajosProps) {
  return (
    <Dialog
      open={abierto}
      onOpenChange={(siguienteAbierto) => {
        if (!siguienteAbierto) onCerrar();
      }}
    >
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Atajos de teclado</DialogTitle>
          <DialogDescription>Accesos rápidos disponibles en esta pantalla.</DialogDescription>
        </DialogHeader>
        <ul className="flex flex-col gap-2 text-sm">
          {atajos.map((atajo) => (
            <li key={atajo.descripcion} className="flex items-center justify-between gap-4">
              <span className="text-muted-foreground">{atajo.descripcion}</span>
              <AtajoTeclado teclas={atajo.teclas} />
            </li>
          ))}
        </ul>
      </DialogContent>
    </Dialog>
  );
}
