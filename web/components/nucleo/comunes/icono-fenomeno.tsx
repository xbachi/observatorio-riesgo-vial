import { svgGlifoCategoria, svgGlifoFenomeno } from '@/components/nucleo/mapa/simbolos';
import type { CategoriaAmenaza, Fenomeno } from '@/data';
import { cn } from '@/lib/utils';

const ETIQUETAS_FENOMENO: Record<Fenomeno, string> = {
  lluvia: 'Lluvia',
  viento: 'Viento',
  nieve: 'Nieve',
  visibilidad: 'Visibilidad reducida',
  crecida: 'Crecida',
  fuego: 'Fuego',
  bloqueo: 'Bloqueo',
  conflicto: 'Conflicto',
};

const ETIQUETAS_CATEGORIA: Record<CategoriaAmenaza, string> = {
  meteorologia: 'Meteorología',
  hidrologia: 'Hidrología',
  incendios: 'Incendios',
  transporte: 'Transporte',
  infraestructura: 'Infraestructura',
  seguridad: 'Seguridad',
  geologia: 'Geología',
  ambiental: 'Ambiental',
  sin_clasificar: 'Sin clasificar',
};

// Clases literales por categoría (no interpoladas) para que Tailwind las detecte.
const COLOR_POR_CATEGORIA: Record<CategoriaAmenaza, string> = {
  meteorologia: 'text-(--cat-meteorologia)',
  hidrologia: 'text-(--cat-hidrologia)',
  incendios: 'text-(--cat-incendios)',
  transporte: 'text-(--cat-transporte)',
  infraestructura: 'text-(--cat-infraestructura)',
  seguridad: 'text-(--cat-seguridad)',
  geologia: 'text-(--cat-geologia)',
  ambiental: 'text-(--cat-ambiental)',
  sin_clasificar: 'text-(--cat-sin_clasificar)',
};

interface IconoFenomenoProps {
  fenomeno: Fenomeno | null;
  categoria?: CategoriaAmenaza;
  tamano?: number;
  className?: string;
}

/**
 * Glifo del fenómeno reportado; si no hay fenómeno (`null`), cae al glifo de
 * la categoría. Dibuja en `currentColor`: el color lo pone el contenedor
 * (o `categoria`, vía token `--cat-*`).
 */
export function IconoFenomeno({ fenomeno, categoria, tamano = 16, className }: IconoFenomenoProps) {
  const titulo = fenomeno ? ETIQUETAS_FENOMENO[fenomeno] : categoria ? ETIQUETAS_CATEGORIA[categoria] : 'Sin clasificar';
  const svg = fenomeno
    ? svgGlifoFenomeno(fenomeno, 'currentColor', tamano)
    : categoria
      ? svgGlifoCategoria(categoria, 'currentColor', tamano)
      : `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="${tamano}" height="${tamano}"><circle cx="16" cy="16" r="4" fill="currentColor" /></svg>`;

  return (
    <span
      role="img"
      aria-label={titulo}
      title={titulo}
      className={cn('inline-flex shrink-0 items-center justify-center', categoria ? COLOR_POR_CATEGORIA[categoria] : undefined, className)}
      style={{ width: tamano, height: tamano }}
      dangerouslySetInnerHTML={{ __html: svg }}
    />
  );
}
