'use client';

import { useEffect, useMemo, useState, type RefObject } from 'react';

import type { CategoriaAmenaza, EventoNucleo } from '@/data';
import { useNavegacionLista } from '@/lib/nucleo/navegacion-lista';

import { BloqueEventos, ORDEN_BLOQUES_CATEGORIA, type ClaveBloque } from './bloque-eventos';
import type { EstadoVisibilidad } from './visibilidad-categorias';

const CLAVE_SESSION_STORAGE = 'nucleo.bloques.colapsados';

function leerColapsados(): Set<ClaveBloque> {
  if (typeof window === 'undefined') return new Set();
  try {
    const crudo = window.sessionStorage.getItem(CLAVE_SESSION_STORAGE);
    if (!crudo) return new Set();
    return new Set(JSON.parse(crudo) as ClaveBloque[]);
  } catch {
    return new Set();
  }
}

function guardarColapsados(colapsados: ReadonlySet<ClaveBloque>) {
  if (typeof window === 'undefined') return;
  try {
    window.sessionStorage.setItem(CLAVE_SESSION_STORAGE, JSON.stringify([...colapsados]));
  } catch {
    // Si el navegador bloquea el almacenamiento, conservar sólo el estado local.
  }
}

interface Bloque {
  clave: ClaveBloque;
  eventos: EventoNucleo[];
  total: number;
}

/** Agrupa por categoría (orden alfabético fijo) preservando el orden que ya trae `eventos`; "sin geolocalizar" (geom null) siempre al final. */
function agruparPorBloque(eventos: EventoNucleo[], conteosTotal: Partial<Record<ClaveBloque, number>>): Bloque[] {
  const porCategoria = new Map<CategoriaAmenaza, EventoNucleo[]>();
  const sinGeolocalizar: EventoNucleo[] = [];
  for (const evento of eventos) {
    if (evento.geom === null) {
      sinGeolocalizar.push(evento);
      continue;
    }
    const lista = porCategoria.get(evento.categoria);
    if (lista) lista.push(evento);
    else porCategoria.set(evento.categoria, [evento]);
  }

  const bloques: Bloque[] = [];
  for (const categoria of ORDEN_BLOQUES_CATEGORIA) {
    const lista = porCategoria.get(categoria);
    if (!lista || lista.length === 0) continue;
    bloques.push({ clave: categoria, eventos: lista, total: conteosTotal[categoria] ?? lista.length });
  }
  if (sinGeolocalizar.length > 0) {
    bloques.push({ clave: 'sin_geolocalizar', eventos: sinGeolocalizar, total: conteosTotal.sin_geolocalizar ?? sinGeolocalizar.length });
  }
  return bloques;
}

interface ListaEventosProps {
  /** ya filtrados y ordenados (vienen de `useEventos`); se agrupan acá por categoría */
  eventos: EventoNucleo[];
  /** conteo sin filtrar por bloque, para mostrar "visibles/total" en la cabecera cuando hay filtros activos */
  conteosTotal: Partial<Record<ClaveBloque, number>>;
  seleccionadoId: number | null;
  onSeleccionar: (evento: EventoNucleo) => void;
  onHover: (evento: EventoNucleo | null) => void;
  onFiltrarCategoria: (categoria: CategoriaAmenaza) => void;
  /** estado del ojo de cada cabecera: qué está dibujando el mapa, no qué está filtrado */
  visibilidadPorCategoria: Record<CategoriaAmenaza, EstadoVisibilidad>;
  onAlternarVisibilidad: (categoria: CategoriaAmenaza) => void;
  refLista: RefObject<HTMLDivElement | null>;
}

