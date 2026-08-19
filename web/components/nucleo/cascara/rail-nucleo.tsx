'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { ChartNoAxesColumn, ClipboardCheck, FilePlus2, FlaskConical, LayoutDashboard, Map, Info, Radio, Rss, ScanSearch, TriangleAlert, Truck } from 'lucide-react';
import type { LucideIcon } from 'lucide-react';

import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { USA_MOCK, useInstantanea } from '@/data';
import { usePendientesSinResponder } from '@/components/vigilante-alertas';
import type { NombreEscenario } from '@/data';
import { cn } from '@/lib/utils';

import { ConmutadorTema } from './conmutador-tema';
import { SelectorEscenario } from './selector-escenario';

interface Destino {
  href: string;
  etiqueta: string;
  Icono: LucideIcon;
}

// El rail es la navegación del sitio: acá se agrega cada pantalla a medida que
// adopta esta cáscara. Las que todavía no migraron siguen colgando de la nav
// vieja del header, que se retira cuando no quede ninguna.
const DESTINOS: Destino[] = [
  { href: '/resumen', etiqueta: 'Resumen', Icono: LayoutDashboard },
  { href: '/mapa', etiqueta: 'Mapa', Icono: Map },
  { href: '/', etiqueta: 'Feed', Icono: Rss },
  { href: '/amenazas', etiqueta: 'Amenazas', Icono: TriangleAlert },
  { href: '/revision', etiqueta: 'Revisión', Icono: ClipboardCheck },
  { href: '/cobertura', etiqueta: 'Cobertura', Icono: ScanSearch },
  { href: '/fuentes', etiqueta: 'Fuentes', Icono: Radio },
  { href: '/metricas', etiqueta: 'Métricas', Icono: ChartNoAxesColumn },
  { href: '/aparcaderos', etiqueta: 'Playas', Icono: Truck },
  { href: '/carga', etiqueta: 'Carga', Icono: FilePlus2 },
];

const ETIQUETA_ESCENARIO_CORTA: Record<NombreEscenario, string> = {
  base: 'Base',
  quinientos: '500 ev.',
  vacio: 'Vacío',
  apagon: 'Apagón',
  sano: 'Sano',
};

/**
 * Rail vertical fijo (--carril-ancho): marca, navegación entre las tres
 * pantallas del núcleo y utilidades (tema, escenario de fixtures, volver).
 * Reemplaza la nav horizontal que tenía `EncabezadoNucleo`.
 */
