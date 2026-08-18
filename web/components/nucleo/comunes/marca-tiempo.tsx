import { formatearFechaHora, formatearHace } from '@/lib/formato';

type ModoMarcaTiempo = 'absoluto' | 'relativo' | 'ambos';

interface MarcaTiempoProps {
  valor: string | null;
  modo?: ModoMarcaTiempo;
  vacio?: string;
  className?: string;
}

/** `<time>` con fecha absoluta y/o relativa, en horario de Argentina. `null` ⇒ `vacio`. */
export function MarcaTiempo({ valor, modo = 'absoluto', vacio = '—', className }: MarcaTiempoProps) {
  if (!valor) {
    return <span className={className}>{vacio}</span>;
  }
  const absoluto = formatearFechaHora(valor);
  const relativo = formatearHace(valor);
  const texto = modo === 'relativo' ? relativo : modo === 'ambos' ? `${absoluto} (${relativo})` : absoluto;
  const titulo = modo === 'relativo' ? absoluto : modo === 'absoluto' ? relativo : undefined;
  return (
    <time dateTime={valor} title={titulo} className={className}>
      {texto}
    </time>
  );
}
