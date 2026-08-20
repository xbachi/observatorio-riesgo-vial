import {
  coberturaDeLaRed,
  coberturaFuentes,
  coberturaFenomenoRol,
  coberturaEventosSinUbicacion,
  coberturaEventosSinTramo,
  eventosRecuperadosPorFrontera,
  estacionesSinIngesta,
} from '@/lib/consultas';
import { formatearNumero } from '@/lib/formato';

import { HeaderCobertura } from '@/components/cobertura/header-cobertura';
import { BloqueCpasRed } from '@/components/cobertura/bloque-capas-red';
import { BloqueEventosSinUbicacion } from '@/components/cobertura/bloque-eventos-sin-ubicacion';
import { BloqueEventosSinTramo } from '@/components/cobertura/bloque-eventos-sin-tramo';
import { BloqueFenomenoRol } from '@/components/cobertura/bloque-fenomeno-rol';
import { TablaRutasPeor } from '@/components/cobertura/tabla-rutas-peor';
import { TablaProvincias } from '@/components/cobertura/tabla-provincias';
import { BloqueFuentesAtraso } from '@/components/cobertura/bloque-fuentes-atraso';
import { BloqueEstacionesSinIngesta } from '@/components/cobertura/bloque-estaciones-sin-ingesta';

export const dynamic = 'force-dynamic';

export default async function PaginaCobertura() {
  const [
    red,
    fuentes,
    fenomenoRol,
    sinUbicacion,
    sinTramo,
    recuperadosFrontera,
    estacionesSinLeer,
  ] = await Promise.all([
    coberturaDeLaRed(12),
    coberturaFuentes(),
    coberturaFenomenoRol(24),
    coberturaEventosSinUbicacion(40),
    coberturaEventosSinTramo(40),
    eventosRecuperadosPorFrontera(),
    estacionesSinIngesta(),
  ]);

  const { resumen, peoresRutas, porProvincia } = red;

  if (!resumen || resumen.tramos === 0) {
    return (
      <div className="space-y-3 p-5">
        <h1 className="text-[22px] font-semibold text-foreground">Cobertura</h1>
        <div className="rounded-[var(--radio-card)] border border-border bg-muted p-4 text-[11px] text-muted-foreground">
          La tabla <code className="font-mono text-[10px]">red_vial</code> está vacía: no hay tramos sobre los que medir cobertura.
        </div>
      </div>
    );
  }

  const total = resumen.tramos;
  const sinProvincia = porProvincia.find((p) => p.provincia === null);
  const conProvincia = porProvincia.filter((p) => p.provincia !== null);

  return (
    <div>
      <div className="animar-escalonado mx-auto flex max-w-[1600px] flex-col gap-4 p-5">
        <HeaderCobertura resumen={resumen} total={total} />
        <BloqueCpasRed resumen={resumen} total={total} />
        <BloqueEventosSinUbicacion datos={sinUbicacion} />
        <BloqueEventosSinTramo datos={sinTramo} recuperados={recuperadosFrontera} />
        <BloqueFenomenoRol filas={fenomenoRol} />

        <div className="grid gap-4 lg:grid-cols-2">
          <TablaRutasPeor rutas={peoresRutas} />
          <TablaProvincias sinProvincia={sinProvincia} conProvincia={conProvincia} total={total} />
        </div>

        <BloqueFuentesAtraso fuentes={fuentes} />
        <BloqueEstacionesSinIngesta filas={estacionesSinLeer} />
      </div>
    </div>
  );
}
