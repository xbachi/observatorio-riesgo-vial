import { formatearNumero } from '@/lib/formato';
import type { ResumenCoberturaRed } from '@/lib/consultas';

export function HeaderCobertura({
  resumen,
  total,
}: {
  resumen: ResumenCoberturaRed;
  total: number;
}) {
  return (
    <div className="flex flex-col gap-1">
      <h1 className="text-[22px] font-semibold text-foreground">Cobertura</h1>
      <p className="text-[11px] text-muted-foreground leading-relaxed">
        Tablero de progreso del plan: qué sabemos de la red vial y qué tan al día está cada fuente.
        Cada capa vacía es una celda que va a cambiar cuando entre la fuente que le corresponde, así que
        el hueco se muestra explícito en vez de esconderse detrás de un promedio.
      </p>
      <p className="text-[12px] text-muted-foreground mt-1">
        {formatearNumero(total)} tramos · {formatearNumero(resumen.km_totales, 0)} km declarados ·{' '}
        {formatearNumero(resumen.rutas)} rutas
      </p>
    </div>
  );
}
