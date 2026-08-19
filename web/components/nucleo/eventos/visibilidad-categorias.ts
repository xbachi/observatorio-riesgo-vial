import type { CapasVisibles, CategoriaAmenaza, Subcategoria } from '@/data';
import { SUBCATEGORIAS_POR_CATEGORIA } from '@/data';

/**
 * Visibilidad de una categoría entera en el mapa, derivada de sus subcategorías.
 *
 * Vive acá y no dentro de un componente porque hay DOS controles que prenden y
 * apagan lo mismo —el ojo de la cabecera de cada bloque de la lista y el árbol
 * del panel "Capas"— y si cada uno tuviera su propia versión de "¿está
 * prendida?" alcanzaría con que uno tratara distinto el caso mixto para que los
 * dos se contradigan en pantalla sobre el mismo estado.
 */
export type EstadoVisibilidad = 'todas' | 'algunas' | 'ninguna';

export function estadoCategoria(categoria: CategoriaAmenaza, subVisibles: ReadonlySet<Subcategoria>): EstadoVisibilidad {
  const subs = SUBCATEGORIAS_POR_CATEGORIA[categoria];
  const prendidas = subs.filter((s) => subVisibles.has(s)).length;
  if (prendidas === 0) return 'ninguna';
  if (prendidas === subs.length) return 'todas';
  return 'algunas';
}

/**
 * Prende o apaga la categoría entera. `algunas` cuenta como prendida, así que
 * el primer clic APAGA: desde un estado mixto lo que se quiere es sacar la
 * categoría de encima, no completarla.
 */
export function alternarCategoria(visibles: CapasVisibles, categoria: CategoriaAmenaza): CapasVisibles {
  const subs = SUBCATEGORIAS_POR_CATEGORIA[categoria];
  const apagar = estadoCategoria(categoria, visibles.subcategorias) !== 'ninguna';
  const siguiente = new Set(visibles.subcategorias);
  for (const s of subs) {
    if (apagar) siguiente.delete(s);
    else siguiente.add(s);
  }
  return { ...visibles, subcategorias: siguiente };
}
