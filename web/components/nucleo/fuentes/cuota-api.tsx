import type { CuotaApi as CuotaApiValor } from '@/data';
import { formatearNumero, formatearPorcentaje } from '@/lib/formato';

import { TituloBloque } from './titulo-bloque';

interface CuotaApiProps {
  cuota: CuotaApiValor | null;
  claveFuente: string;
}

/**
 * Consumo del mes contra el tope del PROVEEDOR.
 *
 * Tres estados y ninguno se parece a otro:
 *   - sin contador   → esta fuente no gasta cuota este mes (no que no tenga tope);
 *   - contador sin tope → se mide, no se corta;
 *   - contador con tope → barra, y al agotarse la fuente se apaga o se pausa
 *     hasta fin de mes (CLAUDE.md, `core/cuotas.py`).
 *
 * Cuando el contador es compartido se dice con quién: `clima` e `inundacion`
 * se agotan JUNTAS porque el tope es de Open-Meteo, y una barra al 90 % en una
 * de las dos también es una advertencia sobre la otra.
 */
export function CuotaApi({ cuota, claveFuente }: CuotaApiProps) {
  return (
    <div className="card-app flex flex-col gap-2 p-4">
      <TituloBloque>Cuota de API del mes</TituloBloque>
      {cuota === null ? (
        <p className="text-[12px] text-muted-foreground">Sin contador este mes.</p>
      ) : cuota.tope === null ? (
        <p className="dato-mono text-[12px]">
          {formatearNumero(cuota.llamadas)} llamadas · sin tope declarado
        </p>
      ) : (
        (() => {
          const pct = cuota.tope > 0 ? Math.min((cuota.llamadas / cuota.tope) * 100, 100) : 0;
          const tono = pct >= 90 ? 'var(--salud-error)' : pct >= 70 ? 'var(--salud-atencion)' : 'var(--salud-sana)';
          return (
            <div className="flex flex-col gap-2">
              <svg
                viewBox="0 0 100 12"
                preserveAspectRatio="none"
                className="h-3 w-full"
                role="img"
                aria-label={`${formatearNumero(cuota.llamadas)} de ${formatearNumero(cuota.tope)} llamadas, ${formatearPorcentaje(pct)}`}
              >
                <rect x={0} y={0} width={100} height={12} fill="var(--muted)" />
                <rect x={0} y={0} width={pct} height={12} fill={tono} />
              </svg>
              <p className="dato-mono text-[12px]">
                {formatearNumero(cuota.llamadas)} / {formatearNumero(cuota.tope)} · {formatearPorcentaje(pct)}
              </p>
            </div>
          );
        })()
      )}
      {cuota !== null && (
        <p className="text-[11px] text-muted-foreground">
          período {cuota.periodo}
          {cuota.clave !== claveFuente && <> · contador del proveedor «{cuota.clave}»</>}
          {cuota.comparte_con !== null && cuota.comparte_con.length > 0 && (
            <> · compartido con {cuota.comparte_con.join(', ')}: se agotan juntas</>
          )}
        </p>
      )}
    </div>
  );
}