export function RailNucleo() {
  const ruta = usePathname();
  const escenario = useInstantanea().escenario;
  const pendientes = usePendientesSinResponder();

  return (
    <nav
      aria-label="Navegación del núcleo"
      className="flex w-(--carril-ancho) shrink-0 flex-col items-center gap-1 border-r border-border bg-card py-2.5"
    >
      <div
        role="img"
        aria-label="Núcleo · Inteligencia territorial"
        title="Núcleo · Inteligencia territorial"
        className="mb-3 flex size-9 shrink-0 items-center justify-center rounded-(--radio-control) bg-primary text-sm font-bold text-primary-foreground"
      >
        N
      </div>

      <div className="flex flex-1 flex-col items-center gap-1">
        {DESTINOS.map(({ href, etiqueta, Icono }) => {
          const activo = href === '/' ? ruta === '/' : ruta === href || ruta.startsWith(href + '/');
          return (
            <Link
              key={href}
              href={href}
              aria-current={activo ? 'page' : undefined}
              className={cn(
                'transicion-rapida flex w-14 flex-col items-center gap-1 rounded-(--radio-control) py-1.5',
                activo ? 'bg-accent text-(--mapa-seleccion)' : 'text-muted-foreground hover:bg-muted hover:text-foreground',
              )}
            >
              <span className="relative">
                <Icono className="size-5" aria-hidden="true" />
                {/* El backlog de alertas era un aviso permanente tapando la
                    esquina. Es un estado, no un cambio, así que vive acá: se
                    ve siempre, no interrumpe nunca, y no se puede cerrar por
                    error. */}
                {href === '/amenazas' && pendientes > 0 && (
                  <span
                    className="dato-mono absolute -top-1.5 -right-2.5 min-w-4 rounded-full bg-(--salud-error) px-1 text-[9px] leading-4 font-semibold text-(--sev-critica-texto)"
                    title={`${pendientes} ${pendientes === 1 ? 'alerta espera' : 'alertas esperan'} respuesta`}
                  >
                    {pendientes > 99 ? '99+' : pendientes}
                  </span>
                )}
              </span>
              <span className="text-[9px] leading-none font-medium">{etiqueta}</span>
            </Link>
          );
        })}
      </div>

      <div className="flex flex-col items-center gap-1.5 pb-1">
        <ConmutadorTema />

        {/* El indicador de escenario existe SÓLO con fixtures, y no por
            prolijidad: su cartel dice "ningún dato de esta pantalla viene de
            una fuente real". Dejarlo con datos reales sería una mentira en
            pantalla. */}
        {USA_MOCK && (
          <Popover>
            <PopoverTrigger
              render={
                <button
                  type="button"
                  title="Datos de prueba: ningún dato de esta pantalla viene de una fuente real"
                  aria-label={`Escenario de datos cargado: ${ETIQUETA_ESCENARIO_CORTA[escenario]}`}
                  className="transicion-rapida flex w-14 flex-col items-center gap-1 rounded-(--radio-control) py-1.5 text-muted-foreground data-[popup-open]:bg-muted data-[popup-open]:text-foreground hover:bg-muted hover:text-foreground"
                />
              }
            >
              <FlaskConical className="size-5" aria-hidden="true" />
              <span className="dato-mono text-[9px] leading-none font-medium">{ETIQUETA_ESCENARIO_CORTA[escenario]}</span>
            </PopoverTrigger>
            <PopoverContent side="right" align="end" className="w-auto">
              <SelectorEscenario />
            </PopoverContent>
          </Popover>
        )}

        {/*
          Atribuciones. NO es decorativo y no se puede sacar: el plan gratuito
          de Open-Meteo sirve sus datos bajo CC BY 4.0, que EXIGE atribución, y
          toda la rama meteorológica del motor se apoya en esa fuente
          (`ingest/sources/clima/FUENTE.md`).

          Vivían en el <footer> del root layout, que esta cáscara apaga con
          `body:has([data-nucleo]) > footer { display: none }`. O sea que
          desaparecieron de todas las pantallas del núcleo sin que nadie lo
          notara. Acá vuelven, en el único lugar que está presente en las diez.
        */}
        <Popover>
          <PopoverTrigger
            render={
              <button
                type="button"
                title="Atribuciones y licencias de los datos"
                aria-label="Atribuciones y licencias de los datos"
                className="transicion-rapida flex size-9 items-center justify-center rounded-(--radio-control) text-muted-foreground data-[popup-open]:bg-muted data-[popup-open]:text-foreground hover:bg-muted hover:text-foreground"
              />
            }
          >
            <Info className="size-4" aria-hidden="true" />
          </PopoverTrigger>
          <PopoverContent side="right" align="end" className="w-64">
            <p className="text-[12px] leading-relaxed text-muted-foreground">
              Datos meteorológicos:{' '}
              <a href="https://open-meteo.com/" target="_blank" rel="noreferrer noopener" className="text-foreground underline underline-offset-2">
                Open-Meteo
              </a>{' '}
              (
              <a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noreferrer noopener" className="text-foreground underline underline-offset-2">
                CC BY 4.0
              </a>
              , uso no comercial). Mapa base:{' '}
              <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer noopener" className="text-foreground underline underline-offset-2">
                © OpenStreetMap contributors
              </a>
              .
            </p>
          </PopoverContent>
        </Popover>
      </div>
    </nav>
  );
}
