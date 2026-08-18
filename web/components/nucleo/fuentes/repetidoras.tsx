import Link from 'next/link';

import { InsigniaSalud } from '@/components/nucleo/comunes';
import type { FuenteNucleo } from '@/data';

import { TituloBloque } from './titulo-bloque';

interface RepetidorasProps {
  repetidoras: readonly FuenteNucleo[];
  originadora: FuenteNucleo | null;
}

/** Tarjeta "Linaje": hacia dónde repite esta fuente (si es repetidora) o quién la repite a ella (si es originadora). */
export function Repetidoras({ repetidoras, originadora }: RepetidorasProps) {
  return (
    <div className="flex flex-col gap-2 rounded-lg border border-border bg-card p-3">
      <TituloBloque>Linaje</TituloBloque>
      {originadora ? (
        <p className="text-[12px] text-foreground">
          Repite a{' '}
          <Link href={`/nucleo/fuentes/${originadora.id}`} className="font-medium text-(--mapa-seleccion) hover:underline">
            {originadora.nombre}
          </Link>
        </p>
      ) : repetidoras.length > 0 ? (
        <div className="flex flex-col gap-1.5">
          <p className="text-[12px] text-muted-foreground">
            La republican {repetidoras.length} fuentes (no cuentan como evidencia independiente).
          </p>
          <ul className="flex flex-col gap-1">
            {repetidoras.map((r) => (
              <li key={r.id} className="flex items-center gap-1.5 text-[12px]">
                <InsigniaSalud estado={r.estado_salud} compacta />
                <Link href={`/nucleo/fuentes/${r.id}`} className="text-foreground hover:underline">
                  {r.nombre}
                </Link>
              </li>
            ))}
          </ul>
        </div>
      ) : (
        <p className="text-[12px] text-muted-foreground">Fuente originadora sin repetidoras.</p>
      )}
    </div>
  );
}
