/**
 * Elige el backend de datos del núcleo y expone la MISMA superficie para los
 * dos, así `hooks.ts` y los componentes no saben cuál está corriendo.
 *
 * `NEXT_PUBLIC_NUCLEO_DATOS=mock` ⇒ fixtures; cualquier otra cosa (incluido no
 * definirla) ⇒ Postgres.
 *
 * El mock NO es deuda: se conserva porque cubre estados que la base real no
 * tiene hoy y que hay que poder mirar sin esperar a que pasen —`tomtom` con la
 * cuota al 91,5 % y el cortacircuito abierto por `AUTH`, 500 eventos para medir
 * la lista bajo carga, y los escenarios `vacio` y `apagon`—. Lo que sí es deuda
 * sería dejarlo desactualizado: cada campo nuevo de `tipos-front.ts` tiene que
 * llegar también a `data/fixtures/*` o esta rama deja de compilar, que es
 * exactamente la alarma que queremos.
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
