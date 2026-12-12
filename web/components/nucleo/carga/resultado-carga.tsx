import Link from 'next/link';
import { CheckCircle2 } from 'lucide-react';

import { InsigniaSituacion } from '@/components/nucleo/comunes';
import { Button, buttonVariants } from '@/components/ui/button';
import type { ResultadoCarga as ResultadoCargaTipo } from '@/data';

import { TituloBloque } from './titulo-bloque';

interface ResultadoCargaProps {
  resultado: ResultadoCargaTipo;
  onOtra: () => void;
}

/** Confirmación tras crear la carga: ids, situación resultante y accesos directos al mapa/ficha/crudo. */
export function ResultadoCarga({ resultado, onOtra }: ResultadoCargaProps) {
  const { observacion, evento, documento } = resultado;
  const estiloEnlace = buttonVariants({ variant: 'outline', size: 'sm', className: 'rounded-full' });
  const vigente = evento && evento.vigente !== false && evento.situacion !== 'VENCIDO';
  const hrefMapa = evento ? `/mapa?modo=activos&seleccionado=${evento.id}` : '/mapa';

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
        {vigente && evento.geom && <Link className={estiloEnlace} href={hrefMapa}>
          Ver en el mapa
        </Link>}
        {evento && !vigente && <p className="w-full text-xs">El parte ya terminó. Queda en el historial y en su ficha.</p>}
        {vigente && !evento.geom && <p className="w-full text-xs">Sin posición en el mapa. Podés consultarlo en la ficha.</p>}
        {evento && (
          <Link className={estiloEnlace} href={`/eventos/${evento.id}`}>
            Abrir ficha
          </Link>
        )}
        <Link className={estiloEnlace} href={`/documentos/${documento.id}`}>
          Ver crudo
        </Link>
        <Button size="sm" type="button" className="rounded-full" onClick={onOtra}>
          Cargar otra
        </Button>
      </div>
    </div>
  );
}
