'use client';

/**
 * Hooks de lectura sobre `repositorio`. Leen la instantánea vía `useSyncExternalStore` y
 * computan con los helpers que expone `repositorio-activo.ts`, que es quien elige entre el
 * mock y Postgres. Por eso ningún componente sabe contra qué backend está corriendo.
 *
 * Contra Postgres los tres hooks de detalle devuelven `undefined` mientras el fetch viaja
 * (`null` significa "no existe"); el re-render lo dispara `inst.version`, que el repositorio
 * incrementa cuando el detalle aterriza.
 */
import { useMemo, useSyncExternalStore } from 'react';
import { repositorio } from './repositorio-activo';
import { armarDetalleDocumento, armarDetalleEvento, armarDetalleFuente, filtrarYOrdenar } from './repositorio-activo';
import type { AmenazaNucleo, DetalleDocumento, DetalleEvento, DetalleFuente, FiltrosEventos, FuenteNucleo, Instantanea, SaludSistema } from './tipos-front';
import type { EstadoAmenaza, VentanaHoras } from './tipos';

export function useInstantanea(): Instantanea {
  return useSyncExternalStore(repositorio.suscribir, repositorio.instantanea, repositorio.instantanea);
}

export function useEventos(filtros?: FiltrosEventos): { eventos: ReturnType<typeof filtrarYOrdenar>; total: number } {
  const inst = useInstantanea();
  const claveFiltros = JSON.stringify(filtros ?? {}, (_k, v) => (v instanceof Set ? [...v] : v));

  return useMemo(
    () => ({ eventos: filtrarYOrdenar(inst, filtros), total: inst.eventos.length }),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `claveFiltros` serializa `filtros`
    [inst.version, claveFiltros],
  );
}

/** `id === null` (nada seleccionado) devuelve `null` sin pedir nada. */
export function useEvento(id: number | null): DetalleEvento | null | undefined {
  const inst = useInstantanea();
  return useMemo(() => (inst.cargando || id === null ? (id === null ? null : undefined) : armarDetalleEvento(inst, id)), [inst, id]);
}

export function useFuentes(): FuenteNucleo[] {
  const inst = useInstantanea();
  return inst.fuentes;
}

export function useFuente(id: number): DetalleFuente | null | undefined {
  const inst = useInstantanea();
  return useMemo(() => (inst.cargando ? undefined : armarDetalleFuente(inst, id)), [inst, id]);
}

export function useDocumento(id: number): DetalleDocumento | null | undefined {
  const inst = useInstantanea();
  return useMemo(() => (inst.cargando ? undefined : armarDetalleDocumento(inst, id)), [inst, id]);
}

export function useSalud(): SaludSistema {
  const inst = useInstantanea();
  return inst.salud;
}

export function useAmenazas(f?: { ventana?: VentanaHoras; estados?: EstadoAmenaza[] }): AmenazaNucleo[] {
  const inst = useInstantanea();
  return useMemo(() => {
    let resultado = inst.amenazas;
    if (f?.ventana !== undefined) resultado = resultado.filter((a) => a.ventana_horas === f.ventana);
    if (f?.estados && f.estados.length > 0) {
      const estados = f.estados;
      resultado = resultado.filter((a) => estados.includes(a.estado));
    }
    return resultado;
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `f` se compara por valor abajo
  }, [inst.version, f?.ventana, f?.estados?.join(',')]);
}
