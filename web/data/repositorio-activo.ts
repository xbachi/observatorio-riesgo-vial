/**
 * Elige el backend de datos del núcleo y expone la MISMA superficie para los
 * dos, así `hooks.ts` y los componentes no saben cuál está corriendo.
 *
 * `NEXT_PUBLIC_NUCLEO_DATOS=mock` ⇒ fixtures; cualquier otra cosa (incluido no
 * definirla) ⇒ Postgres. El default es la base porque el mock es lo
 * excepcional: se conserva sólo hasta terminar de migrar las 4 pantallas.
 *
 * `NEXT_PUBLIC_` y no una variable de servidor porque la decisión se toma en
 * el cliente, que es donde vive el almacén.
 */
import * as db from './repositorio-db';
import * as mock from './repositorio-mock';

export const USA_MOCK = process.env.NEXT_PUBLIC_NUCLEO_DATOS === 'mock';

const activo = USA_MOCK ? mock : db;

export const repositorio = activo.repositorio;
export const filtrarYOrdenar = activo.filtrarYOrdenar;
export const armarDetalleEvento = activo.armarDetalleEvento;
export const armarDetalleFuente = activo.armarDetalleFuente;
export const armarDetalleDocumento = activo.armarDetalleDocumento;
