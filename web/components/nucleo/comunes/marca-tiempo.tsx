import { emisionPosterior, formatearFechaHora, formatearHace, REVISAR_EMISION } from '@/lib/formato';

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

/** Comparar la hora declarada con la recepción de esta observación concreta. */
export function HoraParte({ parte, ...props }: Omit<MarcaTiempoProps, 'valor'> & {
  parte: { publicado_en: string | null; creado_en: string };
}) {
  if (!emisionPosterior(parte.publicado_en, parte.creado_en)) {
    return <MarcaTiempo {...props} valor={parte.publicado_en ?? parte.creado_en} />;
  }
  return (
    <span className={props.className} title={REVISAR_EMISION}>
      Recibido <MarcaTiempo valor={parte.creado_en} /> · Emisión a verificar <MarcaTiempo valor={parte.publicado_en} />
    </span>
  );
}
