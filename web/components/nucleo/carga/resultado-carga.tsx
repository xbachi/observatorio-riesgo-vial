import Link from 'next/link';
import { CheckCircle2 } from 'lucide-react';

import { InsigniaSituacion } from '@/components/nucleo/comunes';
import { Button } from '@/components/ui/button';
import type { ResultadoCarga as ResultadoCargaTipo } from '@/data';

import { TituloBloque } from './titulo-bloque';

interface ResultadoCargaProps {
  resultado: ResultadoCargaTipo;
  onOtra: () => void;
}

/** Confirmación tras crear la carga: ids, situación resultante y accesos directos al mapa/ficha/crudo. */
export function ResultadoCarga({ resultado, onOtra }: ResultadoCargaProps) {
  const { observacion, evento, documento } = resultado;
  const hrefMapa = evento ? `/nucleo?seleccionado=${evento.id}` : '/nucleo';

  return (
    <div role="status" className="animar-aparecer flex flex-col gap-3 rounded-[var(--radio-card)] border-2 border-(--salud-sana) bg-card p-5 shadow-[var(--sombra-card)]">
      <div className="flex items-center gap-2">
        <CheckCircle2 className="size-4 shrink-0 text-(--salud-sana)" aria-hidden={true} />
        <TituloBloque>Creado</TituloBloque>
      </div>

      <p className="text-[13px] text-foreground">
        Observación #{observacion.id}
        {evento && (
          <>
            {' · evento #'}
            {evento.id}
            {' '}
            <InsigniaSituacion situacion={evento.situacion} severidad={evento.severidad} compacta className="ml-1 align-middle" />
          </>
        )}
        {' · documento #'}
        {documento.id}
      </p>

      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="outline" className="rounded-full" nativeButton={false} render={<Link href={hrefMapa} />}>
          Ver en el mapa
        </Button>
        {evento && (
          <Button size="sm" variant="outline" className="rounded-full" nativeButton={false} render={<Link href={`/nucleo/eventos/${evento.id}`} />}>
            Abrir ficha
          </Button>
        )}
        <Button size="sm" variant="outline" className="rounded-full" nativeButton={false} render={<Link href={`/nucleo/documentos/${documento.id}`} />}>
          Ver crudo
        </Button>
        <Button size="sm" type="button" className="rounded-full" onClick={onOtra}>
          Cargar otra
        </Button>
      </div>
    </div>
  );
}