/** Lista de eventos agrupada en bloques colapsables por categoría, con roving tabindex entre bloques expandidos. */
export function ListaEventos({ eventos, conteosTotal, seleccionadoId, onSeleccionar, onHover, onFiltrarCategoria, visibilidadPorCategoria, onAlternarVisibilidad, refLista }: ListaEventosProps) {
  const [colapsados, setColapsados] = useState<Set<ClaveBloque>>(() => leerColapsados());
  const [indiceActivo, setIndiceActivo] = useState(0);

  const bloques = useMemo(() => agruparPorBloque(eventos, conteosTotal), [eventos, conteosTotal]);

  const filasVisibles = useMemo(() => bloques.flatMap((b) => (colapsados.has(b.clave) ? [] : b.eventos)), [bloques, colapsados]);

  function cambiarColapso(clave: ClaveBloque, colapsado: boolean) {
    setColapsados((prev) => {
      const siguiente = new Set(prev);
      if (colapsado) siguiente.add(clave);
      else siguiente.delete(clave);
      guardarColapsados(siguiente);
      return siguiente;
    });
  }

  function expandirTodo() {
    setColapsados(new Set());
    guardarColapsados(new Set());
  }

  function colapsarTodo() {
    const todas = new Set(bloques.map((b) => b.clave));
    setColapsados(todas);
    guardarColapsados(todas);
  }

  // Selección desde el mapa/URL: si el evento está en un bloque colapsado, expandirlo primero.
  useEffect(() => {
    if (seleccionadoId === null) return;
    const bloque = bloques.find((b) => b.eventos.some((e) => e.id === seleccionadoId));
    if (bloque && colapsados.has(bloque.clave)) cambiarColapso(bloque.clave, false);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- sólo reacciona a que cambie la selección o los bloques
  }, [seleccionadoId, bloques]);

  // Una vez expandido (o si ya lo estaba), llevarlo a la vista.
  useEffect(() => {
    if (seleccionadoId === null) return;
    const marco = requestAnimationFrame(() => {
      refLista.current?.querySelector(`[data-evento-id="${seleccionadoId}"]`)?.scrollIntoView({ block: 'nearest' });
    });
    return () => cancelAnimationFrame(marco);
  }, [seleccionadoId, colapsados, refLista]);

  // La selección puede venir del mapa: sigue la fila activa del roving tabindex.
  useEffect(() => {
    if (seleccionadoId === null) return;
    const i = filasVisibles.findIndex((e) => e.id === seleccionadoId);
    if (i >= 0) setIndiceActivo(i);
  }, [seleccionadoId, filasVisibles]);

  // El filtro (o el colapso de bloques) puede achicar la lista por debajo del índice activo.
  useEffect(() => {
    if (filasVisibles.length > 0 && indiceActivo >= filasVisibles.length) setIndiceActivo(filasVisibles.length - 1);
  }, [filasVisibles.length, indiceActivo]);

  // Sólo mueve el foco del DOM si ya había foco dentro de la lista (navegación por teclado en curso).
  useEffect(() => {
    const contenedor = refLista.current;
    if (!contenedor || !contenedor.contains(document.activeElement)) return;
    const id = filasVisibles[indiceActivo]?.id;
    if (id === undefined) return;
    contenedor.querySelector<HTMLElement>(`[data-evento-id="${id}"]`)?.focus();
  }, [indiceActivo, filasVisibles, refLista]);

  const { onKeyDown } = useNavegacionLista({
    cantidad: filasVisibles.length,
    indiceActivo,
    onCambiar: setIndiceActivo,
    onActivar: (i) => {
      const evento = filasVisibles[i];
      if (evento) onSeleccionar(evento);
    },
  });

  const indiceActivoId = filasVisibles[indiceActivo]?.id ?? null;

  return (
    <div className="flex min-h-0 min-w-0 flex-1 flex-col">
      <div className="flex h-7 shrink-0 items-center justify-end gap-2 border-b border-border px-2.5 text-[11px] text-muted-foreground">
        <button type="button" onClick={expandirTodo} className="hover:text-foreground hover:underline">
          Expandir todo
        </button>
        <span aria-hidden="true">·</span>
        <button type="button" onClick={colapsarTodo} className="hover:text-foreground hover:underline">
          Colapsar todo
        </button>
      </div>
      <div
        ref={refLista}
        role="listbox"
        aria-label="Eventos"
        onKeyDown={onKeyDown}
        className="animar-escalonado flex min-h-0 min-w-0 flex-1 flex-col gap-2 overflow-y-auto p-2"
      >
        {bloques.map((bloque) => {
          const clave = bloque.clave;
          return (
            <BloqueEventos
              key={clave}
              clave={clave}
              eventos={bloque.eventos}
              total={bloque.total}
              colapsado={colapsados.has(clave)}
              onCambiarColapsado={(colapsado) => cambiarColapso(clave, colapsado)}
              onFiltroRapido={clave === 'sin_geolocalizar' ? undefined : () => onFiltrarCategoria(clave)}
              estadoVisibilidad={clave === 'sin_geolocalizar' ? undefined : visibilidadPorCategoria[clave]}
              onAlternarVisibilidad={clave === 'sin_geolocalizar' ? undefined : () => onAlternarVisibilidad(clave)}
              seleccionadoId={seleccionadoId}
              indiceActivoId={indiceActivoId}
              onSeleccionar={onSeleccionar}
              onHover={onHover}
            />
          );
        })}
      </div>
    </div>
  );
}
