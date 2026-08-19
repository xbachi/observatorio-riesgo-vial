'use client';

import { AlertCircle } from 'lucide-react';
import type { CausaSinTramo, CoberturaEventosSinTramo, EventoRecuperadoPorFrontera } from '@/lib/consultas';

/**
 * El radio de match estricto, en metros (`RADIO_GEOM_M` de `lib/consultas`).
 *
 * Se copia el número en vez de importarlo: este componente es `'use client'` y
 * `lib/consultas` importa `lib/db`, que importa `postgres`, que importa `net`
 * de Node. Un solo import de VALOR desde acá arrastraba el driver de Postgres
 * al bundle del navegador y tiraba abajo la compilación de TODAS las rutas con
 * "Module not found: Can't resolve 'net'" — no sólo la de cobertura.
 * TypeScript no lo ve porque el tipo existe; sólo revienta al empaquetar.
 * Los `import type` de este archivo sí son seguros: se borran al compilar.
 */
const RADIO_GEOM_M = 2000;
import { formatearNumero } from '@/lib/formato';
import { EstadoVacio } from '@/components/estado-vacio';

const GLOSA_CAUSA: Record<CausaSinTramo, React.ReactNode> = {
  sin_continuidad_vial: (
    <>
      <strong>No es una falla que haya que arreglar: es una abstención declarada</strong> (migración
      077). El evento es de un paso fronterizo que el catálogo{' '}
      <code className="font-mono text-[10px]">paso_continuidad_vial</code> clasificó como cruce por{' '}
      <strong>agua</strong>: no hay ruta que cruce, así que no hay tramo al que llegar. Arrastrar un
      cruce en lancha sobre el Paraná hasta la RN12 que pasa a 5 km inventaría un corte de la RN12
      porque no sale una lancha. Su contrapeso —a quién sí se recuperó ampliando el radio— está en la
      tabla de abajo.
    </>
  ),
  geom_lejos: (
    <>
      La geometría está a más de {RADIO_GEOM_M / 1000} km del tramo más cercano. La columna «distancia»
      separa las dos historias: apenas afuera del radio la ruta existe y no alcanzó; a decenas de
      kilómetros no hay ruta ahí, y eso es un hueco de la <strong>red</strong>, no del matcheo.
    </>
  ),
  ruta_sin_km_oficial: (
    <>
      La ruta existe en <code className="font-mono text-[10px]">red_vial</code> pero ninguno de sus
      tramos tiene <code className="font-mono text-[10px]">km_oficial</code>, así que el matcheo por
      progresiva está vedado. No es un bug: en la red provincial el km de un tramo es un desplazamiento
      sobre la traza, no una progresiva oficial.
    </>
  ),
  ruta_desconocida: (
    <>
      Ese nombre de ruta no existe en <code className="font-mono text-[10px]">red_vial</code>: o es
      una ruta que no cargamos, o el nombre que publica la fuente no coincide con el nuestro.
    </>
  ),
  km_fuera_de_rango: 'Progresiva fuera del rango de la ruta.',
  km_sin_ruta: 'Sin progresiva ni geometría — ingreso incompleto.',
};

export function BloqueEventosSinTramo({
  datos,
  recuperados,
}: {
  datos: CoberturaEventosSinTramo;
  recuperados: EventoRecuperadoPorFrontera[];
}) {
  const conCausa = Object.entries(datos.por_causa || {}) as Array<[CausaSinTramo, number]>;
  const mostrados = Object.values(datos.por_causa || {}).reduce((a, b) => a + b, 0);

  return (
    <div className="space-y-4">
      {/* Eventos sin tramo */}
      <div className="card-app space-y-4 p-4">
        <div className="flex items-center gap-2">
          <AlertCircle className="size-4 text-foreground" />
          <div className="flex-1">
            <h2 className="text-sm font-semibold text-foreground">Eventos sin tramo — por causa</h2>
            <p className="text-[11px] text-muted-foreground">
              Ubicados (geom o km) pero no matcheados a red_vial.
            </p>
          </div>
        </div>

        {mostrados === 0 ? (
          <div className="rounded-[var(--radio-card)] border border-border bg-muted p-4 text-[11px] text-muted-foreground">
            Todos los eventos ubicados matchean a un tramo.
          </div>
        ) : (
          <div className="space-y-2">
            {conCausa.map(([causa, cantidad]) => (
              <div
                key={causa}
                className="flex items-start gap-3 rounded-[var(--radio-control)] border border-border bg-muted p-3"
              >
                <div className="flex-1 text-[11px]">
                  <p className="font-medium text-foreground">{GLOSA_CAUSA[causa]}</p>
                  <p className="text-[10px] text-muted-foreground mt-1">
                    <strong>{formatearNumero(cantidad)}</strong> eventos
                  </p>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Recuperados por frontera */}
      {recuperados.length > 0 && (
        <div className="card-app space-y-4 p-4">
          <div className="flex items-center gap-2">
            <AlertCircle className="size-4 text-[var(--sev-baja)]" />
            <div className="flex-1">
              <h2 className="text-sm font-semibold text-foreground">Recuperados por radio de frontera</h2>
              <p className="text-[11px] text-muted-foreground leading-relaxed">
                La migración 077 tomó UNA decisión partida en dos mitades: a quién se deja afuera
                ({' '}<code className="font-mono text-[10px]">sin_continuidad_vial</code>) y a quién
                se mete adentro con el radio de frontera. Publicar sólo la abstención se leería como
                una mejora sin costo. Pasos terrestres que no matchearon con 2.000 m ampliados a 5 km.
              </p>
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-[11px]">
              <thead>
                <tr className="border-b border-border">
                  <th className="px-2 py-2 text-left font-medium text-muted-foreground">Evento</th>
                  <th className="px-2 py-2 text-left font-medium text-muted-foreground">Localidad</th>
                  <th className="px-2 py-2 text-right font-medium text-muted-foreground">Tramos</th>
                  <th className="px-2 py-2 text-right font-medium text-muted-foreground">Radio</th>
                  <th className="px-2 py-2 text-left font-medium text-muted-foreground">Fuentes</th>
                </tr>
              </thead>
              <tbody>
                {recuperados.map((r) => (
                  <tr key={r.id} className="border-b border-border hover:bg-accent">
                    <td className="px-2 py-2 font-mono text-muted-foreground">#{r.id}</td>
                    <td className="px-2 py-2 text-foreground">{r.localidad || '—'}</td>
                    <td className="px-2 py-2 text-right text-foreground tabular-nums">
                      {formatearNumero(r.tramos)}
                    </td>
                    <td className="px-2 py-2 text-right text-muted-foreground tabular-nums">
                      {formatearNumero(r.radio_aplicado_m, 0)} m
                    </td>
                    <td className="px-2 py-2 text-[10px]">
                      {r.fuentes.length === 0 ? '—' : r.fuentes.join(', ')}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
