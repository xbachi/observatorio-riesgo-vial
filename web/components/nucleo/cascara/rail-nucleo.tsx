'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { ArrowLeft, FilePlus2, FlaskConical, LayoutDashboard, Map, Radio } from 'lucide-react';
import type { LucideIcon } from 'lucide-react';

import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { USA_MOCK, useInstantanea } from '@/data';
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
  { href: '/fuentes', etiqueta: 'Fuentes', Icono: Radio },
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
          const activo = ruta === href || ruta.startsWith(href + '/');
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
              <Icono className="size-5" aria-hidden="true" />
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

        <Link
          href="/"
          title="Volver al observatorio"
          aria-label="Volver al observatorio"
          className="transicion-rapida flex size-9 items-center justify-center rounded-(--radio-control) text-muted-foreground hover:bg-muted hover:text-foreground"
        >
          <ArrowLeft className="size-4" aria-hidden="true" />
        </Link>
      </div>
    </nav>
  );
}
